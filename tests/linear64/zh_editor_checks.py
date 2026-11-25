"""Import a single Chinese dialogue glyph through the FEB window and observe the game."""
import argparse
import json
from pathlib import Path
import shutil
import struct
from PIL import Image

from debug_checks import write_native_event
from dialogue_checks import dialogue_event, observe, read_text
from graphics_dump_checks import run_file_dialog
from rebuild_checks import BUS, TABLES, word
from run_checks import build_library, run_case, sha, test_directory
from zh_engine_checks import PROFILES, scene, slot


def check(args,work,result):
    reference=json.loads(args.reference.read_text(encoding="utf-8"))
    game=reference["game"]
    fingerprint,literal,bank,code=PROFILES[game]
    if not reference["passed"] or fingerprint!=sha(args.rom) or sha(args.mgba)!=reference["mgba_sha256"]:
        raise ValueError("Different input or incomplete native control")
    original=args.rom.read_bytes()
    staged=work/"input.gba"
    shutil.copyfile(args.rom,staged)
    runner=args.runner or work/"Zh.dll"
    if not args.runner: build_library(runner,args.exe)
    if args.boundaries:
        with staged.open("r+b") as f: f.truncate(64<<20)
        saved_hash=sha(staged)
        log=work/"guards.txt"
        p=run_case(runner,"zh-font-boundaries",staged,log,args.exe)
        if p.returncode: raise ValueError((p.stdout+p.stderr).decode(errors="replace")[-1800:])
        guards=log.read_text().split()
        result.update(game=game,checked=guards,passed=len(guards)==7 and sha(staged)==saved_hash and sha(args.rom)==fingerprint)
        return
    active=bank
    if args.linear:
        active=int(reference["high_bank"],16)-BUS
        size=reference["copied_bytes"]
        with staged.open("r+b") as f:
            f.truncate(64<<20)
            f.seek(active); f.write(original[bank:bank+size])
            f.seek(literal); f.write(struct.pack("<I",BUS+active))
    glyph=active+84*slot(code)+(44 if args.item else 0)
    record=40 if args.item else 44
    before=staged.read_bytes()
    out=work/"edited.gba"
    Path(str(out)+".spec").write_text(reference["character"]+("\n0\n" if args.item else "\n1\n"),encoding="utf-8")
    run_file_dialog(args.exe,runner,"zh-glyph-png",staged,out,str(out)+".png")
    actual=int(Path(str(out)+".address").read_text(),16)
    edited=out.read_bytes()
    raster_width,height=before[glyph:glyph+2]
    length=(raster_width*height+3)//4
    action=Path(str(out)+".action").read_text()
    raster=before[glyph+4:glyph+4+length]
    with Image.open(str(out)+".preview.png") as preview:
        preview_matches=preview.size==(raster_width,height) and all(
            preview.getpixel((i%raster_width,i//raster_width))==(raster[i//4]>>(2*(i%4)))&3
            for i in range(raster_width*height))
    packed=bytearray(length)
    if args.item:
        for i in range(raster_width*height):
            packed[i//4]|=(1+2*(i%raster_width)+3*(i//raster_width))%4 << (2*(i%4))
    result.update(character=reference["character"],text_id=reference["text_id"],expected_address=hex(BUS+glyph),
                  selected_address=hex(actual),action=action,
                  prior_header=before[glyph:glyph+4].hex(),saved_header=edited[glyph:glyph+4].hex(),
                  next_header_before=before[glyph+record:glyph+record+4].hex(),next_header_after=edited[glyph+record:glyph+record+4].hex(),
                  preview_matches_native_pixels=preview_matches, packed_bitmap_matches=edited[glyph+4:glyph+4+length]==packed,
                  unrelated_bytes_preserved=(len(before)==len(edited) and before[:glyph]==edited[:glyph]
                                             and before[glyph+4+length:]==edited[glyph+4+length:]))
    text_id,keys=scene(game)
    _,raw=read_text(original,game,word(original,TABLES[game][3])-BUS+4*text_id)
    with out.open("r+b") as f:
        f.truncate(64<<20)
        if not keys: write_native_event(f,game,dialogue_event(game,text_id))
    got=observe(args.mgba,out,raw,game,last_frame=1200 if keys else 600,keyframes=keys)
    result["ewram"]=got["ewram"]
    samples=reference["cases"]["original"]["samples"]
    result["changed_frames"]=[n for n,(colors,digest) in got["samples"].items()
                              if colors>=3 and samples[str(n)][0]>=3 and digest!=samples[str(n)][1]]
    if action=="PNG import": result["imported_png_sha256"]=sha(Path(str(out)+".png"))
    result["undo_redo_verified"]=Path(str(out)+".undo").exists()
    result["passed"]=bool(action=="PNG import" and (args.item or result["changed_frames"]) and int(got["ewram"],16)
                          and actual==BUS+glyph and preview_matches and result["undo_redo_verified"]
                          and result["packed_bitmap_matches"] and result["unrelated_bytes_preserved"]
                          and result["prior_header"]==result["saved_header"] and sha(args.rom)==fingerprint)


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    for name in ("exe","rom","mgba","reference","report","runner"):
        ap.add_argument("--"+name,required=name!="runner",type=lambda s:Path(s).resolve())
    ap.add_argument("--linear",action="store_true")
    ap.add_argument("--item",action="store_true")
    ap.add_argument("--boundaries",action="store_true")
    args=ap.parse_args()
    result=dict(passed=False,exe_sha256=sha(args.exe),original_sha256=sha(args.rom),linear=args.linear,item=args.item)
    try:
        with test_directory(args.report.parent,"zh-editor-") as folder:
            check(args,folder,result)
    except Exception as error:
        result["error"]=str(error)
        raise
    finally:
        args.report.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    raise SystemExit(0 if result["passed"] else 1)
