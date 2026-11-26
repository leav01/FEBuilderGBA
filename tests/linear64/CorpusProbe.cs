using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Imaging;
using System.IO;
using System.Reflection;
using System.Runtime.CompilerServices;
using System.Security.Cryptography;
using System.Text;
using FEBuilderGBA;

internal static class CorpusProbe
{
    static string phase = "open";
    static string executable;
    static string Hash(byte[] data)
    {
        using (SHA256 sha = SHA256.Create()) return BitConverter.ToString(sha.ComputeHash(data)).Replace("-", "").ToLowerInvariant();
    }

    [STAThread]
    static int Main(string[] args)
    {
#if NET10_0_OR_GREATER
        Encoding.RegisterProvider(CodePagesEncodingProvider.Instance);
        if (args.Length > 0 && args[0] == "real-item") return RealItemProbe.Run(args);
        if (args.Length > 0 && args[0] is "real-edit" or "real-debug" or "real-rename" or "real-rename-project")
            return RealProjectProbe.Run(args);
        if (args[0] == "debugger" || args[0] == "ram")
        {
            executable = Path.GetFullPath(args[3]);
            Environment.CurrentDirectory = Path.GetDirectoryName(executable);
            RomChecks.LaunchEmulator(args);
            return 0;
        }
#endif
        executable = Path.GetFullPath(args[0]);
        Environment.CurrentDirectory = Path.GetDirectoryName(executable);
        AppDomain.CurrentDomain.AssemblyResolve += delegate(object sender, ResolveEventArgs e) {
            return new AssemblyName(e.Name).Name == "FEBuilderGBA" ? Assembly.LoadFrom(executable) : null;
        };
        try
        {
            string source=Path.GetFullPath(args[1]);
            if (args.Length==4 && args[3]=="--allocated-text") return VerifyAllocatedText(source,Path.GetFullPath(args[2]));
            if (args.Length==3) return SaveFixture(source,Path.GetFullPath(args[2]));
            return Run(source);
        }
        catch (Exception ex)
        {
            Console.Error.WriteLine(phase + ": " + ex);
            return phase=="open" ? 3 : 1;
        }
    }

    internal static ROM Open(string file)
    {
        Type program = typeof(MainFormUtil).Assembly.GetType("FEBuilderGBA.Program");
        if (program.GetProperty("Config").GetValue(null,null)==null)
        {
            program.GetProperty("BaseDirectory").GetSetMethod(true).Invoke(null,new object[]{Environment.CurrentDirectory});
            foreach (string name in new[]{"Config","UpdateWatcher"})
            {
                PropertyInfo property=program.GetProperty(name);
                property.GetSetMethod(true).Invoke(null,new[]{Activator.CreateInstance(property.PropertyType)});
            }
            program.GetProperty("ArgsDic").GetSetMethod(true).Invoke(null,new object[]{new Dictionary<string,string>()});
            program.GetProperty("IsCommandLine").GetSetMethod(true).Invoke(null,new object[]{true});
        }
#if NET10_0_OR_GREATER
        CoreState.BaseDirectory = (string)program.GetProperty("BaseDirectory").GetValue(null);
        CoreState.Config = (Config)program.GetProperty("Config").GetValue(null);
#endif
        ((Dictionary<string,string>)program.GetProperty("Config").GetValue(null,null))["Last_Rom_Filename"]=file;
        if (!MainFormUtil.Open(null,file,false,"")) throw new InvalidDataException("FEB declined ordinary open");
        return (ROM)program.GetProperty("ROM").GetValue(null,null);
    }

    internal static string Observe(ROM rom, out uint slot)
    {
        uint item=ItemForm.GetItemAddr(1);
        uint unit=UnitForm.GetUnitAddr(0);
        uint table=TextForm.GetBaseAddress();
        if (item<0xc0 || unit<0xc0 || table<0xc0 || (ulong)item+32u>(ulong)rom.Data.Length
            || (ulong)unit+32u>(ulong)rom.Data.Length || (ulong)table+4u>(ulong)rom.Data.Length
            || !U.isSafetyOffset(item,rom) || !U.isSafetyOffset(unit,rom) || !U.isSafetyOffset(table,rom))
            throw new InvalidDataException("Editor tables unavailable");
        string unitName=UnitForm.GetUnitName(1);
        string itemName=ItemForm.GetItemNameAddr(item);
        if (String.IsNullOrWhiteSpace(itemName) && String.IsNullOrWhiteSpace(unitName))
            throw new InvalidDataException("Neither sample name resolves");
        uint id=rom.u16(String.IsNullOrWhiteSpace(itemName) ? unit : item);
        slot=table+4*id;
        if (slot+4>(ulong)rom.Data.Length) throw new InvalidDataException("Text table field unavailable");
        string icon;
        using (Bitmap bmp=ImageItemIconForm.DrawIconWhereID(rom.u8(item+29)))
        using (MemoryStream output=new MemoryStream())
        {
            bmp.Save(output,ImageFormat.Png);
            icon=Hash(output.ToArray());
        }
        return Hash(Encoding.UTF8.GetBytes(unitName+"\0"+itemName+"\0"+icon+"\0"+
            Hash(rom.getBinaryData(unit,32))+"\0"+Hash(rom.getBinaryData(item,32))));
    }

    static void VerifyFile(string path,byte[] data)
    {
        long expected=data.Length>32<<20 ? 64<<20 : data.Length;
        using (FileStream input=File.OpenRead(path))
        {
            if (input.Length!=expected) throw new InvalidDataException("Unexpected save length");
            byte[] buf=new byte[65536];
            int pos=0, count;
            while ((count=input.Read(buf,0,buf.Length))!=0)
            {
                for (int i=0;i<count;i++,pos++)
                    if (buf[i]!=(pos<data.Length ? data[pos] : 0xff))
                        throw new InvalidDataException("Unexpected saved byte at "+pos.ToString("X"));
            }
        }
    }

    [MethodImpl(MethodImplOptions.NoInlining)]
    static int VerifyAllocatedText(string source, string output)
    {
        ROM rom = Open(source);
        uint slot;
        string original = Observe(rom, out slot);
        uint old = rom.u32(slot);
        uint pointer = old & 0x7fffffff;
        if (!U.isPointer(pointer)) throw new InvalidDataException("Missing test text pointer");
        byte[] data = rom.getBinaryData(U.toOffset(pointer), 4096);
        rom.write_u32(slot, 0);
        var undo = (Undo.UndoData)typeof(Undo).GetMethod("NewUndoDataLow",BindingFlags.Instance|BindingFlags.NonPublic)
            .Invoke(new Undo(),new object[]{"Relocate text in expanded project"});
        uint address = InputFormRef.WriteBinaryDataPointer(null,slot,data,null,undo);
        if (address < 0x02000000 || address >= 0x04000000 || rom.p32(slot)!=address)
            throw new InvalidDataException("High allocation failed");
        rom.write_u32(slot,rom.u32(slot) | (old & 0x80000000));
        const uint lastWord = 0x03fffffc;
        rom.write_p32(lastWord - 4, lastWord);
        rom.write_u32(lastWord, 0xB6F00864);
        if (rom.u32(lastWord - 4) != 0x0bfffffc || rom.p32(lastWord - 4) != lastWord)
            throw new InvalidDataException("Final 0B bank pointer mismatch");
        rom.Save(output,false);
        ROM reopened = Open(output);
        uint again;
        if (reopened.p32(lastWord - 4) != lastWord || reopened.u32(lastWord) != 0xB6F00864
            || Observe(reopened,out again)!=original || again!=slot || !reopened.CompareByte(address,data)
            || reopened.u32(slot)!=((0x08000000+address)|(old & 0x80000000)))
            throw new InvalidDataException("Reopened text or pointer differs");
        Console.WriteLine("ALLOCATED " + address.ToString("X8"));
        return 0;
    }

    [MethodImpl(MethodImplOptions.NoInlining)]
    static int SaveFixture(string source,string output)
    {
        ROM rom=Open(source);
        rom.Save(output,false);
        VerifyFile(output,rom.Data);
        return 0;
    }

    [MethodImpl(MethodImplOptions.NoInlining)]
    static int Run(string source)
    {
        ROM rom=Open(source);
        uint slot;
        string state=Observe(rom,out slot);
        int size=rom.Data.Length;
        string dir=Path.GetDirectoryName(source);
        Console.WriteLine("CORPUS_OPEN "+state);
        phase="normal save";
        string saved=Path.Combine(dir,"saved.gba");
        rom.Save(saved,true);
        VerifyFile(saved,rom.Data);
        phase="extended open";
        string high=Path.Combine(dir,"high.gba");
        File.Copy(source,high);
        using (FileStream f=File.OpenWrite(high))
            if (f.Length<40<<20) f.SetLength(40<<20);
        rom=Open(high);
        uint highSlot;
        if (Observe(rom,out highSlot)!=state || slot!=highSlot)
            throw new InvalidDataException("Extended editor results differ from original");
        uint raw=rom.u32(slot), ptr=raw & 0x7fffffffu;
        uint target=Math.Max(0x02450000u,((uint)size+3)&~3u);
        bool moved=ptr>=0x08000000 && ptr-0x08000000<size && target+4096<=rom.Data.Length;
        if (moved)
        {
            phase="relocated text";
            uint from=ptr-0x08000000;
            uint len=Math.Min(4096u,(uint)size-from);
            rom.write_range(target,rom.getBinaryData(from,len));
            rom.write_u32(slot,(raw & 0x80000000u) | (0x08000000u+target));
            if (Observe(rom,out highSlot)!=state) throw new InvalidDataException("Moved text changed the decoded result");
        }
        phase="extended save";
        rom.Save(saved,false);
        VerifyFile(saved,rom.Data);
        phase="reopen";
        rom=Open(saved);
        if (Observe(rom,out highSlot)!=state || (moved && rom.u32(slot)!=((raw&0x80000000u)|(0x08000000u+target))))
            throw new InvalidDataException("Saved high data differs after opening");
        Console.WriteLine("CORPUS_OK "+state+" "+(moved ? ((raw>>31)==1 ? "raw" : "huffman") : "no-move")+" "+rom.Data.Length);
        return 0;
    }
}
