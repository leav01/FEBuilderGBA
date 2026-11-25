"""Verify a relocated main portrait through the original game's dialogue renderer."""
import argparse
import json
from pathlib import Path
import shutil
import struct

from PIL import Image, ImageChops
from debug_checks import write_native_event
from dialogue_checks import DIALOGUES, dialogue_event, observe, read_text
from rebuild_checks import BUS, TABLES, filled_image, lz_size, word
from run_checks import MIB, build_library, run_case, sha, test_directory


FACES = {"FE6J":0xd7, "FE7J":0x16, "FE7U":0x16, "FE8J":0x42, "FE8U":0x42}


def check(args, work, result):
    fingerprint = sha(args.rom)
    originals = json.loads(Path(__file__).with_name("fixtures.json").read_text())["originals"]
    game = next(row["game"] for row in originals if row["sha256"] == fingerprint)
    base = args.rom.read_bytes()
    portrait_root, stride, _, text_root = TABLES[game]
    face = FACES[game]
    slot = word(base, portrait_root) - BUS + stride*face
    old = word(base, slot) - BUS
    text_id = DIALOGUES[game][0]
    _, raw = read_text(base, game, word(base,text_root)-BUS+4*text_id)
    if bytes([0x10,face,1]) not in raw:
        raise ValueError("Dialogue does not load the selected face")
    if base[old] == 0x10:
        length = word(base,old) >> 8
        sheet = base[old:old+lz_size(base,old)]
        changed = filled_image(b"\x24",length)
    else:
        if word(base,old) != 0x100400:
            raise ValueError("Unknown raw sheet layout")
        sheet = base[old:old+4100]
        changed = sheet[:4] + b"\x24"*4096
    runner = args.runner or work/"PortraitTests.dll"
    if not args.runner:
        build_library(runner,args.exe)
    result.update(game=game, original_sha256=fingerprint, face=hex(face), slot=hex(BUS+slot),
                  dialogue_id=hex(text_id), cases={})
    captures = {}
    for name,target,data in (("original",old,sheet),("relocated",0x02037000,sheet),
                             ("second",0x03018000,sheet),("alternate",0x03018000,changed)):
        source, saved = work/(name+"-input.gba"), work/(name+".gba")
        shutil.copyfile(args.rom,source)
        with source.open("r+b") as f:
            f.truncate(max(40*MIB,target+len(data)))
            write_native_event(f,game,dialogue_event(game,text_id))
            if target != old:
                f.seek(slot)
                f.write(struct.pack("<I",BUS+target))
                f.seek(target)
                f.write(data)
        proc = run_case(runner,"save-fixture",source,saved,args.exe)
        if proc.returncode or saved.stat().st_size != 64*MIB:
            raise RuntimeError("FEB did not save the portrait project")
        observation = observe(args.mgba,saved,raw,game,last_frame=600)
        if int(observation["ewram"],16) == 0:
            raise ValueError("Game did not decode the matching dialogue")
        captures[name] = observation["samples"]
        result["cases"][name] = dict(pointer=hex(BUS+target), stored_bytes=len(data), rom_sha256=sha(saved))
    original = captures["original"]
    if original != captures["relocated"] or original != captures["second"]:
        raise ValueError("Game frames changed after moving the same portrait")
    changes = []
    for n in original:
        if original[n] == captures["alternate"][n]: continue
        with Image.open(work/f"original.png{n}.png") as before, Image.open(work/f"alternate.png{n}.png") as after:
            diff = ImageChops.difference(before.convert("RGB"),after.convert("RGB"))
            pixels = sum(count for count,color in diff.getcolors(diff.width*diff.height) if any(color))
            changes.append((pixels,n,diff.getbbox()))
    if not changes or max(changes)[0] < 64:
        raise ValueError("Changing the selected portrait produced less than one tile of visible differences")
    pixels,frame,bounds = max(changes)
    result.update(frame=frame,changed_pixels=pixels,changed_bounds=bounds)
    for name in captures:
        result["cases"][name]["screen_sha256"] = captures[name][frame][1]
    if sha(args.rom) != fingerprint:
        raise ValueError("Original ROM changed")
    result["passed"] = True


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    for name in ("exe","rom","mgba","report","runner"):
        ap.add_argument("--"+name,required=name!="runner",type=lambda s:Path(s).resolve())
    args = ap.parse_args()
    result = dict(passed=False,exe_sha256=sha(args.exe),mgba_sha256=sha(args.mgba))
    try:
        with test_directory(args.exe.parent,"feb-portrait-") as work:
            check(args,work,result)
    finally:
        args.report.write_text(json.dumps(result,indent=2)+"\n",encoding="utf-8")
