"""Retest local hacks using the published WinForms probe and the packaged converter and GDB target."""
import argparse
import collections
import concurrent.futures
import json
from pathlib import Path
import re
import shutil
import socket
import struct
import subprocess
import tempfile
import time

from corpus_checks import HEADERS, PROTECTED, digest


def save(path, value):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def release_record(work, exe, runner):
    app = exe.parent
    names = (exe.name, "FEBuilderGBA.dll", "FEBuilderGBA.Core.dll", "FEBuilderGBA64-Expand.exe",
             "tools/mGBA-rom64/mGBA.exe", "FEBuilderGBA.runtimeconfig.json")
    hashes = {name: digest(app/name) for name in names}
    for name in ("FEBuilderGBA.dll", "FEBuilderGBA.Core.dll"):
        if hashes[name] != digest(runner.parent/name):
            raise ValueError("The probe and the editor have different binaries: " + name)
    record = work/"release.json"
    if not record.exists():
        with tempfile.NamedTemporaryFile("w", dir=work, delete=False, encoding="utf-8") as file:
            json.dump(hashes, file, indent=2)
            tmp = Path(file.name)
        try:
            try:
                # On Windows rename publishes the complete file and rejects an existing target.
                tmp.rename(record)
            except FileExistsError:
                pass
        finally:
            tmp.unlink(missing_ok=True)
    if load(record) != hashes:
        raise ValueError("A different FEB release owns these receipts. Use another work directory.")
    return hashes


def edit(args, key, aliases, marked):
    receipt = args.work / "edits" / (key + ".json")
    result = {"sha256": key, "aliases": [row.get("source", row["path"]) for row in aliases],
              "size": aliases[0]["size"], "header": aliases[0]["header"]}
    if receipt.exists() and not args.retry:
        previous = load(receipt)["status"]
        if previous != "edited" or (args.work/"edited"/key/"edited.gba").is_file():
            return previous
    source = Path(aliases[0]["path"])
    if any(row["path"] in marked or PROTECTED.search(row.get("source",row["path"])) for row in aliases):
        result["status"] = "skip-protection"
    else:
        with source.open("rb") as stream:
            stream.seek(0xac)
            header = stream.read(6)
        if header not in HEADERS or not HEADERS[header] <= result["size"] <= 64 << 20:
            result["status"] = "skip-unsupported"
        else:
            folder = args.work / "edited" / key
            folder.mkdir(exist_ok=True)
            out = folder / "edited.gba"
            with tempfile.TemporaryDirectory(dir=args.work / "scratch") as td:
                stage = Path(td) / "source.gba"
                shutil.copyfile(source, stage)
                if digest(stage) != key:
                    raise ValueError("Inventory changed: " + str(source))
                try:
                    run = subprocess.run([args.runner, "real-edit", args.exe, stage, out],
                        cwd=args.exe.parent, capture_output=True, stdin=subprocess.DEVNULL, timeout=args.timeout)
                    stdout = run.stdout.decode("utf-8","replace").splitlines()
                    marker = next((line[8:] for line in stdout if line.startswith("EDIT_OK ")), None)
                    if run.returncode == 0 and marker:
                        result.update(status="edited", edit=json.loads(marker), saved_sha256=digest(out))
                    else:
                        message = run.stderr.decode("utf-8","replace")[-7000:]
                        result.update(status="failed-edit" if "ADMITTED" in stdout else
                            ("editor-unavailable" if "OPENED" in stdout else "open-unavailable"),
                            error=message, exit=run.returncode)
                except subprocess.TimeoutExpired as exc:
                    stdout = exc.stdout or b""
                    result.update(status="timeout-after-open" if b"OPENED" in stdout else "open-timeout",
                                  error=stdout[-750:].decode("utf-8","replace"))
                if digest(stage) != key or digest(source) != key:
                    raise ValueError("Input integrity check failed: " + str(source))
                result["source_unchanged"] = True
    save(receipt,result)
    return result["status"]


def debug(args, key, row):
    receipt = args.work / "debug" / (key + ".json")
    if receipt.exists() and not args.retry:
        return load(receipt)["status"]
    saved = args.work / "edited" / key / "edited.gba"
    result = {"sha256": key, "saved_sha256": row["saved_sha256"]}
    pidfile = saved.parent / "pid"
    stop = saved.parent / "pid.stop"
    for marker in (pidfile, stop):
        marker.unlink(missing_ok=True)
    if digest(saved) != row["saved_sha256"]: raise ValueError("Edited image changed")
    info = row["edit"]
    with saved.open("rb") as stream:
        reset, = struct.unpack("<I", stream.read(4))
    # Explicit signed displacement, in ARM state; select the actual cartridge entry otherwise.
    branch = reset & 0x00ffffff
    entry = 8 + ((branch if branch < 0x800000 else branch - 0x1000000) * 4) if reset >> 24 == 0xea else 0
    addr = 0x08000000 + (entry if 0 <= entry < saved.stat().st_size else 0)
    commands = ["set pagination off","set confirm off","set architecture armv4t","set remotetimeout 5",
        "target remote 127.0.0.1:2345",f"hbreak *{addr:#x}","continue",'printf "HIT %x\\n", $pc',
        "delete breakpoints","stepi",'printf "STEP %x\\n", $pc']
    regions = {"text": (info["at"],min(64,info["size"])), "pointer":(info["slot"],4),
               "end":(0x03fffff8,8),"mirror":(0x01fffffc,4)}
    for tag,(off,n) in regions.items():
        commands.append(f"dump binary memory {tag}.bin {0x08000000+off:#x} {0x08000000+off+n:#x}")
    commands.append("disconnect")
    script = saved.parent / "read.gdb"
    script.write_text("\n".join(commands)+"\n",encoding="ascii")
    host = None
    try:
        with socket.socket() as port:
            port.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            port.bind(("127.0.0.1",2345))
        with (saved.parent / "debug.log").open("wb") as log:
            host = subprocess.Popen([args.runner,"real-debug",args.exe,saved,pidfile],cwd=args.exe.parent,
                                   stdout=log,stderr=subprocess.STDOUT,stdin=subprocess.DEVNULL)
            deadline=time.monotonic()+65
            while not pidfile.is_file() or not pidfile.stat().st_size:
                if host.poll() is not None or time.monotonic()>deadline:raise RuntimeError("FEB debugger launch failed")
                time.sleep(.075)
            pid=int(pidfile.read_text())
            while True:
                ports=subprocess.check_output(["netstat","-ano","-p","tcp"]).decode(errors="replace")
                if re.search(r":2345\s+\S+\s+\S+\s+"+str(pid)+r"\s*$",ports,re.M):break
                if host.poll() is not None or time.monotonic()>deadline:raise RuntimeError("GDB listener PID differs")
                time.sleep(.1)
            gdb=subprocess.run([args.gdb,"-nx","-batch","-x",script.name],cwd=saved.parent,
                               capture_output=True,timeout=30)
            output=(gdb.stdout+gdb.stderr).decode(errors="replace")
            hit=re.search(r"^HIT ([0-9a-f]+)",output,re.M)
            step=re.search(r"^STEP ([0-9a-f]+)",output,re.M)
            if gdb.returncode or not hit or int(hit[1],16)!=addr or not step or int(step[1],16)==addr:
                raise ValueError("Native breakpoint/step failed: "+output[-1200:])
            reads={}
            with saved.open("rb") as stream:
                for tag,(off,n) in regions.items():
                    data=(saved.parent/(tag+".bin")).read_bytes()
                    stream.seek(off)
                    if data!=stream.read(n):raise ValueError("Debugger read differs at "+tag)
                    reads[tag]=data.hex()
            if reads["end"][-8:]==reads["mirror"]:raise ValueError("High window mirrored the low one")
            session_image=saved.with_suffix(".emulator2.gba")
            if digest(session_image)!=row["saved_sha256"]:raise ValueError("FEB debug session image differs")
            result.update(status="passed",entry=hex(addr),step=hex(int(step[1],16)),reads=reads)
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError) as exc:
        result.update(status="failed-debug",error=str(exc))
    finally:
        stop.touch()
        if host is not None:
            try: host.wait(timeout=8)
            except subprocess.TimeoutExpired:
                subprocess.run(["taskkill","/F","/T","/PID",str(host.pid)],capture_output=True)
                host.wait(timeout=10)
        if digest(saved)!=row["saved_sha256"]:raise ValueError("Debugger changed saved image")
        # Exports belong to this individual test and can be recreated by FEB from edited.gba.
        saved.with_suffix(".emulator2.gba").unlink(missing_ok=True)
    save(receipt,result)
    return result["status"]


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode",choices=["edit","debug"])
    for name in ("inventory","exe","runner","work","gdb"):
        p.add_argument("--"+name,type=lambda path:Path(path).resolve(),required=True)
    p.add_argument("--jobs",type=int,default=2)
    p.add_argument("--timeout",type=int,default=115)
    p.add_argument("--retry",action="store_true")
    p.add_argument("--hash",action="append")
    args=p.parse_args()
    for path in ("edits","debug","edited","scratch"):
        (args.work/path).mkdir(exist_ok=True,parents=True)
    release_record(args.work, args.exe, args.runner)
    index=load(args.inventory/"index.json")
    groups=collections.defaultdict(list)
    for row in index["items"]+load(args.inventory/"archives.json")["members"]:
        groups[row["sha256"]].append(row)
    keys=args.hash or sorted(groups,key=lambda k:(groups[k][0]["size"] <= (32<<20),k))
    marks={p for p,_ in index["skips"]}
    counts=collections.Counter()
    if args.mode=="edit":
        with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
            futures=[pool.submit(edit,args,k,groups[k],marks) for k in keys]
            for i,f in enumerate(concurrent.futures.as_completed(futures),1):
                counts[f.result()]+=1
                if i%25==0:print(i,dict(counts),flush=True)
    else:
        pending=set(keys)
        while pending:
            ready=[k for k in keys if k in pending and (args.work/"edits"/(k+".json")).exists()]
            if not ready:
                time.sleep(1)
                continue
            for k in ready:
                row=load(args.work/"edits"/(k+".json"))
                if row["status"]=="edited":
                    counts[debug(args,k,row)]+=1
                    if sum(counts.values())%25==0: print(dict(counts),flush=True)
                pending.remove(k)
    print(dict(counts),flush=True)

if __name__=="__main__":main()
