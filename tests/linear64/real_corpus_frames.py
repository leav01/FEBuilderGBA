"""Compare native mGBA frames and all expanded ROM bytes against each unmodified hack."""
import argparse
import collections
import concurrent.futures
import hashlib
from pathlib import Path
import shutil
import struct
import tempfile
import time

from corpus_native_checks import boot
from real_corpus_checks import digest, load, save


def check(args, key, source, row):
    receipt=args.work/"frames"/(key+".json")
    if receipt.exists() and not args.retry:return load(receipt)["status"]
    saved=args.work/"edited"/key/"edited.gba"
    result={"sha256":key}
    try:
        with tempfile.TemporaryDirectory(dir=args.work/"scratch") as temp:
            directory=Path(temp)
            baseline=directory/"original.gba"
            shutil.copyfile(source,baseline)
            edited=directory/"expanded.gba"
            shutil.copyfile(saved,edited)
            data=bytearray(baseline.read_bytes())
            if hashlib.sha256(data).hexdigest()!=key:raise ValueError("Baseline fingerprint differs")
            data.extend(b"\xff"* ((64<<20)-len(data)))
            e=row["edit"]
            old=(e["originalWord"] & 0x7fffffff)-0x08000000
            data[e["at"]:e["at"]+e["size"]]=data[old:old+e["size"]]
            struct.pack_into("<I",data,e["slot"],(e["originalWord"]&0x80000000)|(0x08000000+e["at"]))
            struct.pack_into("<II",data,0x03fffff8,0x0bfffffc,e["marker"])
            expected=hashlib.sha256(data).hexdigest()
            del data
            if expected!=row["saved_sha256"] or expected!=digest(edited):
                raise ValueError("64 MiB output differs from the independently constructed expected image")
            result["exact_image"]=True
            before=boot(args.mgba,baseline,0,0,args.frames)
            after=boot(args.mgba,edited,0,0,args.frames)
            result.update(before=before,after=after)
            if [x["pixels"] for x in before]!=[x["pixels"] for x in after]:
                raise ValueError("Native startup frames differ")
            if not all(int(x["tail"],16)==e["marker"] and int(x["mirror"],16)==(e["marker"]^0xffffffff) for x in after):
                raise ValueError("Native high and mirror readback differs")
            if digest(baseline)!=key or digest(edited)!=expected:raise ValueError("Boot changed the input")
            result["status"]="passed"
    except (RuntimeError,ValueError,OSError) as exc:
        result.update(status="failed-frames",error=str(exc))
    save(receipt,result)
    return result["status"]


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for key in ("mgba","work","inventory"):
        p.add_argument("--"+key,type=lambda v:Path(v).resolve(),required=True)
    p.add_argument("--jobs",type=int,default=2)
    p.add_argument("--frames",type=int,default=120)
    p.add_argument("--retry",action="store_true")
    p.add_argument("--hash",action="append")
    a=p.parse_args()
    (a.work/"frames").mkdir(exist_ok=True)
    if digest(a.mgba) != load(a.work/"release.json")["tools/mGBA-rom64/mGBA.exe"]:
        raise ValueError("Frame comparison requires the same mGBA as the debugger checks")
    rows=load(a.inventory/"index.json")["items"]+load(a.inventory/"archives.json")["members"]
    paths={}
    for r in rows:paths.setdefault(r["sha256"],Path(r["path"]))
    pending=set(a.hash or paths)
    counts=collections.Counter()
    with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
        running={}
        while pending or running:
            for fut in list(running):
                if fut.done():
                    counts[fut.result()]+=1
                    del running[fut]
                    if sum(counts.values())%25==0:print(dict(counts),flush=True)
            if len(running)<a.jobs:
                for key in sorted(pending):
                    r=a.work/"edits"/(key+".json")
                    if not r.exists():continue
                    e=load(r)
                    pending.remove(key)
                    if e["status"]=="edited":
                        running[pool.submit(check,a,key,paths[key],e)]=key
                        if len(running)==a.jobs:break
            time.sleep(.15)
    print(dict(counts),flush=True)

if __name__=="__main__":main()
