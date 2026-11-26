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

internal static partial class RomChecks
{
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

    internal static void LaunchEmulator(string[] args)
    {
        ROM rom = Open(args[1]);
        Type program = typeof(MainFormUtil).Assembly.GetType("FEBuilderGBA.Program");
#if !NET10_0_OR_GREATER
        foreach (string name in new string[] { "Config", "UpdateWatcher", "Undo", "RAM" })
        {
            PropertyInfo property = program.GetProperty(name);
            property.GetSetMethod(true).Invoke(null, new object[] { Activator.CreateInstance(property.PropertyType) });
        }
#endif
        Dictionary<string,string> config = (Dictionary<string,string>)program.GetProperty("Config").GetValue(null,null);
        bool debugger = args[0] == "debugger";
        if (!debugger)
        {
            SetProgram("BaseDirectory", Path.GetDirectoryName(args[3]));
            SetProgram("ArgsDic", new Dictionary<string,string>());
            SetProgram("IsCommandLine", true);
        }
        string key = debugger ? "emulator2" : "emulator";
        bool bundled = args[4] == "--bundled";
        string expected = args[4];
        if (bundled)
        {
            string app = Path.GetDirectoryName(args[3]);
            SetProgram("BaseDirectory", app);
            config.GetType().GetMethod("Load").Invoke(config, new object[] { Path.Combine(app, "config", "config.xml") });
            Environment.CurrentDirectory = Path.GetDirectoryName(args[1]);
            expected = Path.Combine(app, @"tools\mGBA-rom64\mGBA.exe");
        }
        else config[key] = args[4];
        config["func_auto_connect_emulator"] = "0";
        // A change only in this editing session must be visible to GDB.
        if (debugger) rom.write_u32(0x0200100c, 0x64384246);
        Type main = typeof(MainFormUtil);
        MethodInfo launch = main.GetMethod("RunAs", new Type[] { typeof(string), typeof(string), typeof(string) });
        using (Process child = (Process)launch.Invoke(null, new object[] { key, "<<ROM>>", "" }))
        {
            Check(child != null && !child.HasExited, "FEB emulator launch");
            try
            {
                if (debugger)
                {
                    Check(String.Equals(child.StartInfo.FileName, expected, StringComparison.OrdinalIgnoreCase), "debugger executable");
                    File.WriteAllText(args[2], child.Id.ToString());
                    DateTime deadline = DateTime.UtcNow.AddSeconds(90);
                    while (!child.WaitForExit(100) && DateTime.UtcNow < deadline && !File.Exists(args[2] + ".stop")) { }
                }
                else
                {
                    Check(String.Equals(child.StartInfo.FileName, expected, StringComparison.OrdinalIgnoreCase), "F5 executable");
                    CheckRam(rom, program.GetProperty("RAM").GetValue(null, null));
                }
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
