using System;
using System.IO;
using System.Security.Cryptography;

namespace FEBuilderGBA
{
    internal static class LinearRomFile
    {
        internal const int StandardSize = 0x02000000;
        internal const int LinearSize = 0x04000000;

        internal static void Write(string path, byte[] data, uint used, int length, bool recordSpace)
        {
            path = Path.GetFullPath(path);
            string temp = Path.Combine(Path.GetDirectoryName(path), Guid.NewGuid().ToString("N") + ".tmp");
            string newMarker = null, newDirectory = null;
            bool published = false;
            try
            {
                using (FileStream output = new FileStream(temp, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                {
                    output.Write(data, 0, data.Length);
                    if (data.Length < length)
                    {
                        byte[] fill = new byte[65536];
                        for (int i = 0; i < fill.Length; i++)
                            fill[i] = 0xff;
                        while (output.Position < length)
                            output.Write(fill, 0, (int)Math.Min(fill.Length, length - output.Position));
                    }
                    output.Flush(true);
                }
                if (recordSpace && (used < length || Directory.Exists(path + ".feb64")))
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
                    if (!Directory.Exists(directory))
                    {
                        Directory.CreateDirectory(directory);
                        newDirectory = directory;
                    }
                    string marker = Path.Combine(directory, digest + "-" + used.ToString("X8") + ".space");
                    if (!File.Exists(marker))
                    {
                        try
                        {
                            using (File.Open(marker, FileMode.CreateNew, FileAccess.Write, FileShare.ReadWrite)) { }
                            newMarker = marker;
                        }
                        catch (IOException) { if (!File.Exists(marker)) throw; }
                    }
                }
                if (File.Exists(path))
                    File.Replace(temp, path, null);
                else
                    File.Move(temp, path);
                published = true;
            }
            finally
            {
                if (File.Exists(temp))
                    File.Delete(temp);
                if (!published && newMarker != null) File.Delete(newMarker);
                if (!published && newDirectory != null && Directory.Exists(newDirectory))
                {
                    try { Directory.Delete(newDirectory, false); }
                    catch (IOException) { /* Another writer may already own a record here. */ }
                }
            }
        }
    }
}
