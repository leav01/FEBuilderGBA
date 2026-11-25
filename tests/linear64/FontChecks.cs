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
    static void ChineseFontBoundaries(string path,string result)
    {
        ROM rom=OpenMenuProject(path);
        Type program=typeof(ROM).Assembly.GetType("FEBuilderGBA.Program");
        ((Dictionary<string,string>)program.GetProperty("Config").GetValue(null,null))["func_textencoding"]="4";
        OptionForm.ClearCache();
        SetProgram("SystemTextEncoder",new SystemTextEncoder(OptionForm.textencoding_enum.ZH_TBL,rom));
        uint literal=rom.RomInfo.version==6 ? 0x5714u : rom.RomInfo.version==7 ? 0x52f0u : 0x3c34u;
        uint previous=rom.u32(literal);
        uint last=(uint)rom.Data.Length-84;
        Check(FontZHForm.GetFontPointer(false,rom)==previous-0x08000000,"recognized native selector");
        rom.write_u32(literal,0x08000000+last);
        foreach(bool item in new[]{false,true})
        {
            uint address=last+(item ? 44u:0u);
            rom.write_range(address,new byte[]{3,3,5,0,0,0,3});
            int width;
            using(Bitmap glyph=FontZHForm.DrawFont(0x8081,item,out width))
            {
                Check(width==5 && glyph.Width==3 && glyph.Height==3 &&
                      glyph.GetPixel(2,2).ToArgb()==glyph.Palette.Entries[3].ToArgb(),"partial final byte drawn");
                var imageUtil=typeof(ROM).Assembly.GetType("FEBuilderGBA.ImageUtil");
                var packed=(byte[])imageUtil.GetMethod("Image4ToByteZH").Invoke(null,new object[]{glyph,3});
                Check(packed.Length==3 && packed[2]==3,"nine pixels encoded continuously");
            }
            foreach(uint c in new uint[]{0x8080,0x7f81,0x8181,0x8099})
                Check(FontZHForm.DrawFont(c,item,out width)==null,"unrepresentable or out of range glyph");
        }
        foreach(uint invalid in new[]{0x08000000+last+4,0x02000000u,0x0c000000u})
        {
            rom.write_u32(literal,invalid);
            Check(FontZHForm.GetFontPointer(false,rom)==U.NOT_FOUND,"invalid pair root");
        }
        rom.write_u32(literal,previous);
        uint opcode=rom.u8(literal-16);
        rom.write_u8(literal-16,opcode^1);
        Check(FontZHForm.GetFontPointer(false,rom)==U.NOT_FOUND,"unknown native font selector");
        rom.write_u8(literal-16,opcode);
        using(var window=(FontZHForm)InputFormRef.JumpFormLow<FontZHForm>())
        {
            window.Show();
            Application.DoEvents();
            bool repainted=false;
            PaintEventHandler repaint=null;
            repaint=delegate
            {
                window.Paint-=repaint;
                using (Form transient=InputFormRef.JumpFormLow<Form>())
                {
                    transient.Show();
                    transient.Close();
                }
                repainted=true;
            };
            window.Paint+=repaint;
            InputFormRef.InvalidateALLForms();
            Check(repainted,"a registered form opened and closed during refresh");
            window.Close();
        }
        RomTests.StopMenuWorker(typeof(ROM).Assembly);
        File.WriteAllText(result,"final-pair partial-pixel invalid-index truncated-pair invalid-root unknown-selector reentrant-refresh");
    }

    static void CheckUtf8FontChains(string source,string manifest)
    {
        ROM rom=OpenMenuProject(source);
        var encoding=PatchUtil.SearchPriorityCode(rom);
        Check(encoding==PatchUtil.PRIORITY_CODE.UTF8,"UTF-8 font chain profile");
        foreach(string line in File.ReadLines(manifest))
        {
            string[] columns=line.Split(' ');
            uint table=FontForm.GetFontPointer(columns[0]=="item",rom);
            uint key=Convert.ToUInt32(columns[1],16);
            uint expected=Convert.ToUInt32(columns[2],16);
            uint prev;
            uint actual=FontForm.FindFontData(table,key,out prev,rom,encoding);
            Check(actual==expected && rom.p32(prev)==expected,"UTF-8 glyph and referencing slot "+line);
        }
    }

    static void Utf8ProjectGlyph(string source,string output)
    {
        ROM rom=OpenMenuProject(source);
        var encoding=PatchUtil.SearchPriorityCode(rom);
        Check(encoding==PatchUtil.PRIORITY_CODE.UTF8,"FEB identified the UTF-8 renderer");
        string[] spec=File.ReadAllLines(output+".spec");
        using (Form menu=DetailedMenu((int)rom.RomInfo.version))
        {
            menu.Show();
            ((Button)menu.Controls.Find("FontButton",true)[0]).PerformClick();
            Application.DoEvents();
            using (var editor=(FontForm)Application.OpenForms["FontForm"])
            {
                Check(editor!=null && editor.Visible,"regional main menu opened UTF-8 font editor");
                editor.Controls.Find("SearchChar",true)[0].Text=spec[3];
                for (int bank=0;bank<2;bank++)
                {
                    ((ComboBox)editor.Controls.Find("FontType",true)[0]).SelectedIndex=bank;
                    ((Button)editor.Controls.Find("SearchButton",true)[0]).PerformClick();
                    uint expected=Convert.ToUInt32(spec[bank],16);
                    Check(((NumericUpDown)editor.Controls.Find("Address",true)[0]).Value==expected,"selected UTF-8 address");
                    var width=(NumericUpDown)editor.Controls.Find("FontWidth",true)[0];
                    Check(width.Value==rom.u8(expected-0x08000000+5),"selected UTF-8 width");
                    if (bank==1 && spec[2]=="write")
                    {
                        width.Value+=3;
                        ((Button)editor.Controls.Find("WriteButton",true)[0]).PerformClick();
                    }
                }
                rom.Save(output,false);
                editor.Close();
            }
            RomTests.StopMenuWorker(typeof(ROM).Assembly);
        }
    }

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
