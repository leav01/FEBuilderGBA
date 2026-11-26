using System;
using System.Diagnostics;
using System.IO;
using System.Text.Json;
using FEBuilderGBA;

internal static class RealProjectProbe
{
    const uint Bus = 0x08000000;
    const uint Tail = 0x03fffffc;

    // Some projects have a readable character editor and text table but no item row 1.
    // Use ordinary, named records only. Never infer a replacement table address.
    static string Observe(ROM rom, out uint slot, out string editor)
    {
        try
        {
            editor = "character-item-icon";
            return CorpusProbe.Observe(rom, out slot);
        }
        catch (InvalidDataException)
        {
            uint table = TextForm.GetBaseAddress();
            if (!U.isSafetyOffset(table, rom)) throw;
            foreach (bool unit in new[] { true, false })
            {
                uint first = unit ? UnitForm.GetUnitAddr(0) : ItemForm.GetItemAddr(1);
                if (!U.isSafetyOffset(first, rom)) continue;
                for (uint i = 0; i < 16; i++)
                {
                    uint addr = unit ? UnitForm.GetUnitAddr(i) : ItemForm.GetItemAddr(i + 1);
                    if (!U.isSafetyOffset(addr, rom) || (ulong)addr + 32 > (ulong)rom.Data.Length) continue;
                    uint id = rom.u16(addr);
                    if (id == 0 || (ulong)table + 4UL * id + 4 > (ulong)rom.Data.Length) continue;
                    slot = table + 4 * id;
                    uint pointer = rom.u32(slot) & 0x7fffffff;
                    if (pointer < Bus || pointer - Bus >= rom.Data.Length) continue;
                    string name = unit ? UnitForm.GetUnitNameByAddr(addr) : ItemForm.GetItemNameAddr(addr);
                    if (string.IsNullOrWhiteSpace(name) || name.Trim() == "???") continue;
                    editor = unit ? "character-text" : "item-text";
                    return Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(
                        System.Text.Encoding.UTF8.GetBytes(editor + ":" + name + ":" +
                            Convert.ToHexString(rom.Data, (int)addr, 32))));
                }
            }
            throw;
        }
    }

    internal static int Run(string[] args)
    {
        Environment.CurrentDirectory = Path.GetDirectoryName(args[1]);
        string phase = "open";
        try
        {
            string source = Path.GetFullPath(args[2]);
            ROM rom = CorpusProbe.Open(source);
            Console.WriteLine("OPENED");
            if (args[0] == "real-debug")
            {
                phase = "debug";
                CoreState.Config["func_auto_connect_emulator"] = "0";
                using Process p = MainFormUtil.RunAs("emulator2", "<<ROM>>", "");
                if (p == null) throw new IOException("FEB did not launch mGBA.");
                try
                {
                    if (!string.Equals(p.StartInfo.FileName, Path.Combine(CoreState.BaseDirectory,
                        "tools", "mGBA-rom64", "mGBA.exe"), StringComparison.OrdinalIgnoreCase))
                        throw new IOException("Debugger path differs from bundled mGBA.");
                    File.WriteAllText(args[3], p.Id.ToString());
                    var end = DateTime.UtcNow.AddSeconds(70);
                    while (!p.WaitForExit(80) && !File.Exists(args[3] + ".stop") && DateTime.UtcNow < end) { }
                }
                finally
                {
                    if (!p.HasExited) p.Kill();
                    p.WaitForExit();
                }
                return 0;
            }
            phase = "read-editors";
            string state = Observe(rom, out uint slot, out string editor);
            uint originalWord = rom.u32(slot);
            uint pointer = originalWord & 0x7fffffff;
            if (pointer < Bus || pointer - Bus >= rom.Data.Length)
                throw new InvalidDataException("Selected text does not refer to this ROM.");
            byte[] text = rom.getBinaryData(pointer - Bus, Math.Min(4096, rom.Data.Length - (int)(pointer - Bus)));
            Console.WriteLine("ADMITTED");
            phase = "convert";
            var start = new ProcessStartInfo(Path.Combine(CoreState.BaseDirectory, "FEBuilderGBA64-Expand.exe"))
                { UseShellExecute = false, CreateNoWindow = true };
            start.ArgumentList.Add("--convert");
            start.ArgumentList.Add(source);
            using (var converter = Process.Start(start))
            {
                if (!converter.WaitForExit(45000)) { converter.Kill(); throw new TimeoutException("Converter timeout."); }
                if (converter.ExitCode != 0) throw new IOException("Converter rejected input.");
            }
            string expanded = rom.Data.Length == (64 << 20) ? source : Path.Combine(Path.GetDirectoryName(source),
                Path.GetFileNameWithoutExtension(source) + "_64MiB", Path.GetFileName(source));
            phase = "expanded-open";
            var high = CorpusProbe.Open(expanded);
            if (high.Data.Length != (64 << 20) || !high.IsLinear64 || !high.Data.AsSpan(0,rom.Data.Length).SequenceEqual(rom.Data)
                || high.Data.AsSpan(rom.Data.Length).IndexOfAnyExcept((byte)0xff) >= 0
                || Observe(high, out uint same, out var highEditor) != state || highEditor != editor || same != slot)
                throw new InvalidDataException("Original bytes, padding or editor data changed on conversion.");
            phase = "allocate";
            var undo = CoreState.Undo.NewUndoData("Corpus verification");
            high.write_u32(slot, 0, undo);
            uint at = InputFormRef.WriteBinaryDataPointer(null, slot, text, null, undo);
            if (at < 0x02000000 || (ulong)at + (uint)text.Length > Tail - 4 || high.p32(slot) != at)
                throw new InvalidDataException("High text allocation failed.");
            high.write_u32(slot, (Bus + at) | (originalWord & 0x80000000), undo);
            if (Tail - 4 < rom.Data.Length) throw new InvalidDataException("No isolated end-of-ROM space.");
            high.write_p32(Tail - 4, Tail, undo);
            uint marker = ~high.u32(0x01fffffc);
            high.write_u32(Tail, marker, undo);
            CoreState.Undo.Push(undo);
            phase = "save";
            high.Save(args[3], false);
            phase = "reopen";
            var opened = CorpusProbe.Open(args[3]);
            if (!opened.Data.AsSpan().SequenceEqual(high.Data) || opened.p32(Tail - 4) != Tail ||
                opened.u32(Tail) != marker || opened.u32(slot) != ((Bus + at) | (originalWord & 0x80000000)) ||
                !opened.CompareByte(at, text) || Observe(opened, out same, out var reopenedEditor) != state || reopenedEditor != editor || same != slot)
                throw new InvalidDataException("Saved ROM or reopened editor data differs.");
            Console.WriteLine("EDIT_OK " + JsonSerializer.Serialize(new { slot, at, size = text.Length, marker, originalWord, state, editor }));
            return 0;
        }
        catch (Exception error)
        {
            Console.Error.WriteLine("PHASE " + phase + " " + error);
            return 1;
        }
    }
}
