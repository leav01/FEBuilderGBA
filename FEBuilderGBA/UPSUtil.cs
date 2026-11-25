using System;
using System.Collections.Generic;
using System.IO;
using System.Diagnostics;
using System.Text;
using System.Windows.Forms;
using System.Runtime.CompilerServices;

namespace FEBuilderGBA
{
    class UPSUtil
    {
        public static uint GetUPSSrcCRC32(string upsfilename)
        {
            byte[] patch = File.ReadAllBytes(upsfilename);
            if (patch.Length < 18)
            {
                return U.NOT_FOUND;
            }
            uint src_crc32 = U.u32(patch, (uint)(patch.Length - 12));
            return src_crc32;
        }

        public static bool ApplyUPS(ROM retrom, string upsfilename)
        {
            byte[] patch = File.ReadAllBytes(upsfilename);
            if (patch.Length < 18)
            {
                R.ShowStopError("UPSファイルが壊れています。最低サイズ以下です。");
                return false;
            }

            if (patch[0] != 'U'
              || patch[1] != 'P'
              || patch[2] != 'S'
              || patch[3] != '1')
            {
                R.ShowStopError("UPSファイルが壊れています。ヘッダUPS1がありません。");
                return false;
            }

            U.CRC32 crc32 = new U.CRC32();
            uint cursor = 4;
            uint end = (uint)patch.Length - 12;
            uint sourceSize, targetSize;
            if (!ReadValue(patch, ref cursor, end, out sourceSize)
                || !ReadValue(patch, ref cursor, end, out targetSize)
                || sourceSize != retrom.Data.Length || targetSize < 0x100 || targetSize > RomAddressSpace.LinearSize)
            {
                R.ShowStopError("Invalid UPS source or target size.");
                return false;
            }
            bool linear = retrom.IsLinear64 || targetSize > RomAddressSpace.StandardSize;
            {
                uint patch_calc_crc32 = crc32.Calc(U.subrange(patch, 0, (uint)(patch.Length - 4)));
                uint patch_crc32 = U.u32(patch, (uint)(patch.Length - 4));
                if (patch_calc_crc32 != patch_crc32)
                {
                    if (linear) { R.ShowStopError("UPS patch checksum mismatch."); return false; }
                    DialogResult dr = R.ShowNoYes("UPSファイルが壊れています。CRCが一致しません。\r\n\r\nnupsで作成したupsはCRCが壊れていることがあります。\r\nファイルのCRCが破損していますが、処理を続行しますか？\r\n");
                    if (dr != DialogResult.Yes)
                    {
                        return false;
                    }
                }
            }
            {
                uint src_calc_crc32 = crc32.Calc(retrom.Data);
                uint src_crc32 = U.u32(patch, (uint)(patch.Length - 12));
                if (src_calc_crc32 != src_crc32)
                {
                    R.ShowStopError("現在開いているROMには適応できません。CRCが一致しません。\r\nこのUPSを開くには{0}が必要です。\r\nあなたが指定したのは{1}です。", markUpSrcROMByCRC32(src_crc32), markUpSrcROMByCRC32(src_calc_crc32));
                    return false;
                }
            }

            byte[] bin = new byte[targetSize];
            Array.Copy(retrom.Data, bin, Math.Min(sourceSize, targetSize));
            if (!ApplyChanges(patch, cursor, end, Math.Max(sourceSize, targetSize), bin))
            {
                R.ShowStopError("Invalid UPS change range.");
                return false;
            }

            uint dest_calc_crc32 = crc32.Calc(bin);
            uint dest_crc32 = U.u32(patch, (uint)(patch.Length - 8));
            if (dest_calc_crc32 != dest_crc32)
            {
                if (linear) { R.ShowStopError("UPS target checksum mismatch."); return false; }
                DialogResult dr = R.ShowNoYes("UPSを適応した結果が正しくありません。CRCが不一致です。\r\n\r\nnupsで作成したupsはCRCが壊れていることがあります。\r\nファイルのCRCが破損していますが、処理を続行しますか？\r\n");
                if (dr != DialogResult.Yes)
                {
                    return false;
                }
            }

            retrom.SwapNewROMDataDirect(bin);
            retrom.ClearModifiedFlag();
            return true;
        }


        //https://github.com/rameshvarun/ups/blob/master/writer/writer.go
        // based off of the source for http://www.romhacking.net/utilities/606/
        static void append_val_code(List<byte> data, uint v)
        {
            byte x = (byte)(v & 0x7f);
            v = v >> 7;

            while (v != 0x0)
            {
                data.Add((byte)(x));
                v--;
                x = (byte)(v & 0x7f);
                v = v >> 7;
            }
            data.Add((byte)(x | 0x80));
        }
        static bool ReadValue(byte[] data, ref uint cursor, uint end, out uint result)
        {
            ulong shift = 1, value = 0;
            result = 0;
            while (cursor < end && shift <= uint.MaxValue)
            {
                byte b = data[cursor++];
                value += (uint)(b & 0x7f) * shift;
                if (value > uint.MaxValue) return false;
                if ((b & 0x80) != 0)
                {
                    result = (uint)value;
                    return true;
                }
                shift <<= 7;
                value += shift;
            }
            return false;
        }

        static bool ApplyChanges(byte[] patch, uint cursor, uint end, uint extent, byte[] target)
        {
            uint offset = 0;
            while (cursor < end)
            {
                uint skip;
                if (!ReadValue(patch, ref cursor, end, out skip) || !RomAddressSpace.Contains(extent, offset, skip))
                    return false;
                offset += skip;
                while (cursor < end && patch[cursor] != 0)
                {
                    if (offset >= extent) return false;
                    if (offset < target.Length) target[offset] ^= patch[cursor];
                    offset++;
                    cursor++;
                }
                if (cursor == end) return false;
                cursor++;
                offset++;
            }
            return true;
        }

        static byte[] WriteBuildVersion(byte[] d)
        {
            uint addr = Program.ROM.RomInfo.builddate_address;
            if (!U.isSafetyOffset(addr))
            {
                return d;
            }

            byte[] newd = new byte[d.Length];
            Array.Copy(d, newd, d.Length);

            System.Globalization.CultureInfo ci = new System.Globalization.CultureInfo("en-US");
            string version = DateTime.Now.ToString("yyyy/MM/dd(ddd) HH:mm:ss",ci).ToUpper() + "\0";
            byte[] str = System.Text.Encoding.ASCII.GetBytes(version);
            U.write_range(newd,addr, str);

            return newd;
        }

        static public void MakeUPS(string orignalROMFilename, string upsFilename)
        {
            byte[] s = File.ReadAllBytes(orignalROMFilename);
            byte[] d = Program.ROM.Data;
            if (Program.ROM.IsLinear64 && d.Length < RomAddressSpace.LinearSize)
            {
                int length = d.Length;
                Array.Resize(ref d, RomAddressSpace.LinearSize);
                U.write_fill(d, (uint)length, (uint)(d.Length - length), 0xff);
            }

            bool r = PatchUtil.IsWriteBuildVersion();
            if (r)
            {
                d = WriteBuildVersion(d);
            }

            MakeUPS(s, d, upsFilename);
        }

        static public void MakeUPS(byte[] s, byte[] d, string upsFilename)
        {
            List<byte> ups = new List<byte>();
            ups.Add((byte)'U');
            ups.Add((byte)'P');
            ups.Add((byte)'S');
            ups.Add((byte)'1');
            append_val_code(ups, (uint)s.Length);
            append_val_code(ups, (uint)d.Length);

            uint length = (uint)Math.Max(s.Length, d.Length);
            uint last_point = 0;
            for (uint i = 0; i < length; i++)
            {
                int ss = i < s.Length ? s[i] : 0;
                int dd = i < d.Length ? d[i] : 0;

                if (ss == dd)
                {
                    continue;
                }

                append_val_code(ups, (uint)(i - last_point));

                ups.Add((byte)(ss ^ dd));

                uint n;
                for (n = i + 1; n < length; n++)
                {
                    ss = n < s.Length ? s[n] : 0;
                    dd = n < d.Length ? d[n] : 0;
                    if (ss == dd)
                    {
                        break;
                    }
                    ups.Add((byte)(ss ^ dd));
                }
                //i-n
                ups.Add(0);

                i = n;
                last_point = n + 1;
            }
            U.CRC32 crc32 = new U.CRC32();
            U.append_u32(ups, crc32.Calc(s));
            U.append_u32(ups, crc32.Calc(d));
            U.append_u32(ups, crc32.Calc(ups.ToArray()));

            U.WriteAllBytes(upsFilename, ups.ToArray());
        }

        public static bool IsUPSFile(string filename)
        {
            byte[] bin = File.ReadAllBytes(filename);
            if (bin.Length <= 4)
            {
                return false;
            }
            return bin[0] == 'U' &&
                    bin[1] == 'P' &&
                    bin[2] == 'S' &&
                    bin[3] == '1';
        }
 
        static string markUpSrcROMByCRC32(uint src_crc32)
        {
            if (src_crc32 == 0xa47246ae)
            {//FE8U
                return String.Format("FE8U (CRC32: {0})", U.To0xHexString(src_crc32));
            }
            if (src_crc32 == 0x9d76826f)
            {//FE8J
                return String.Format("FE8J (CRC32: {0})", U.To0xHexString(src_crc32));
            }
            if (src_crc32 == 0x2a524221)
            {//FE7U
                return String.Format("FE7U (CRC32: {0})", U.To0xHexString(src_crc32));
            }
            if (src_crc32 == 0xf0c10e72)
            {//FE7J
                return String.Format("FE7J (CRC32: {0})", U.To0xHexString(src_crc32));
            }
            if (src_crc32 == 0xd38763e1)
            {//FE6
                return String.Format("FE6 (CRC32: {0})", U.To0xHexString(src_crc32));
            }
            return R._("不明なバージョン(CRC32: {0})", U.To0xHexString(src_crc32));
        }
    }
}
