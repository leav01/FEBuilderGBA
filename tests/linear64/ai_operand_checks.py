"""Exercise the actual AI parameter dialogs and verify saved script operands on disk."""
import argparse
import json
import shutil
import struct
from pathlib import Path

from run_checks import MIB, build_library, run_case, sha, test_directory


ROOTS = {"FE6J":0x5c97f8,"FE7J":0xc07cb0,"FE7U":0xb989f0,"FE8J":0x5d30ec,"FE8U":0x5a91e4}


def check(args,folder,result):
    digest=sha(args.rom)
    originals=json.loads(Path(__file__).with_name("fixtures.json").read_text())["originals"]
    game=next(x["game"] for x in originals if x["sha256"]==digest)
    source=folder/"input.gba"
    shutil.copyfile(args.rom,source)
    with source.open("r+b") as stream:
        stream.truncate(40*MIB)
    runner=args.runner or folder/"OperandTests.dll"
    if not args.runner:
        build_library(runner,args.exe)
    dest=folder/"saved.gba"
    before=sha(source)
    proc=run_case(runner,"ai-operands",source,dest,args.exe)
    result["output"]=(proc.stdout+proc.stderr).decode("utf-8",errors="replace").strip()
    if proc.returncode or dest.stat().st_size!=64*MIB or sha(source)!=before:
        raise RuntimeError(result["output"])
    dialogs=["AIUnitsForm","AITilesForm"]
    if game!="FE6J":
        dialogs.extend(["AIASMRangeForm","AIASMCoordinateForm","AIASMCALLTALKForm"])
    fields=[]
    with dest.open("rb") as stream:
        def u32(at):
            stream.seek(at)
            return struct.unpack("<I",stream.read(4))[0]
        slot=u32(ROOTS[game])-0x08000000+8
        script=u32(slot)-0x08000000
        for i,name in enumerate(dialogs):
            offset=script+16*i+(8 if i<2 else 12)
            ptr=u32(offset)
            if ptr!=0x0a624000+16*i or name not in result["output"]:
                raise ValueError("Missing high dialog operand for "+name)
            fields.append(dict(dialog=name,operand_address=hex(0x08000000+offset),target=hex(ptr)))
    result.update(game=game,base_sha256=digest,saved_sha256=sha(dest),script_slot=hex(0x08000000+slot),
                  saved_operands=fields,passed=sha(args.rom)==digest)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ("exe","rom","report","runner"):
        parser.add_argument("--"+name,required=name!="runner",type=lambda s:Path(s).resolve())
    args=parser.parse_args()
    result=dict(exe_sha256=sha(args.exe),passed=False)
    try:
        with test_directory(args.exe.parent,"feb-ai-") as folder:
            check(args,folder,result)
    finally:
        args.report.write_text(json.dumps(result,indent=2)+"\n",encoding="utf-8")
