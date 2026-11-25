using System;
using System.IO;
using System.Globalization;
using System.Security.Cryptography;

namespace FEBuilderGBA
{
    internal static class RomAddressSpace
    {
        internal const int StandardSize = 0x02000000;
        internal const int LinearSize = 0x04000000;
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
            path = Path.GetFullPath(path);
            string temp = Path.Combine(Path.GetDirectoryName(path), Guid.NewGuid().ToString("N") + ".tmp");
            try
            {
                using (FileStream output = new FileStream(temp, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                {
                    output.Write(data, 0, data.Length);
                    if (data.Length > StandardSize && data.Length < LinearSize)
                    {
                        byte[] fill = new byte[65536];
                        for (int i = 0; i < fill.Length; i++)
                            fill[i] = 0xff;
                        while (output.Position < LinearSize)
                            output.Write(fill, 0, (int)Math.Min(fill.Length, LinearSize - output.Position));
                    }
                    output.Flush(true);
                }
                if (recordSpace && data.Length > StandardSize && (used < LinearSize || Directory.Exists(path + ".feb64")))
                {
                    // Preserve reservations, including all-FF allocations. A marker only
                    // applies to this exact output. Multiple records use the largest end.
                    for (int i = data.Length - 1; i >= used; i--)
                        if (data[i] != 0xff) { used = (uint)i + 1; break; }
                    string digest;
                    using (FileStream input = File.OpenRead(temp))
                    using (SHA256 hash = SHA256.Create())
                        digest = BitConverter.ToString(hash.ComputeHash(input)).Replace("-", "");
                    string directory = path + ".feb64";
                    Directory.CreateDirectory(directory);
                    string marker = Path.Combine(directory, digest + "-" + used.ToString("X8") + ".space");
                    using (File.Open(marker, FileMode.OpenOrCreate, FileAccess.Write, FileShare.ReadWrite)) { }
                }
                if (File.Exists(path))
                    File.Replace(temp, path, null);
                else
                    File.Move(temp, path);
            }
            finally
            {
                if (File.Exists(temp))
                    File.Delete(temp);
            }
        }
    }
}
