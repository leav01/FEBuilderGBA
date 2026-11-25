"""Compare cold boots and live native GAMECTRL pointers on normally-opened hacks and FEB-saved 64 MiB copies."""
import argparse
import collections
import concurrent.futures
import hashlib
import json
from pathlib import Path
import shutil
import struct
import subprocess
import time
from PIL import Image
from corpus_checks import records
from debug_checks import GAMECTRL
from run_checks import sha, test_directory

BUS=0x08000000
MARKER=0x36424546
GAMES={"AFEJ":"FE6J","AE7J":"FE7J","AE7E":"FE7U","BE8J":"FE8J","BE8E":"FE8U"}

def literals(data,game):
    script,size,readers=GAMECTRL[game]
    slots=set()
    for offset in readers:
        op,=struct.unpack_from("<H",data,offset)
        if op&0xf800!=0x4800:return None
        field=((offset+4)&~3)+(op&255)*4
        if struct.unpack_from("<I",data,field)[0]!=script:return None
        slots.add(field)
    start=script-BUS
    if start+size>len(data) or data[start+size-8:start+size]!=bytes(8):return None
    return script,size,sorted(slots)

def boot(mgba,rom,root,length,frames):
    log=rom.with_suffix(".log");lua=rom.with_suffix(".lua");name=rom.with_suffix("").as_posix()
    lua.write_text("""
local f=assert(io.open(%s,'w'))
local n=0
local root=%d
callbacks:add('frame', function()
 n=n+1
 if n==45 or n==135 then emu:setKeys(8) elseif n==50 or n==140 then emu:setKeys(0) end
 if n%%60~=0 or n>%d then return end
 local found,exec=0,0
 if root~=0 then
  for _,range in ipairs({{0x02000000,0x40000},{0x03000000,0x8000}}) do
   local ram=emu:readRange(range[1],range[2]);local key=string.pack('<I4',root);local first=1
   while true do
    local i=string.find(ram,key,first,true); if not i then break end
    local addr=range[1]+i-1;local cur=emu:read32(addr+4)
    if addr%%4==0 and cur>=root and cur<root+%d then found=addr;exec=cur;break end
    first=i+1
   end
   if found~=0 then break end
  end
 end
 emu:screenshot(%s..n..'.png')
 f:write(string.format('%%d %%08x %%08x %%08x %%08x\\n',n,found,exec,emu:read32(0x0bfffffc),emu:read32(0x09fffffc)))
 f:flush()
 if n==%d then f:close() end
end)
"""%(json.dumps(log.as_posix()),root,frames,length,json.dumps(name),frames),encoding="utf8")
    # The Lua source has one literal backslash in its newline escape.
    startup=subprocess.STARTUPINFO();startup.dwFlags|=subprocess.STARTF_USESHOWWINDOW
    p=subprocess.Popen([mgba,"--script",lua,rom],cwd=mgba.parent,startupinfo=startup,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        until=time.monotonic()+30+frames/25
        while True:
            rows=log.read_text().splitlines() if log.exists() else []
            if len(rows)==frames//60:break
            if p.poll() is not None or time.monotonic()>until:raise RuntimeError("No completed mGBA observations")
            time.sleep(.1)
    finally:
        if p.poll() is None:p.terminate()
        p.wait(timeout=12)
    out=[]
    for line in rows:
        n,proc,pc,tail,mirror=line.split()
        with Image.open(name+n+".png") as im:
            rgb=im.convert("RGB")
            out.append(dict(frame=int(n),proc=proc,current=pc,tail=tail,mirror=mirror,
                            colors=len(rgb.getcolors(rgb.width*rgb.height)),pixels=hashlib.sha256(rgb.tobytes()).hexdigest()))
    return out

def check(args,g,row):
    r=dict(rom_sha256=g,game=GAMES[row["header"]],original_bytes=row["size"],exe_sha256=sha(args.exe),mgba_sha256=sha(args.mgba))
    with test_directory(args.reports,"native-") as work:
        rom=work/"normal.gba";src=Path(row["path"]);shutil.copyfile(src,rom)
        data=rom.read_bytes()
        profile=literals(data,r["game"])
        old,size,slots=profile or (0,0,[])
        if len(data)>0x03ffe000:raise ValueError("ROM lacks isolated tail space")
        first=boot(args.mgba,rom,old,size,args.frames)
        stages={}
        for kind,target in (("end-bank",0x03ffe000),("first-bank",0x02140000)):
            if kind=="first-bank" and not args.both:continue
            if target<len(data):continue
            staged=work/(kind+"-input.gba");shutil.copyfile(rom,staged)
            with staged.open("r+b") as f:
                f.truncate(64<<20)
                if profile:
                    f.seek(target);f.write(data[old-BUS:old-BUS+size])
                    for field in slots:f.seek(field);f.write(struct.pack("<I",BUS+target))
                f.seek(0x03fffffc);f.write(struct.pack("<I",MARKER))
            saved=work/(kind+".gba")
            p=subprocess.run([args.runner,args.exe,staged,saved],cwd=args.exe.parent,capture_output=True,timeout=65)
            if p.returncode or saved.stat().st_size!=64<<20:raise ValueError("FEB save or byte comparison failed")
            second=boot(args.mgba,saved,BUS+target if profile else 0,size,args.frames)
            same=(len(first)==len(second)==args.frames//60 and
                  all((a["frame"],a["pixels"])==(b["frame"],b["pixels"]) for a,b in zip(first,second)))
            tail=all(int(b["tail"],16)==MARKER and b["tail"]!=b["mirror"] for b in second)
            live=[b["frame"] for a,b in zip(first,second) if int(a["proc"],16) and a["proc"]==b["proc"]
                  and int(b["current"],16)-(BUS+target)==int(a["current"],16)-old]
            active=[a["frame"] for a in first if int(a["proc"],16)]
            stages[kind]=dict(target=hex(BUS+target) if profile else None,frames=second,
                              original_live_proc_frames=active,
                              matched_pixels=same,distinct_high_tail=tail,matched_live_proc_frames=live)
            if args.export and kind=="end-bank" and same and tail and live:
                dest=args.export/g[:12]
                dest.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(saved,dest/"linear64.gba")
                n=max((v for v in second if v["frame"] in live),key=lambda v:v["colors"])["frame"]
                for label,source in (("original",rom),("linear64",saved)):
                    shutil.copyfile(source.with_name(source.stem+str(n)+".png"),dest/(label+".png"))
                stages[kind].update(exported_rom_sha256=sha(saved),exported_frame=n)
        r.update(stages=stages,original_frames=first,gamectrl_original=hex(old) if profile else None,
                 referenced_slots=[hex(BUS+p) for p in slots],source_preserved=sha(src)==g)
        r["passed"]=bool(stages and r["source_preserved"] and all(s["matched_pixels"] and s["distinct_high_tail"]
            and s["matched_live_proc_frames"]==s["original_live_proc_frames"] for s in stages.values()))
        return r

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    for arg in ("index","archives","admitted","exe","runner","mgba","reports"):
        ap.add_argument("--"+arg,required=True,type=lambda p:Path(p).resolve())
    ap.add_argument("--per-game",type=int,default=2)
    ap.add_argument("--frames",type=int,default=360)
    ap.add_argument("--both",action="store_true")
    ap.add_argument("--all",action="store_true",help="Run every admitted project, including archive-only samples")
    ap.add_argument("--project-hash",action="append",help="Select one or more admitted SHA-256s explicitly")
    ap.add_argument("--export",type=Path,help="Keep a local playable copy and two matched screenshots for an explicitly selected project")
    ap.add_argument("--jobs",type=int,default=2)
    args=ap.parse_args();args.reports.mkdir(exist_ok=True,parents=True)
    groups=records(args)
    admitted={p.stem for p in args.admitted.glob("*.json") if json.loads(p.read_text())["status"]=="passed"}
    valid=[(g,r[0]) for g,r in groups.items() if g in admitted]
    chosen={}
    for code in GAMES:
        for idx in (0,1):
            rows=[(g,r) for g,r in valid if r["header"]==code and any(x.get("root")==idx for x in groups[g])]
            for g,r in sorted(rows)[:args.per_game]:chosen[g]=r
    chosen.update((g,r) for g,r in valid if r["size"]>32<<20)
    if args.all:chosen=dict(valid)
    if args.project_hash:
        chosen={g:r for g,r in valid if g in args.project_hash}
        if set(chosen)!=set(args.project_hash):ap.error("Selected project lacks a passing editor result")
    if args.export and not args.project_hash:ap.error("Select explicit project hashes to save playable copies")
    def run(entry):
        g,r=entry;out=args.reports/(g+".json")
        if out.exists() and not args.export:
            old=json.loads(out.read_text())
            if (old["passed"] and old["exe_sha256"]==sha(args.exe) and old["mgba_sha256"]==sha(args.mgba)
                    and len(old["original_frames"])*60>=args.frames
                    and (not args.both or "first-bank" in old["stages"])):return True
        try:result=check(args,g,r)
        except Exception as e:result=dict(passed=False,rom_sha256=g,game=GAMES[r["header"]],error=str(e))
        out.write_text(json.dumps(result,indent=2)+"\n",encoding="utf8");print(r["header"],g[:10],result["passed"],result.get("error",""),flush=True)
        return result["passed"]
    with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:return int(not all(list(pool.map(run,chosen.items()))))
if __name__=="__main__":raise SystemExit(main())
