"""Check every UTF-8 glyph link on two successively relocated copies of the supplied FE8U template."""
import argparse
import json
from pathlib import Path
import struct

from dialogue_checks import observe
from rebuild_checks import BUS, word
from run_checks import build_library, run_case, sha, test_directory


def banks(data):
    physical = {}
    links = {}
    chars = {}
    for kind, table in (("item", 0x58c7ec), ("dialogue", 0x58f6f4)):
        for bucket in range(256):
            slot = table + 4 * bucket
            first = word(data, slot)
            if first:
                links[slot] = first - BUS
            visited = set()
            ptr = first
            while ptr:
                addr = ptr - BUS
                if addr in visited or not 0 <= addr <= len(data)-72:
                    raise ValueError("Invalid UTF-8 chain at "+hex(ptr))
                visited.add(addr)
                record = data[addr:addr+72]
                key = bucket | record[4] << 8 | int.from_bytes(record[6:8], "little") << 16
                if (kind,key) in chars:
                    raise ValueError("Duplicate Unicode key in "+kind)
                chars[kind,key] = addr
                physical[addr] = bytes(record)
                ptr = word(data,addr)
    return physical,links,chars


def check(args, work, result):
    ref = json.loads(args.reference.read_text(encoding="utf-8"))
    if (not ref["passed"] or ref["rom_sha256"]!=sha(args.rom) or ref["exe_sha256"]!=sha(args.exe)
            or ref["mgba_sha256"]!=sha(args.mgba) or ref["project"]!="瓜群圣魔修改模板 v3.11"):
        raise ValueError("Wrong template or incomplete editor and game control")
    data = bytearray(args.rom.read_bytes())
    original, _, original_keys = banks(data)
    logical = {k:original[a][4:] for k,a in original_keys.items()}
    start = (int(ref["encoded_text_pointer"],16)&0x7fffffff)-BUS
    raw = bytes(data[start:data.index(0,start)])
    events = [(70,8),(210,8)]+[(n,1) for n in range(320,1191,80)]
    keys = [p for n,k in events for p in ((n,k),(n+5,0))]
    runner = work/"AllUtf8.dll"
    build_library(runner,args.exe)
    result.update(original_sha256=sha(args.rom), item_keys=sum(k[0]=="item" for k in logical),
                  dialogue_keys=sum(k[0]=="dialogue" for k in logical),physical_records=len(original),stages={})
    for label, dest in (("original", None), ("first",0x02140000), ("second",0x03140000)):
        if dest is not None:
            if len(data)<64<<20: data.extend(bytes((64<<20)-len(data)))
            records,roots,_ = banks(data)
            order=sorted(records)
            physical={a:dest+72*i for i,a in enumerate(order)}
            if any(data[dest:dest+72*len(order)]): raise ValueError("High target occupied")
            for old,new in physical.items():
                row=records[old]
                next_ptr=int.from_bytes(row[:4],"little")
                data[new:new+72]=struct.pack("<I",BUS+physical[next_ptr-BUS] if next_ptr else 0)+row[4:]
            for slot,old in roots.items(): struct.pack_into("<I",data,slot,BUS+physical[old])
        records,roots,found=banks(data)
        if {k:records[a][4:] for k,a in found.items()} != logical:
            raise ValueError("UTF-8 metrics, keys or pixels changed during relocation")
        if dest is not None and set(found.values())!=set(physical.values()):
            raise ValueError("References outside current high bank")
        rom=work/(label+".gba")
        rom.write_bytes(data)
        listing=work/(label+".txt")
        listing.write_text("".join(f"{kind} {code:x} {addr:x}\n" for (kind,code),addr in found.items()),encoding="ascii")
        verified=run_case(runner,"utf8-font-chains",rom,listing,args.exe)
        if verified.returncode: raise ValueError((verified.stdout+verified.stderr).decode(errors="replace")[-1600:])
        obs=observe(args.mgba,rom,raw,"FE8U",last_frame=1320,keyframes=keys)
        observed={str(n):list(sample) for n,sample in obs["samples"].items()}
        if not int(obs["ewram"],16) or observed!=ref["cases"]["normal"]["samples"]:
            raise ValueError("Native opening differs after complete font relocation")
        result["stages"][label]=dict(rom_sha256=sha(rom),size=len(data),first_glyph=hex(BUS+min(records)),
                                     last_glyph=hex(BUS+max(records)),head_pointers=len(roots),
                                     checked_editor_keys=len(found),matching_game_frames=len(observed),ewram=obs["ewram"])
    result["passed"]=sha(args.rom)==result["original_sha256"]


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    for name in ("rom","exe","mgba","reference","report"):
        ap.add_argument("--"+name,required=True,type=lambda s:Path(s).resolve())
    args=ap.parse_args()
    result=dict(passed=False,exe_sha256=sha(args.exe),mgba_sha256=sha(args.mgba))
    try:
        with test_directory(args.report.parent,"utf8-bank-") as work: check(args,work,result)
    except Exception as error:
        result["error"]=str(error)
        raise
    finally:
        args.report.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    raise SystemExit(0 if result["passed"] else 1)
