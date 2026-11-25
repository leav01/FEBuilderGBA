using System;
using System.Collections.Generic;
using System.Reflection;
using System.Windows.Forms;
using FEBuilderGBA;

internal static partial class RomChecks
{
    static void GraphicsDump(string source,string output)
    {
        ROM rom=OpenMenuProject(source);
        var program=typeof(ROM).Assembly.GetType("FEBuilderGBA.Program");
        var config=(Dictionary<string,string>)program.GetProperty("Config").GetValue(null,null);
        config["func_select_in_explorer_when_export"]="0";
        var spec=System.IO.File.ReadAllLines(output+".spec");
        int mode=int.Parse(spec[0]);
        uint slot=Convert.ToUInt32(spec[1],16);
        uint image=rom.p32(slot), palette=rom.p32(slot-4), image2=rom.p32(slot-8);
        using (Form menu=DetailedMenu((int)rom.RomInfo.version))
        {
            menu.Show();
            var action=(ToolStripMenuItem)menu.GetType().GetField("GraphicsToolStripMenuItem",
                BindingFlags.Instance|BindingFlags.NonPublic).GetValue(menu);
            action.PerformClick();
            Application.DoEvents();
            using (var edit=(GraphicsToolForm)Application.OpenForms["GraphicsToolForm"])
            {
                Check(edit!=null && edit.Visible,"opened graphics tool");
                var hits=(List<GraphicsToolForm.FoundImage>)edit.GetType().GetField("FoundImages",
                    BindingFlags.NonPublic|BindingFlags.Instance).GetValue(edit);
                Check(hits.Exists(h=>h.addr==image && h.pointer==slot),"image discovered from its cartridge pointer");
                var list=new List<Address>();
                GraphicsToolForm.MakeLZ77DataList(list);
                Check(list.Exists(a=>a.Addr==image && a.Pointer==slot),"LZ77 directory captured the same slot");
                edit.GetType().GetMethod("MakeTSAAndPaletteRecomend",BindingFlags.NonPublic|BindingFlags.Instance)
                    .Invoke(edit,new object[]{image});
                var choices=(ComboBox)edit.Controls.Find("PALETTE_Recomend",true)[0];
                bool recommended=false;
                foreach (var choice in choices.Items)
                    if (U.atoh(choice.ToString())==palette) recommended=true;
                Check(recommended,"palette suggested from a neighboring ROM slot");
                edit.Jump(16,16,image,mode,0,0,palette,0,mode==4 ? 16 : 1,image2);
                var zoom=(ComboBox)edit.Controls.Find("ZoomComboBox",true)[0];
                zoom.SelectedIndex=zoom.SelectedIndex==0 ? 1 : 0;
                Application.DoEvents();
                System.IO.File.WriteAllText(output+".pid",System.Diagnostics.Process.GetCurrentProcess().Id.ToString());
                ((Button)edit.Controls.Find("DataDumpButton",true)[0]).PerformClick();
                Check(!rom.Modified,"export left the active ROM unchanged");
                edit.Close();
            }
            RomTests.StopMenuWorker(typeof(ROM).Assembly);
        }
    }

    static void ImportExportIcon(string source, string output)
    {
        ROM rom = OpenMenuProject(source);
        var program = typeof(ROM).Assembly.GetType("FEBuilderGBA.Program");
        var config = (Dictionary<string,string>)program.GetProperty("Config").GetValue(null,null);
        config["func_select_in_explorer_when_export"] = "0";
        using (Form menu = DetailedMenu((int)rom.RomInfo.version))
        {
            menu.Show();
            Application.DoEvents();
            ((Button)menu.Controls.Find("ImageIconButton",true)[0]).PerformClick();
            Application.DoEvents();
            var edit = (ImageItemIconForm)Application.OpenForms["ImageItemIconForm"];
            Check(edit != null && edit.Visible, "opened item icon editor");
            var list = (ListBox)edit.Controls.Find("AddressList",true)[0];
            list.SelectedIndex = 1;
            Application.DoEvents();
            System.IO.File.WriteAllText(output + ".pid", System.Diagnostics.Process.GetCurrentProcess().Id.ToString());
            ((Button)edit.Controls.Find("ExportButton",true)[0]).PerformClick();
            string modified = output + ".import.png";
            DateTime deadline = DateTime.UtcNow.AddSeconds(35);
            while (!System.IO.File.Exists(modified))
            {
                if (DateTime.UtcNow > deadline) throw new TimeoutException("Edited PNG missing");
                System.Threading.Thread.Sleep(30);
            }
            var data = new DataObject(DataFormats.FileDrop, new string[]{modified});
            var drop = new DragEventArgs(data, 0, 0, 0, DragDropEffects.Copy, DragDropEffects.None);
            const BindingFlags binding = BindingFlags.NonPublic | BindingFlags.Instance;
            typeof(Control).GetMethod("OnDragEnter",binding).Invoke(edit,new object[]{drop});
            Check(drop.Effect != DragDropEffects.None, "item icon editor accepts PNG");
            typeof(Control).GetMethod("OnDragDrop",binding).Invoke(edit,new object[]{drop});
            Check(rom.Modified, "PNG import modified ROM");
            rom.Save(output,false);
            edit.Close();
            RomTests.StopMenuWorker(typeof(ROM).Assembly);
        }
    }

    static void GraphicPreviews(string source, string output)
    {
        ROM rom = OpenMenuProject(source);
        var rows = new List<string>();
        using (Form menu = DetailedMenu((int)rom.RomInfo.version))
        {
            menu.Show();
            Application.DoEvents();
            foreach (string line in System.IO.File.ReadAllLines(output + ".tables"))
            {
                string[] spec = line.Split('\t');
                var button = (Button)menu.Controls.Find(spec[0], true)[0];
                Check(button.Visible && button.Enabled, "available graphic menu " + spec[0]);
                button.PerformClick();
                Application.DoEvents();
                var edit = Application.OpenForms[spec[1]];
                Check(edit != null && edit.Visible, "opened " + spec[1]);
                var list = (ListBox)edit.Controls.Find("AddressList", true)[0];
                var picture = (PictureBox)edit.Controls.Find(spec[3], true)[0];
                var root = (uint)rom.RomInfo.GetType().GetProperty(spec[2]).GetValue(rom.RomInfo, null);
                var table = (InputFormRef)edit.GetType().GetField("InputFormRef", BindingFlags.Instance |
                    BindingFlags.Public | BindingFlags.NonPublic).GetValue(edit);
                uint start = rom.p32(root);
                int received = 0;
                for (int i = 1; i < Math.Min(list.Items.Count, 10) && received < 2; i++)
                {
                    list.SelectedIndex = i;
                    Application.DoEvents();
                    var bitmap = picture.Image as System.Drawing.Bitmap;
                    if (bitmap == null) continue;
                    string digest;
                    try { digest = PixelHash(bitmap); }
                    catch (System.IO.InvalidDataException) { continue; } // Some stock entries have an empty preview.
                    uint record = table.IDToAddr((uint)i);
                    uint bytes = table.BaseAddress - start + (table.DataCount + 2) * table.BlockSize;
                    if (edit is ImageGenericEnemyPortraitForm)
                        bytes = Math.Max(bytes, 32u + table.DataCount * 4); // Parallel palette pointers at table + 8 words.
                    Check(record >= start && record < start + bytes && bytes < 0x40000, "graphic selection " + spec[1]);
                    rows.Add(String.Join("\t", new[]{spec[0],spec[1],i.ToString(),root.ToString(),start.ToString(),
                        bytes.ToString(),record.ToString(),bitmap.Width.ToString(),bitmap.Height.ToString(),digest}));
                    received++;
                }
                Check(received != 0, "rendered an original picture in " + spec[1]);
                edit.Close();
            }
            RomTests.StopMenuWorker(typeof(ROM).Assembly);
        }
        System.IO.File.WriteAllLines(output, rows.ToArray());
    }

    static void ResourcePointers(string source, string output)
    {
        ROM rom=OpenMenuProject(source);
        uint at=rom.IsLinear64 ? 0x03018000u : 0x01018000u;
        uint bus=0x08000000, slot=at-0x1000;
        var program=typeof(ROM).Assembly.GetType("FEBuilderGBA.Program");
        var undo=(Undo)program.GetProperty("Undo").GetValue(null,null);
        var image=new byte[0x3004];
        for (int i=0; i<image.Length;i++) image[i]=(byte)(i*13+3);
        using (Form parent=new Form())
        using (var first=new NumericUpDown())
        using (var second=new NumericUpDown())
        {
            first.Maximum=second.Maximum=UInt32.MaxValue;
            parent.Controls.Add(first);
            parent.Controls.Add(second);
            parent.Show();
            first.Value=at;
            second.Value=at+0x4000;
            var change=Begin(undo);
            uint tail=ImageFormRef.WriteImageData2(parent,first,slot,second,slot+4,image,false,change);
            undo.Push(change);
            Check(tail==at+0x4000 && first.Value==bus+at && second.Value==bus+tail,"split image control pointers");
            Check(rom.u32(slot)==first.Value && rom.u32(slot+4)==second.Value && rom.u8(tail)==3,"split image ROM pointers");
            int savedPosition=undo.Postion;
            undo.RunUndo();
            Check(rom.u32(slot)==0 && rom.u8(at)==0,"image undo");
            undo.Rollback(savedPosition);
            var palette=new byte[32];
            palette[0]=0x7c;
            first.Value=at+0x5000;
            change=Begin(undo);
            ImageFormRef.WritePalettePointerData(first,palette,slot+8,0,change);
            undo.Push(change);
            Check(first.Value==bus+at+0x5000 && rom.u32(slot+8)==first.Value,"palette field and pointer slot");
            Check(ImageFormRef.checkForceSeparationAddress(at+0x5000,new[]{(uint)first.Value}),"mixed representation palette alias");

            using(var chooser=new Form())
            using(var list=new ListBox())
            {
                chooser.Controls.Add(list);
                list.Items.Add("selected record");
                list.Tag=new List<U.AddrResult>{new U.AddrResult(at+0x6000,"selected record")};
                list.SelectedIndex=0;
                InputFormRef.MakeInjectionAddrCallback(chooser,list,first);
                chooser.Show();
                typeof(Control).GetMethod("OnMouseDoubleClick",BindingFlags.Instance|BindingFlags.NonPublic)
                    .Invoke(list,new object[]{new MouseEventArgs(MouseButtons.Left,2,1,1,0)});
                Check(first.Value==bus+at+0x6000,"list selection returned a cartridge pointer");
            }
            InputFormRef.WritePointerButton(parent,slot+12,at+0x6000,"selected record");
            Check(rom.u32(slot+12)==first.Value,"selected pointer written");
            var encode=typeof(EventTemplateImpl).GetMethod("ToPointerToString",BindingFlags.Static|BindingFlags.NonPublic);
            string expected=BitConverter.ToString(BitConverter.GetBytes(bus+at+0x6000)).Replace("-","");
            Check(String.Equals((string)encode.Invoke(null,new object[]{at+0x6000}),expected,StringComparison.OrdinalIgnoreCase),
                  "event template emits little-endian cartridge pointer");
            uint str=at+0x7000;
            rom.write_range(str,new byte[]{65,66,67,68,69,70,0});
            first.Value=bus+str;
            using(var text=new CStringForm())
            {
                text.Init(first);
                text.Show();
                text.Controls.Find("String",true)[0].Text="AB";
                ((Button)text.Controls.Find("WriteButton",true)[0]).PerformClick();
                Check(first.Value==bus+str && rom.u8(str)==65 && rom.u8(str+1)==66 && rom.u8(str+2)==0,"C string returned pointer");
            }
            InputFormRef.WritePointerButton(parent,slot+16,(uint)first.Value,"C string");
            rom.Save(output,false);
        }
        RomTests.StopMenuWorker(typeof(ROM).Assembly);
    }
}
