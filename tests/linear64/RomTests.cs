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
                Assembly.LoadFrom(args[3]);
                using (var stream = File.CreateText(log))
                {
                    TextWriter stdout = Console.Out, stderr = Console.Error;
                    try
                    {
                        Console.SetOut(stream);
                        Console.SetError(stream);
                        Assert.AreEqual(0, RomChecks.Main(args), "FEB check failed");
                    }
                    finally { Console.SetOut(stdout); Console.SetError(stderr); }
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
}
