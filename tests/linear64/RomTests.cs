using System;
using System.IO;
using System.Reflection;
using System.Threading;
using Microsoft.VisualStudio.TestTools.UnitTesting;

[TestClass]
public class RomTests
{
    [TestMethod]
    public void CheckRom()
    {
        string[] args = File.ReadAllLines(Environment.GetEnvironmentVariable("FEB64_TEST_ARGS"));
        string log = Environment.GetEnvironmentVariable("FEB64_TEST_LOG");
        Exception failure = null;
        var thread = new Thread(delegate()
        {
            try
            {
                Environment.CurrentDirectory = Path.GetDirectoryName(args[3]);
                Assembly feb = Assembly.LoadFrom(args[3]);
                using (var stream = File.CreateText(log))
                {
                    stream.AutoFlush = true;
                    TextWriter stdout = Console.Out, stderr = Console.Error;
                    try
                    {
                        Console.SetOut(stream);
                        Console.SetError(stream);
                        Assert.AreEqual(0, RomChecks.Main(args), "FEB check failed");
                    }
                    finally
                    {
                        Console.SetOut(stdout);
                        Console.SetError(stderr);
                        if (args[0].StartsWith("menus") || args[0].StartsWith("details")) StopMenuWorker(feb);
                    }
                }
            }
            catch (Exception ex) { failure = ex; }
        });
        thread.SetApartmentState(ApartmentState.STA);
        thread.Start();
        thread.Join();
        if (failure != null) throw failure;
        File.WriteAllText(log + ".passed", "passed");
    }

    internal static void StopMenuWorker(Assembly feb)
    {
        object cache = feb.GetType("FEBuilderGBA.Program").GetProperty("AsmMapFileAsmCache").GetValue(null,null);
        if (cache == null) return;
        Type type = cache.GetType();
        DateTime deadline = DateTime.UtcNow.AddSeconds(75);
        while ((bool)type.GetMethod("IsBusyThread").Invoke(cache,null))
        {
            if (DateTime.UtcNow>=deadline) throw new TimeoutException("Menu background scan did not stop");
            type.GetMethod("StopRequest").Invoke(cache,null);
            System.Windows.Forms.Application.DoEvents();
            Thread.Sleep(20);
        }
    }
}
