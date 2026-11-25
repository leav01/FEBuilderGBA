"""Relocate real shops twice, edit through ItemShopForm and verify the saved stock and terminator."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import struct

from run_checks import build_library, run_case, sha, test_directory

BUS = 0x08000000


def check(args, work, result):
    bases=json.loads(Path(__file__).with_name("fixtures.json").read_text(encoding="utf-8"))["originals"]
    game=next(r["game"] for r in bases if r["sha256"]==result["original_sha256"])
    runner=args.runner or work/"ShopTests.dll"
    if not args.runner: build_library(runner,args.exe)
    def invoke(mode, source, output):
        proc=run_case(runner,mode,source,output,args.exe)
        if proc.returncode:
            raise RuntimeError((proc.stdout+proc.stderr).decode("utf-8",errors="replace")[-2500:])
        return output.read_text(encoding="utf-8-sig").splitlines()
    source=work/"stock.gba"
    shutil.copyfile(args.rom,source)
    slots=dict((name,int(field,16)) for name,field in
               (row.split("\t") for row in invoke("shop-find",source,work/"found.tsv")))
    kinds={s.split("-")[0] for s in slots}
    expected={"chapter"}
    if not game.startswith("FE7"): expected.add("preparation")
    if game.startswith("FE8"): expected.add("world")
    if kinds!=expected or len(slots)!=len(set(slots.values())): raise ValueError(f"Unexpected shop list: {slots}")
    result.update(game=game,stages=[])
    for stage,start in enumerate((0x02030000,0x03040000),1):
        previous=source.read_bytes()
        expected_rom=bytearray(previous)
        if stage==1: expected_rom.extend(bytes((64<<20)-len(previous)))
        items=[]
        for i,(name,slot) in enumerate(slots.items()):
            old=struct.unpack_from("<I",previous,slot)[0]-BUS
            if not 0<=old<len(previous)-1: raise ValueError("Invalid stock pointer")
            end=old
            while end+2<=len(previous) and previous[end]:
                end+=2
                if end-old>512: raise ValueError("Unbounded shop list")
            if end==old or previous[end:end+2]!=b"\0\0": raise ValueError("Invalid shop terminator")
            addr=start+i*0x1000
            stock=previous[old:end]+bytes([4,0,0,0])
            struct.pack_into("<I",expected_rom,slot,BUS+addr)
            expected_rom[addr:addr+len(stock)]=stock
            items.append(dict(kind=name,slot=f"{slot:08X}",old=f"{old:08X}",address=f"{addr:08X}",count=len(stock)//2-1))
        source=work/f"moved-{stage}.gba"
        source.write_bytes(expected_rom)
        before=sha(source)
        manifest="".join(f"{s['kind']}\t{s['slot']}\t{s['address']}\t{s['count']}\n" for s in items)
        fields=[]
        for mode in ("shop-write","shop-reopen"):
            output=work/f"{mode}-{stage}.tsv"
            Path(str(output)+".slots").write_text(manifest,encoding="ascii")
            rows=invoke(mode,source,output)
            if mode=="shop-write":
                if sha(source)!=before: raise ValueError("Editor overwrote test input")
                fields=rows
                source=Path(str(output)+".gba")
                for s in items:
                    expected_rom[int(s["address"],16)+2*(s["count"]-1)]=1
                if sha(source)!=hashlib.sha256(expected_rom).hexdigest(): raise ValueError("Unexpected saved shop bytes")
            elif rows!=fields or any(not r.endswith("\t1") for r in rows):
                raise ValueError("Reopened fields differ")
        result["stages"].append(dict(shops=items,bytes=len(expected_rom),sha256=sha(source)))
    result["passed"]=sha(args.rom)==result["original_sha256"]


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ("exe","rom","runner","report"):
        parser.add_argument("--"+name,type=lambda p:Path(p).resolve(),required=name!="runner")
    args=parser.parse_args()
    result=dict(exe_sha256=sha(args.exe),original_sha256=sha(args.rom),passed=False)
    try:
        with test_directory(args.exe.parent,"feb-shops-") as work: check(args,work,result)
    except Exception as exc:
        result["error"]=str(exc)
        raise
    finally:
        args.report.write_text(json.dumps(result,indent=2)+"\n",encoding="utf-8")
