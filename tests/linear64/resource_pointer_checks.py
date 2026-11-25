"""Verify image, palette, event and C-string controls against the pointers in FEB's saved ROM."""
import argparse
import json
from pathlib import Path
import shutil
import struct

from run_checks import build_library, run_case, sha, test_directory


def verify(args,work,result):
    runner=args.runner or work/"PointerTests.dll"
    if not args.runner: build_library(runner,args.exe)
    for size,data in ((32<<20,0x1018000),(64<<20,0x3018000)):
        src,dst=work/"source.gba",work/"saved.gba"
        shutil.copyfile(args.rom,src)
        with src.open("r+b") as stream: stream.truncate(size)
        before=sha(src)
        proc=run_case(runner,"resource-pointers",src,dst,args.exe)
        if proc.returncode: raise RuntimeError((proc.stdout+proc.stderr).decode("utf-8",errors="replace")[-3000:])
        offsets=[data+i for i in (0,0x4000,0x5000,0x6000,0x7000)]
        with dst.open("rb") as stream:
            stream.seek(data-0x1000)
            pointers=struct.unpack("<5I",stream.read(20))
            if list(pointers)!=[0x08000000+i for i in offsets]: raise ValueError("Incorrect saved pointer")
            stream.seek(offsets[0])
            first=stream.read(0x3000)
            stream.seek(offsets[1])
            if first+stream.read(4)!=bytes((i*13+3)&255 for i in range(0x3004)):
                raise ValueError("Incorrect split image bytes")
            stream.seek(offsets[2])
            if stream.read(32)!=b"\x7c"+bytes(31): raise ValueError("Incorrect palette")
            stream.seek(offsets[4])
            if stream.read(3)!=b"AB\0": raise ValueError("Incorrect C string")
        if sha(src)!=before or dst.stat().st_size!=size: raise ValueError("Input or size changed")
        result["cases"].append(dict(bytes=size,slot=hex(data-0x1000),pointers=list(map(hex,pointers)),saved_sha256=sha(dst)))
    result["passed"]=sha(args.rom)==result["original_sha256"]


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    for name in ("rom","exe","report","runner"):
        ap.add_argument("--"+name,type=lambda v:Path(v).resolve(),required=name!="runner")
    args=ap.parse_args()
    result=dict(exe_sha256=sha(args.exe),original_sha256=sha(args.rom),cases=[],passed=False)
    try:
        with test_directory(args.exe.parent,"feb-resource-pointers-") as work: verify(args,work,result)
    except Exception as exc:
        result["error"]=str(exc)
        raise
    finally:
        args.report.write_text(json.dumps(result,indent=2)+"\n",encoding="utf-8")
