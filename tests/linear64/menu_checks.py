"""Write, save and reopen real simple and detailed menu editors on normal and relocated tables."""
import argparse
import csv
import json
import shutil
import struct
from pathlib import Path

from run_checks import build_library, run_case, sha, test_directory


# Only ordinary scalar fields are edited. The root and field names are taken
# from the individual editors; regional dispatch is taken from the C# route map.
DETAIL_FIELDS = {
    "AIMapSettingForm": ("ai_map_setting_pointer","B3"),
    "SupportAttributeForm": ("support_attribute_pointer","B1"),
    "SupportTalkFE6Form": ("support_talk_pointer","B0"),
    "SupportTalkFE7Form": ("support_talk_pointer","B0"),
    "SupportTalkForm": ("support_talk_pointer","B0"),
    "ItemWeaponTriangleForm": ("item_cornered_pointer","B1"),
    "AIStealItemForm": ("ai_steal_item_pointer","B0"),
    "AITargetForm": ("ai3_pointer","B1"),
    "ArenaEnemyWeaponForm": ("arena_enemy_weapon_basic_pointer","B0"),
    "EventHaikuFE6Form": ("event_haiku_pointer","B3"),
    "EventHaikuFE7Form": ("event_haiku_pointer","B1"),
    "EventHaikuForm": ("event_haiku_pointer","B3"),
    "EventBattleTalkFE6Form": ("event_ballte_talk_pointer","B1"),
    "EventBattleTalkFE7Form": ("event_ballte_talk_pointer","B1"),
    "EventBattleTalkForm": ("event_ballte_talk_pointer","B4"),
    "StatusOptionOrderForm": ("status_game_option_order_pointer","B0"),
    "SoundBossBGMForm": ("sound_boss_bgm_pointer","D4"),
    "WorldMapBGMForm": ("worldmap_bgm_pointer","W2"),
    "WorldMapPointForm": ("worldmap_point_pointer","W24"),
    "MonsterProbabilityForm": ("monster_probability_pointer","B1"),
    "MonsterItemForm": ("monster_item_item_pointer","B1"),
    "SummonUnitForm": ("summon_unit_pointer","B1"),
    "LinkArenaDenyUnitForm": ("link_arena_deny_unit_pointer","B0"),
}


MORE_FIELDS = {
    "ArenaClassForm": ("arena_class_near_weapon_pointer","B0"),
    "MenuDefinitionForm": ("menu_definiton_pointer","B1"),
    "StatusOptionForm": ("status_game_option_pointer","W10"),
    "StatusUnitsMenuForm": ("status_units_menu_pointer","D0"),
    "MonsterWMapProbabilityForm": ("monster_wmap_base_point_pointer","B0"),
    "MapTerrainNameEngForm": ("map_terrain_name_pointer","W0"),
    "TextCharCodeForm": ("mask_pointer","W0"),
    "TextDicForm": ("dic_main_pointer","W6"),
    "OPClassDemoFE7Form": ("op_class_demo_pointer","B12"),
    "OPClassDemoFE7UForm": ("op_class_demo_pointer","B13"),
    "OPClassDemoFE8UForm": ("op_class_demo_pointer","B13"),
    "OPClassDemoForm": ("op_class_demo_pointer","B13"),
    "OPPrologueForm": ("op_prologue_image_pointer","B10"),
    "UnitPaletteForm": ("unit_palette_color_pointer","B2"),
    "ImagePortraitFE6Form": ("portrait_pointer","B12"),
    "ImagePortraitForm": ("portrait_pointer","B20"),
    "ImageCGFE7UForm": ("bigcg_pointer","B0"),
    "SoundRoomFE6Form": ("sound_room_pointer","D0"),
    "SoundRoomForm": ("sound_room_pointer","D0"),
    "ItemWeaponEffectForm": ("item_effect_pointer","B3"),
    "SupportUnitFE6Form": ("support_unit_pointer","B20"),
    "SupportUnitForm": ("support_unit_pointer","B20"),
    "AIPerformItemForm": ("ai_preform_item_pointer","W2"),
    "AIPerformStaffForm": ("ai_preform_staff_pointer","W2"),
    "EventForceSortieForm": ("event_force_sortie_pointer","B3"),
    "WorldMapPathForm": ("worldmap_road_pointer","B5"),
    "EDForm": ("ed_1_pointer","B1"),
    "SummonsDemonKingForm": ("summons_demon_king_pointer","B6"),
}


def detail_routes(game, fields=DETAIL_FIELDS):
    with Path(__file__).with_name("root-routes.csv").open(encoding="utf-8", newline="") as f:
        return [(r["control"],r["target"],*fields[r["target"]]) for r in csv.DictReader(f)
                if r["form"] == "MainFE"+game[2]+"Form" and r[game]=="candidate"
                and r["event"]=="Click" and r["target"] in fields]


def stock_character_codes(rom, game):
    data=rom.read_bytes()
    def word(offset):
        return struct.unpack_from("<I",data,offset)[0]
    slot=0x6b8 if game=="FE7U" else 0x6dc
    base=word(slot+4)-0x08000000
    root=word(word(slot)-0x08000000)-0x08000000
    codes={}
    def visit(offset, path):
        left,right=struct.unpack_from("<HH",data,offset)
        for index,child in enumerate((left,right)):
            address=base+4*child
            node=word(address)
            bits=path+str(index)
            if node & 0x80000000:
                codes[node & 0xffff]=(int(bits[::-1],2),len(bits))
            else:
                visit(address,bits)
    visit(root,"")
    bits,length=codes[0]
    codes[0]=(bits,max(length,8 if game.endswith("J") else 7))
    return codes


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    for name in ("exe", "rom", "report"):
        ap.add_argument("--"+name, required=True, type=lambda value: Path(value).resolve())
    ap.add_argument("--runner", type=lambda value: Path(value).resolve())
    ap.add_argument("--detailed", action="store_true", help="Write stock tables through the region's detailed menu")
    ap.add_argument("--keyboard", action="store_true", help="Configure F6 to open unit/class/item and write/close through default shortcuts")
    ap.add_argument("--more-tables", action="store_true", help="Exercise further stock sound, support, AI and regional tables")
    args = ap.parse_args()
    fingerprint = sha(args.rom)
    originals = json.loads(Path(__file__).with_name("fixtures.json").read_text())["originals"]
    game = next(item["game"] for item in originals if item["sha256"] == fingerprint)
    catalog = json.loads(Path(__file__).with_name("coverage.json").read_text(encoding="utf-8"))
    roots = {name for name, games in catalog["candidate_games_by_form"].items() if game in games}
    bindings = [row["id"].split("/") for row in catalog["rows"] if row["id"].split("/")[0] in roots]
    result = {"game":game, "exe_sha256":sha(args.exe), "original_sha256":fingerprint, "cases":[], "passed":False}
    if args.more_tables:
        args.detailed=True
    if args.detailed and args.keyboard:
        ap.error("--keyboard uses the simple menu")
    mode = "menus-keys" if args.keyboard else "details" if args.detailed else "menus"
    if args.keyboard:
        result["shortcuts"] = {"15":{"key":"F6","actions":[20,21,22]}, "3":{"key":"Ctrl+K","actions":[12]},
                               "11":{"key":"Ctrl+W","actions":[13]}}
    details = detail_routes(game, MORE_FIELDS if args.more_tables else DETAIL_FIELDS) if args.detailed else []
    try:
        with test_directory(args.exe.parent,"feb-menu-") as folder:
            runner = args.runner or folder/"MenuTests.dll"
            if not args.runner: build_library(runner,args.exe)
            for linear in (False, True):
                source = folder/("linear.gba" if linear else "normal.gba")
                shutil.copyfile(args.rom,source)
                if linear:
                    with source.open("r+b") as stream: stream.truncate(64<<20)
                before = sha(source)
                output = folder/(source.stem+".tsv")
                reopened = folder/(source.stem+"-reopened.tsv")
                if args.detailed:
                    specification = "\n".join("\t".join(row) for row in details)
                    for manifest in (output,reopened):
                        Path(str(manifest)+".tables").write_text(specification,encoding="utf-8")
                proc = run_case(runner,mode,source,output,args.exe)
                if proc.returncode:
                    result["error"] = (proc.stdout+proc.stderr).decode("utf-8",errors="replace")
                    raise RuntimeError(result["error"])
                persisted = Path(str(output)+".gba")
                proc = run_case(runner,mode+"-reopen",persisted,reopened,args.exe)
                if proc.returncode:
                    raise RuntimeError((proc.stdout+proc.stderr).decode("utf-8",errors="replace")[:2000])
                if reopened.read_bytes()!=output.read_bytes():
                    raise ValueError("A reopened editor resolved a different record or field value")
                routes = []
                with persisted.open("rb") as saved:
                    for row in output.read_text(encoding="utf-8-sig").splitlines():
                        control,form,base,selected,count,field,address,value,*flags = row.split("\t")
                        if flags and flags!=["protected"]: raise ValueError("Unexpected operation result")
                        saved.seek(int(address,16))
                        if int.from_bytes(saved.read({"B":1,"W":2,"D":4}[field[0]]),"little")!=int(value):
                            raise ValueError("Persisted "+form+" field differs")
                        routes.append(dict(control=control,form=form,table_offset=base,selected_offset=selected,count=int(count),
                                           edited_field=field,file_offset=address,reopened_value=int(value)))
                        if flags:
                            with args.rom.open("rb") as stock:
                                stock.seek(int(address,16))
                                if int.from_bytes(stock.read({"B":1,"W":2,"D":4}[field[0]]),"little")!=int(value):
                                    raise ValueError("Protected value differs from original")
                            routes[-1]["operation"]="write refused, original value reopened"
                expected_count = len(details) if args.detailed else 3 if args.keyboard else 5
                if len(routes)!=expected_count or sha(source)!=before:
                    raise ValueError("Incomplete menu observations or input changed")
                if args.detailed or args.keyboard:
                    case=dict(input_bytes=source.stat().st_size,routes=routes,saved_sha256=sha(persisted))
                    if args.more_tables:
                        codes=Path(str(output)+".codes")
                        observed={n:(bits,length) for n,bits,length in
                                  (map(int,line.split()) for line in codes.read_text(encoding="utf-8-sig").splitlines())}
                        if observed != stock_character_codes(args.rom, game):
                            raise ValueError("Huffman encoder differs from the stock tree")
                        case["character_codes"]=dict(count=len(observed),sha256=sha(codes))
                        if linear:
                            if Path(str(output)+".refused").read_text() != "preserved":
                                raise ValueError("Missing transactional rejection")
                            case["sole_terminator_edit_refused"]=True
                    result["cases"].append(case)
                    continue
                observed = {}
                for row in Path(str(output)+".controls").read_text(encoding="utf-8-sig").splitlines():
                    form, control, enabled, visible = row.split("\t")
                    observed[form,control] = ("enabled" if enabled=="True" else "disabled",
                                              "shown" if visible=="True" else "hidden")
                states = {}
                for form, control, event, handler in bindings:
                    state = "/".join(observed[form,control])
                    states.setdefault(form, {}).setdefault(state, set()).add(control)
                states = {form:{state:sorted(names) for state,names in groups.items()} for form,groups in states.items()}
                result["cases"].append(dict(input_bytes=source.stat().st_size,routes=routes,
                                            saved_sha256=sha(persisted),observed_root_bindings=len(bindings),root_controls=states))
            for normal,high in zip(*(case["routes"] for case in result["cases"])):
                if normal["count"]!=high["count"] or normal["form"]!=high["form"]:
                    raise ValueError("Menu observations differ between normal and relocated tables")
                if int(normal["table_offset"],16)>=32<<20 or int(high["table_offset"],16)<32<<20:
                    raise ValueError("Menu forms did not resolve both table address ranges")
                if (int(normal["selected_offset"],16)-int(normal["table_offset"],16) !=
                        int(high["selected_offset"],16)-int(high["table_offset"],16)):
                    raise ValueError("Selected record moved to a different index")
            if sha(args.rom)!=fingerprint:
                raise ValueError("Original ROM changed during menu checks")
            result["passed"] = True
    finally:
        args.report.write_text(json.dumps(result,indent=2)+"\n",encoding="utf-8")
