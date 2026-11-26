using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Data;
using System.Drawing;
using System.Text;
using System.Diagnostics;
using System.Windows.Forms;
using System.IO;

namespace FEBuilderGBA
{
    public partial class FontZHForm : Form
    {
        //中国語は独自のデータ構造をしているため別フォームに作る
        byte[] SelectFontBitmapByte = null;

        static bool isZH()
        {
            if (Program.ROM.RomInfo.is_multibyte)
            {
                OptionForm.textencoding_enum textencoding = OptionForm.textencoding();
                if (textencoding == OptionForm.textencoding_enum.ZH_TBL)
                {
                    return true;
                }
            }
            return false;
        }

        public FontZHForm()
        {
            InitializeComponent();
            this.FontWidth.Maximum = 255;
            this.ZoomComboBox.SelectedIndex = 2;
            this.FontType.SelectedIndex = 0;
            U.SetIcon(ExportButton, Properties.Resources.icon_arrow);
            U.SetIcon(ImportButton, Properties.Resources.icon_upload);

            U.SetIcon(ExportALLButton, Properties.Resources.icon_arrow);

            UseFontNameTextEdit.Text = UseFontNameTextEdit.Font.FontFamily.ToString();
            AutoGenbutton.AccessibleDescription = R._("ROMに存在しいフォントをPCに存在するフォントから自動的に作成します。\r\nまとめて複数のフォントを一気に作りたい場合は、ROM翻訳ツールから作ることをお勧めします。");

            Debug.Assert(isZH());

            this.FontSample.Text = "铁@铁"; ///No Translate
            this.SearchChar.Text = "剑";          ///No Translate
        }

        const uint PairSize = 84;
        const uint DialogueSize = 44;
        const uint ItemSize = PairSize - DialogueSize;
        int bitmapWidth;
        int bitmapHeight;
        static readonly byte[] FontSelector = {
            0x03,0x49,0x00,0x28,0x00,0xd1,0x2c,0x31,0x02,0x48,0x00,0x68,0x41,0x60,0x70,0x47
        };

        static uint GlyphOffset(uint code)
        {
            uint lead = code & 255, trail = code >> 8;
            uint last = Program.ROM.RomInfo.version == 6 ? 0x94u : 0x98u;
            if (lead < 0x81 || lead > last || trail < 0x80 || trail > 0xff)
                return U.NOT_FOUND;
            return ((lead - 0x81) * 128 + trail - 0x80) * PairSize;
        }

        static uint GlyphAddress(bool item, uint code)
        {
            uint root = GetFontPointer(item);
            uint offset = GlyphOffset(code);
            uint length = item ? ItemSize : DialogueSize;
            if (root == U.NOT_FOUND || offset == U.NOT_FOUND ||
                (ulong)root + offset + length > (uint)Program.ROM.Data.Length)
                return U.NOT_FOUND;
            return root + offset;
        }

        static bool Fits(bool item, int width, int height)
        {
            return width > 0 && width <= 16 && height > 0 && height <= 16
                && (width * height + 3) / 4 <= (item ? ItemSize : DialogueSize) - 4;
        }

        static Bitmap ReadBitmap(uint addr, bool item)
        {
            int width = (int)Program.ROM.u8(addr);
            int height = (int)Program.ROM.u8(addr + 1);
            if (!Fits(item, width, height)) return null;
            byte[] data = Program.ROM.getBinaryData(addr + 4, (uint)((width * height + 3) / 4));
            return ImageUtil.ByteToImage4ZH(width, height, data, 0, GetFontColor(item));
        }

        public static Color ItemFontColor = Color.FromArgb(0x68, 0x88, 0xa8);
        public static Color SerifFontColor = Color.FromArgb(0xE0, 0xE0, 0xE0);

        //フォントの描画
        void DrawFonts()
        {
            if (SearchChar.Text.Length <= 0)
            {
                return;
            }

            Bitmap fontSampleBitmap;

            bool IsItemFont = this.FontType.SelectedIndex == 0;

            PatchUtil.PRIORITY_CODE priorityCode = PatchUtil.SearchPriorityCode();

            Color bgcolor = GetFontColor(IsItemFont);
            fontSampleBitmap = ImageUtil.Blank(FontPictureBox.Width, FontPictureBox.Height);

            int drawwidth = 0;
            for (int i = 0; i < this.FontSample.Text.Length; i++)
            {
                uint search_char;
                if (this.FontSample.Text[i] == '@')
                {
                    search_char = U.ConvertMojiCharToUnitFast(this.SearchChar.Text, priorityCode);
                }
                else
                {
                    search_char = U.ConvertMojiCharToUnitFast(this.FontSample.Text.Substring(i, 1), priorityCode);
                }

                uint addr = GlyphAddress(IsItemFont, search_char);
                if (addr == U.NOT_FOUND) continue;
                int advance = (int)Program.ROM.u8(addr + 2);
                Bitmap glyph;
                if (this.FontSample.Text[i] == '@' && this.Address.Value == RomAddressSpace.Base + addr
                    && this.SelectFontBitmapByte != null)
                {
                    advance = (int)this.FontWidth.Value;
                    glyph = ImageUtil.ByteToImage4ZH(bitmapWidth, bitmapHeight, SelectFontBitmapByte, 0, bgcolor);
                }
                else glyph = ReadBitmap(addr, IsItemFont);
                if (glyph == null) continue;
                using (glyph)
                {
                    fontSampleBitmap.Palette = glyph.Palette;
                    ImageUtil.BitBlt(fontSampleBitmap, drawwidth, 0, glyph.Width, glyph.Height, glyph, 0, 0);
                }
                drawwidth += advance;
            }
            Image previous = FontPictureBox.Image;
            FontPictureBox.Image = U.Zoom(fontSampleBitmap, ZoomComboBox.SelectedIndex);
            if (previous != null) previous.Dispose();
            if (FontPictureBox.Image != fontSampleBitmap) fontSampleBitmap.Dispose();
        }

        //検索して表示
        private void SearchButton_Click(object sender, EventArgs e)
        {
            PatchUtil.PRIORITY_CODE priorityCode = PatchUtil.SearchPriorityCode();
            uint search_char = U.ConvertMojiCharToUnitFast(this.SearchChar.Text, priorityCode);

            bool item = this.FontType.SelectedIndex == 0;
            uint addr = GlyphAddress(item, search_char);
            this.SelectFontBitmapByte = null;
            this.Address.Value = 0;
            if (addr != U.NOT_FOUND)
            {
                bitmapWidth = (int)Program.ROM.u8(addr);
                bitmapHeight = (int)Program.ROM.u8(addr + 1);
                if (Fits(item, bitmapWidth, bitmapHeight))
                    this.SelectFontBitmapByte = Program.ROM.getBinaryData(addr + 4, (uint)((bitmapWidth * bitmapHeight + 3) / 4));
                this.Address.Value = RomAddressSpace.Base + addr;
            }
            ImportButton.Enabled = addr != U.NOT_FOUND;
            WriteButton.Enabled = SelectFontBitmapByte != null;
            ExportButton.Enabled = WriteButton.Enabled;
            U.ForceUpdate(this.FontWidth, addr == U.NOT_FOUND ? 0 : Program.ROM.u8(addr + 2));
            DrawFonts();
        }

        private void FontWidth_ValueChanged(object sender, EventArgs e)
        {
            DrawFonts();
        }
        private void WriteButton_Click(object sender, EventArgs e)
        {
            bool item = this.FontType.SelectedIndex == 0;
            uint code = U.ConvertMojiCharToUnitFast(this.SearchChar.Text, PatchUtil.SearchPriorityCode());
            uint addr = GlyphAddress(item, code);
            if (addr == U.NOT_FOUND || this.Address.Value != RomAddressSpace.Base + addr
                || !Fits(item, bitmapWidth, bitmapHeight) || SelectFontBitmapByte == null
                || SelectFontBitmapByte.Length != (bitmapWidth * bitmapHeight + 3) / 4)
                return;
            byte[] bytes = Program.ROM.getBinaryData(addr, (uint)SelectFontBitmapByte.Length + 4);
            bytes[0] = (byte)bitmapWidth;
            bytes[1] = (byte)bitmapHeight;
            bytes[2] = (byte)this.FontWidth.Value;
            Array.Copy(SelectFontBitmapByte, 0, bytes, 4, SelectFontBitmapByte.Length);
            if (Program.ROM.CompareByte(addr,bytes)) return;
            var undo = Program.Undo.NewUndoData("FONT " + this.SearchChar.Text);
            Program.ROM.write_range(addr,bytes,undo);
            Program.Undo.Push(undo);
            InputFormRef.ShowWriteNotifyAnimation(this, addr);
        }

        private void FontForm_Load(object sender, EventArgs e)
        {
            this.SearchButton.PerformClick();
        }
        public static Bitmap DrawFont(string one, bool IsItemFont, out int out_width)
        {
            PatchUtil.PRIORITY_CODE priorityCode = PatchUtil.SearchPriorityCode();
            uint search_char = U.ConvertMojiCharToUnitFast(one, priorityCode);
            return DrawFont(search_char, IsItemFont, out out_width);
        }
        public static Bitmap DrawFont(uint search_char, bool IsItemFont, out int out_width)
        {
            uint addr = GlyphAddress(IsItemFont, search_char);
            out_width = addr == U.NOT_FOUND ? 0 : (int)Program.ROM.u8(addr + 2);
            return addr == U.NOT_FOUND ? null : ReadBitmap(addr, IsItemFont);
        }

        private void ExportButton_Click(object sender, EventArgs e)
        {
            if (this.SearchChar.Text.Length <= 0)
            {
                return;
            }
            int width;
            if (this.FontType.SelectedIndex == 0)
            {
                //アイテム
                Bitmap bitmap = FontZHForm.DrawFont(this.SearchChar.Text, true, out width);
                ImageFormRef.ExportImage(this, bitmap, InputFormRef.MakeSaveImageFilename(this, "Item_" + this.SearchChar.Text), 8);
            }
            else
            {
                //セリフ
                Bitmap bitmap = FontZHForm.DrawFont(this.SearchChar.Text, false, out width);
                ImageFormRef.ExportImage(this,bitmap, InputFormRef.MakeSaveImageFilename(this, "Serif_" + this.SearchChar.Text), 8);
            }

        }

        private void ImportButton_Click(object sender, EventArgs e)
        {
            if (this.SearchChar.Text.Length <= 0)
            {
                return;
            }

            bool IsItemFont = (this.FontType.SelectedIndex == 0);
            uint code = U.ConvertMojiCharToUnitFast(this.SearchChar.Text, PatchUtil.SearchPriorityCode());
            uint addr = GlyphAddress(IsItemFont, code);
            if (addr == U.NOT_FOUND || this.Address.Value != RomAddressSpace.Base + addr) return;
            using (Bitmap hint = ImageUtil.ByteToImage4ZH(1, 1, new byte[1], 0, GetFontColor(IsItemFont)))
            using (Bitmap image = ImageUtil.LoadAndCheckPaletteUI(this, hint, 0, 0))
            {
                if (image == null) return;
                if (!Fits(IsItemFont, image.Width, image.Height))
                {
                    R.ShowStopError("The image does not fit in this Chinese font record.");
                    return;
                }
                bitmapWidth = image.Width;
                bitmapHeight = image.Height;
                SelectFontBitmapByte = ImageUtil.Image4ToByteZH(image, bitmapWidth);
                if (FontWidth.Value == 0) U.ForceUpdate(FontWidth,(uint)bitmapWidth);
                WriteButton.Enabled = true;
                WriteButton.PerformClick();
                SearchButton.PerformClick();
            }
        }

        private void SearchChar_KeyDown(object sender, KeyEventArgs e)
        {
            if (e.KeyCode == Keys.Enter)
            {
                this.SearchButton.PerformClick();
            }
        }

        static Color GetFontColor(bool IsItemFont)
        {
            if (IsItemFont)
            {
                //アイテム
                return ItemFontColor;
            }
            else
            {
                //セリフ
                return SerifFontColor;
            }
        }
        public static uint GetFontPointer(bool IsItemFont,ROM rom)
        {
            uint literal;
            switch (rom.RomInfo.version)
            {
                case 6: literal = 0x5714; break;
                case 7: literal = 0x52f0; break;
                case 8: literal = 0x3c34; break;
                default: return U.NOT_FOUND;
            }
            if (!rom.RomInfo.is_multibyte || literal + 4 > rom.Data.Length
                || !rom.CompareByte(literal - 16, FontSelector))
                return U.NOT_FOUND;
            uint pointer = rom.u32(literal);
            if (!U.isSafetyPointer(pointer,rom)) return U.NOT_FOUND;
            uint offset = pointer - RomAddressSpace.Base;
            if ((offset & 3) != 0 || (ulong)offset + PairSize > (uint)rom.Data.Length) return U.NOT_FOUND;
            return offset + (IsItemFont ? DialogueSize : 0);
        }
        public static uint GetFontPointer(bool IsItemFont)
        {
            return GetFontPointer(IsItemFont, Program.ROM);
        }
        
        //フォントで描画した場合の幅を求める.
        public static int[] MeasureTextWidthOneLineInts(string str, bool IsItemFont)
        {
            PatchUtil.PRIORITY_CODE priorityCode = PatchUtil.SearchPriorityCode();

            int[] widths = new int[str.Length];
            for (int i = 0; i < str.Length; i++)
            {
                string one = str.Substring(i, 1);
                uint search_char = U.ConvertMojiCharToUnitFast(one, priorityCode);

                uint addr = GlyphAddress(IsItemFont, search_char);
                if (addr != U.NOT_FOUND) widths[i] = (int)Program.ROM.u8(addr + 2);
            }
            return widths;
        }

        public void JumpToItem(uint value)
        {
            if (!Program.ROM.RomInfo.is_multibyte)
            {//英語版は2バイトではないので、最初の1バイトのみ評価.
                value = value & 0xff;
            }

            byte[] str = new byte[2];
            U.write_u16(str, 0, value);

            FETextDecode decoder = new FETextDecode();
            this.SearchChar.Text = decoder.listbyte_to_string(str, str.Length);
            this.FontType.SelectedIndex = 0;
            SearchButton_Click(null, null);
        }
        public void JumpToSerif(uint value)
        {
            if (!Program.ROM.RomInfo.is_multibyte)
            {//英語版は2バイトではないので、最初の1バイトのみ評価.
                value = value & 0xff;
            }

            byte[] str = new byte[2];
            U.write_u16(str, 0, value);

            FETextDecode decoder = new FETextDecode();
            this.SearchChar.Text = decoder.listbyte_to_string(str, str.Length);
            this.FontType.SelectedIndex = 1;
            SearchButton_Click(null, null);
        }

        public static void MakeAllDataLength(List<Address> list)
        {
            Dictionary<uint, string> codeBMap = MakeCodeBMap(isKanjiOnly: false);

            //アイテム
            MakeAllDataLengthInner(true, ref list, codeBMap);
            //セリフ
            MakeAllDataLengthInner(false, ref list, codeBMap);
        }

        static Dictionary<uint, string> MakeCodeBMap(bool isKanjiOnly)
        {
            Dictionary<string, uint> encodeMap = Program.SystemTextEncoder.GetTBLEncodeDicLow();
            Dictionary<uint, string> codeBMap = new Dictionary<uint,string>();
            foreach(var p in encodeMap)
            {
                if (isKanjiOnly)
                {
                    uint bigendian = ((p.Value & 0xff) << 8) | ((p.Value >> 8) & 0xff);
                    if (bigendian <= 0x8397)
                    {
                        continue;
                    }
                }
                
                uint offset = GlyphOffset(p.Value);
                if (offset != U.NOT_FOUND) codeBMap[offset] = p.Key;
            }
            return codeBMap;
        }


        static void MakeAllDataLengthInner(bool isItemFont, ref List<Address> list, Dictionary<uint, string> codeBMap)
        {
            string name = isItemFont ? "FontItem" : "FontText";
            uint topaddress = GetFontPointer(isItemFont);

            if (topaddress == U.NOT_FOUND) return;
            uint fontSize = isItemFont ? ItemSize : DialogueSize;
            foreach (var p in codeBMap)
            {
                uint addr = topaddress + p.Key;
                if ((ulong)addr + fontSize > (uint)Program.ROM.Data.Length) continue;
                FEBuilderGBA.Address.AddAddress(list, addr
                    , fontSize
                    , U.NOT_FOUND
                    , name + p.Value
                    , FEBuilderGBA.Address.DataTypeEnum.FONTCN);
            }
        }


        private void ZoomComboBox_SelectedIndexChanged(object sender, EventArgs e)
        {
            DrawFonts();
        }

        private void FontSample_TextChanged(object sender, EventArgs e)
        {
            DrawFonts();
        }

        private void FontType_SelectedIndexChanged(object sender, EventArgs e)
        {
            if (SearchChar.Text.Length <= 0)
            {
                return;
            }
            this.SearchButton.PerformClick();
        }

        private void AutoGenbutton_Click(object sender, EventArgs e)
        {//フォントの自動生成.
            string mojiText = SearchChar.Text;
            mojiText = mojiText.Trim();
            if (mojiText.Length <= 0)
            {
                return;
            }

            bool isItemFont = this.FontType.SelectedIndex == 0;
            bool isSquareFont = true;
            int font_width;
            Bitmap autogen = ImageUtil.AutoGenerateFont(mojiText, UseFontNameTextEdit.Font, isItemFont, isSquareFont, out font_width);
            if (autogen == null)
            {
                R.ShowStopError("フォントの自動生成に失敗しました。対応する日本語フォントがありません。");
                return;
            }

            DialogResult dr = R.ShowQ("フォントを自動生成しました。\r\nROMに書き込みますか？\r\n\r\n「はい」ならば、ROMに書き込みます。\r\n「いいえ」ならば、画像ファイルとして保存します。\r\n");
            if (dr == System.Windows.Forms.DialogResult.Yes)
            {
                //画像
                if (!Fits(isItemFont, font_width, autogen.Height)) return;
                bitmapWidth = font_width;
                bitmapHeight = autogen.Height;
                this.SelectFontBitmapByte = ImageUtil.Image4ToByteZH(autogen, bitmapWidth);
                U.ForceUpdate(this.FontWidth, font_width);

                //画像等データの書き込み
                WriteButton.PerformClick();
                //即検索
                SearchButton.PerformClick();
            }
            else if (dr == System.Windows.Forms.DialogResult.No)
            {
                if (this.FontType.SelectedIndex == 0)
                {
                    //アイテム
                    ImageFormRef.ExportImage(this, autogen, InputFormRef.MakeSaveImageFilename(this, "Item_" + mojiText), font_width);
                }
                else
                {
                    //セリフ
                    ImageFormRef.ExportImage(this, autogen, InputFormRef.MakeSaveImageFilename(this, "Serif_" + mojiText), font_width);
                }
            }
        }

        private void UseFontNameButton_Click(object sender, EventArgs e)
        {
            FontDialog fd = new FontDialog();
            fd.ShowColor = false;
            fd.ShowEffects = false;
            fd.Font = UseFontNameTextEdit.Font;
            DialogResult dr = fd.ShowDialog();
            if (dr != System.Windows.Forms.DialogResult.OK)
            {
                return;
            }
            UseFontNameTextEdit.Font = fd.Font;
            UseFontNameTextEdit.Text = fd.Font.FontFamily.ToString();
        }

        private void ExportALLButton_Click(object sender, EventArgs e)
        {
            if (InputFormRef.IsPleaseWaitDialog(this))
            {//2重割り込み禁止
                return;
            }

            bool isUserFontOnly = false;

            string title = R._("保存するファイル名を選択してください");
            string filter = R._("TXT|*.fontall.txt|All files|*");

            SaveFileDialog save = new SaveFileDialog();
            save.Title = title;
            save.Filter = filter;
            save.AddExtension = true;
            Program.LastSelectedFilename.Load(this, "", save, "font");

            DialogResult dr = save.ShowDialog();
            if (dr != DialogResult.OK)
            {
                return;
            }
            if (save.FileNames.Length <= 0 || !U.CanWriteFileRetry(save.FileNames[0]))
            {
                return;
            }
            string filename = save.FileNames[0];
            //少し時間がかかるので、しばらくお待ちください表示.
            using (InputFormRef.AutoPleaseWait pleaseWait = new InputFormRef.AutoPleaseWait(this))
            {
                string basedir = Path.GetDirectoryName(filename);
                Dictionary<uint, string> codeBMap = MakeCodeBMap(isKanjiOnly: true);

                StringBuilder sb = new StringBuilder();
                sb.AppendLine("//char\ttype\tWidth\tFilename");
                sb.Append(ExportALL(pleaseWait, basedir, true , isUserFontOnly, codeBMap));
                sb.Append(ExportALL(pleaseWait, basedir, false, isUserFontOnly, codeBMap));

                File.WriteAllText(filename, sb.ToString());
            }
            Program.LastSelectedFilename.Save(this, "", save);

        }
        StringBuilder ExportALL(InputFormRef.AutoPleaseWait pleaseWait, string basedir, bool isItemFont, bool isUserFontOnly, Dictionary<uint, string> codeBMap)
        {
            List<Address> list = new List<Address>();
            MakeAllDataLengthInner(isItemFont, ref list, codeBMap);
            PatchUtil.PRIORITY_CODE priorityCode = PatchUtil.SearchPriorityCode();
            StringBuilder sb = new StringBuilder();

            foreach (Address a in list)
            {
                if (a.DataType != FEBuilderGBA.Address.DataTypeEnum.FONTCN)
                {
                    continue;
                }

                if (isUserFontOnly
                    && a.Addr <= Program.ROM.RomInfo.font_default_end)
                {//規定のフォント
                    continue;
                }

                int width = (int)Program.ROM.u8(a.Addr + 2);
                string ch = GetFontCharFromExportName(a.Info);
                if (ch == "" || width == 0) continue;
                uint hex = U.ConvertMojiCharToUnitFast(ch, priorityCode);
                string type = isItemFont ? "item" : "text";
                Bitmap bitmap;
                using (Bitmap glyph = ReadBitmap(a.Addr, isItemFont))
                {
                    if (glyph == null) continue;
                    bitmap = ConvertVanillaFontSizeBitmap(glyph, isItemFont ? 2 : 1);
                }

                ImageUtil.BlackOutUnnecessaryColors(bitmap, 1);
                string name = U.escape_filename(a.Info) + "_" + U.ToHexString(hex);
                string font_filename = Path.Combine(basedir, name + ".png");
                /*try
                {
                    U.BitmapSave(bitmap, font_filename);
                }
                catch (Exception)*/
                {//このOSではこの文字のファイル名は使えないので削ります
                    string trimName = U.substr(a.Info, 0, a.Info.Length - 1);
                    name = trimName + "_" + BitConverter.ToString(Encoding.UTF8.GetBytes(ch)).Replace("-", "");
                    font_filename = Path.Combine(basedir, name + ".png");
                    U.BitmapSave(bitmap, font_filename);
                }

                bitmap.Dispose();

                sb.Append(ch);
                sb.Append("\t");
                sb.Append(type);
                sb.Append("\t");
                sb.Append(width);
                sb.Append("\t");
                sb.AppendLine(Path.GetFileName(font_filename));
            }

            return sb;
        }
        static string GetFontCharFromExportName(string name)
        {
            string a = name.Substring(8);
            return a;
        }

        static Bitmap ConvertVanillaFontSizeBitmap(Bitmap zhFont, int shiftHeight)
        {
            Bitmap bitmap = ImageUtil.Blank(16, 16, zhFont);
            ImageUtil.BitBlt(bitmap, 0, shiftHeight, 16, 16, zhFont, 0, 0);

            return bitmap;
        }

    }
}
