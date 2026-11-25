"""Use a real FE8U UTF-8 project to follow a Chinese glyph through both editor and game."""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import zipfile

from PIL import Image, ImageChops

from dialogue_checks import observe
from rebuild_checks import BUS, TABLES, word
from run_checks import build_library, run_case, sha, test_directory


PROJECTS = {
    "2b85397b7bea833e535466c10ff6b49537b654e9ee720a99595c121958be7b49": "FE8 大师任务汉化版 v1.0",
    "0a22240fb7d67de003f4fbd6568fc38ff25cfa42874353da99ac465ee959536a": "神圣三重奏·最终之战（全汉化）",
    "648674e077c66428c69e0b3d7547d2a3294b7c5676b938e4505e42c0555ad5c9": "瓜群圣魔修改模板 v3.11",
    "e8da06410d09b24e9f42d9edc31f6c547cf82306705cc2bbf321a2f16f0c494c": "fe8u不知名网友修改版",
}


def find_glyph(data,root,character):
    cp=ord(character)
    slot=root+4*(cp&255)
    seen=set()
    while True:
        address=word(data,slot)-BUS
        if not 0<=address<=len(data)-72 or address in seen:
            raise ValueError("Character missing from expected UTF-8 font chain")
        if (data[address+4]==(cp>>8)&255 and data[address+6:address+8]==(cp>>16).to_bytes(2,"little")):
            return slot,address
        seen.add(address)
        slot=address


def check(args,work,result):
    if zipfile.is_zipfile(args.rom):
        with zipfile.ZipFile(args.rom) as archive:
            member,=[p for p in archive.namelist() if p.lower().endswith(".gba")]
            data=archive.read(member)
    else: data=args.rom.read_bytes()
    digest=hashlib.sha256(data).hexdigest()
    if digest not in PROJECTS or data[0xac:0xb0] != b"BE8E": raise ValueError("Different project")
    if data[0x44d2:0x44d8]!=bytes.fromhex("00 00 00 4b 18 47"): raise ValueError("Different glyph hook")
    table=word(data,TABLES["FE8U"][3])-BUS
    text_id=0x8db
    ptr=word(data,table+4*text_id)
    if not ptr>>31: raise ValueError("Expected Anti-Huffman text pointer")
    start=(ptr&0x7fffffff)-BUS
    raw=data[start:data.index(0,start)]
    character="玛"
    if not raw.startswith(character.encode()): raise ValueError("Dialogue lacks chosen glyph")
    slots,low=zip(*(find_glyph(data,root,character) for root in (0x58c7ec,0x58f6f4)))
    keys=[]
    for frame,buttons in [(70,8),(210,8)]+[(n,1) for n in range(320,1191,80)]:
        keys.extend(((frame,buttons),(frame+5,0)))
    base=work/"fixture.gba"
    with base.open("wb+") as f:
        f.write(data); f.truncate(64<<20)
    candidate=base.read_bytes()
    runner=args.runner or work/"Utf8.dll"
    if not args.runner: build_library(runner,args.exe)
    result.update(project=PROJECTS[digest],rom_sha256=digest,original_bytes=len(data),text_id=hex(text_id),
                  encoded_text_pointer=hex(ptr),character=character,game="FE8U",renderer_thumb=hex(word(data,0x44d8)),
                  scene="new game, first world map narration",
                  item_and_dialogue_links=[hex(BUS+p) for p in slots],cases={})
    samples={}
    for name,offset,edit in (("normal",None,False),("normal-edit",None,True),
                             ("low",None,False),("low-edit",None,True),("first",0x02160000,False),
                             ("second",0x03160000,False),("second-edit",0x03160000,True)):
        if args.normal_control and not name.startswith("normal"): continue
        image=bytearray(data if name.startswith("normal") else candidate)
        targets=list(low) if offset is None else [offset,offset+0x100]
        if offset is not None:
            for slot,old,target in zip(slots,low,targets):
                image[target:target+72]=data[old:old+72]
                struct.pack_into("<I",image,slot,BUS+target)
        src,out=work/(name+".source.gba"),work/(name+".gba")
        src.write_bytes(image)
        Path(str(out)+".spec").write_text("\n".join([*(f"{BUS+a:08x}" for a in targets),"write" if edit else "read",character]),encoding="utf-8")
        p=run_case(runner,"utf8-project-glyph",src,out,args.exe)
        if p.returncode: raise ValueError((p.stdout+p.stderr).decode(errors="replace")[-1800:])
        if edit: image[targets[1]+5]+=3
        if sha(out)!=hashlib.sha256(image).hexdigest(): raise ValueError("Unexpected saved ROM bytes: "+name)
        last_frame=990 if PROJECTS[digest]=="fe8u不知名网友修改版" else 1320
        obs=observe(args.mgba,out,raw,"FE8U",last_frame=last_frame,keyframes=keys)
        if not int(obs["ewram"],16): raise ValueError("Native UTF-8 dialogue missing")
        samples[name]=obs.pop("samples")
        result["cases"][name]=dict(addresses=[hex(BUS+a) for a in targets],rom_sha256=sha(out),size=out.stat().st_size,
                                   samples=samples[name],widths=[image[a+5] for a in targets],**obs)
    if not args.normal_control and not (samples["normal"]==samples["low"]==samples["first"]==samples["second"]
            and samples["normal-edit"]==samples["low-edit"]==samples["second-edit"]):
        raise ValueError("UTF-8 rendering differs by address")
    edited_name="normal-edit" if args.normal_control else "second-edit"
    changes=[n for n,frame in samples["normal"].items() if frame[0]>=3 and frame!=samples[edited_name][n]]
    if changes:
        frame=changes[-1]
        with Image.open(work/f"normal.png{frame}.png") as original, Image.open(work/f"{edited_name}.png{frame}.png") as edited:
            delta=ImageChops.difference(original.convert("RGB"),edited.convert("RGB"))
            result["pixel_difference"]=dict(frame=frame,bounds=delta.getbbox(),count=sum(p!=(0,0,0) for p in delta.getdata()))
            if args.screens:
                args.screens.mkdir(parents=True,exist_ok=True)
                original.save(args.screens/"original.png")
                edited.save(args.screens/"high-edited.png")
    result.update(changed_frames=changes,passed=bool(changes and sha(args.rom)==result["input_sha256"]))


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    for name in ("rom","exe","mgba","report"):
        ap.add_argument("--"+name,required=True,type=lambda s:Path(s).resolve())
    ap.add_argument("--screens",type=Path)
    ap.add_argument("--runner",type=lambda s:Path(s).resolve())
    ap.add_argument("--normal-control",action="store_true",help="Run the two ordinary-size layouts on the upstream editor")
    args=ap.parse_args()
    result=dict(passed=False,exe_sha256=sha(args.exe),input_sha256=sha(args.rom),mgba_sha256=sha(args.mgba))
    try:
        with test_directory(args.report.parent,"utf8-project-") as work: check(args,work,result)
    except Exception as exc:
        result["error"]=str(exc)
        raise
    finally: args.report.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    raise SystemExit(0 if result["passed"] else 1)
