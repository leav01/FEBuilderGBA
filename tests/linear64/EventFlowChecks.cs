using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using FEBuilderGBA;

internal static partial class RomChecks
{
    static void EventFlow(string source, string output)
    {
        ROM rom = OpenMenuProject(source);
        var program = typeof(ROM).Assembly.GetType("FEBuilderGBA.Program");
        var decoder = (EventScript)program.GetProperty("EventScript").GetValue(null,null);
        var rows = new List<string>();
        foreach (string name in File.ReadAllLines(output+".events"))
        {
            uint offset = uint.Parse(name, NumberStyles.HexNumber);
            string text = Path.Combine(Path.GetDirectoryName(output), name+".txt");
            byte[] bytes = EventScriptInnerControl.ConverteventTextToBin(text, EventScriptInnerControl.TermCode.NoTerm);
            Check(bytes.Length >= 4, "compiled game event");
            rom.write_range(offset, bytes);
            for (uint pos = offset; pos < offset + bytes.Length; )
            {
                var code = decoder.DisAseemble(rom.Data, pos);
                Check(code.Script.Size > 0 && pos + code.Script.Size <= offset + bytes.Length, "complete event instruction");
                rows.Add(pos.ToString("X8")+"\t"+code.Script.LowCode+"\t"+BitConverter.ToString(code.ByteData).Replace("-",""));
                pos += (uint)code.Script.Size;
            }
        }
        rom.Save(output,false);
        File.WriteAllLines(output+".decoded",rows.ToArray());
        RomTests.StopMenuWorker(typeof(ROM).Assembly);
    }
}
