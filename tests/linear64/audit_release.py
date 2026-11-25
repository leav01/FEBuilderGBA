"""Check that every expected receipt comes from the delivered executable and its five known ROMs."""
import argparse
import json
from pathlib import Path

from run_checks import sha


def audit(directory, exe, package, translations=None):
    digest=sha(exe)
    bases=json.loads(Path(__file__).with_name("fixtures.json").read_text(encoding="utf-8"))["originals"]
    expected={}
    families=("gui","menus","details","more-tables","keys","archive","io","ai-operands","pointer-cli","ups-cli","shops",
              "resource-pointers","graphic-previews","icon-png","graphics-dump","disasm","song-exchange","debug","ram","dialogue","font-play","music","portrait-play","event-flow","rebuild")
    for base in bases:
        game=base["game"].lower()
        names=[f"{f}-{game}" for f in families]+[game+"-candidate-lint", game+"-extended-cli"]
        expected.update({name:base["sha256"] for name in names})
    for name in ("project-cli","project-gdb","portrait-project-gdb","portable-smoke"):
        expected[name]=None
    results={}
    for name,base_hash in expected.items():
        path=directory/(name+".json")
        data=json.loads(path.read_text(encoding="utf-8"))
        if data["passed"] is not True or data.get("exe_sha256",data.get("feb_sha256")) != digest:
            raise ValueError("Incorrect build or failed receipt: "+name)
        input_hashes=[data.get(k) for k in ("original_sha256","base_sha256","rom_sha256","project_sha256")]
        if base_hash and base_hash not in input_hashes:
            raise ValueError("Wrong or missing base identity: "+name)
        results[name]=data
    counts={"reports":len(results),"menu_writes":0,"protected_writes":0,"shortcut_writes":0,"shop_writes":0,
            "ai_operands":0,"pointer_comparisons":0,"relocations":0,"conflicts":0,"song_imports":0,"image_editors":0,"preview_images":0,
            "png_roundtrips":0, "disassembly_listings":0,"event_layouts":0,"graphics_dumps":0,"huffman_codes":0,"terminator_refusals":0}
    for base in bases:
        game=base["game"].lower()
        cases=results["io-"+game]["cases"]
        operations={r.get("operation") for r in cases}
        if not all(r["passed"] for r in cases) or not {"font-bank","rebuild-session","ea","dictionary","text","table-resize"} <= operations:
            raise ValueError("Incomplete resource suite for "+game)
        rebuild=results["rebuild-"+game]
        if ("Moved 15 of 16 high objects" not in rebuild["move_log"] or rebuild["output_bytes"] != 64<<20
                or rebuild["output_sha256"] != rebuild["replayed_sha256"] or len(rebuild["rollback"])!=10
                or not rebuild["failed_publish_restored_prior_record"] or not rebuild["truncated_record_rejected"]):
            raise ValueError("Incomplete relocation, replay or rollback for "+game)
        for r in rebuild["rollback"]:
            if not r["input_and_prior_outputs_unchanged"] or int(r["source_start"],16)>=int(r["source_end_exclusive"],16) or not r["target"]:
                raise ValueError("Unverified conflict for "+game)
        counts["relocations"]+=15
        counts["conflicts"]+=len(rebuild["rollback"])
        for family in ("menus","details","more-tables","keys"):
            routes=[r for case in results[family+"-"+game]["cases"] for r in case["routes"]]
            for route in routes:
                if "reopened_value" not in route: raise ValueError("Missing reopened value: "+game)
                category = "protected_writes" if route.get("operation") else "shortcut_writes" if family=="keys" else "menu_writes"
                counts[category]+=1
        counts["shop_writes"]+=sum(len(s["shops"]) for s in results["shops-"+game]["stages"])
        counts["ai_operands"]+=len(results["ai-operands-"+game]["saved_operands"])
        counts["pointer_comparisons"]+=len(results["pointer-cli-"+game]["cases"])
        for case in results["song-exchange-"+game]["cases"]:
            if not case["zero_slot_rejected"] or case["songs"][0]["wave"] != case["songs"][1]["wave"]:
                raise ValueError("Missing song exchange verification: "+game)
            counts["song_imports"] += len(case["songs"])
        preview = results["graphic-previews-"+game]
        if set(preview["stages"]) != {"first","second"} or not preview["editors"]:
            raise ValueError("Missing graphic editor verification: "+game)
        counts["image_editors"] += len(preview["editors"])
        counts["preview_images"] += sum(len(r["images"]) for r in preview["editors"].values()) * 3
        stages=results["icon-png-"+game]["stages"]
        if len(stages)!=3 or not stages[0]["file_offset"]<32<<20<=stages[1]["file_offset"]<stages[2]["file_offset"]:
            raise ValueError("Missing PNG relocation: "+game)
        counts["png_roundtrips"] += len(stages)
        exports=results["graphics-dump-"+game]["cases"]
        if ([case["mode"] for case in exports]!=[0,2,4]
                or any(int(case["slot"],16)+4!=case["input_bytes"] for case in exports)
                or ".img2.dmp" not in exports[1]["streams"]):
            raise ValueError("Incomplete compressed-graphics exports: "+game)
        counts["graphics_dumps"]+=len(exports)
        normal,linear=results["more-tables-"+game]["cases"]
        if (not linear["sole_terminator_edit_refused"] or normal["character_codes"]!=linear["character_codes"]
                or not linear["character_codes"]["count"]):
            raise ValueError("Huffman codes or rejected edit differ: "+game)
        counts["huffman_codes"]+=linear["character_codes"]["count"]
        counts["terminator_refusals"]+=1
        listings=results["disasm-"+game]["cases"]
        if [c["linear"] for c in listings] != [False,True] or not all(len(c["instructions"])==2 for c in listings):
            raise ValueError("Missing low/high listing: "+game)
        counts["disassembly_listings"]+=len(listings)
        events=results["event-flow-"+game]
        if [s["marker"]["value"] for s in events["stages"]] != [27,23]:
            raise ValueError("The event engine did not finish the edited scripts: "+game)
        if game.startswith("fe7"):
            controls=events["nested_controls"]
            if controls["nested-mixed"]["marker"]["value"] != controls["nested-low"]["marker"]["value"]:
                raise ValueError("FE7 nested CALL differs after relocation: "+game)
        counts["event_layouts"]+=len(events["stages"])+len(events.get("nested_controls",{}))
        probe=results["debug-"+game]
        if probe.get("breakpoint_symbols")!=["arm_fn","thumb_fn"] or not probe["different_high_code_rejected"]:
            raise ValueError("Named breakpoints or ELF mismatch test missing: "+game)
    portable=results["portable-smoke"]
    if (portable["package_sha256"]!=sha(package) or set(portable["cases"])!={"editor-write-save-reopen","f5-game-ram","ctrl-f5-arm-thumb"}
            or not all(p["passed"] for p in portable["cases"].values())):
        raise ValueError("Portable package evidence differs")
    emulator_hashes={r["mgba_sha256"] for r in results.values() if "mgba_sha256" in r}
    if len(emulator_hashes)!=1 or any(results["io-"+base["game"].lower()]["ea_sha256"] != portable["ea_sha256"] for base in bases):
        raise ValueError("Inconsistent emulator or EA build")
    if results["project-cli"]["project_sha256"] != results["project-gdb"]["project_sha256"]:
        raise ValueError("Project CLI and GDB did not use the same project")
    for name in ("project-gdb", "portrait-project-gdb"):
        project = results[name]
        symbols = project.get("symbol_file")
        if not symbols:
            continue
        for i, section in enumerate(symbols["matched_rom_code_sections"]):
            observed = project["reads"]["elf_section_" + str(i)]
            if any(observed[field] != section[field] for field in ("address", "bytes")):
                raise ValueError("ELF section readback differs: " + name)
        if project.get("entry_symbol"):
            stop = " in " + project["entry_symbol"] + " ()"
            if stop not in project["gdb_output"] or "STEP " not in project["gdb_output"]:
                raise ValueError("Missing named project breakpoint or step: " + name)
    counts["named_project_breakpoints"] = sum(bool(results[name].get("entry_symbol"))
                                              for name in ("project-gdb", "portrait-project-gdb"))
    actual=results["rebuild-fe8u"]["real_project"]
    if not actual["preserved"] or actual["sha256"]!=results["portrait-project-gdb"]["project_sha256"]:
        raise ValueError("Actual FE8U project evidence differs")
    portable_game=next(base["sha256"] for base in bases if base["game"]=="FE8U")
    if portable["game_sha256"]!=portable_game:
        raise ValueError("Unexpected ROM in portable test")
    if translations is not None:
        counts["translated_engines"] = 0
        counts["translated_editor_cases"] = 0
        counts["translated_boundary_checks"] = 0
        for game, glyph, rawcode in (("fe6j","在",0x92de),("fe7j","泥",0x8da8),("fe8j","竟",0x8a80)):
            native=json.loads((translations/f"zh-engine-{game}.json").read_text(encoding="utf-8"))
            cases=native["cases"]
            if (not native["passed"] or native["mgba_sha256"] not in emulator_hashes
                    or native["character"]!=glyph or int(native["encoded"],16)!=rawcode
                    or cases["original"]["samples"]!=cases["first-high"]["samples"]
                    or cases["original"]["samples"]!=cases["high"]["samples"]
                    or cases["low-edit-first"]["samples"]!=cases["edit-first"]["samples"]
                    or not native["changed_frames"]["edit-first"] or native["pixel_difference"]["count"]<=0):
                raise ValueError("Native translated glyph control differs: "+game)
            counts["translated_engines"] += 1
            guards=json.loads((translations/f"zh-guards-{game}.json").read_text(encoding="utf-8"))
            expected_guards={"final-pair","partial-pixel","invalid-index","truncated-pair","invalid-root","unknown-selector","reentrant-refresh"}
            if (not guards["passed"] or guards["exe_sha256"]!=digest or guards["original_sha256"]!=native["original_sha256"]
                    or set(guards["checked"])!=expected_guards):
                raise ValueError("Incomplete font boundary checks: "+game)
            counts["translated_boundary_checks"] += len(expected_guards)
            offset=(((rawcode>>8)-0x81)*128+(rawcode&255)-0x80)*84
            for layout in ("original","linear"):
                bank=int(native["original_bank" if layout=="original" else "high_bank"],16)
                for kind in ("dialogue","item"):
                    name=f"zh-{layout}-{kind}-{game}"
                    check=json.loads((translations/(name+".json")).read_text(encoding="utf-8"))
                    address=bank+offset+(44 if kind=="item" else 0)
                    if (not check["passed"] or check["exe_sha256"]!=digest or check["original_sha256"]!=native["original_sha256"]
                            or (layout=="linear")!=check["linear"] or (kind=="item")!=check["item"]
                            or check["character"]!=glyph or check["text_id"]!=native["text_id"] or not int(check["ewram"],16)
                            or int(check["selected_address"],16)!=address or check["prior_header"]!=check["saved_header"]
                            or check["next_header_before"]!=check["next_header_after"] or check["action"]!="PNG import"
                            or not all(check[k] for k in ("preview_matches_native_pixels","packed_bitmap_matches",
                                                         "unrelated_bytes_preserved","undo_redo_verified","imported_png_sha256"))
                            or (kind=="dialogue" and not check["changed_frames"])):
                        raise ValueError("Translated glyph editor proof failed: "+name)
                    counts["translated_editor_cases"] += 1
        counts["utf8_project_layouts"]=0
        for name,rom_hash in (("utf8-project-fe8u","e8da06410d09b24e9f42d9edc31f6c547cf82306705cc2bbf321a2f16f0c494c"),
                              ("utf8-gua-v311-fe8u","648674e077c66428c69e0b3d7547d2a3294b7c5676b938e4505e42c0555ad5c9")):
            utf8=json.loads((translations/(name+".json")).read_text(encoding="utf-8"))
            stages=utf8["cases"]
            if (not utf8["passed"] or utf8["exe_sha256"]!=digest or utf8["mgba_sha256"] not in emulator_hashes
                    or utf8["rom_sha256"]!=rom_hash or stages["normal"]["rom_sha256"]!=rom_hash
                    or utf8["text_id"]!="0x8db" or utf8["character"]!="玛" or not utf8["changed_frames"]
                    or utf8["pixel_difference"]["count"]<=0
                    or not stages["normal"]["samples"]==stages["low"]["samples"]==stages["first"]["samples"]==stages["second"]["samples"]
                    or not stages["normal-edit"]["samples"]==stages["low-edit"]["samples"]==stages["second-edit"]["samples"]
                    or any(s["size"]!=(utf8["original_bytes"] if k.startswith("normal") else 64<<20)
                           or not int(s["ewram"],16) or s["widths"]!=[8,15 if k.endswith("edit") else 12] for k,s in stages.items())
                    or stages["first"]["addresses"]!=["0xa160000","0xa160100"]
                    or stages["second-edit"]["addresses"]!=["0xb160000","0xb160100"]):
                raise ValueError("UTF-8 project, editor write or native scene differs: "+name)
            counts["utf8_project_layouts"]+=len(stages)
            if name=="utf8-gua-v311-fe8u":
                upstream=json.loads((translations/"utf8-gua-upstream-fe8u.json").read_text(encoding="utf-8"))
                if (not upstream["passed"] or upstream["rom_sha256"]!=rom_hash or upstream["mgba_sha256"]!=utf8["mgba_sha256"]
                        or upstream["exe_sha256"]!="ff17b530d1d55f72baf7c64615cdc7db11b31e530d73884fe899432998c518fe"
                        or any(upstream["cases"][k]!=stages[k] for k in ("normal","normal-edit"))):
                    raise ValueError("Original editor's ordinary-size result differs on the supplied template")
                bank=json.loads((translations/"utf8-gua-banks-fe8u.json").read_text(encoding="utf-8"))
                if (not bank["passed"] or bank["exe_sha256"]!=digest or bank["original_sha256"]!=rom_hash
                        or bank["mgba_sha256"]!=utf8["mgba_sha256"] or bank["item_keys"]!=7005 or bank["dialogue_keys"]!=7009
                        or bank["stages"]["original"]["rom_sha256"]!=rom_hash or set(bank["stages"])!={"original","first","second"}
                        or [bank["stages"][s]["first_glyph"] for s in ("first","second")]!=["0xa140000","0xb140000"]
                        or any(s["checked_editor_keys"]!=14014 or s["matching_game_frames"]!=44 for s in bank["stages"].values())):
                    raise ValueError("Full UTF-8 font chain verification failed")
                counts["gua_template_font_keys"]=bank["item_keys"]+bank["dialogue_keys"]
    return counts


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ("reports","exe","package"):
        parser.add_argument("--"+name,type=Path,required=True)
    parser.add_argument("--zh-reports",type=Path)
    args=parser.parse_args()
    print(json.dumps(audit(args.reports,args.exe,args.package,args.zh_reports),indent=2))
