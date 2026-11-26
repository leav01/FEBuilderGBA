using System;
using System.IO;
using FEBuilderGBA;

internal static partial class RomChecks
{
    static ROM Open(string path) => CorpusProbe.Open(path);

    static void Check(bool condition, string message)
    {
        if (!condition) throw new InvalidDataException(message);
    }

    static void SetProgram(string name, object value)
    {
        var program = typeof(MainFormUtil).Assembly.GetType("FEBuilderGBA.Program", true);
        program.GetProperty(name).GetSetMethod(true).Invoke(null, new[] { value });
    }
}
