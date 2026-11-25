"""Compile scripts through FEB and observe nested calls and returns in the original event engine."""
import argparse
import json
import struct
import subprocess
import time
from pathlib import Path

from debug_checks import write_native_event
from run_checks import build_library, run_case, sha, test_directory


BUS = 0x08000000
SCRATCH = 0x0203fe80
TAG = 0x46454236


def observe(mgba, rom, expected, completed_values=None):
    report = rom.with_suffix(".ram")
    script = rom.with_suffix(".lua")
    script.write_text("""
local frame=0
callbacks:add('frame',function()
  frame=frame+1
  local value=emu:read8(%d)
  if (value==%d and emu:read32(%d)==%d) or frame==600 then
    local f=assert(io.open(%s,'w'))
    f:write(string.format('%%d %%d %%08X %%08X',frame,value,emu:readRegister('pc'),emu:read32(%d)))
    f:close()
  end
end)
""" % (SCRATCH,expected,SCRATCH+4,TAG,json.dumps(report.as_posix()),SCRATCH+4),encoding="utf-8")
    startup=subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    proc=subprocess.Popen([mgba,"--script",script,rom],cwd=mgba.parent,startupinfo=startup,
                          stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        deadline=time.monotonic()+75
        while not report.exists() or not report.stat().st_size:
            if proc.poll() is not None or time.monotonic()>deadline: raise TimeoutError("Event marker not observed")
            time.sleep(.05)
        frame,value,pc,tag=report.read_text().split()
        accepted = completed_values if completed_values is not None else (expected,)
        if int(value) not in accepted or int(tag,16)!=TAG: raise ValueError(f"Unexpected event marker {value}/{tag} at frame {frame}, PC {pc}")
        return dict(frame=int(frame), value=int(value), pc=pc)
    finally:
        if proc.poll() is None: proc.terminate()
        proc.wait(timeout=12)


def check(args, work, result):
    catalog=json.loads(Path(__file__).with_name("fixtures.json").read_text(encoding="utf-8"))
    game=next(g["game"] for g in catalog["originals"] if g["sha256"]==result["original_sha256"])
    asm={"FE6J":0x17,"FE7J":0x3d,"FE7U":0x3f,"FE8J":0x0d40,"FE8U":0x0d40}[game]
    call={"FE7J":0xcc,"FE7U":0xcb,"FE8J":0x0a40,"FE8U":0x0a40}.get(game)
    end=struct.pack("<I",0x120) if game.startswith("FE8") else struct.pack("<II",6 if game=="FE6J" else 10,0)
    runner=args.runner or work/"Events.dll"
    if not args.runner: build_library(runner,args.exe)
    layouts = [("first",2,0x02012000,0x01100000,0x03024000),("second",1,0x03012000,0x02180000,0x01108000)]
    if game.startswith("FE7"):
        layouts += [("nested-low",2,0x01100000,0x01110000,0x01120000),
                    ("nested-mixed",2,0x02012000,0x01100000,0x03024000)]
    for stage, digit,root,middle,leaf in layouts:
        source,output=work/f"input-{stage}.gba",work/f"saved-{stage}.gba"
        funcs = ([0x01140000,0x01140020,0x01140040,0x01140060] if stage=="nested-low"
                 else [0x01140000,0x02056000,0x01140040,0x03056000])
        asmc=lambda index: struct.pack("<II",asm,BUS+funcs[index]+1)
        if game.startswith("FE7") and not stage.startswith("nested"):
            sections={root:[asmc(0),struct.pack("<II",call,BUS+middle),struct.pack("<II",call,BUS+leaf),asmc(3),end],
                      middle:[asmc(1),end],leaf:[asmc(2),end]}
        elif call:
            sections={root:[asmc(0),struct.pack("<II",call,BUS+middle),asmc(3),end],
                      middle:[struct.pack("<II",call,BUS+leaf),asmc(2),end],
                      leaf:[asmc(1),end]}
        else:
            sections={root:[asmc(i) for i in range(4)]+[end]}
        source.write_bytes(args.rom.read_bytes())
        with source.open("r+b") as f:
            f.truncate(64<<20)
            write_native_event(f,game,b"")
            f.seek(0x02011008)
            f.write(struct.pack("<I", BUS+root))
            for index,(pos,number) in enumerate(zip(funcs,(0,1,digit,3))):
                f.seek(pos)
                if index==0:
                    f.write(struct.pack("<6H2I",0x4802,0x4903,0x6041,0x2100,0x7001,0x4770,SCRATCH,TAG))
                else:
                    f.write(struct.pack("<8HI",0x4803,0x7801,0x0089,0x3100+number,
                                        0x7001,0x2000,0x4770,0x46c0,SCRATCH))
        before=sha(source)
        names=[]
        for offset,lines in sections.items():
            name=f"{offset:08X}"
            (work/(name+".txt")).write_text("\n".join(b.hex() for b in lines),encoding="ascii")
            names.append(name)
        Path(str(output)+".events").write_text("\n".join(names),encoding="ascii")
        proc=run_case(runner,"event-flow",source,output,args.exe)
        if proc.returncode: raise RuntimeError((proc.stdout+proc.stderr).decode("utf-8",errors="replace")[-2500:])
        decoded=Path(str(output)+".decoded").read_text(encoding="utf-8-sig").splitlines()
        commands={int(line.split("\t")[0],16):bytes.fromhex(line.split("\t")[2]) for line in decoded}
        with output.open("rb") as f:
            for offset,parts in sections.items():
                text=b"".join(parts)
                f.seek(offset)
                if f.read(len(text))!=text: raise ValueError("Compiled script differs on disk")
                pos=offset
                while pos<offset+len(text):
                    raw=commands[pos]
                    if not raw or raw!=text[pos-offset:pos-offset+len(raw)]: raise ValueError("Different decoded command")
                    pos+=len(raw)
        measured=observe(args.mgba,output,16+4*digit+3,(6,27) if stage.startswith("nested") else None)
        row=dict(root=hex(BUS+root), scripts=len(sections), instructions=decoded, marker=measured, saved_sha256=sha(output))
        if stage.startswith("nested"):
            result.setdefault("nested_controls",{})[stage]=row
        else:
            result["stages"].append(row)
        if sha(source)!=before: raise ValueError("Event source was modified")
    if game.startswith("FE7"):
        controls=result["nested_controls"]
        if controls["nested-low"]["marker"]["value"]!=controls["nested-mixed"]["marker"]["value"]:
            raise ValueError("FE7 nested event behavior differs from the low-address control")
        result["mechanism"]="successive event calls and returns"
    else:
        result["mechanism"]="nested event calls" if call else "event-to-Thumb subroutines"
    result["passed"]=sha(args.rom)==result["original_sha256"]


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    for name in ("rom","exe","mgba","runner","report"):
        ap.add_argument("--"+name,type=lambda s:Path(s).resolve(),required=name!="runner")
    args=ap.parse_args()
    result=dict(passed=False,exe_sha256=sha(args.exe),mgba_sha256=sha(args.mgba),original_sha256=sha(args.rom),stages=[])
    try:
        with test_directory(args.exe.parent,"feb-event-flow-") as folder: check(args,folder,result)
    except Exception as exc:
        result["error"]=str(exc)
        raise
    finally:
        args.report.write_text(json.dumps(result,indent=2)+"\n",encoding="utf-8")
