using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Imaging;
using System.IO;
using System.Reflection;
using System.Security.Cryptography;
using System.Windows.Forms;
using FEBuilderGBA;

internal static partial class RomChecks
{
    static void ChineseGlyph(string source, string output)
    {
        ROM rom = OpenMenuProject(source);
        Type program = typeof(ROM).Assembly.GetType("FEBuilderGBA.Program");
        var config = (Dictionary<string,string>)program.GetProperty("Config").GetValue(null,null);
        config["func_textencoding"] = ((int)OptionForm.textencoding_enum.ZH_TBL).ToString();
        OptionForm.ClearCache();
        SetProgram("SystemTextEncoder",new SystemTextEncoder(OptionForm.textencoding_enum.ZH_TBL,rom));
        string[] spec = File.ReadAllLines(output+".spec");
        using (Form menu = DetailedMenu((int)rom.RomInfo.version))
        {
            menu.Show();
            ((Button)menu.Controls.Find("FontButton",true)[0]).PerformClick();
            Application.DoEvents();
            using (var form = (FontZHForm)Application.OpenForms["FontZHForm"])
            {
                Check(form != null && form.Visible,"Chinese glyph editor opened");
                form.Controls.Find("SearchChar",true)[0].Text = spec[0];
                ((ComboBox)form.Controls.Find("FontType",true)[0]).SelectedIndex = int.Parse(spec[1]);
                ((Button)form.Controls.Find("SearchButton",true)[0]).PerformClick();
                var address = (NumericUpDown)form.Controls.Find("Address",true)[0];
                File.WriteAllText(output+".address",((uint)address.Value).ToString("X8"));
                int advance;
                using (Bitmap glyph = FontZHForm.DrawFont(spec[0],spec[1]=="0",out advance))
                using (Bitmap blank = new Bitmap(glyph.Width,glyph.Height,PixelFormat.Format8bppIndexed))
                {
                    glyph.Save(output+".preview.png",ImageFormat.Png);
                    blank.Palette = glyph.Palette;
                    if (spec[1]=="0")
                    {
                        var bits=blank.LockBits(new Rectangle(Point.Empty,blank.Size),ImageLockMode.WriteOnly,blank.PixelFormat);
                        for (int y=0; y<blank.Height; y++)
                            for (int x=0; x<blank.Width; x++)
                                System.Runtime.InteropServices.Marshal.WriteByte(bits.Scan0,y*bits.Stride+x,(byte)((x*2+y*3+1)%4));
                        blank.UnlockBits(bits);
                    }
                    blank.Save(output+".png",ImageFormat.Png);
                }
                var import=(Button)form.Controls.Find("ImportButton",true)[0];
                if (import.Visible)
                {
                    var undo=(Undo)program.GetProperty("Undo").GetValue(null,null);
                    int cursor=undo.Postion;
                    string before;
                    using (var hash=SHA256.Create()) before=Convert.ToBase64String(hash.ComputeHash(rom.Data));
                    File.WriteAllText(output+".action","PNG import");
                    File.WriteAllText(output+".pid",System.Diagnostics.Process.GetCurrentProcess().Id.ToString());
                    import.PerformClick();
                    Check(undo.Postion==cursor+1,"one Chinese glyph transaction");
                    string after;
                    using (var hash=SHA256.Create()) after=Convert.ToBase64String(hash.ComputeHash(rom.Data));
                    undo.RunUndo();
                    using (var hash=SHA256.Create()) Check(Convert.ToBase64String(hash.ComputeHash(rom.Data))==before,"complete font undo");
                    undo.Rollback(cursor+1);
                    using (var hash=SHA256.Create()) Check(Convert.ToBase64String(hash.ComputeHash(rom.Data))==after,"complete font redo");
                    File.WriteAllText(output+".undo","verified");
                }
                else
                {
                    File.WriteAllText(output+".action","width + 1, Write (PNG import hidden)");
                    ((NumericUpDown)form.Controls.Find("FontWidth",true)[0]).Value=advance+1;
                    ((Button)form.Controls.Find("WriteButton",true)[0]).PerformClick();
                }
                Check(rom.Modified,"visible font editor action changed ROM");
                rom.Save(output,false);
                form.Close();
            }
            RomTests.StopMenuWorker(typeof(ROM).Assembly);
        }
    }

    static void FontBanks(string path, string save, bool play)
    {
        ROM rom = OpenMenuProject(path);
        bool japanese = rom.RomInfo.is_multibyte;
        var encoding = PatchUtil.SearchPriorityCode();
        var roots = new Dictionary<uint,uint>();
        var glyphs = new SortedDictionary<uint,byte[]>();
        var keys = new Dictionary<uint,uint>[2];
        var location = new Dictionary<uint,uint>();
        for (int bank=0; bank<2; bank++)
        {
            keys[bank] = new Dictionary<uint,uint>();
            uint table = FontForm.GetFontPointer(bank==0);
            for (uint bucket=japanese ? 0x1fu : 0u; bucket<256; bucket++)
            {
                uint slot = table + 4*bucket - (japanese ? 0x100u : 0u);
                uint ptr = rom.u32(slot);
                if (!U.isSafetyPointer(ptr,rom)) continue;
                roots[slot]=ptr-0x08000000;
                var chain = new HashSet<uint>();
                while (U.isSafetyPointer(ptr,rom))
                {
                    uint old = ptr-0x08000000;
                    Check(old+72<=rom.Data.Length && chain.Add(old),"complete acyclic stock font chain");
                    if (!glyphs.ContainsKey(old)) glyphs.Add(old,rom.getBinaryData(old,72));
                    uint code = japanese ? (bucket<<8) | rom.u8(old+4) : bucket;
                    if (!keys[bank].ContainsKey(code)) keys[bank].Add(code,old);
                    if (!japanese) break;
                    ptr=rom.u32(old);
                }
            }
            Check(keys[bank].Count>75,"populated original font bank");
        }
        for (int pass=0; pass<=2; pass++)
        {
            uint target=pass==1 ? 0x02040000u : 0x02440000u;
            foreach (uint old in glyphs.Keys)
            {
                location[old]=pass==0 ? old : target;
                target+=72;
            }
            if (pass!=0)
            {
                foreach (var pair in glyphs)
                {
                    uint dest=location[pair.Key];
                    rom.write_range(dest,pair.Value);
                    uint next=BitConverter.ToUInt32(pair.Value,0)-0x08000000;
                    if (japanese && location.ContainsKey(next)) rom.write_p32(dest,location[next]);
                }
                foreach (var pair in roots) rom.write_p32(pair.Key,location[pair.Value]);
                rom.Save(save,false);
                rom=Open(save);
            }
            for (int bank=0; bank<2; bank++)
                foreach (var pair in keys[bank])
                {
                    uint addr=FontForm.FindFontData(FontForm.GetFontPointer(bank==0),pair.Key,encoding);
                    Check(addr==location[pair.Value],"glyph lookup "+bank+" "+pair.Key.ToString("X")+" pass "+pass);
                    byte[] data=glyphs[pair.Value];
                    Check(rom.u8(addr+5)==data[5],"original glyph width");
                    for (int b=8;b<72;b++) Check(rom.u8(addr+(uint)b)==data[b],"original glyph pixels");
                }
        }
        Console.WriteLine("Complete stock item/dialogue banks: "+keys[0].Count+"/"+keys[1].Count+
            " addressable character keys, "+glyphs.Count+" distinct physical glyphs, two relocations and reopens.");
        if (play)
        {
            foreach (uint addr in location.Values) rom.write_fill(addr+8,64,0x55);
            rom.Save(save+".changed.gba",false);
        }
        else FontImportTransaction(rom,save,encoding);
    }

    static void FontImportTransaction(ROM rom,string save,PatchUtil.PRIORITY_CODE encoding)
    {
        string ch = rom.RomInfo.is_multibyte ? "あ" : "A";
        uint key=U.ConvertMojiCharToUnitFast(ch,encoding);
        uint prev;
        uint glyph=FontForm.FindFontData(FontForm.GetFontPointer(false),key,out prev,encoding);
        Check(glyph>=0x02000000 && glyph<rom.Data.Length,"high source glyph");
        string manifest=Path.ChangeExtension(save,".fontall.txt");
        string bitmapPath=Path.ChangeExtension(save,".png");
        string row=ch+"\tserif\t9\t"+Path.GetFileName(bitmapPath)+"\n";
        int width;
        using (Bitmap bitmap=FontForm.DrawFont(ch,false,out width,encoding))
        {
            Check(bitmap!=null && width==rom.u8(glyph+5),"string export resolves font without recursion");
            bitmap.Save(bitmapPath,ImageFormat.Png);
        }
        rom.write_u32(prev,0); // remove the selected glyph so import must allocate and relink
        MethodInfo import=typeof(FontForm).GetMethod("ImportAll",BindingFlags.NonPublic|BindingFlags.Static);
        var undo=(Undo)typeof(ROM).Assembly.GetType("FEBuilderGBA.Program").GetProperty("Undo").GetValue(null,null);
        int cursor=undo.Postion;
        byte[] before;
        using (var hash=SHA256.Create()) before=hash.ComputeHash(rom.Data);
        File.WriteAllText(manifest,row+row.Replace(Path.GetFileName(bitmapPath),"missing-glyph.png"));
        Check(((string)import.Invoke(null,new object[]{null,manifest})).Length>0 && undo.Postion==cursor,"failed batch returns error");
        using (var hash=SHA256.Create()) Check(Convert.ToBase64String(before)==Convert.ToBase64String(hash.ComputeHash(rom.Data)),"failed batch restored all bytes");
        File.WriteAllText(manifest,row);
        Check((string)import.Invoke(null,new object[]{null,manifest})=="" && undo.Postion==cursor+1,"one successful font import");
        uint inserted=rom.p32(prev);
        Check(inserted>=0x02000000 && rom.u32(prev)==inserted+0x08000000 && rom.u8(inserted+5)==9 &&
            inserted==FontForm.FindFontData(FontForm.GetFontPointer(false),key,encoding),"new glyph encoded in high ROM");
        undo.RunUndo();
        Check(rom.u32(prev)==0,"undo removes the new link");
        undo.Rollback(cursor+1);
        rom.Save(save,false);
        rom=Open(save);
        Check(rom.p32(prev)==inserted && rom.CompareByte(inserted+8,rom.getBinaryData(glyph+8,64)),"reopened PNG glyph after redo");
        // An intact bucket can be empty. A damaged bucket must never become an append point.
        rom.write_u32(prev,0x02000000);
        Check(FontForm.FindFontData(FontForm.GetFontPointer(false),key,out prev,encoding)==U.NOT_FOUND &&
              prev==U.NOT_FOUND,"damaged link cannot be overwritten");
        Console.WriteLine("PNG import, failure on a later file, allocation, undo/redo and saved high glyph bytes verified.");
    }
}
