using System;
using System.IO;
using System.Reflection;
using System.Text.Json;
using System.Windows.Forms;
using FEBuilderGBA;

internal static class RealItemProbe
{
    static void Require(bool value, string message)
    {
        if (!value) throw new InvalidDataException(message);
    }

    static uint ShowDurability(ROM rom, Type formType, uint address, bool change)
    {
        using var form = formType == typeof(ItemFE6Form) ? InputFormRef.JumpFormLow<ItemFE6Form>() : InputFormRef.JumpFormLow<ItemForm>();
        form.Show();
        Application.DoEvents();
        var list = (ListBox)form.Controls.Find("AddressList", true)[0];
        list.SelectedIndex = 1;
        Application.DoEvents();
        var field = (NumericUpDown)form.Controls.Find("B20", true)[0];
        uint value = (uint)field.Value;
        Require(value == rom.u8(address), "Durability field differs from the selected record.");
        if (change)
        {
            value = value == 1 ? 2u : 1u;
            field.Value = value;
            ((Button)form.Controls.Find("WriteButton", true)[0]).PerformClick();
            Application.DoEvents();
            Require(rom.u8(address) == value, "Item write button did not update the high record.");
        }
        return value;
    }

    internal static int Run(string[] args)
    {
        try
        {
            Application.SetUnhandledExceptionMode(UnhandledExceptionMode.ThrowException);
            Environment.CurrentDirectory = Path.GetDirectoryName(args[1]);
            ROM low = CorpusProbe.Open(args[2]);
            TextForm.UpdateDataCountCache();
            Require(TextForm.GetDataCount() == 0, "Expected the same empty text editor before expansion.");
            var formType = low.RomInfo.version == 6 ? typeof(ItemFE6Form) : typeof(ItemForm);
            var program = typeof(ItemForm).Assembly.GetType("FEBuilderGBA.Program");
            program.GetMethod("InitSystem", BindingFlags.NonPublic | BindingFlags.Static)
                .Invoke(null, new object[] { args[2] });
            ROM high = CorpusProbe.Open(args[3]);
            TextForm.UpdateDataCountCache();
            Require(high.IsLinear64 && TextForm.GetDataCount() == 0, "Unexpected expanded text list.");
            var init = formType.GetMethod("Init", BindingFlags.NonPublic | BindingFlags.Static);
            var table = (InputFormRef)init.Invoke(null, new object[] { null });
            uint root = high.RomInfo.item_pointer, old = high.p32(root);
            uint size = checked((table.DataCount + 1) * table.BlockSize);
            const uint at = 0x03100000;
            Require(table.DataCount >= 2 && table.BaseAddress == old && table.BlockSize >= 21 &&
                (ulong)old + size <= (ulong)high.Data.Length && size < 0x10000 &&
                high.Data.AsSpan((int)at, (int)size).IndexOfAnyExcept((byte)0xff) < 0, "Unsafe test table.");
            high.write_range(at, high.getBinaryData(old, (int)size));
            high.write_p32(root, at);
            InputFormRef.ClearCacheDataCount();
            uint address = at + table.BlockSize + 20;
            uint before = high.u8(address);
            uint after = ShowDurability(high, formType, address, true);
            high.Save(args[4], false);
            var reopened = CorpusProbe.Open(args[4]);
            Require(reopened.p32(root) == at && reopened.u8(old + table.BlockSize + 20) == before &&
                after != before && ShowDurability(reopened, formType, address, false) == after,
                "Reopened item data differs.");
            Console.WriteLine("ITEM_OK " + JsonSerializer.Serialize(new { at, root, address, before, after, size }));
            return 0;
        }
        catch (Exception ex) { Console.Error.WriteLine(ex); return 1; }
    }
}
