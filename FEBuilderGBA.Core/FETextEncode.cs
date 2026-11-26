using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Text;

namespace FEBuilderGBA
{
    public class FETextEncode
    {
        public class CharCounter
        {
            public uint mojiBin;
            public int count;
            public int length;
        }

        public int DataSize { get; private set; }
        public struct huffman_value_st{
            public uint bit;
            public byte bitcount;
            public huffman_value_st(uint bit, byte bitcount)
            {
                this.bit = bit;
                this.bitcount = bitcount;
            }
        };
        Dictionary<uint,huffman_value_st> huffman_map;
        public FETextEncode()
        {
            MakeRepalceSPCode();
            huffman_map = BuildHuffmanMap(U.NOT_FOUND, 0);
        }

        internal static Dictionary<uint,huffman_value_st> BuildHuffmanMap(uint editedAddress, uint editedValue)
        {
            ROM rom = CoreState.ROM;
            var codes = new Dictionary<uint,huffman_value_st>();
            if (rom.RomInfo.version == 0)
            {
                codes[0] = new huffman_value_st();
                return codes;
            }

            uint treeBase = rom.p32(rom.RomInfo.mask_pointer);
            uint root = rom.p32p(rom.RomInfo.mask_point_base_pointer);
            if (!U.isSafetyOffset(treeBase, rom))
            {
                throw InvalidTree(treeBase);
            }
            Func<uint,uint> readNode = delegate(uint addr)
            {
                if (!U.isSafetyOffset(addr, rom) || !RomAddressSpace.Contains((uint)rom.Data.Length, addr, 4))
                {
                    throw InvalidTree(addr);
                }
                return addr == editedAddress ? editedValue : rom.u32(addr);
            };
            var active = new HashSet<uint>();
            var finished = new HashSet<uint>();
            AddHuffmanCodes(treeBase, root, readNode(root), 0, 0, readNode, codes, active, finished);

            huffman_value_st terminator;
            if (!codes.TryGetValue(0, out terminator))
            {
                throw InvalidTree(root);
            }
            terminator.bitcount = Math.Max(terminator.bitcount, (byte)(rom.RomInfo.is_multibyte ? 8 : 7));
            codes[0] = terminator;
            return codes;
        }

        static FETextDecode.FETextException InvalidTree(uint addr)
        {
            return new FETextDecode.FETextException(R._("text decoder table broken 0x{0}.this is broken rom.", U.ToHexString(addr)));
        }

        static void AddHuffmanCodes(uint treeBase, uint addr, uint node, uint bits, byte depth,
            Func<uint,uint> readNode, Dictionary<uint,huffman_value_st> codes, HashSet<uint> active, HashSet<uint> finished)
        {
            if (finished.Contains(addr)) return;
            if (depth >= 32 || !active.Add(addr)) throw InvalidTree(addr);
            // The original left-to-right walk kept the last path to a repeated
            // character. Visiting the right branch first preserves that choice
            // and lets a shared subtree be processed only once.
            for (int branch = 1; branch >= 0; branch--)
            {
                uint child = treeBase + ((node >> (16 * branch)) & 0xffff) * 4;
                uint value = readNode(child);
                uint path = bits | ((uint)branch << depth);
                byte length = (byte)(depth + 1);
                if ((value & 0x80000000) == 0)
                {
                    AddHuffmanCodes(treeBase, child, value, path, length, readNode, codes, active, finished);
                    continue;
                }
                uint code = value & 0xffff;
                if (!codes.ContainsKey(code)) codes.Add(code, new huffman_value_st(path, length));
            }
            active.Remove(addr);
            finished.Add(addr);
        }

		public String Encode(String str,out byte[] outByte) 
		{
            str = ConvertSPMoji(str);
            if (str == "")
            {
                outByte = new byte[0];
                return "";
            }


            uint bitcount = 0;

            byte[] sjisstr = CoreState.SystemTextEncoder.Encode(str); 
            int length = sjisstr.Length;

            List<byte> dest = new List<byte>(length*3);
            dest.Add(0);
            int writePoint = 0;
            
            for(int i = 0; i <= length ; )
			{
                huffman_value_st huffman_value;
                if (i == length)
                {
                    //終端コード
                    //FE6J   0x23 8ビット?
                    //FE7J   0x51 8ビット?
                    //FE8J   0x65 8ビット?
                    //FE7U   0x49 7ビット
                    //FE8U   0x5E 7ビット
                    huffman_value = this.huffman_map[0];
                    i = length + 1;
                }
                else
                {
                    uint code;
                    int nexti = string_to_code_next(sjisstr, i, out code);

                    if (!huffman_map.TryGetValue(code, out huffman_value))
                    {//辞書にない
                        outByte = null;
                        return show_sjis(sjisstr, i, nexti);
                    }
                    i = nexti;
                }

				uint shiftbit = (bitcount%8);
                dest[writePoint] |= (byte)(((huffman_value.bit & 0xFF) << (byte)shiftbit) & 0xFF);

                uint remainbit = 8 - shiftbit;
				if (remainbit < huffman_value.bitcount)
				{
					for( ; remainbit < huffman_value.bitcount ; remainbit += 8)
					{
						writePoint++;
                        dest.Add(0);
                        dest[writePoint] |= (byte)((huffman_value.bit >> (byte)remainbit) & 0xFF);
					}
				}

                bitcount += huffman_value.bitcount;

                if ( (bitcount % 8) == 0)
                {
                    writePoint++;
                    dest.Add(0);
                }
            }

			uint ret_array_size = (uint)(bitcount/8 + (bitcount%8 != 0 ? 1 : 0));
			outByte = new byte[ret_array_size];
			Array.Copy(dest.ToArray(),0,outByte,0,ret_array_size);
 
            return "";
		}

		String show_sjis(byte[] sjisstr,int nowi,int nexti)
		{
            return CoreState.SystemTextEncoder.Decode(sjisstr, nowi, nexti - nowi);
		}
        int string_to_code_next(byte[] sjisstr,int nowi,out uint out_code)
		{
			if (sjisstr[nowi] == '@')
			{
                uint code = at_code_to_binary(sjisstr, nowi, out nowi);

                out_code = code;
                return nowi;
			}
            if (sjisstr[nowi] < 0x20)
            {//SPACE以下の制御コード
                out_code = (uint)sjisstr[nowi];
                return nowi + 1;
            }
			if ( sjisstr[nowi] <= 0x7e)
			{
                if (sjisstr.Length <= nowi + 1)
                {//NOP
                }
                else if (sjisstr[nowi + 1] <= 0x7e)
                {//連続して 0x7e以下の場合、連結できる可能性を検討.
                    out_code = ((uint)sjisstr[nowi]) | (((uint)sjisstr[nowi + 1]) << 8);

                    if (huffman_map.ContainsKey(out_code))
                    {//念のため辞書確認.
                        return nowi + 2;
                    }
                }

                out_code = (uint) sjisstr[nowi];
                return nowi + 1;
			}
            if (sjisstr.Length <= nowi + 1)
            {
                out_code = ((uint)sjisstr[nowi]);
                return nowi + 1;
            }
            out_code = ((uint)sjisstr[nowi]) | (((uint)sjisstr[nowi + 1]) << 8);
			return nowi + 2;
		}

        public static uint at_code_to_binary(byte[] sjisstr,int i,out int out_newI)
        {
            uint code = 0;

            int n = 1;
            for (; n < 5; n++)
            {
                if (sjisstr.Length <= i + n)
                {
                    break;
                }
                else if ((sjisstr[i + n] >= '0' && sjisstr[i + n] <= '9'))
                {
                    code = code * 16 + (uint)(sjisstr[i + n] - '0');
                }
                else if ((sjisstr[i + n] >= 'a' && sjisstr[i + n] <= 'f'))
                {
                    code = code * 16 + (uint)(sjisstr[i + n] - 'a' + 10);
                }
                else if ((sjisstr[i + n] >= 'A' && sjisstr[i + n] <= 'F'))
                {
                    code = code * 16 + (uint)(sjisstr[i + n] - 'A' + 10);
                }
                else
                {
                    break;
                }
            }
            out_newI = i + n;
            return code;
        }

        byte[] convert_unHuffman_code_to_binary(byte[] sjisstr)
        {
            PatchDetection.PRIORITY_CODE priorityCode = PatchDetection.SearchPriorityCode();
            PatchDetection.TextEngineRework_enum textEngineRework = PatchDetection.SearchTextEngineReworkPatch();

            List<byte> ret = new List<byte>();
            for (int i = 0; i < sjisstr.Length; )
            {
                if (sjisstr[i] == '@')
                {
                    uint code1 = at_code_to_binary(sjisstr, i , out i);

                    //unHuffman patchでは可変長デコードらしい.
                    //@0009 -> 0x09
                    //@0080@000d -> 0x80 0x0d
                    //@0010@0102 -> 0x10 0x02 0x01 または、0x10 0x02 0x01 0xFF(昔のルーチン?)
                    //
                    //0x10だけ別処理が必要.
                    //0x10の後、+2バイト後に 終端0xFFがあることがある.

                    if (code1 == 0x80)
                    {
                        uint code2 = 0x1C;
                        if (i < sjisstr.Length && sjisstr[i] == '@')
                        {
                            code2 = at_code_to_binary(sjisstr, i, out i);
                        }
                        else
                        {
                            //一番無害な、 0x1C 目を開ける で補正しよう
                            Log.Error("@0080の後に、@命令が続いていません。@001Cで補正します。");
                        }
                        ret.Add((byte)(code1));     //@0080
                        ret.Add((byte)(code2));    //@0000

                        if (textEngineRework == PatchDetection.TextEngineRework_enum.TeqTextEngineRework)
                        {
                            i += TeqTextEngineRework(ret, code2, sjisstr, i);
                        }
                    }
                    else if (code1 == 0x10)
                    {
                        uint code2 = 0x0101;
                        if (i < sjisstr.Length && sjisstr[i] == '@')
                        {
                            code2 = at_code_to_binary(sjisstr, i, out i);
                            if (code2 < 0x100)
                            {//@0010 の次のコードが 0x0003 みたいに 0x100以下
                                R.Debug("@0010の次のコードが 0x100以下です。危険なので、+0x100補正します。 code2:{0}", code2);
                                code2 += 0x100;
                            }
                        }
                        else
                        {
                            //一番 無害な 0x0101で補正.
                            R.Debug("@0010の後に、@命令が続いていません。@0010@0101@0001で補正します。");
                        }


                        uint code3 = 0x0;
                        if (i < sjisstr.Length && sjisstr[i] == '@')
                        {
                            code3 = at_code_to_binary(sjisstr, i, out i);
                        }
                        else
                        {//@0010@0101???
                            R.Debug("@0010命令が途中で終わってしまいました。");
                        }

                        ret.Add((byte)(code1));     //@0010

                        ret.Add((byte)(code2 & 0xFF));    //@0000       //@0102 みたいなのは、リトルエンディアン化する必要がある
                        ret.Add((byte)((code2 >> 8) & 0xFF));    //@0000

                        if (code3 > 0)
                        {
                            ret.Add((byte)(code3));     //@0010終端に謎のコード 大昔は 0xFFでも入れていたのかなあ・・・?
                        }
                    }
                    else
                    {//@0080 と @0010 以外は1バイトで格納
                        ret.Add((byte)(code1 & 0xFF));
                    }
                    continue;
                }

                if (i + 1 >= sjisstr.Length)
                {//もう余白がないので1バイト文字列
                    ret.Add(sjisstr[i]);   i++;
                }
                else
                {
                    byte code1 = sjisstr[i];
                    byte code2 = sjisstr[i + 1];
                    if (priorityCode == PatchDetection.PRIORITY_CODE.UTF8 
                        && code1 >= 0xC0 && code1 >= 0x80)
                    {
                        i += U.AppendUTF8(ret, sjisstr, i);
                    }
                    else if (priorityCode == PatchDetection.PRIORITY_CODE.SJIS
                        && U.isSJIS1stCode(code1) && U.isSJIS2ndCode(code2))
                    {
                        ret.Add(sjisstr[i]); i++;
                        ret.Add(sjisstr[i]); i++;
                    }
                    else
                    {//1バイト
                        ret.Add(sjisstr[i]); i++;
                    }
                }

            }
            //0終端
            ret.Add(0);
            ret.Add(0); //終端が2つないとダメ?らしい.

            return ret.ToArray();
        }

        int TeqTextEngineRework(List<byte> ret,uint code2,byte[] sjisstr,int i)
        {
            if (i >= sjisstr.Length || sjisstr[i] != '@')
            {
                return 0;
            }
            int orignalI = i;
            uint code3 = at_code_to_binary(sjisstr, i, out i);
            if (code3 >= 0x20)
            {
                return 0;
            }

            if (code2 == 0x26 || (code2 >= 0x28 && code2 <= 0x2C) || (code2 >= 0x30 && code2 <= 0x38))
            {
                ret.Add((byte)(code3));
                return i - orignalI;
            }
            else if (code2 == 0x27 || code2 == 0x2E)
            {
                if (i >= sjisstr.Length || sjisstr[i] != '@')
                {
                    return 0;
                }
                uint code4 = at_code_to_binary(sjisstr, i, out i);
                ret.Add((byte)(code3));
                ret.Add((byte)(code4));
                return i - orignalI;
            }
            else if (code2 == 0x2D)
            {
                if (i >= sjisstr.Length || sjisstr[i] != '@')
                {
                    return 0;
                }
                uint code4 = at_code_to_binary(sjisstr, i, out i);

                if (i >= sjisstr.Length || sjisstr[i] != '@')
                {
                    return 0;
                }
                uint code5 = at_code_to_binary(sjisstr, i, out i);

                if (i >= sjisstr.Length || sjisstr[i] != '@')
                {
                    return 0;
                }
                uint code6 = at_code_to_binary(sjisstr, i, out i);

                ret.Add((byte)(code3));
                ret.Add((byte)(code4));
                ret.Add((byte)(code5));
                ret.Add((byte)(code6));
                return i - orignalI;
            }
            else if (code2 == 0x2F)
            {
                if (i >= sjisstr.Length || sjisstr[i] != '@')
                {
                    return 0;
                }
                uint code4 = at_code_to_binary(sjisstr, i, out i);

                if (i >= sjisstr.Length || sjisstr[i] != '@')
                {
                    return 0;
                }
                uint code5 = at_code_to_binary(sjisstr, i, out i);

                if (i >= sjisstr.Length || sjisstr[i] != '@')
                {
                    return 0;
                }
                uint code6 = at_code_to_binary(sjisstr, i, out i);

                if (i >= sjisstr.Length || sjisstr[i] != '@')
                {
                    return 0;
                }
                uint code7 = at_code_to_binary(sjisstr, i, out i);

                if (i >= sjisstr.Length || sjisstr[i] != '@')
                {
                    return 0;
                }
                uint code8 = at_code_to_binary(sjisstr, i, out i);

                ret.Add((byte)(code3));
                ret.Add((byte)(code4));
                ret.Add((byte)(code5));
                ret.Add((byte)(code6));
                ret.Add((byte)(code7));
                ret.Add((byte)(code8));
                return i - orignalI;
            }
            return 0;
        }


        //iw-ramにデータをおいている人がいるらしい.
        public static bool IsUnHuffmanPatch_IW_RAMPointer(uint pointer)
        {
            return (pointer >= 0x83000000 && pointer <= 0x83007FFF);
        }
        //ew-ramにデータをおいている人がいるらしい.
        public static bool IsUnHuffmanPatch_EW_RAMPointer(uint pointer)
        {
            return (pointer >= 0x82000000 && pointer <= 0x8203FFFF);
        }

        public static bool IsUnHuffmanPatchPointer(uint pointer)
        {
            return (pointer & 0x80000000) != 0 && U.isPointer(pointer & 0x7fffffff);
        }
        public static uint ConvertUnHuffmanPatchToPointer(uint pointer)
        {
            if (!IsUnHuffmanPatchPointer(pointer))
            {
                return pointer;
            }
            return pointer - 0x80000000;
        }
        public static uint ConvertPointerToUnHuffmanPatchPointer(uint pointer)
        {
            if (!U.isPointer(pointer))
            {
                return pointer;
            }
            return pointer + 0x80000000;
        }


        //unhuffman path対応.
        public void UnHuffmanEncode(string str, out byte[] outByte)
        {
            //前処理 改行を@0001にするなど.
            str = ConvertSPMoji(str);
            if (str == "")
            {
                outByte = new byte[0];
                return;
            }

            byte[] sjisstr = CoreState.SystemTextEncoder.Encode(str);
            outByte = convert_unHuffman_code_to_binary(sjisstr);
        }

        public void StringCount(string str, Dictionary<uint, CharCounter> charCounterMap)
        {
            str = ConvertSPMoji(str);
            if (str == "")
            {
                return;
            }

            byte[] sjisstr = CoreState.SystemTextEncoder.Encode(str); 
            int length = sjisstr.Length;

            for (int i = 0; i <= length; )
            {
                if (i == length)
                {
                    break;
                }
                uint code;
                int nexti = string_to_code_next(sjisstr, i, out code);
                i = nexti;

                CharCounter p;
                if (! charCounterMap.TryGetValue(code, out p))
                {
                    p = new CharCounter();
                    charCounterMap[code] = p;
                    p.mojiBin = code;
                }
                p.count++;
                p.length += length / 32;
            }
        }

        public void StringCountEN(string str, Dictionary<uint, CharCounter> charCounterMap)
        {
            str = ConvertSPMoji(str);
            if (str == "")
            {
                return;
            }

            byte[] sjisstr = CoreState.SystemTextEncoder.Encode(str);
            int length = sjisstr.Length;

            for (int i = 0; i <= length; )
            {
                if (i == length)
                {
                    break;
                }
                uint code;
                int nexti = string_to_code_next(sjisstr, i, out code);
                i = nexti;

                if (i != length)
                {
                    if (code >= 0x30 && code < 0x100 && code != 80)
                    {
                        //１つ先読み
                        uint code2;
                        int nexti2 = string_to_code_next(sjisstr, i, out code2);
                        if (code2 >= 0x30 && code2 < 0x100 && code2 != 80)
                        {
//                            code = (code << 8) | code2;
                            code = (code2 << 8) | code;
                        }
                    }
                }

                CharCounter p;
                if (!charCounterMap.TryGetValue(code, out p))
                {
                    p = new CharCounter();
                    charCounterMap[code] = p;
                    p.mojiBin = code;
                }
                p.count++;
                p.length += length / 32;
            }
        }


        public static string ConvertSPMoji(string str)
        {
            return U.table_replace(str, g_RepalceSPCode);
        }

        public static string RevConvertSPMoji(string str)
        {
            return U.table_replace_rev(str, g_RepalceSPCode);
        }

        //特殊文字の置換テーブル
        static List<string> g_RepalceSPCode = new List<string>();
        static void MakeRepalceSPCode()
        {
            g_RepalceSPCode = new List<string>();
            g_RepalceSPCode.Add("\r\n"); g_RepalceSPCode.Add("@0001");
            if (CoreState.ROM.RomInfo.is_multibyte)
            {
                if (CoreState.ROM.RomInfo.version == 8)
                {
                    g_RepalceSPCode.Add("(ｻﾝﾀﾞｰｽﾄｰﾑ)"); g_RepalceSPCode.Add("нопр");///No Translate
                    g_RepalceSPCode.Add("(ﾌｫﾚｽﾄﾅｲﾄ)"); g_RepalceSPCode.Add("⊂⊃┌┐");///No Translate
                    g_RepalceSPCode.Add("(ﾄﾞﾗｺﾞﾝﾏｽﾀｰ)"); g_RepalceSPCode.Add("абвг");///No Translate
                    g_RepalceSPCode.Add("(ﾜｲﾊﾞｰﾝﾅｲﾄ)"); g_RepalceSPCode.Add("шщъы");///No Translate
                    g_RepalceSPCode.Add("(ﾌｧﾙｺﾝﾅｲﾄ)"); g_RepalceSPCode.Add("жзий");///No Translate
                    g_RepalceSPCode.Add("(ﾓｰｻﾄﾞｩｰｸﾞ)"); g_RepalceSPCode.Add("∞┴∠∧");///No Translate
                    g_RepalceSPCode.Add("(ﾃﾞｽｶﾞｰｺﾞｲﾙ)"); g_RepalceSPCode.Add("∇∈∋├");///No Translate
                    g_RepalceSPCode.Add("(ﾄﾞﾗｺﾞﾝｿﾞﾝﾋﾞ)"); g_RepalceSPCode.Add("≠≡≦≧");///No Translate
                    g_RepalceSPCode.Add("(ｺﾞｰｺﾞﾝの卵)"); g_RepalceSPCode.Add("∪∫∬∴");///No Translate
                }
                else if (CoreState.ROM.RomInfo.version == 7)
                {
                    g_RepalceSPCode.Add("(ｻﾝﾀﾞｰｽﾄｰﾑ)"); g_RepalceSPCode.Add("⑮⑯⑰⑱⑲⑳α");///No Translate
                    g_RepalceSPCode.Add("(ﾌｧﾙｺﾝﾅｲﾄ)"); g_RepalceSPCode.Add("⑧⑨⑩⑪⑫⑬⑭");///No Translate
                    g_RepalceSPCode.Add("(ﾄﾞﾗｺﾞﾝﾏｽﾀｰ)"); g_RepalceSPCode.Add("①②③④⑤⑥⑦");///No Translate
                }
                else if (CoreState.ROM.RomInfo.version == 6)
                {
                    g_RepalceSPCode.Add("(ｻﾝﾀﾞｰｽﾄｰﾑ)"); g_RepalceSPCode.Add("①②③④⑤⑥⑦");///No Translate
                    g_RepalceSPCode.Add("(ﾌｧﾙｺﾝﾅｲﾄ)"); g_RepalceSPCode.Add("ⅠⅡⅢⅣⅤⅥⅦ");///No Translate
                    g_RepalceSPCode.Add("(ﾄﾞﾗｺﾞﾝﾏｽﾀｰ)"); g_RepalceSPCode.Add("⑪⑫⑬⑭⑮⑯⑰");///No Translate
                }
            }
            else
            {
                PatchDetection.PRIORITY_CODE priorityCode = PatchDetection.SearchPriorityCode();
                if (priorityCode != PatchDetection.PRIORITY_CODE.UTF8)
                {
//                    g_RepalceSPCode.Add("\u0090"); g_RepalceSPCode.Add("@0090");///No Translate
//                    g_RepalceSPCode.Add("\u0091"); g_RepalceSPCode.Add("@0091");///No Translate
//                    g_RepalceSPCode.Add("\u0092"); g_RepalceSPCode.Add("@0092");///No Translate
//                    g_RepalceSPCode.Add("\u0093"); g_RepalceSPCode.Add("@0093");///No Translate
                    g_RepalceSPCode.Add("¡"); g_RepalceSPCode.Add("@00A1");///No Translate
                    g_RepalceSPCode.Add("ª"); g_RepalceSPCode.Add("@00AA");///No Translate
                    g_RepalceSPCode.Add("«"); g_RepalceSPCode.Add("@00AB");///No Translate
                    g_RepalceSPCode.Add("»"); g_RepalceSPCode.Add("@00BB");///No Translate
                    g_RepalceSPCode.Add("¿"); g_RepalceSPCode.Add("@00BF");///No Translate
                    g_RepalceSPCode.Add("À"); g_RepalceSPCode.Add("@00C0");///No Translate
                    g_RepalceSPCode.Add("Á"); g_RepalceSPCode.Add("@00C1");///No Translate
                    g_RepalceSPCode.Add("Â"); g_RepalceSPCode.Add("@00C2");///No Translate
                    g_RepalceSPCode.Add("Ä"); g_RepalceSPCode.Add("@00C4");///No Translate
                    g_RepalceSPCode.Add("Ç"); g_RepalceSPCode.Add("@00C7");///No Translate
                    g_RepalceSPCode.Add("È"); g_RepalceSPCode.Add("@00C8");///No Translate
                    g_RepalceSPCode.Add("É"); g_RepalceSPCode.Add("@00C9");///No Translate
                    g_RepalceSPCode.Add("Ê"); g_RepalceSPCode.Add("@00CA");///No Translate
                    g_RepalceSPCode.Add("Ë"); g_RepalceSPCode.Add("@00CB");///No Translate
                    g_RepalceSPCode.Add("Ì"); g_RepalceSPCode.Add("@00CC");///No Translate
                    g_RepalceSPCode.Add("Í"); g_RepalceSPCode.Add("@00CD");///No Translate
                    g_RepalceSPCode.Add("Î"); g_RepalceSPCode.Add("@00CE");///No Translate
                    g_RepalceSPCode.Add("Ï"); g_RepalceSPCode.Add("@00CF");///No Translate
                    g_RepalceSPCode.Add("Ñ"); g_RepalceSPCode.Add("@00D1");///No Translate
                    g_RepalceSPCode.Add("Ò"); g_RepalceSPCode.Add("@00D2");///No Translate
                    g_RepalceSPCode.Add("Ó"); g_RepalceSPCode.Add("@00D3");///No Translate
                    g_RepalceSPCode.Add("Ô"); g_RepalceSPCode.Add("@00D4");///No Translate
                    g_RepalceSPCode.Add("Ö"); g_RepalceSPCode.Add("@00D6");///No Translate
                    g_RepalceSPCode.Add("Ù"); g_RepalceSPCode.Add("@00D9");///No Translate
                    g_RepalceSPCode.Add("Ú"); g_RepalceSPCode.Add("@00DA");///No Translate
                    g_RepalceSPCode.Add("Û"); g_RepalceSPCode.Add("@00DB");///No Translate
                    g_RepalceSPCode.Add("Ü"); g_RepalceSPCode.Add("@00DC");///No Translate
                    g_RepalceSPCode.Add("ß"); g_RepalceSPCode.Add("@00DF");///No Translate
                    g_RepalceSPCode.Add("à"); g_RepalceSPCode.Add("@00E0");///No Translate
                    g_RepalceSPCode.Add("á"); g_RepalceSPCode.Add("@00E1");///No Translate
                    g_RepalceSPCode.Add("â"); g_RepalceSPCode.Add("@00E2");///No Translate
                    g_RepalceSPCode.Add("ä"); g_RepalceSPCode.Add("@00E4");///No Translate
                    g_RepalceSPCode.Add("ç"); g_RepalceSPCode.Add("@00E7");///No Translate
                    g_RepalceSPCode.Add("è"); g_RepalceSPCode.Add("@00E8");///No Translate
                    g_RepalceSPCode.Add("é"); g_RepalceSPCode.Add("@00E9");///No Translate
                    g_RepalceSPCode.Add("ê"); g_RepalceSPCode.Add("@00EA");///No Translate
                    g_RepalceSPCode.Add("ë"); g_RepalceSPCode.Add("@00EB");///No Translate
                    g_RepalceSPCode.Add("ì"); g_RepalceSPCode.Add("@00EC");///No Translate
                    g_RepalceSPCode.Add("í"); g_RepalceSPCode.Add("@00ED");///No Translate
                    g_RepalceSPCode.Add("î"); g_RepalceSPCode.Add("@00EE");///No Translate
                    g_RepalceSPCode.Add("ï"); g_RepalceSPCode.Add("@00EF");///No Translate
                    g_RepalceSPCode.Add("ñ"); g_RepalceSPCode.Add("@00F1");///No Translate
                    g_RepalceSPCode.Add("ò"); g_RepalceSPCode.Add("@00F2");///No Translate
                    g_RepalceSPCode.Add("ó"); g_RepalceSPCode.Add("@00F3");///No Translate
                    g_RepalceSPCode.Add("ô"); g_RepalceSPCode.Add("@00F4");///No Translate
                    g_RepalceSPCode.Add("ö"); g_RepalceSPCode.Add("@00F6");///No Translate
                    g_RepalceSPCode.Add("ù"); g_RepalceSPCode.Add("@00F9");///No Translate
                    g_RepalceSPCode.Add("ú"); g_RepalceSPCode.Add("@00FA");///No Translate
                    g_RepalceSPCode.Add("û"); g_RepalceSPCode.Add("@00FB");///No Translate
                    g_RepalceSPCode.Add("ü"); g_RepalceSPCode.Add("@00FC");///No Translate
                }
            }
        }

    }
}
