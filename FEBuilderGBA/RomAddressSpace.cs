using System;
using System.IO;
using System.Globalization;
using System.Security.Cryptography;

namespace FEBuilderGBA
{
    internal static class RomAddressSpace
    {
        internal const int StandardSize = LinearRomFile.StandardSize;
        internal const int LinearSize = LinearRomFile.LinearSize;
        internal const uint Base = 0x08000000;

        internal static uint Capacity(int length)
        {
            return length > StandardSize ? (uint)LinearSize : StandardSize;
        }

        internal static bool Contains(uint length, uint offset, uint width)
        {
            return offset <= length && width <= length - offset;
        }

        internal static bool IsPointer(uint value, int length)
        {
            return value >= Base && value - Base < Capacity(length);
        }

        internal static uint DecodePointer(uint value, int length)
        {
            return IsPointer(value, length) ? value - Base : value;
        }

        // For ROM pointer fields. RAM operands and address literals use raw u32.
        internal static uint EncodePointer(uint value, int length)
        {
            return value > 1 && value < Capacity(length) ? Base + value : value;
        }

        internal static void ValidateSize(long length)
        {
            if (length > LinearSize)
                throw new InvalidDataException(R._("ROM size {0} exceeds the 64 MiB limit.", length));
        }

        internal static uint ReadOwnedTail(string path, byte[] data)
        {
            uint fallback = (uint)data.Length;
            string directory = path + ".feb64";
            if (data.Length != LinearSize || !Directory.Exists(directory)) return fallback;
            try
            {
                string digest;
                using (SHA256 hash = SHA256.Create())
                    digest = BitConverter.ToString(hash.ComputeHash(data)).Replace("-", "");
                uint used = 0;
                foreach (string file in Directory.GetFiles(directory, digest + "-*.space"))
                {
                    string record = Path.GetFileNameWithoutExtension(file).Substring(digest.Length + 1);
                    uint end;
                    if (!uint.TryParse(record, NumberStyles.HexNumber, CultureInfo.InvariantCulture, out end)
                        || end < StandardSize || end > LinearSize) return fallback;
                    used = Math.Max(used, end);
                }
                if (used == 0) return fallback;
                for (uint i = used; i < data.Length; i++)
                    if (data[i] != 0xff) return fallback;
                return used;
            }
            catch (IOException) { return fallback; }
            catch (UnauthorizedAccessException) { return fallback; }
        }

        internal static void Save(string path, byte[] data, uint used, bool recordSpace)
        {
            ValidateSize(data.Length);
            int length = data.Length > StandardSize ? LinearSize : data.Length;
            LinearRomFile.Write(path, data, used, length, recordSpace && data.Length > StandardSize);
        }
    }
}
