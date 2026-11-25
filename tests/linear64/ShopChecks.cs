using System;
using System.Collections.Generic;
using System.IO;
using System.Windows.Forms;
using FEBuilderGBA;

internal static partial class RomChecks
{
    static void ShopEditors(string mode, string source, string output)
    {
        ROM rom = OpenMenuProject(source);
        var rows = new List<string>();
        if (mode == "shop-find")
        {
            uint preparation = rom.RomInfo.item_shop_hensei_pointer;
            if (preparation != 0) rows.Add("preparation\t" + preparation.ToString("X8"));
            if (rom.RomInfo.version == 8)
            {
                foreach (var point in WorldMapPointForm.MakeWorldMapPointList())
                {
                    var shop = WorldMapPointForm.GetShopAddr(U.toOffset(point.addr)).Find(s => rom.u8(s.addr) != 0);
                    if (shop == null) continue;
                    rows.Add("world-map\t" + shop.tag.ToString("X8"));
                    break;
                }
            }
            var maps = MapSettingForm.MakeMapIDList();
            for (uint chapter = 0; chapter < maps.Count; chapter++)
            {
                uint entry = MapSettingForm.GetEventAddrWhereMapID(chapter);
                if (!U.isSafetyOffset(entry)) continue;
                var shop = EventCondForm.MakeShopPointerListBox(entry).Find(s => rom.u8(s.addr) != 0);
                if (shop == null) continue;
                rows.Add("chapter-" + chapter + "\t" + shop.tag.ToString("X8"));
                break;
            }
        }
        else using (Form menu = DetailedMenu((int)rom.RomInfo.version))
        {
            menu.Show();
            Application.DoEvents();
            ((Button)menu.Controls.Find("ItemShopButton",true)[0]).PerformClick();
            Application.DoEvents();
            using (var form = (ItemShopForm)Application.OpenForms["ItemShopForm"])
            {
                Check(form != null && form.Visible, "opened shop from detailed menu");
                var shopList = form.GetShopListBox();
                var goods = (ListBox)form.Controls.Find("AddressList",true)[0];
                var item = (NumericUpDown)form.Controls.Find("B0",true)[0];
                foreach (string row in File.ReadAllLines(output+".slots"))
                {
                    var part = row.Split('\t');
                    uint slot = Convert.ToUInt32(part[1],16), location = Convert.ToUInt32(part[2],16);
                    uint select = InputFormRef.AddrToSelect(shopList,location);
                    Check(rom.p32(slot)==location && select != U.NOT_FOUND, "shop catalog resolves "+part[0]);
                    shopList.SelectedIndex = (int)select;
                    Application.DoEvents();
                    int count = int.Parse(part[3]);
                    Check(form.InputFormRef.BaseAddress==location && goods.Items.Count==count, "shop table and terminator");
                    goods.SelectedIndex=count-1;
                    Application.DoEvents();
                    uint before=rom.u8(location+2*(uint)(count-1));
                    Check(item.Value==before, "last item displayed");
                    if (mode=="shop-write")
                    {
                        item.Value=before==1 ? 2 : 1;
                        ((Button)form.Controls.Find("WriteButton",true)[0]).PerformClick();
                        Application.DoEvents();
                    }
                    uint after=rom.u8(location+2*(uint)(count-1));
                    Check(item.Value==after && (mode!="shop-write" || after!=before), "persisted item ID");
                    rows.Add(row+"\t"+after);
                }
                if (mode=="shop-write") rom.Save(output+".gba",false);
            }
        }
        File.WriteAllLines(output, rows.ToArray());
        RomTests.StopMenuWorker(typeof(ROM).Assembly);
    }
}
