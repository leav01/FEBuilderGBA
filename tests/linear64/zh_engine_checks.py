"""Identify the font actually drawn in three fingerprinted Chinese translations using the original event engine."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import struct
from PIL import Image, ImageChops

from debug_checks import write_native_event
from dialogue_checks import DIALOGUES, dialogue_event, observe, read_text
from rebuild_checks import BUS, TABLES, word
from run_checks import sha, test_directory


# Embedded Thumb literal for the paired tables and the first Chinese character
# shown by the selected native dialogue, identified with the shipped .tbl.
PROFILES={
    "FE6J":("2bec6cf136bdb20f60d48dc7fa1a28c7b27a04dabc40d78ea88e4e52260677db",0x5714,0x58ef28,0x92de),
    "FE7J":("828b8bb1bff54a66b89cb1e43901d88bb783a4da6e543ac31aa6edc17e162d25",0x52f0,0xbc0698,0x8da8),
    "FE8J":("7a9477ec47be4e1cb5d0a1505eab1929b9e7622295464c3a88b919da543015d6",0x3c34,0x577ff4,0x8a80),
}


def slot(code):
    return ((code>>8)-0x81)*128+(code&0xff)-0x80


def scene(game):
    if game != "FE6J":
        return DIALOGUES[game][0], []
    keys=[]
    for frame,key in ((70,8),(210,8),(320,8),(450,1),(540,1),(630,1),(720,1),(820,8)):
        keys.extend(((frame,key),(frame+5,0)))
    return 0xa76,keys


def check(args, work, result):
    base=args.rom.read_bytes()
    digest=hashlib.sha256(base).hexdigest()
    game=next(g for g,row in PROFILES.items() if row[0]==digest)
    _,literal,bank,code=PROFILES[game]
    text_id,keyframes=scene(game)
    _,raw=read_text(base,game,word(base,TABLES[game][3])-BUS+4*text_id)
    tbl=args.tables/(game[:3]+".tbl")
    rows={}
    for line in tbl.read_text(encoding="utf-8-sig").splitlines():
        if "\t" not in line: continue
        key,value=line.split("\t",1)
        bounds=[int(k,16) for k in key.split("-")]
        for number in range(bounds[0],bounds[-1]+1):
            rows[number]=value
    if code.to_bytes(2,"big") not in raw or word(base,literal)!=bank+BUS:
        raise ValueError("The selected text or native literal differs")
    # Copy every slot addressable through the supplied code table, including its gaps.
    size=(max(slot(k) for k in rows)+1)*84
    first=0x02140000
    high=0x03140000
    template=work/"template.gba"
    with template.open("w+b") as f:
        f.write(base)
        f.truncate(64<<20)
        if game != "FE6J":
            write_native_event(f,game,dialogue_event(game,text_id))
    cases={}
    result.update(game=game,original_sha256=digest,table_sha256=sha(tbl),literal=hex(BUS+literal),
                  original_bank=hex(BUS+bank),first_high_bank=hex(BUS+first),high_bank=hex(BUS+high),copied_bytes=size,text_id=hex(text_id),
                  character=rows[code],encoded=hex(code),pair_offset=hex(84*slot(code)),cases=cases,
                  scene="new game, world map prologue" if game=="FE6J" else "original dialogue event")
    for name in ("original","first-high","high","low-edit-first","edit-first","edit-second"):
        rom=work/(name+".gba")
        shutil.copyfile(template,rom)
        if name!="original":
            with rom.open("r+b") as f:
                active = bank
                if name != "low-edit-first":
                    for target in ([first] if name=="first-high" else [first,high]):
                        f.seek(active); contents=f.read(size)
                        f.seek(target); f.write(contents)
                        f.seek(literal); f.write(struct.pack("<I",BUS+target))
                        active=target
                if "edit-" in name:
                    loc=active+84*slot(code)+(44 if name=="edit-second" else 0)+4
                    f.seek(loc)
                    before=f.read(28)
                    if not any(before): raise ValueError("Unexpected blank character")
                    f.seek(loc); f.write(bytes(28))
        obs=observe(args.mgba,rom,raw,game,last_frame=1200 if keyframes else 600,keyframes=keyframes)
        if int(obs["ewram"],16)==0: raise ValueError("Dialogue missing in "+name)
        cases[name]=obs
    original=cases["original"]["samples"]
    if original!=cases["first-high"]["samples"] or original!=cases["high"]["samples"]:
        raise ValueError("Unedited high bank changed native output")
    changed={name:[f for f in original if min(original[f][0],cases[name]["samples"][f][0])>=3
                   and original[f]!=cases[name]["samples"][f]] for name in ("edit-first","edit-second")}
    result["changed_frames"]=changed
    if cases["low-edit-first"]["samples"] != cases["edit-first"]["samples"]:
        raise ValueError("Low and high edits produced different frames")
    if not any(changed.values()) or sha(args.rom)!=digest: raise ValueError("Edited high glyph did not affect the game")
    case=next(name for name in changed if changed[name])
    frame=changed[case][-1]
    with Image.open(work/f"original.png{frame}.png") as old, Image.open(work/f"{case}.png{frame}.png") as new:
        delta=ImageChops.difference(old.convert("RGB"),new.convert("RGB"))
        result["pixel_difference"]=dict(frame=frame,bounds=delta.getbbox(),count=sum(pixel!=(0,0,0) for pixel in delta.getdata()))
        if args.screens:
            args.screens.mkdir(exist_ok=True,parents=True)
            for label,source in (("original",old),("edited",new)):
                source.save(args.screens/f"{game}-{label}.png")
    result["passed"]=True


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    for name in ("rom","mgba","tables","report"):
        ap.add_argument("--"+name,required=True,type=lambda p:Path(p).resolve())
    ap.add_argument("--screens",type=Path)
    args=ap.parse_args()
    result=dict(mgba_sha256=sha(args.mgba),passed=False)
    try:
        with test_directory(args.report.parent,"feb-zh-engine-") as work:
            check(args,work,result)
    except Exception as error:
        result["error"]=str(error)
        raise
    finally:
        args.report.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
