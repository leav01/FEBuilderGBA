using System;
using System.Drawing;
using System.IO;
using System.Reflection;
using System.Diagnostics;
using System.Collections.Generic;
using System.Collections;
using System.Threading;
using System.Security.Cryptography;
using System.Windows.Forms;
using FEBuilderGBA;

internal static class RomChecks
{
    static void Check(bool condition, string name)
    {
        if (!condition) throw new InvalidDataException(name);
    }

    static ROM Open(string path)
    {
        ROM rom = new ROM();
        string version;
        Check(rom.Load(path, out version), "ROM.Load");
        typeof(ROM).Assembly.GetType("FEBuilderGBA.Program").GetProperty("ROM")
            .GetSetMethod(true).Invoke(null, new object[] { rom });
        return rom;
    }

    static void Boundary(string path, string save)
    {
        int size = (int)new FileInfo(path).Length;
        if (size > 0x4000000)
        {
            try { Open(path); }
            catch (InvalidDataException e)
            {
                Check(e.Message.Contains("64 MiB"), "oversize diagnostic");
                return;
            }
            throw new Exception("accepted oversize input");
        }
        ROM rom = Open(path);
        bool linear = size > 0x2000000;
        Type lz = typeof(ROM).Assembly.GetType("FEBuilderGBA.LZ77");
        byte[] truncated = {0x10,0x20,0};
        foreach (string method in new[]{"getCompressedSize","getUncompressSize"})
            Check((uint)lz.GetMethod(method).Invoke(null, new object[]{truncated,0u}) == 0,"truncated LZ header");
        Check(rom.SourceLength == size && rom.IsLinear64 == linear, "input identity");
        Check(U.isPointer(0x0a000000) == linear && !U.isPointer(0x0c000000), "mapped windows");
        Check(!U.isPointer(0x0e000000) && !U.isPointer(0x02001000), "non-ROM buses");
        Check(U.is_02RAMPointer(0x02001000) && U.toPointer(0x02001000) == 0x02001000, "RAM operand");
        Check(U.toROMPointer(0x02001000) == (linear ? 0x0a001000u : 0x02001000u), "typed file offset");
        Check(U.toROMPointer(0) == 0 && U.toROMPointer(1) == 1, "field sentinels");
        Check(U.isPointerASM(0x0bfffffd) == linear && !U.isPointerASM(0x0bfffffc), "Thumb bit");
        Check(U.isSafetyLength((uint)size - 4, 4) && !U.isSafetyLength((uint)size - 3, 4)
            && !U.isSafetyLength(0xffffff00, 0x300), "read width and overflow");
        Check(rom.p32((uint)size - 3) == 0, "partial pointer");
        if (linear)
        {
            Type text = typeof(ROM).Assembly.GetType("FEBuilderGBA.FETextEncode");
            object decoded = text.GetMethod("ConvertUnHuffmanPatchToPointer").Invoke(null, new object[] { 0x8bffffffu });
            Check((uint)decoded == 0x0bffffff, "text bit 31");
            rom.write_p32(0x100, 0x02001001);
            Check(rom.u32(0x100) == 0x0a001001 && rom.p32(0x100) == 0x02001001, "odd data address");
        }
        rom.write_u8((uint)size - 1, 0x35);
        Check(rom.CompareByte((uint)size - 1, new byte[] {0x35}), "last byte");
        U.WriteTempROM("emulator");
        Check(rom.Modified, "F5 dirty flag");
        File.WriteAllText(save, "previous file");
        using (FileStream locked = File.Open(save, FileMode.Open, FileAccess.ReadWrite, FileShare.None))
        {
            try { rom.Save(save, false); throw new Exception("overwrote locked file"); }
            catch (IOException) { Check(rom.Modified, "failed save dirty flag"); }
        }
        Check(File.ReadAllText(save) == "previous file", "failed save kept file");
        rom.Save(save, false);
        Check(!rom.Modified, "save dirty flag");
        ROM reopened = Open(save);
        Check(reopened.Data.Length == (linear ? 0x4000000 : size), "output length");
        Check(reopened.u8((uint)size - 1) == 0x35, "reopened last source byte");
    }

    static string Pixels(ROM rom, uint slot)
    {
        using (Bitmap bitmap = ImagePortraitForm.DrawPortraitUnit(rom.u32(slot), rom.u32(slot+8),
            rom.p32(slot+12), (byte)rom.u8(slot+20), (byte)rom.u8(slot+21), (byte)rom.u8(slot+22),
            (byte)rom.u8(slot+23), (byte)rom.u8(slot+26), rom.u32(slot+16), (byte)rom.u8(slot+24), 0))
            return PixelHash(bitmap);
    }

    static string PixelHash(Bitmap bitmap)
    {
            using (MemoryStream data = new MemoryStream())
            using (BinaryWriter writer = new BinaryWriter(data))
            using (SHA256 hash = SHA256.Create())
            {
                int first = bitmap.GetPixel(0,0).ToArgb();
                bool hasDetail = false;
                for (int y = 0; y < bitmap.Height; y++)
                    for (int x = 0; x < bitmap.Width; x++)
                    {
                        int pixel = bitmap.GetPixel(x,y).ToArgb();
                        hasDetail |= pixel != first;
                        writer.Write(pixel);
                    }
                Check(hasDetail, "blank portrait");
                return BitConverter.ToString(hash.ComputeHash(data.ToArray())).Replace("-", "");
            }
    }

    static void Portrait(string path, string save)
    {
        ROM rom = Open(path);
        uint slot = rom.p32(rom.RomInfo.portrait_pointer) + 4 * rom.RomInfo.portrait_datasize;
        uint face = rom.p32(slot);
        Check(face >= 0x02000000 && face < 0x04000000, "source portrait is in high ROM");
        string before = Pixels(rom, slot);
        // Isolated fixture: select unused space by construction in the test copy.
        uint target = 0x03001000;
        Check(rom.IsEmpty(target, 0x3000), "fixture target must be padding");
        rom.write_range(target, rom.getBinaryData(face, 0x3000));
        rom.write_p32(slot, target);
        rom.write_u32(face + 4, ~rom.u32(face + 4));
        rom.Save(save, false);
        rom = Open(save);
        Check(rom.u32(slot) == 0x0b001000 && before == Pixels(rom, slot), "reopened relocated portrait");
        Console.WriteLine("portrait ARGB SHA256 " + before);
    }

    static void Tables(string path, string save)
    {
        ROM rom = Open(path);
        Func<uint,uint>[] readers = { UnitForm.GetUnitAddr, ClassForm.GetClassAddr,
            ItemForm.GetItemAddr, SongTableForm.GetSongAddr };
        if (rom.RomInfo.version == 6)
        {
            readers[0] = delegate(uint id) { return FormEntry(typeof(UnitFE6Form), id); };
            readers[1] = delegate(uint id) { return FormEntry(typeof(ClassFE6Form), id); };
            readers[2] = ItemFE6Form.GetItemAddr;
        }
        if (rom.RomInfo.version == 7)
            readers[0] = delegate(uint id) { return FormEntry(typeof(UnitFE7Form), id); };
        uint[] slots = { rom.RomInfo.unit_pointer, rom.RomInfo.class_pointer,
            rom.RomInfo.item_pointer, SongTableForm.GetSoundTablePointer() };
        uint[] offsets = new uint[slots.Length];
        uint[] old = new uint[slots.Length];
        uint[] expected = new uint[slots.Length];
        for (int i = 0; i < slots.Length; i++)
        {
            old[i] = rom.p32(slots[i]);
            uint entry = readers[i](2);
            Check(entry >= old[i] && entry - old[i] < 512, "original table entry");
            offsets[i] = entry - old[i];
            expected[i] = rom.u32(entry);
        }
        for (int pass = 0; pass < 2; pass++)
        {
            for (int i = 0; i < slots.Length; i++)
            {
                uint target = (pass == 0 ? 0x02010000u : 0x02610000u) + (uint)i * 0x20000;
                // Known-empty ranges in this generated fixture. Leave the old table present
                // to detect a reader that follows a stale root after the second move.
                rom.write_range(target, rom.getBinaryData(old[i], 0x10000));
                rom.write_p32(slots[i], target);
                rom.write_u32(old[i] + offsets[i], ~expected[i]);
                old[i] = target;
            }
            rom.Save(save, false);
            rom = Open(save);
            for (int i = 0; i < slots.Length; i++)
            {
                uint entry = readers[i](2);
                Check(entry == old[i] + offsets[i] && rom.u32(entry) == expected[i],
                    "reopened table " + i + " pass " + pass);
            }
        }
        Console.WriteLine("FE" + rom.RomInfo.version + " unit, class, item and song editors resolved both relocations");
    }

    static uint FormEntry(Type type, uint id)
    {
        InputFormRef form = (InputFormRef)type.GetMethod("Init", BindingFlags.Static | BindingFlags.NonPublic)
            .Invoke(null, new object[] { null });
        return form.IDToAddr(id);
    }

    static string ReadText(ROM rom, uint id, out int size)
    {
        Type decoder = typeof(ROM).Assembly.GetType("FEBuilderGBA.FETextDecode");
        SystemTextEncoder encoder = new SystemTextEncoder(OptionForm.textencoding_enum.Auto, rom);
        object instance = Activator.CreateInstance(decoder, new object[] { rom, encoder });
        object[] args = { id, 0 };
        string result = (string)decoder.GetMethod("Decode", new Type[] { typeof(uint), typeof(int).MakeByRefType() })
            .Invoke(instance, args);
        size = (int)args[1];
        return result;
    }

    static void TextBank(string path, string save)
    {
        ROM rom = Open(path);
        uint root = rom.RomInfo.text_pointer;
        uint table = rom.p32(root);
        uint id = 0x200;
        int size;
        string original = ReadText(rom, id, out size);
        Check(original.Length != 0 && size > 0 && size < 0x10000, "baseline Huffman text");
        uint oldText = rom.p32(table + id * 4);
        const uint highTable = 0x02080000, highStream = 0x02680000;
        rom.write_range(highTable, rom.getBinaryData(table, (int)((id + 2) * 4)));
        rom.write_range(highStream, rom.getBinaryData(oldText, size + 8));
        rom.write_p32(root, highTable);
        rom.write_p32(highTable + id * 4, highStream);
        rom.write_p32(table + id * 4, 0);
        rom.write_u32(highTable + (id + 1) * 4, 0x88000000u + highStream + 0x10000);
        rom.write_range(highStream + 0x10000, new byte[] { 70, 69, 66, 0, 0 });
        rom.Save(save, false);
        rom = Open(save);
        Check(ReadText(rom, id, out size) == original, "reopened high compressed text");
        Check(ReadText(rom, id + 1, out size).Contains("FEB"), "reopened high uncompressed text");
        Console.WriteLine("Huffman and flagged uncompressed streams resolved through the high text table");
        Type program = typeof(ROM).Assembly.GetType("FEBuilderGBA.Program");
        SetProgram("BaseDirectory", Environment.CurrentDirectory);
        foreach (string key in new[]{"Config","UpdateWatcher"})
            SetProgram(key,Activator.CreateInstance(program.GetProperty(key).PropertyType));
        SetProgram("ArgsDic",new Dictionary<string,string>());
        SetProgram("IsCommandLine",true);
        program.GetMethod("InitSystem", BindingFlags.NonPublic|BindingFlags.Static).Invoke(null,new object[]{""});
        // The importer can recycle this single known high string. A truncated pointer
        // would look like EWRAM on reopening and lose the uncompressed-text flag.
        rom.write_fill(highStream + 0x10000, 48, 65);
        rom.write_u8(highStream + 0x10000 + 48, 0);
        string import = Path.ChangeExtension(save, ".input.txt"), export = Path.ChangeExtension(save, ".export.txt");
        File.WriteAllText(import, "[201]\r\nFEB\r\n");
        new ToolTranslateROM().ImportAllText(null, import, false, Begin(new Undo()));
        Check(rom.u32(highTable + (id+1)*4) == 0x88000000u + highStream + 0x10000,
              "bulk import retains the high address and bit31");
        rom.Save(save,false);
        rom=Open(save);
        Check(ReadText(rom, id+1, out size).Contains("FEB"), "reopen bulk import");
        string text;
        TextWriter previous=Console.Out;
        try
        {
            Console.SetOut(TextWriter.Null);
            new ToolTranslateROM().ExportallText(null,export,"","","","",false,false);
            text=File.ReadAllText(export);
        }
        finally { Console.SetOut(previous); }
        Check(System.Text.RegularExpressions.Regex.IsMatch(text, @"\[0*201\]\r?\nFEB(?:\r?\n|$)"),
              "bulk export emits the changed high text under its own ID");
        Console.WriteLine("Bulk TXT import/reopen/export preserved text ID 0201 and its high flagged pointer.");
    }

    static void SetProgram(string name, object value)
    {
        typeof(ROM).Assembly.GetType("FEBuilderGBA.Program").GetProperty(name)
            .GetSetMethod(true).Invoke(null, new object[] { value });
    }

    static Undo.UndoData Begin(Undo undo)
    {
        return (Undo.UndoData)typeof(Undo).GetMethod("NewUndoDataLow", BindingFlags.Instance | BindingFlags.NonPublic)
            .Invoke(undo, new object[] { "round trip" });
    }

    static void NearFull(string path, string save)
    {
        ROM rom = Open(path);
        Type program = typeof(ROM).Assembly.GetType("FEBuilderGBA.Program");
        var config = Activator.CreateInstance(program.GetProperty("Config").PropertyType);
        ((Dictionary<string,string>)config)["func_rom_extends_option"] = "0";
        SetProgram("Config", config);
        SetProgram("IsCommandLine", true);
        var options = new Dictionary<string,string>();
        SetProgram("ArgsDic", options);
        Undo undo = new Undo();
        uint slot = rom.p32(rom.RomInfo.text_pointer) + 4*0x200;
        rom.write_u32(slot, 0);
        byte[] payload = {19,42,83,64,75,27,68,17};
        byte[] before = (byte[])rom.Data.Clone();
        Undo.UndoData edit = Begin(undo);
        Check(InputFormRef.WriteBinaryDataPointer(null, slot, payload, null, edit) == U.NOT_FOUND, "declined allocation");
        Check(edit.list.Count == 0 && !rom.IsLinear64 && rom.CompareByte(0,before), "cancel preserves session");
        options["--allow-linear64"] = "1";
        uint offset = InputFormRef.WriteBinaryDataPointer(null, slot, payload, null, edit);
        Check(offset == 0x2000000 && rom.u32(slot) == 0x0a000000 && rom.CompareByte(offset,payload), "crossing allocation");
        rom.Save(save, true);
        ROM readback = new ROM();
        string version;
        Check(readback.Load(save,out version) && readback.p32(slot) == offset && readback.CompareByte(offset,payload), "saved allocation");
        undo.Rollback(edit);
        Check(rom.Modified && !rom.IsLinear64 && rom.CompareByte(0,before), "rollback kept previous edit");
        Console.WriteLine("32 MiB occupied: cancel, retry, save/reopen and rollback");
    }

    static void Assets(string path, string save)
    {
        ROM rom = Open(path);
        Type program = typeof(ROM).Assembly.GetType("FEBuilderGBA.Program");
        SetProgram("BaseDirectory", Environment.CurrentDirectory);
        foreach (string name in new[]{"Config","UpdateWatcher"})
            SetProgram(name, Activator.CreateInstance(program.GetProperty(name).PropertyType));
        SetProgram("ArgsDic", new Dictionary<string,string>());
        SetProgram("IsCommandLine", true);
        program.GetMethod("InitSystem", BindingFlags.Static|BindingFlags.NonPublic).Invoke(null,new object[]{""});
        uint portrait = rom.p32(rom.RomInfo.portrait_pointer) + rom.RomInfo.portrait_datasize;
        uint song = SongTableForm.GetSongAddr(1);
        uint header = rom.p32(song);
        uint mapID = MapSettingForm.GetMapPListsWhereMapID(1).mappointer_plist;
        uint mapSlot;
        uint map = MapPointerForm.PlistToOffsetAddrFast(MapPointerForm.PLIST_TYPE.MAP, mapID, out mapSlot);
        uint eventSlot = MapSettingForm.GetEventAddrWhereMapID(1) + 4u*(rom.RomInfo.version == 6 ? 6u : rom.RomInfo.version == 7 ? 15u : 19u);
        uint eventSize = EventScript.SearchEveneLength(rom.Data,rom.p32(eventSlot));
        var decoder = (EventScript)program.GetProperty("EventScript").GetValue(null,null);
        List<string> originalCommands = null;
        MethodInfo mar = typeof(ROM).Assembly.GetType("FEBuilderGBA.ImageUtilMap").GetMethod("UnLZ77MapData");
        MethodInfo lz = typeof(ROM).Assembly.GetType("FEBuilderGBA.LZ77").GetMethod("getCompressedSize");
        byte[] expectedMap = (byte[])mar.Invoke(null,new object[]{mapID});
        Check(expectedMap.Length > 32 && expectedMap[0] > 1 && expectedMap[1] > 1, "real map");
        uint[] slots = {portrait+4, portrait+8, mapSlot, song, eventSlot};
        uint[] sizes = {rom.RomInfo.version == 6 ? 512u : (uint)lz.Invoke(null,new object[]{rom.Data,rom.p32(portrait+4)}),
            32u, (uint)lz.Invoke(null,new object[]{rom.Data,map}), 8+rom.u8(header)*4, eventSize};
        string face;
        using (Bitmap b = ImagePortraitForm.DrawPortraitMap(1)) face = PixelHash(b);
        string midi = save+".mid";
        byte[] expectedMidi = null;
        for (int pass = 0; pass <= 2; pass++)
        {
            if (pass > 0)
            {
                uint[] old = new uint[slots.Length];
                byte[][] payload = new byte[slots.Length][];
                for (int i = 0; i < slots.Length; i++)
                {
                    Check(sizes[i] > 0 && sizes[i] < 0x20000, "resource size");
                    old[i] = rom.p32(slots[i]);
                    payload[i] = rom.getBinaryData(old[i], sizes[i]);
                }
                for (int i = 0; i < slots.Length; i++)
                {
                    uint target = (pass==1 ? 0x02010000u : 0x02610000u)+(uint)i*0x20000;
                    rom.write_range(target,payload[i]);
                    rom.write_p32(slots[i],target);
                    rom.write_u32(old[i],0xdeadbeef);
                }
                rom.Save(save,false);
                rom = Open(save);
            }
            using (Bitmap b = ImagePortraitForm.DrawPortraitMap(1)) Check(PixelHash(b)==face,"minimug pixels");
            byte[] actualMap = (byte[])mar.Invoke(null,new object[]{mapID});
            Check(Convert.ToBase64String(actualMap)==Convert.ToBase64String(expectedMap),"all decompressed map bytes");
            uint script = U.toOffset(EventCondForm.GetEndEvent(1));
            Check(script == rom.p32(eventSlot), "chapter end-event root");
            List<string> commands = new List<string>();
            for (uint n = 0; n < eventSize;)
            {
                EventScript.OneCode op = decoder.DisAseemble(rom.Data, script+n);
                Check(op.Script.Size > 0 && n+op.Script.Size <= eventSize,"event command width");
                commands.Add(op.Script.LowCode + " " + Convert.ToBase64String(op.ByteData));
                n += (uint)op.Script.Size;
            }
            if (pass == 0) originalCommands = commands;
            Check(commands.Count > 0 && String.Join("\n",commands) == String.Join("\n",originalCommands),"decoded chapter commands");
            header = rom.p32(SongTableForm.GetSongAddr(1));
            List<SongUtil.Track> tracks = SongUtil.ParseTrack(header,rom.u8(header));
            Check(tracks.Count > 0 && tracks[0].codes.Count > 0,"song decoded");
            SongUtil.ExportMidiFile(midi,"Track",tracks,(int)rom.u8(header+1),(int)rom.u8(header+2),(int)rom.u8(header+3),rom.p32(header+4));
            byte[] content = File.ReadAllBytes(midi);
            if (pass==0) expectedMidi = content;
            Check(content.Length>32 && Convert.ToBase64String(content)==Convert.ToBase64String(expectedMidi),"MIDI bytes");
        }
        Console.WriteLine("Two relocations: minimug ARGB {0}, map {1}x{2}, MIDI {3} bytes, chapter event {4} instructions",
            face,expectedMap[0],expectedMap[1],expectedMidi.Length,originalCommands.Count);
        ChapterDeployment(rom, save);
    }

    static void ChapterDeployment(ROM rom, string save)
    {
        Type editor = rom.RomInfo.version == 6 ? typeof(EventUnitFE6Form) :
                      rom.RomInfo.version == 7 ? typeof(EventUnitFE7Form) : typeof(EventUnitForm);
        var init = editor.GetMethod("Init", BindingFlags.Static | BindingFlags.NonPublic);
        uint stride = rom.RomInfo.eventunit_data_size;
        uint chapter = 0, slot = 0, count = 0;
        for (; chapter < MapSettingForm.GetDataCount() && count == 0; chapter++)
        {
            uint events = MapSettingForm.GetEventAddrWhereMapID(chapter);
            if (!U.isSafetyOffset(events)) continue;
            for (int n = 0; n < EventCondForm.MapCond.Count; n++)
            {
                var kind = EventCondForm.MapCond[n].Type;
                if (kind != EventCondForm.CONDTYPE.PLAYER_UNIT && kind != EventCondForm.CONDTYPE.ENEMY_UNIT) continue;
                slot = events + (uint)n * 4;
                uint source = rom.p32(slot);
                if (!U.isSafetyOffset(source)) continue;
                InputFormRef records = (InputFormRef)init.Invoke(null, new object[]{null});
                records.ReInit(source);
                if (records.DataCount < 2 || records.DataCount > 128) continue;
                count = records.DataCount;
                break;
            }
        }
        Check(count > 0, "chapter has a populated deployment root");
        chapter--;
        byte[] expected = rom.getBinaryData(rom.p32(slot), count * stride);
        for (int pass = 1; pass <= 2; pass++)
        {
            uint target = pass == 1 ? 0x020f0000u : 0x02700000u;
            uint previous = rom.p32(slot);
            Array.Resize(ref expected, expected.Length + (int)stride);
            Buffer.BlockCopy(expected, 0, expected, expected.Length - (int)stride, (int)stride);
            rom.write_range(target, expected);
            rom.write_range(target + (uint)expected.Length, new byte[stride]);
            rom.write_p32(slot, target);
            rom.Save(save, false);
            rom = Open(save);
            var referenced = EventCondForm.MakeUnitPointer(chapter);
            Check(referenced.Exists(p => p.addr == target) && rom.p32(slot) != previous, "chapter resolves relocated deployment");
            var actual = (InputFormRef)init.Invoke(null, new object[]{null});
            actual.ReInit(target);
            Check(actual.DataCount == count + pass && rom.CompareByte(target, expected), "unit editor reads every grown record and terminator");
        }
        Console.WriteLine("Chapter {0:X2} unit editor {1}: {2} -> {3} -> {4} records at two high locations.",chapter,editor.Name,count,count+1,count+2);
    }

    static void AdditionalReaders(string path, string save)
    {
        ROM rom = Open(path);
        Type program = typeof(ROM).Assembly.GetType("FEBuilderGBA.Program");
        SetProgram("BaseDirectory", Environment.CurrentDirectory);
        foreach (string key in new[]{"Config","UpdateWatcher"})
            SetProgram(key,Activator.CreateInstance(program.GetProperty(key).PropertyType));
        SetProgram("ArgsDic",new Dictionary<string,string>());
        SetProgram("IsCommandLine",true);
        program.GetMethod("InitSystem", BindingFlags.NonPublic|BindingFlags.Static).Invoke(null,new object[]{""});
        var encoding=PatchUtil.SearchPriorityCode();
        uint character=U.ConvertMojiCharToUnitFast(rom.RomInfo.is_multibyte ? "あ" : "A",encoding);
        uint fontSlot;
        uint glyph=FontForm.FindFontData(FontForm.GetFontPointer(false),character,out fontSlot,encoding);
        Check(glyph!=U.NOT_FOUND && rom.p32(fontSlot)==glyph,"dialogue font pointer");
        uint terrain=rom.p32(rom.RomInfo.battle_terrain_pointer)+24;
        uint animation=rom.p32(rom.RomInfo.image_battle_animelist_pointer);
        uint sampleSlot=U.NOT_FOUND;
        for (uint song=1; song<8 && sampleSlot==U.NOT_FOUND; song++)
        {
            uint header=rom.p32(SongTableForm.GetSongAddr(song));
            uint bank=rom.p32(header+4);
            for (uint id=0; id<64; id++)
            {
                uint record=bank+12*id;
                if (rom.u8(record)!=0 || !U.isSafetyPointer(rom.u32(record+4))) continue;
                uint s=rom.p32(record+4);
                if (!U.isSafetyLength(s,16) || SongUtil.IsDirectSoundWaveCompressedDPCM(s)) continue;
                uint size=SongUtil.GetDirectSoundWaveDataLength(s);
                if (size>64 && size<0x10000 && U.isSafetyLength(s+16,size)) { sampleSlot=record+4; break; }
            }
        }
        Check(sampleSlot!=U.NOT_FOUND,"original DirectSound sample");
        MethodInfo lz=typeof(ROM).Assembly.GetType("FEBuilderGBA.LZ77").GetMethod("getCompressedSize");
        var slots=new List<uint>{fontSlot,terrain+12,terrain+16,sampleSlot};
        var sizes=new List<uint>{72,(uint)lz.Invoke(null,new object[]{rom.Data,rom.p32(terrain+12)}),32,
                                 16+SongUtil.GetDirectSoundWaveDataLength(rom.p32(sampleSlot))};
        foreach (uint field in new uint[]{16,20,24,28})
        {
            uint size=(uint)lz.Invoke(null,new object[]{rom.Data,rom.p32(animation+field)});
            if (size!=0) { slots.Add(animation+field); sizes.Add(size); }
        }
        Check(slots.Count==8,"frame, left and right OAM, and palette are present");
        string glyphHash="", terrainHash="", animationHash="", wavHash="";
        for(int pass=0; pass<=2; pass++)
        {
            if (pass>0)
            {
                var payloads=new List<byte[]>();
                var oldAddresses=new List<uint>();
                for(int i=0; i<slots.Count;i++)
                {
                    Check(sizes[i]>0 && sizes[i]<0x20000,"bounded asset size");
                    oldAddresses.Add(rom.p32(slots[i]));
                    payloads.Add(rom.getBinaryData(oldAddresses[i],sizes[i]));
                }
                for(int i=0;i<slots.Count;i++)
                {
                    uint target=(pass==1 ? 0x02020000u : 0x02520000u)+(uint)i*0x20000;
                    rom.write_range(target,payloads[i]);
                    rom.write_p32(slots[i],target);
                }
                foreach (int i in new[]{0,1,2,3})
                    rom.write_fill(oldAddresses[i]+(i==0?8u:i==3?16u:0u),8,0xa6);
                for (int i=4;i<slots.Count;i++) rom.write_u32(oldAddresses[i],0);
                rom.Save(save,false);
                rom=Open(save);
                uint actual=FontForm.FindFontData(FontForm.GetFontPointer(false),character,out fontSlot,encoding);
                Check(actual==rom.p32(slots[0]) && actual>=0x02000000,"high glyph lookup");
                for (int i=0;i<slots.Count;i++)
                    Check(rom.p32(slots[i])==(pass==1?0x02020000u:0x02520000u)+(uint)i*0x20000,"second pointer lookup");
            }
            int width;
            using (Bitmap font=FontForm.DrawFont(character,false,out width,encoding))
            using (Bitmap ground=ImageBattleTerrainForm.Draw(2))
            using (Bitmap frame=ImageBattleAnimeForm.DrawBattleAnime(1))
            using (var hash=SHA256.Create())
            {
                Check(font!=null && width>0,"real glyph width");
                byte[] wav=SongUtil.byteToWav(rom.Data,rom.p32(sampleSlot));
                Check(wav.Length>44 && System.Text.Encoding.ASCII.GetString(wav,0,4)=="RIFF","native WAV export");
                string f=PixelHash(font), t=PixelHash(ground), a=PixelHash(frame), s=BitConverter.ToString(hash.ComputeHash(wav));
                if(pass==0) { glyphHash=f; terrainHash=t; animationHash=a; wavHash=s; }
                Check(f==glyphHash && t==terrainHash && a==animationHash && s==wavHash,"render/export after relocation");
            }
        }
        Console.WriteLine("Glyph {0:X}, terrain, battle animation ({1} components) and DirectSound WAV matched two relocations. WAV SHA256 {2}",
            character,slots.Count-4,wavHash.Replace("-",""));
    }

    static void Changes(string path, string save)
    {
        ROM rom = Open(path);
        Type program = typeof(ROM).Assembly.GetType("FEBuilderGBA.Program");
        SetProgram("Config", Activator.CreateInstance(program.GetProperty("Config").PropertyType));
        SetProgram("IsCommandLine", true);
        Dictionary<string,string> options = new Dictionary<string,string>();
        SetProgram("ArgsDic", options);
        Undo undo = new Undo();
        rom.write_u8(0x100, 0x42);
        Undo.UndoData operation = Begin(undo);
        byte[] candidate = (byte[])rom.Data.Clone();
        Array.Resize(ref candidate, 0x02000001);
        candidate[0x100] = 0x55;
        candidate[0x02000000] = 0x7e;
        Check(!rom.SwapNewROMData(candidate, "candidate", operation), "unconfirmed conversion");
        Check(rom.Modified && rom.u8(0x100) == 0x42 && !rom.IsLinear64 && operation.list.Count == 0, "cancel kept earlier edits");
        options["--allow-linear64"] = "1";
        Check(rom.SwapNewROMData(candidate, "candidate", operation), "confirmed conversion");
        Check(rom.IsLinear64 && rom.u8(0x02000000) == 0x7e && rom.u8(0x100) == 0x55, "candidate bytes");
        MethodInfo patch = typeof(Undo).GetMethod("Patch", BindingFlags.NonPublic | BindingFlags.Instance);
        patch.Invoke(undo, new object[] { operation, rom });
        Check(!rom.IsLinear64 && rom.Data.Length == 32*1024*1024 && rom.u8(0x100) == 0x42, "undo crossing");
        Check(rom.SwapNewROMData(candidate, "candidate", Begin(undo)), "retry conversion");
        uint p = InputFormRef.AppendBinaryData(new byte[] {0xff,0xff,0xff,0xff}, Begin(undo));
        Check(p == 0x02000004, "owned append and alignment");
        rom.Save(save, false);
        rom = Open(save);
        Check(rom.Data.Length == 0x4000000, "managed save length");
        uint next = InputFormRef.AppendBinaryData(new byte[] {2,3,4,5}, Begin(undo));
        Check(next == p + 4 && rom.u32(next) == 0x05040302, "all-FF allocation survived reopen");
        using (FileStream file = File.Open(save, FileMode.Open, FileAccess.Write))
        {
            file.Position = 0x100;
            file.WriteByte(0xab);
        }
        rom = Open(save);
        Check(MoveToFreeSapceForm.SearchFreeSpaceOne(4, false) == U.NOT_FOUND, "stale provenance ignored");
    }

    static void Ups(string source, string patch)
    {
        ROM rom = Open(source);
        byte[] dest = new byte[0x4000000];
        Array.Copy(rom.Data, dest, rom.Data.Length);
        dest[0x2000000] = 42;
        dest[dest.Length-1] = 99;
        Type ups = typeof(ROM).Assembly.GetType("FEBuilderGBA.UPSUtil");
        ups.GetMethod("MakeUPS", new Type[]{typeof(byte[]), typeof(byte[]), typeof(string)})
            .Invoke(null, new object[]{rom.Data, dest, patch});
        Check((bool)ups.GetMethod("ApplyUPS").Invoke(null, new object[]{rom, patch}), "apply FEB-generated UPS");
        using (SHA256 hash = SHA256.Create())
            Check(BitConverter.ToString(hash.ComputeHash(dest)) == BitConverter.ToString(hash.ComputeHash(rom.Data)),
                  "full UPS expected bytes");
    }

    static void ExternalAssembler(string path, string save, string assembler)
    {
        ROM rom = Open(path);
        Type program = typeof(ROM).Assembly.GetType("FEBuilderGBA.Program");
        SetProgram("BaseDirectory", Environment.CurrentDirectory);
        var config = Activator.CreateInstance(program.GetProperty("Config").PropertyType);
        SetProgram("Config", config);
        SetProgram("ArgsDic", new Dictionary<string,string>());
        SetProgram("IsCommandLine", true);
        MethodInfo locate = typeof(MainFormUtil).GetMethod("GetEventAssembler", BindingFlags.Static | BindingFlags.NonPublic);
        string bundled = (string)locate.Invoke(null, null);
        Check(Path.GetFileName(bundled) == "ColorzCore.exe", "linear EA default");
        if (!String.Equals(Path.GetFullPath(bundled), Path.GetFullPath(assembler), StringComparison.OrdinalIgnoreCase))
            ((Dictionary<string,string>)config)["event_assembler"] = assembler;
        string script = Path.ChangeExtension(save, ".event");
        byte[] payload = new byte[37];
        for (int i=0; i<payload.Length; i++) payload[i]=(byte)(0x40+i);
        File.WriteAllText(script, EventAssemblerForm.BlockToEA(0x02012004, payload));
        Undo undo = new Undo();
        rom.write_u8(0x101,0x71);
        Undo.UndoData edit = Begin(undo);
        byte[] before = (byte[])rom.Data.Clone();
        EventAssemblerForm.WriteEA(script,U.NOT_FOUND,U.NOT_FOUND,U.NOT_FOUND,edit,SymbolUtil.DebugSymbol.None);
        Check(rom.CompareByte(0x02012004,payload) && rom.u8(0x101)==0x71,"external assembler high write");
        rom.Save(save,true);
        undo.Rollback(edit);
        Check(rom.Data.Length==before.Length && rom.CompareByte(0,before) && rom.Modified,"external assembler rollback");
        string directory = Path.GetDirectoryName(script);
        Check(Directory.GetFiles(directory,"*.event_assembler*.gba").Length == 0,"candidate cleanup after install");
        File.WriteAllText(script,"THIS_COMMAND_DOES_NOT_EXIST\n");
        try
        {
            EventAssemblerForm.WriteEA(script,U.NOT_FOUND,U.NOT_FOUND,U.NOT_FOUND,Begin(undo),SymbolUtil.DebugSymbol.None);
            throw new InvalidDataException("Expected assembler syntax failure");
        }
        catch (PatchForm.PatchException) { }
        Check(rom.CompareByte(0,before) && Directory.GetFiles(directory,"*.event_assembler*.gba").Length == 0,"failed assembler cleanup");
        string invalidTool = Path.ChangeExtension(script, ".exe");
        File.WriteAllText(invalidTool, "Invalid executable for process launch failure test");
        ((Dictionary<string,string>)config)["event_assembler"] = invalidTool;
        try
        {
            EventAssemblerForm.WriteEA(script,U.NOT_FOUND,U.NOT_FOUND,U.NOT_FOUND,Begin(undo),SymbolUtil.DebugSymbol.None);
            throw new InvalidDataException("Expected assembler launch failure");
        }
        catch (PatchForm.PatchException) { }
        Check(rom.CompareByte(0,before) && Directory.GetFiles(directory,"*.event_assembler*.gba").Length == 0
              && Directory.GetFiles(directory,"_FBG_Temp_*.event").Length == 0, "launch-failure cleanup");
        Console.WriteLine("External EA wrote 37 bytes at 0x0A012004; undo, syntax errors and launch failure verified");
    }

    static void ThumbBranches()
    {
        const uint from = 0x02000000;
        foreach (bool link in new[] { false, true })
        {
            int reach = link ? 0x400000 : 2048;
            foreach (int distance in new[] { -reach - 2, -reach, -2, 0, reach - 2, reach })
            {
                uint target = (uint)((int)from + 4 + distance);
                bool fits = distance >= -reach && distance <= reach - 2;
                byte[] code;
                try
                {
                    code = link ? DisassemblerTrumb.MakeBLJump(from, target | 1)
                                : DisassemblerTrumb.MakeBJump(from, target | 1);
                    Check(fits, "out-of-range Thumb instruction accepted");
                }
                catch (ArgumentOutOfRangeException) { if (fits) throw; continue; }
                int first = BitConverter.ToUInt16(code, 0);
                int encoded = first & 2047;
                if (link)
                {
                    int last = BitConverter.ToUInt16(code, 2);
                    Check((first >> 11) == 30 && (last >> 11) == 31, "BL opcodes");
                    encoded = (encoded << 11) | (last & 2047);
                }
                else Check((first >> 11) == 28, "B opcode");
                int bits = link ? 22 : 11;
                int signed = (encoded << (32 - bits)) >> (32 - bits);
                Check(from + 4 + 2 * signed == target, "decoded Thumb destination");
            }
        }
    }

    static void PatchGroup(string path)
    {
        ROM rom = Open(path);
        string folder = Path.GetDirectoryName(path);
        string configDir = Path.Combine(folder, "config");
        foreach (string kind in new string[] { "data", "translate" })
        {
            string source = Path.Combine(Environment.CurrentDirectory, "config", kind);
            foreach (string file in Directory.GetFiles(source, "*", SearchOption.AllDirectories))
            {
                string copy = Path.Combine(configDir, kind, file.Substring(source.Length + 1));
                Directory.CreateDirectory(Path.GetDirectoryName(copy));
                File.Copy(file, copy, true);
            }
        }
        Directory.CreateDirectory(Path.Combine(configDir, "etc"));
        SetProgram("BaseDirectory", folder);
        string patches = PatchForm.GetPatchDirectory();
        Directory.CreateDirectory(patches);
        Type program = typeof(ROM).Assembly.GetType("FEBuilderGBA.Program");
        foreach (string key in new string[] { "Config", "UpdateWatcher" })
            SetProgram(key, Activator.CreateInstance(program.GetProperty(key).PropertyType));
        SetProgram("ArgsDic", new Dictionary<string,string> {{"--allow-unknown-linear64-patch", "1"}});
        SetProgram("IsCommandLine", true);
        program.GetMethod("InitSystem", BindingFlags.NonPublic | BindingFlags.Static).Invoke(null, new object[] { "" });
        Undo undo = (Undo)program.GetProperty("Undo").GetValue(null, null);
        object notes = program.GetProperty("CommentCache").GetValue(null, null);
        Action<uint,string> note = (address, value) => notes.GetType().GetMethod("Update").Invoke(notes, new object[]{ address, value });
        Func<uint,string> read = address => (string)notes.GetType().GetMethod("At").Invoke(notes, new object[]{ address, "" });
        var run = typeof(Undo).GetMethod("RunPatchGroup", BindingFlags.NonPublic | BindingFlags.Instance);
        string parent = Path.Combine(patches, "PATCH_parent.txt"), child = Path.Combine(patches, "PATCH_child.txt");
        File.WriteAllText(parent, "NAME=FixtureParent\nTYPE=BIN\nBIN:0x0A000110=p.bin\nPATCHED_IF:0x0A000110=0x25 0x37\nAFTER_TRY_EXECUTE:1=PATCH_child.txt\nUPDATE_DEPENDS:1=PATCH_child.txt\n");
        File.WriteAllText(child, "NAME=FixtureChild\nTYPE=BIN\nBIN:0x0A000120=c.bin\nPATCHED_IF:0x0A000120=0x47 0x59\nUPDATE_DEPENDS:1=PATCH_parent.txt\n");
        File.WriteAllBytes(Path.Combine(patches,"p.bin"),new byte[]{0x25,0x37});
        File.WriteAllBytes(Path.Combine(patches,"c.bin"),new byte[]{0x47,0x59});
        const uint root = 0x02000110, dep = 0x02000120;
        note(root, "unsaved note");
        Undo.UndoData earlier = Begin(undo);
        rom.write_u8(root - 1, 0x91, earlier);
        undo.Push(earlier);
        using (var form = (PatchForm)InputFormRef.JumpFormLow<PatchForm>())
        using (var timer = new System.Windows.Forms.Timer())
        {
            form.Show();
            Application.DoEvents();
            Check(form.ApplyPatch("FixtureParent", "", "", true, false), "public patch installation");
            Check(rom.u16(root) == 0x3725 && rom.u16(dep) == 0x5947 && undo.Postion == 2, "parent and child share one undo");
            Check(Object.ReferenceEquals(notes, program.GetProperty("CommentCache").GetValue(null,null)) && read(root) == "unsaved note", "session notes survive reload");
            undo.RunUndo();
            Check(rom.u16(root) == 0 && rom.u16(dep) == 0 && rom.u8(root - 1) == 0x91, "undo both installations");
            undo.Rollback(2);
            Check(rom.u16(root) == 0x3725 && rom.u16(dep) == 0x5947, "redo both installations");
            Undo.UndoData pending = Begin(undo);
            rom.write_u8(dep + 8, 0x87, pending);
            undo.Push(pending);
            undo.RunUndo();
            rom.ClearModifiedFlag();
            byte[] digest;
            using (var sha = SHA256.Create()) digest = sha.ComputeHash(rom.Data);
            File.AppendAllText(child, "UPDATE_PATCH=PATCH_blocked.txt\n");
            string replacement = Path.Combine(patches, "PATCH_blocked.txt");
            File.WriteAllText(replacement, "NAME=BlockedReplacement\nTYPE=BIN\nBIN:0x0A000120=c.bin\nIF:0x0A00012C=0x44 0x66\n");
            timer.Interval = 70;
            timer.Tick += delegate {
                foreach (Form dialog in new List<Form>(GetOpenForms()))
                {
                    if (!(dialog is PatchFormUninstallDialogForm) || !dialog.Visible) continue;
                    var ready = dialog.GetType().GetField("FindBackup", BindingFlags.NonPublic | BindingFlags.Instance);
                    if (ready.GetValue(dialog) == null) continue;
                    dialog.Controls.Find("OrignalFilename",true)[0].Text = path;
                    ((Button)dialog.Controls.Find("UninstallPatchButton",true)[0]).PerformClick();
                    return;
                }
            };
            var spec = Array.Find(PatchForm.ScanPatch(), p => p.PatchFileName == parent);
            Check(spec != null, "parent descriptor");
            timer.Start();
            string error = form.UpdatePatch(spec);
            Check(error.Contains(replacement), "mandatory replacement rejected after uninstall and reinstall: " + error);
            using (var sha = SHA256.Create()) Check(Convert.ToBase64String(sha.ComputeHash(rom.Data)) == Convert.ToBase64String(digest), "full image restored");
            Check(!rom.Modified && read(root) == "unsaved note" && undo.Postion == 2 && undo.UndoBuffer[2] == pending, "failed update restores notes, redo and dirty state");
            undo.Rollback(3);
            Check(rom.u8(dep+8) == 0x87, "prior redo remains usable");
            File.WriteAllText(replacement, "NAME=ReadyReplacement\nTYPE=BIN\nBIN:0x0A00012C=c.bin\nPATCHED_IF:0x0A00012C=0x47 0x59\n");
            error = form.UpdatePatch(spec);
            timer.Stop();
            Check(error == "" && undo.Postion == 4 && rom.u16(dep) == 0x5947 && rom.u16(root) == 0x3725 &&
                  rom.u16(dep+12) == 0x5947 && rom.Data.Length == (40<<20), "cyclic dependencies updated; zero-filled owned tail preserved");
            undo.RunUndo();
            Check(rom.u16(dep+12) == 0 && rom.u8(dep+8) == 0x87 && read(root) == "unsaved note", "single undo restores version and note before update");
            undo.Rollback(4);
            Check(rom.u16(dep+12) == 0x5947, "single redo installs whole update");
            note(root, "uncommitted annotation");
            Func<bool> symbols = delegate { note(dep, "new_symbol"); note(root, "renamed_symbol"); return true; };
            Check((bool)run.Invoke(undo, new object[]{"symbols",symbols}), "commit symbol edits");
            undo.RunUndo();
            Check(read(dep) == "" && read(root) == "uncommitted annotation", "undo symbol add and rename");
            undo.Rollback(5);
            Check(read(dep) == "new_symbol" && read(root) == "renamed_symbol", "redo symbol edits");
        }
        Console.WriteLine("Patch form parent + child, mandatory replacement refusal after reinstall, cyclic update, full-image rollback, pre-existing redo and unsaved symbols verified.");
    }

    static IEnumerable<Form> GetOpenForms()
    {
        foreach (Form form in Application.OpenForms) yield return form;
    }

    static void DiscardPatch(string path)
    {
        ROM rom = Open(path);
        SetProgram("BaseDirectory", Environment.CurrentDirectory);
        Type program = typeof(ROM).Assembly.GetType("FEBuilderGBA.Program");
        foreach (string name in new string[] { "Config", "UpdateWatcher" })
            SetProgram(name, Activator.CreateInstance(program.GetProperty(name).PropertyType));
        Dictionary<string,string> options = new Dictionary<string,string>();
        SetProgram("ArgsDic", options);
        SetProgram("IsCommandLine", true);
        program.GetMethod("InitSystem", BindingFlags.Static | BindingFlags.NonPublic).Invoke(null, new object[] { "" });
        MethodInfo policy = typeof(PatchForm).GetMethod("ConfirmLinearCodePatch", BindingFlags.Static | BindingFlags.NonPublic);
        Check(!(bool)policy.Invoke(null, new object[] { "test BIN" }), "unknown code patch requires confirmation");
        options["--allow-unknown-linear64-patch"] = "1";
        Check((bool)policy.Invoke(null, new object[] { "test BIN" }), "explicit confirmation");
        Undo undo = new Undo();
        SetProgram("Undo", undo);
        Undo.UndoData first = Begin(undo);
        rom.write_u8(0x02000001, 0x12, first);
        undo.Push(first);
        Undo.UndoData second = Begin(undo);
        rom.write_u8(0x02000001, 0x34, second);
        undo.Push(second);
        undo.RunUndo();
        Check(undo.Postion == 1 && rom.u8(0x02000001) == 0x12, "existing redo");
        rom.ClearModifiedFlag();
        Undo.UndoData failed = Begin(undo);
        rom.write_u32(0x02000000, 0xabcdef00, failed);
        rom.write_u16(0x02000001, 0x7777, failed);
        Check(rom.write_resize_data((uint)rom.Data.Length + 64), "partial patch grew image");
        undo.Rollback(failed);
        Check(!rom.Modified && rom.Data.Length == 40 * 1024 * 1024 && rom.u32(0x02000000) == 0x1200,
            "discard restores overlapping writes, old length and saved state");
        Check(undo.Postion == 1 && undo.UndoBuffer.Count == 2 && undo.UndoBuffer[1] == second,
            "failed patch preserved both history entries");
        undo.Rollback(2);
        Check(rom.u8(0x02000001) == 0x34, "redo survived failed patch");
        string folder = Path.GetDirectoryName(path);
        SetProgram("BaseDirectory", folder);
        Directory.CreateDirectory(Path.Combine(folder, "config", "patch2", rom.RomInfo.VersionToFilename));
        File.WriteAllBytes(Path.Combine(folder, "payload.bin"), new byte[] { 1, 3, 5, 7 });
        using (PatchForm form = new PatchForm())
        {
            var descriptor = new PatchForm.PatchSt {
                Name = "high BIN fixture", PatchFileName = Path.Combine(folder, "PATCH_probe.txt"),
                Param = new Dictionary<string,string> { { "BIN:0x0A000010", "payload.bin" } }
            };
            MethodInfo install = typeof(PatchForm).GetMethod("writeBIN", BindingFlags.NonPublic | BindingFlags.Instance);
            Undo.UndoData change = Begin(undo);
            install.Invoke(form, new object[] { descriptor, new string[] { "BIN" }, change });
            Check(rom.u32(0x02000010) == 0x07050301, "BIN payload at high bus address");
            undo.Push(change);
            undo.RunUndo();
            Check(rom.u32(0x02000010) == 0, "successful BIN undo");
            descriptor.Param["BIN:0x0A000020"] = "missing-input.bin";
            change = Begin(undo);
            try
            {
                install.Invoke(form, new object[] { descriptor, new string[] { "BIN" }, change });
                throw new Exception("partially missing BIN reported success");
            }
            catch (TargetInvocationException e)
            {
                if (!(e.InnerException is FileNotFoundException)) throw;
                Check(rom.u32(0x02000010) == 0x07050301, "first BIN actually wrote before failure");
                undo.Rollback(change);
            }
            Check(rom.u32(0x02000010) == 0, "partially installed BIN discarded");
            ThumbBranches();
            uint pc = 0x02001000;
            var disasm = new DisassemblerTrumb();
            var vm = new DisassemblerTrumb.VM();
            rom.write_u16(pc, 0xd001);
            Check(disasm.Disassembler(rom.Data, pc, (uint)rom.Data.Length, vm).Data == 0x0a001006, "high conditional branch uses cartridge PC");
            rom.write_u16(pc, 0xe7fe);
            Check(disasm.Disassembler(rom.Data, pc, (uint)rom.Data.Length, vm).Data == 0x0a001000, "high B to self");
            rom.write_range(pc, DisassemblerTrumb.MakeBLJump(pc,pc+0x1234));
            Check(disasm.Disassembler(rom.Data, pc, (uint)rom.Data.Length, vm).Data == 0x0a002234, "high BL target");
            rom.write_u16(pc, 0x4801);
            rom.write_u32(pc+8, 0x02004000);
            var literal = disasm.Disassembler(rom.Data, pc, (uint)rom.Data.Length, vm);
            Check(literal.IsRomLiteral && literal.Data2 == pc+8 && literal.Data == 0x02004000, "high literal location and unchanged RAM operand");
            var displayed = new DisASMInnerControl.Hexes(0x0a001000,literal,0,pc);
            Check(displayed.Data2 == 0x0a001008 && displayed.Data == 0,
                  "disassembly selection jumps to the ROM pool and does not offer a ROM link for EWRAM");
            string labels = Path.Combine(folder, "labels.sym");
            File.WriteAllText(labels,"0A000400   high_label\n08004400\tlow_label\n0E000100 sram\n0D000100 eeprom\n02000300 ewram\n0BFFFF00 outside_input\n");
            object cache = program.GetProperty("CommentCache").GetValue(null,null);
            cache.GetType().GetMethod("LoadSymbolNoDollGBASym",BindingFlags.NonPublic | BindingFlags.Instance).Invoke(cache,new object[]{labels});
            Func<uint,string> symbol = address => (string)cache.GetType().GetMethod("At").Invoke(cache,new object[]{address,""});
            Check(symbol(0x02000400)=="high_label" && symbol(0x4400)=="low_label" && symbol(0x0e000100)=="" &&
                  symbol(0x0d000100)=="" && symbol(0x02000300)=="" && symbol(0x03ffff00)=="", "bus-qualified symbols restricted to loaded cartridge bytes");
            descriptor.Param.Clear();
            descriptor.Param.Add("JUMP:0x0A000040:$r3", "0x0A001000");
            descriptor.Param.Add("JUMP:0x0A000050:$B", "0x0A000054");
            change = Begin(undo);
            install.Invoke(form, new object[] { descriptor, new string[] { "JUMP" }, change });
            Check(rom.u16(0x02000040) == 0x4b00 && rom.u16(0x02000042) == 0x469f
                  && rom.u32(0x02000044) == 0x0a001000 && rom.u16(0x02000050) == 0xe000,
                  "register jump literal and short branch through BIN installer");
            descriptor.Param.Clear();
            descriptor.Param.Add("JUMP:0x0A000060:$BL", "0x08010000");
            try
            {
                install.Invoke(form, new object[] { descriptor, new string[] { "JUMP" }, change });
                throw new Exception("distant BL installed");
            }
            catch (TargetInvocationException e)
            {
                Check(e.InnerException is PatchForm.PatchException && e.InnerException.Message.Contains("BL"),
                      "out-of-range BL reports patch error");
            }
            undo.Rollback(change);
            Check(rom.u32(0x02000040) == 0 && rom.u32(0x02000044) == 0
                  && rom.u32(0x02000050) == 0 && rom.u32(0x02000060) == 0, "branch group rollback");
        }
        Console.WriteLine("Thumb B/BL forward and backward limits, high register jump and out-of-range patch rollback verified.");
        Console.WriteLine("FEB disassembled high B, conditional B, BL and PC-relative LDR, retained a RAM literal and filtered non-cartridge symbols.");
        Console.WriteLine("unknown-code consent and failed-patch rollback preserved redo and saved state");
    }

    [STAThread]
    internal static int Main(string[] args)
    {
        AppDomain.CurrentDomain.AssemblyResolve += delegate(object sender, ResolveEventArgs e)
        {
            return new AssemblyName(e.Name).Name == "FEBuilderGBA" ? Assembly.LoadFrom(args[3]) : null;
        };
        try
        {
            if (args[0] == "debugger" || args[0] == "ram") LaunchEmulator(args);
            else if (args[0] == "archive-save") ArchiveSave(args[1], args[2]);
            else if (args[0] == "menus" || args[0] == "menus-reopen") MenuEditors(args[1], args[2], args[0] == "menus-reopen");
            else if (args[0] == "portrait") Portrait(args[1], args[2]);
            else if (args[0] == "changes") Changes(args[1], args[2]);
            else if (args[0] == "ups") Ups(args[1], args[2]);
            else if (args[0] == "tables") Tables(args[1], args[2]);
            else if (args[0] == "text") TextBank(args[1], args[2]);
            else if (args[0] == "nearfull") NearFull(args[1], args[2]);
            else if (args[0] == "assets") Assets(args[1], args[2]);
            else if (args[0] == "readers") AdditionalReaders(args[1],args[2]);
            else if (args[0] == "ea") ExternalAssembler(args[1], args[2], args[4]);
            else if (args[0] == "discard") DiscardPatch(args[1]);
            else if (args[0] == "patch-group") PatchGroup(args[1]);
            else if (args[0] == "save-fixture") SaveFixture(args[1],args[2]);
            else Boundary(args[1], args[2]);
            return 0;
        }
        catch (Exception e) { Console.Error.WriteLine(e); return 1; }
    }

    static void SaveFixture(string source, string destination)
    {
        Open(source).Save(destination,false);
    }

    static void MenuEditors(string path, string output, bool reopen)
    {
        Type program = typeof(ROM).Assembly.GetType("FEBuilderGBA.Program");
        SetProgram("BaseDirectory", Environment.CurrentDirectory);
        foreach (string name in new[]{"Config","UpdateWatcher"})
            SetProgram(name, Activator.CreateInstance(program.GetProperty(name).PropertyType));
        SetProgram("ArgsDic", new Dictionary<string,string>());
        SetProgram("IsCommandLine", true);
        ((Dictionary<string,string>)program.GetProperty("Config").GetValue(null,null))["Last_Rom_Filename"] = path;
        Check(MainFormUtil.Open(null, path, false, ""), "open menu fixture");
        ROM rom = (ROM)program.GetProperty("ROM").GetValue(null,null);
        int version = (int)rom.RomInfo.version;
        string region = rom.RomInfo.is_multibyte ? "J" : "U";
        string[] controls = {"UnitButton","ClassButton","ItemButton","SongTableButton","MapSettingButton"};
        string[] forms = {version == 6 ? "UnitFE6Form" : version == 7 ? "UnitFE7Form" : "UnitForm",
            version == 6 ? "ClassFE6Form" : "ClassForm", version == 6 ? "ItemFE6Form" : "ItemForm",
            "SongTableForm", version == 6 ? "MapSettingFE6Form" : version == 8 ? "MapSettingForm" :
            region == "U" ? "MapSettingFE7UForm" : "MapSettingFE7Form"};
        uint[] roots = {rom.RomInfo.unit_pointer, rom.RomInfo.class_pointer, rom.RomInfo.item_pointer,
                        SongTableForm.GetSoundTablePointer(), rom.RomInfo.map_setting_pointer};
        if (rom.IsLinear64 && !reopen)
        {
            for (int i=0; i<roots.Length; i++)
            {
                uint target = 0x03020000u + (uint)i*0x20000;
                rom.write_range(target, rom.getBinaryData(rom.p32(roots[i]), 0x10000));
                rom.write_p32(roots[i],target);
            }
            InputFormRef.ClearCacheDataCount();
        }
        var rows = new List<string>();
        var states = new List<string>();
        using (var menu = (MainSimpleMenuForm)InputFormRef.JumpFormLow<MainSimpleMenuForm>())
        {
            menu.Show();
            System.Windows.Forms.Application.DoEvents();
            CollectControlStates(menu, states);
            for (int i=0; i<controls.Length; i++)
            {
                var button = (System.Windows.Forms.Button)menu.Controls.Find(controls[i], true)[0];
                Check(button.Visible && button.Enabled, controls[i]+" enabled");
                button.PerformClick();
                System.Windows.Forms.Application.DoEvents();
                var child = System.Windows.Forms.Application.OpenForms[forms[i]];
                Check(child!=null && child.Visible && child.GetType().Name==forms[i], controls[i]+" opened "+forms[i]);
                var list = (System.Windows.Forms.ListBox)child.Controls.Find("AddressList",true)[0];
                Check(list.Items.Count>2, forms[i]+" has selectable records");
                list.SelectedIndex=2;
                System.Windows.Forms.Application.DoEvents();
                var table=(InputFormRef)child.GetType().GetField("InputFormRef").GetValue(child);
                uint expected=rom.p32(roots[i]);
                if (forms[i]=="UnitFE6Form") expected+=rom.RomInfo.unit_datasize; // FE6 hides character zero
                Check(table.BaseAddress==expected && list.SelectedIndex==2,forms[i]+" displayed table root and selection");
                string field = new string[]{"B20","B12","B20","D4","B6"}[i];
                var editor = (NumericUpDown)child.Controls.Find(field,true)[0];
                uint record = table.IDToAddr(2);
                uint address = record + UInt32.Parse(field.Substring(1));
                uint value = field[0] == 'D' ? rom.u32(address) : rom.u8(address);
                Check(editor.Value == value, forms[i]+" displays the persisted field");
                if (!reopen)
                {
                    value ^= 1;
                    editor.Value = value;
                    var undo = (Undo)program.GetProperty("Undo").GetValue(null,null);
                    int previous = undo.Postion;
                    ((Button)child.Controls.Find("WriteButton",true)[0]).PerformClick();
                    Application.DoEvents();
                    Check(undo.Postion == previous + 1 && (field[0]=='D'?rom.u32(address):rom.u8(address))==value,
                        forms[i]+" WriteButton changed the selected ROM record");
                }
                rows.Add(String.Join("\t", new[]{controls[i],forms[i],table.BaseAddress.ToString("X8"),
                    record.ToString("X8"),list.Items.Count.ToString(),field,address.ToString("X8"),value.ToString()}));
                child.Close();
            }
            RomTests.StopMenuWorker(typeof(ROM).Assembly);
        }
        File.WriteAllLines(output, rows.ToArray());
        if (reopen) return;
        rom.Save(output+".gba",false);
        using (Form detail = version == 6 ? InputFormRef.JumpFormLow<MainFE6Form>() :
                             version == 7 ? InputFormRef.JumpFormLow<MainFE7Form>() : InputFormRef.JumpFormLow<MainFE8Form>())
        using (Form images = InputFormRef.JumpFormLow<MainSimpleMenuImageSubForm>())
        {
            foreach (var window in new Form[] { detail, images })
            {
                window.Show();
                Application.DoEvents();
                CollectControlStates(window, states);
            }
        }
        File.WriteAllLines(output + ".controls", states.ToArray());
    }

    static void CollectControlStates(Form form, List<string> output)
    {
        output.Add(form.Name + "\t" + form.Name + "\t" + form.Enabled + "\t" + form.Visible);
        foreach (FieldInfo field in form.GetType().GetFields(BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.DeclaredOnly))
        {
            object value = field.GetValue(form);
            Control control = value as Control;
            ToolStripItem item = value as ToolStripItem;
            if (control != null)
                output.Add(form.Name + "\t" + field.Name + "\t" + control.Enabled + "\t" + control.Visible);
            else if (item != null)
            {
                bool available = item.Available && item.Owner != null;
                for (ToolStripItem parent = item.OwnerItem; parent != null; parent = parent.OwnerItem)
                    available &= parent.Available;
                output.Add(form.Name + "\t" + field.Name + "\t" + item.Enabled + "\t" + available);
            }
        }
    }

    static void ArchiveSave(string archive, string output)
    {
        Type program = typeof(ROM).Assembly.GetType("FEBuilderGBA.Program");
        SetProgram("BaseDirectory", Environment.CurrentDirectory);
        foreach (string name in new[]{"Config", "UpdateWatcher"})
            SetProgram(name, Activator.CreateInstance(program.GetProperty(name).PropertyType));
        SetProgram("ArgsDic", new Dictionary<string,string>());
        SetProgram("IsCommandLine", true);
        Check(MainFormUtil.Open(null, archive, false, ""), "Open archive via GUI handler");
        ROM rom = (ROM)program.GetProperty("ROM").GetValue(null,null);
        Check(rom.IsVirtualROM && rom.IsLinear64, "archive produced a linear virtual ROM");
        rom.write_u32(0x02002340, 0x36344246);
        Type menu = typeof(ROM).Assembly.GetType("FEBuilderGBA.MainFE"+rom.RomInfo.version+"Form");
        using (var form = (System.Windows.Forms.Form)Activator.CreateInstance(menu))
        {
            string marker = output+".dialog";
            File.WriteAllText(marker, Process.GetCurrentProcess().Id+" cancel");
            MainFormUtil.SaveForce(form);
            Check(rom.Modified && !File.Exists(output), "cancel kept unsaved data");
            File.WriteAllText(marker, Process.GetCurrentProcess().Id+" save");
            menu.GetMethod("SaveAsToolStripMenuItem_Click", BindingFlags.Instance|BindingFlags.NonPublic)
                .Invoke(form,new object[]{form, EventArgs.Empty});
            Check(!rom.Modified && File.Exists(output), "archive Save As completed");
            ROM saved = Open(output);
            Check(saved.Data.Length==0x04000000 && saved.u32(0x02002340)==0x36344246, "reopen archive edit");
            ((Dictionary<string,string>)program.GetProperty("Config").GetValue(null,null))["func_overraide_simple_error_check"]="0";
            saved.write_u32(0x02002344, 0x12345678);
            MethodInfo overwrite = menu.GetMethod("SaveToolStripMenuItem_Click", BindingFlags.Instance|BindingFlags.NonPublic);
            File.WriteAllText(marker, Process.GetCurrentProcess().Id+" decline");
            overwrite.Invoke(form,new object[]{form,EventArgs.Empty});
            using (var stream=File.OpenRead(output))
            {
                stream.Position=0x02002344;
                Check(saved.Modified && stream.ReadByte()==0xff,"declining overwrite preserved saved copy");
            }
            File.WriteAllText(marker, Process.GetCurrentProcess().Id+" approve");
            overwrite.Invoke(form,new object[]{form,EventArgs.Empty});
            Check(!saved.Modified, "approved overwrite cleared the modification flag");
        }
        ROM copy = Open(output);
        Check(copy.Data.Length==0x04000000 && copy.u32(0x02002340)==0x36344246
              && copy.u32(0x02002344)==0x12345678, "reopen overwritten copy");
        Console.WriteLine("Archive edit, Save As, overwrite decline/approve and reopen verified");
    }

    static void LaunchEmulator(string[] args)
    {
        ROM rom = Open(args[1]);
        Type program = typeof(ROM).Assembly.GetType("FEBuilderGBA.Program");
        foreach (string name in new string[] { "Config", "UpdateWatcher", "Undo", "RAM" })
        {
            PropertyInfo property = program.GetProperty(name);
            property.GetSetMethod(true).Invoke(null, new object[] { Activator.CreateInstance(property.PropertyType) });
        }
        Dictionary<string,string> config = (Dictionary<string,string>)program.GetProperty("Config").GetValue(null,null);
        bool debugger = args[0] == "debugger";
        if (!debugger)
        {
            SetProgram("BaseDirectory", Environment.CurrentDirectory);
            SetProgram("ArgsDic", new Dictionary<string,string>());
            SetProgram("IsCommandLine", true);
        }
        string key = debugger ? "emulator2" : "emulator";
        config[key] = args[4];
        config["func_auto_connect_emulator"] = "0";
        // A change only in this editing session must be visible to GDB.
        if (debugger) rom.write_u32(0x0200100c, 0x64384246);
        Type main = typeof(ROM).Assembly.GetType("FEBuilderGBA.MainFormUtil");
        MethodInfo launch = main.GetMethod("RunAs", new Type[] { typeof(string), typeof(string), typeof(string) });
        using (Process child = (Process)launch.Invoke(null, new object[] { key, "<<ROM>>", "" }))
        {
            Check(child != null && !child.HasExited, "FEB emulator launch");
            try
            {
                if (debugger)
                {
                    File.WriteAllText(args[2], child.Id.ToString());
                    DateTime deadline = DateTime.UtcNow.AddSeconds(90);
                    while (!child.WaitForExit(100) && DateTime.UtcNow < deadline && !File.Exists(args[2] + ".stop")) { }
                }
                else
                    CheckRam(rom, program.GetProperty("RAM").GetValue(null, null));
            }
            finally
            {
                if (!child.HasExited)
                {
                    child.CloseMainWindow();
                    if (!child.WaitForExit(2000)) child.Kill();
                    child.WaitForExit();
                }
                if (!debugger)
                {
                    object closed = program.GetProperty("RAM").GetValue(null,null);
                    Check(!(bool)closed.GetType().GetMethod("UpdateMemory").Invoke(closed,null)
                          && !(bool)closed.GetType().GetMethod("IsConnect").Invoke(closed,null)
                          && ((string)closed.GetType().GetMethod("GetErrorMessage").Invoke(closed,null)).Length>0,
                          "exited instance no longer supplies RAM");
                }
                ((IDisposable)program.GetProperty("RAM").GetValue(null, null)).Dispose();
            }
        }
        if (!debugger)
        {
            config["Last_Rom_Filename"] = args[5];
            Check(MainFormUtil.Open(null,args[5],false,""),"open second project");
            ROM second = (ROM)program.GetProperty("ROM").GetValue(null,null);
            uint unit = second.p32(second.RomInfo.unit_pointer);
            uint stride = second.RomInfo.unit_datasize;
            if (second.u8(unit+4) != 1) unit += stride;
            Check(second.u8(unit+4)==1,"native character record");
            second.write_range(0x0201b000,second.getBinaryData(unit,stride));
            using (Process next=(Process)launch.Invoke(null,new object[]{key,"<<ROM>>",""}))
            {
                try
                {
                    object connected=program.GetProperty("RAM").GetValue(null,null);
                    MethodInfo update=connected.GetType().GetMethod("UpdateMemory");
                    MethodInfo read=connected.GetType().GetMethod("u32");
                    DateTime until=DateTime.UtcNow.AddSeconds(25);
                    uint ptr=0;
                    while (DateTime.UtcNow<until && ptr!=0x0a019000)
                    {
                        Thread.Sleep(100);
                        if ((bool)update.Invoke(connected,null))
                            ptr=(uint)read.Invoke(connected,new object[]{second.RomInfo.workmemory_procs_game_main_address});
                    }
                    Check(ptr==0x0a019000,"second image and RAM session");
                    Console.WriteLine("Second GAMECTRL {0:X8}",ptr);
                    CheckUnitPane(second,unit,connected);
                }
                finally
                {
                    if (!next.HasExited)
                    {
                        next.CloseMainWindow();
                        if (!next.WaitForExit(2000)) next.Kill();
                        next.WaitForExit();
                    }
                    ((IDisposable)program.GetProperty("RAM").GetValue(null,null)).Dispose();
                }
            }
        }
    }

    static void CheckUnitPane(ROM rom, uint unit, object ram)
    {
        const BindingFlags flags=BindingFlags.NonPublic|BindingFlags.Instance;
        Type rt=ram.GetType();
        MethodInfo read=rt.GetMethod("u32"), write=rt.GetMethod("write_u32");
        uint active=rom.RomInfo.workmemory_control_unit_address;
        uint player=rom.RomInfo.workmemory_player_units_address;
        uint oldActive=(uint)read.Invoke(ram,new object[]{active});
        uint oldUnit=(uint)read.Invoke(ram,new object[]{player});
        using (var form=new EmulatorMemoryForm())
        using (Bitmap expected=UnitForm.DrawUnitFacePictureByAddr(unit,true))
        {
            U.MakeTransparent(expected);
            try
            {
                write.Invoke(ram,new object[]{player,0x0a01b000u});
                write.Invoke(ram,new object[]{active,player});
                Check((bool)rt.GetMethod("UpdateMemory").Invoke(ram,null),"refresh controlled unit selection");
                form.GetType().GetMethod("UpdateControlUnit",flags).Invoke(form,null);
                var icon=(System.Windows.Forms.PictureBox)form.GetType().GetField("CHEAT_UNIT_MEMORY_AND_ICON",flags).GetValue(form);
                var caption=(System.Windows.Forms.Control)form.GetType().GetField("CHEAT_UNIT_MEMORY_AND_NAME",flags).GetValue(form);
                string name=UnitForm.GetUnitNameByAddr(unit);
                Check(name.Length>0 && caption.Text.Contains(name) && caption.Text.ToUpperInvariant().Contains("0A01B000")
                      && PixelHash((Bitmap)icon.Image)==PixelHash(expected),"high unit record in actual RAM window");
                Console.WriteLine("Unit pane verified: {0:X8} portrait {1}",0x0a01b000,PixelHash(expected));
            }
            finally
            {
                write.Invoke(ram,new object[]{active,oldActive});
                write.Invoke(ram,new object[]{player,oldUnit});
                Check((bool)rt.GetMethod("UpdateMemory").Invoke(ram,null)
                      && (uint)read.Invoke(ram,new object[]{active})==oldActive
                      && (uint)read.Invoke(ram,new object[]{player})==oldUnit,"restore test selection");
            }
        }
    }

    static void CheckRam(ROM rom, object ram)
    {
        Type rt = ram.GetType();
        MethodInfo refresh = rt.GetMethod("UpdateMemory");
        MethodInfo read = rt.GetMethod("u32");
        uint root = rom.RomInfo.workmemory_procs_game_main_address;
        uint start = 0, line = 0, rootScript = 0;
        uint eventLength = rom.RomInfo.version == 6 ? 24u : 16u;
        bool foundProc = false;
        using (EmulatorMemoryForm form = new EmulatorMemoryForm())
        {
            const BindingFlags flags = BindingFlags.Instance | BindingFlags.NonPublic;
            Type formType = form.GetType();
            FieldInfo treeField = formType.GetField("ProcsTree", flags);
            DateTime deadline = DateTime.UtcNow.AddSeconds(20);
            do
            {
                Thread.Sleep(100);
                if (!(bool)refresh.Invoke(ram, null)) continue;
                rootScript = (uint)read.Invoke(ram, new object[] { root });
                if (rootScript != 0x0a010000) continue;
                IList tree = (IList)Activator.CreateInstance(treeField.FieldType);
                for (uint i = 0; i < 8; i++)
                    formType.GetMethod("MakeProcNode", flags).Invoke(form,
                        new object[] {tree, rom.RomInfo.workmemory_procs_forest_address + i * 4, i, 0u});
                treeField.SetValue(form, tree);
                foreach (object proc in tree)
                    if ((uint)proc.GetType().GetField("ROMAddr").GetValue(proc) == rootScript
                        && (uint)proc.GetType().GetField("RAMAddr").GetValue(proc) == root)
                        foundProc = true;
                if (!foundProc) continue;
                object[] result = new object[] { 0u, 0u };
                formType.GetMethod("FindCurrentEvent", flags).Invoke(form, result);
                start = (uint)result[0];
                line = (uint)result[1];
                if (start == 0x0a012000 && line > start && line < start + eventLength) break;
            } while (DateTime.UtcNow < deadline);
        }
        Console.WriteLine("Proc={0:X8} event={1:X8} line={2:X8} RAM={3}", rootScript,start,line,rt.GetMethod("GetErrorMessage").Invoke(ram,null));
        Check(foundProc && rootScript == 0x0a010000, "live GAMECTRL in the FEB Proc tree");
        Check(start == 0x0a012000 && line > start && line < start+eventLength, "live high event execution line");
        foreach (uint address in new uint[] {root + 0x60, 0x030004e0})
        {
            uint before = (uint)read.Invoke(ram, new object[]{address});
            uint expected = before ^ 0x005a1234;
            rt.GetMethod("write_u24").Invoke(ram, new object[]{address, expected});
            Check((bool)refresh.Invoke(ram, null) && (uint)read.Invoke(ram, new object[]{address}) == expected, "24-bit RAM write");
            rt.GetMethod("write_range").Invoke(ram, new object[]{address, BitConverter.GetBytes(before)});
            Check((bool)refresh.Invoke(ram, null) && (uint)read.Invoke(ram, new object[]{address}) == before, "RAM restore");
        }
        Console.WriteLine("EWRAM/IWRAM verified");
    }
}
