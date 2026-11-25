using System;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Text;
using System.Threading;

namespace FEBuilderGBA
{
    // Each launched mGBA gets a private request directory. The Lua callback only sees GBA RAM.
    internal sealed class MgbaRamSession : IDisposable
    {
        readonly string directory;
        int sequence;
        internal Process Emulator { get; set; }
        internal string Script { get { return Path.Combine(directory, "ram.lua"); } }

        internal MgbaRamSession()
        {
            directory = Path.Combine(Path.GetTempPath(), "FEB-RAM-" + Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(directory);
            try
            {
                using (StreamReader source = new StreamReader(typeof(MgbaRamSession).Assembly.GetManifestResourceStream("FEBuilderGBA.MgbaRam.lua")))
                {
                    string root = directory.Replace('\\', '/').Replace("\"", "\\\"");
                    File.WriteAllText(Script, "local root = \"" + root + "/\"\n" + source.ReadToEnd(), new UTF8Encoding(false));
                }
            }
            catch { Dispose(); throw; }
        }

        internal byte[] Request(uint address, byte[] data, int count)
        {
            if (Emulator == null || Emulator.HasExited) throw new IOException("mGBA has exited.");
            string command = Path.Combine(directory, "request");
            string staging = Path.Combine(directory, "pending");
            int number = ++sequence;
            string reply = Path.Combine(directory, "reply-" + number.ToString(CultureInfo.InvariantCulture));
            string header = String.Format(CultureInfo.InvariantCulture, "{0} {1} {2} {3}\n",
                number, data == null ? "read" : "write", address, count);
            byte[] bytes = Encoding.ASCII.GetBytes(header);
            using (FileStream file = File.Create(staging))
            {
                file.Write(bytes, 0, bytes.Length);
                if (data != null) file.Write(data, 0, count);
            }
            File.Move(staging, command);
            Stopwatch elapsed = Stopwatch.StartNew();
            try
            {
                while (!File.Exists(reply))
                {
                    if (Emulator.HasExited || elapsed.ElapsedMilliseconds > 1200)
                        throw new IOException("No RAM reply from the selected mGBA instance.");
                    Thread.Sleep(5);
                }
                byte[] response = File.ReadAllBytes(reply);
                if (data == null ? response.Length != 0x48000 : response.Length != 1 || response[0] != 1)
                    throw new IOException("Invalid RAM reply from mGBA.");
                return response;
            }
            finally
            {
                File.Delete(command);
                File.Delete(reply);
            }
        }

        public void Dispose()
        {
            try
            {
                foreach (string file in Directory.GetFiles(directory)) File.Delete(file);
                Directory.Delete(directory);
            }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
        }
    }
}
