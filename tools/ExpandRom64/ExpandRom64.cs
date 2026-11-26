using System;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using System.Windows.Forms;
using FEBuilderGBA;

internal static class ExpandRom64
{
    private const string Title = "火焰纹章 ROM 一键扩容";
    private static readonly Regex ProtectedName = new Regex(
        "加密|解密|脱壳|加壳|加殼|保护码|保護|防改|防修改|防破解|已保护|保护版|protectioncode|protected|decrypted|encrypted",
        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);

    [STAThread]
    private static int Main(string[] args)
    {
        bool batch = args.Length > 0 && args[0] == "--convert";
        try
        {
            string path;
            if (args.Length == 0)
            {
                Application.EnableVisualStyles();
                using (var dialog = new OpenFileDialog())
                {
                    dialog.Title = "选择要扩容的火焰纹章 GBA ROM";
                    dialog.Filter = "GBA ROM (*.gba)|*.gba";
                    dialog.RestoreDirectory = true;
                    if (dialog.ShowDialog() != DialogResult.OK) return 0;
                    path = dialog.FileName;
                }
            }
            else if (batch && args.Length == 2) path = args[1];
            else if (!batch && args.Length == 1) path = args[0];
            else throw new ArgumentException("请选择一个 .gba 文件。命令行用法：FEBuilderGBA64-Expand.exe --convert \"游戏.gba\"");

            string result = ConvertRom(Path.GetFullPath(path));
            string message = result == null
                ? "这个 ROM 已经是 64 MiB，可以直接用新版 FEB 打开。现有工程和空间记录已保留。"
                : "扩容完成。用新版 FEB 打开：\r\n\r\n" + result
                    + "\r\n\r\n继续编辑或转交工程时，请一并保留旁边的 .feb64 文件夹。";
            if (batch) Console.WriteLine(result ?? Path.GetFullPath(path));
            else MessageBox.Show(message, Title, MessageBoxButtons.OK, MessageBoxIcon.Information);
            return 0;
        }
        catch (Exception ex)
        {
            if (batch) Console.Error.WriteLine(ex.Message);
            else MessageBox.Show(ex.Message, Title, MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return 1;
        }
    }

    private static string ConvertRom(string source)
    {
        if (!String.Equals(Path.GetExtension(source), ".gba", StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("请选择已解压并可在 FEB 正常打开的 .gba 文件。");
        string parent = Path.GetDirectoryName(source);
        string stem = Path.GetFileNameWithoutExtension(source);
        if (ProtectedName.IsMatch(source) || Directory.GetFiles(parent, stem + "_ProtectionCode*.bin").Length != 0)
            throw new InvalidDataException("该文件带有保护标记，已跳过。");

        byte[] data;
        using (var input = File.Open(source, FileMode.Open, FileAccess.Read, FileShare.Read))
        using (var reader = new BinaryReader(input))
        {
            if (input.Length < 0xb2 || input.Length > LinearRomFile.LinearSize)
                throw new InvalidDataException("文件长度不在支持范围内。工具支持最大 64 MiB 的火焰纹章 GBA ROM。");
            input.Position = 0xac;
            string id = Encoding.ASCII.GetString(reader.ReadBytes(6));
            int minimum;
            switch (id)
            {
                case "AFEJ01": minimum = 8 << 20; break;
                case "AE7J01": case "AE7E01": case "BE8J01": case "BE8E01": minimum = 16 << 20; break;
                default: throw new InvalidDataException("未识别到底版。支持 FE6 日版、FE7 日版和美版、FE8 日版和美版。");
            }
            if (input.Length < minimum) throw new InvalidDataException("文件小于该底版的最小容量，请检查输入 ROM。");
            if (input.Length == LinearRomFile.LinearSize) return null;
            input.Position = 0;
            data = reader.ReadBytes((int)input.Length);
            if (data.Length != input.Length) throw new EndOfStreamException("读取 ROM 不完整。");
        }

        string destination = Path.Combine(parent, stem + "_64MiB");
        if (Directory.Exists(destination) || File.Exists(destination))
            throw new IOException("输出位置已存在。请先检查或重命名它，再重新扩容。\r\n" + destination);

        // Publish the ROM and its allocation record together. Same-volume rename fails on a colliding output.
        string stage = Path.Combine(parent, ".feb64-expand-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(stage);
        string name = Path.GetFileName(source);
        bool published = false;
        try
        {
            uint used = (uint)Math.Max(LinearRomFile.StandardSize, data.Length);
            LinearRomFile.Write(Path.Combine(stage, name), data, used, LinearRomFile.LinearSize, true);
            Directory.Move(stage, destination);
            published = true;
        }
        finally
        {
            if (!published) Directory.Delete(stage, true);
        }
        return Path.Combine(destination, name);
    }
}
