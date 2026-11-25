"""Use the detailed menu's debugger action with actual FE projects and verify the GDB target."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import socket
import struct
import subprocess
import time

from run_checks import MIB, build_library, runner_command, sha, test_directory
from debug_checks import GAMECTRL


BUS = 0x08000000
PORTRAIT_PROJECT = "fbd4c4d9b3f7a1e14669618b3b3887e28a94d084fbd9ccd4766086148a6adf08"

def matching_elf(path, rom):
    """Check the ELF's ROM-mapped ARM code sections before using its symbol addresses."""
    data = path.read_bytes()
    if len(data)<52 or data[:6]!=b"\x7fELF\x01\x01":
        raise ValueError("Expected a little-endian ELF32 executable")
    kind,machine = struct.unpack_from("<HH",data,16)
    table, = struct.unpack_from("<I",data,32)
    stride,count = struct.unpack_from("<HH",data,46)
    if (kind,machine)!=(2,40) or stride<40 or not count or table+count*stride>len(data):
        raise ValueError("Invalid ARM executable or section table")
    sections=[]
    symbols=False
    for i in range(count):
        _,typ,flags,addr,offset,size,_,_,_,entsize=struct.unpack_from("<10I",data,table+i*stride)
        if typ in (2,11) and entsize==16 and size>=32 and offset+size<=len(data):
            symbols=True
        if typ!=1 or flags&6!=6 or not size or not BUS<=addr<BUS+64*MIB:
            continue
        start=addr-BUS
        if offset+size>len(data) or start+size>len(rom) or data[offset:offset+size]!=rom[start:start+size]:
            raise ValueError(f"ELF code differs from the ROM at {addr:#010x}")
        sections.append(dict(address=hex(addr),bytes=size))
    if not sections or not symbols:
        raise ValueError("ELF lacks matching ROM code or a symbol table")
    return dict(filename=path.name,sha256=sha(path),matched_rom_code_sections=sections)


def find_entry_symbol(elf,arm_bin,address,sections):
    if not any(int(s["address"],16)<=address<int(s["address"],16)+s["bytes"] for s in sections):
        return None
    records=subprocess.check_output([arm_bin/"arm-none-eabi-nm.exe","--numeric-sort","--defined-only",elf],text=True)
    for line in records.splitlines():
        match=re.fullmatch(r"([0-9a-fA-F]+) T ([A-Za-z_][A-Za-z0-9_]*)",line)
        if match and (int(match[1],16) & ~1) == address:
            return match[2]
    return None


def check(args, work, result):
    original = args.rom.read_bytes()
    digest = hashlib.sha256(original).hexdigest()
    headers=(b"AFEJ",b"AE7E",b"AE7J",b"BE8E",b"BE8J") if args.corpus_report else (b"BE8E",b"BE8J")
    if len(original)>64*MIB or original[0xac:0xb0] not in headers:
        raise ValueError("Unexpected project header or capacity")
    reset, = struct.unpack_from("<I", original)
    if reset >> 24 != 0xea:
        raise ValueError("Expected an ARM B at cartridge reset")
    entry = 8 + ((reset & 0xffffff) << 2)
    if not 0 <= entry < len(original)-16:
        raise ValueError("Invalid project entry")
    rom = work/"project.gba"
    rom.write_bytes(original)
    if len(original)<=32*MIB:
        with rom.open("ab") as f:
            f.write(b"\xff"*(40*MIB-len(original)))
    expected = hashlib.sha256(original)
    expected.update(b"\xff"*(64*MIB-len(original)))
    regions={"entry":(entry,16),"header":(0xa0,32)}
    if args.corpus_report:
        native=json.loads(args.corpus_report.read_text(encoding="utf8"))
        stage=native["stages"]["end-bank"]
        if (not native["passed"] or not stage["matched_live_proc_frames"] or native["exe_sha256"]!=sha(args.exe)
                or native["mgba_sha256"]!=sha(args.mgba) or stage["exported_rom_sha256"]!=digest or len(original)!=64*MIB):
            raise ValueError("The native game report does not identify this exported project")
        target=int(stage["target"],16)
        regions["gamectrl"]=(target-BUS,GAMECTRL[native["game"]][1])
        regions["end_of_rom"]=(64*MIB-4,4)
        for i,pointer in enumerate(native["referenced_slots"]):
            field=int(pointer,16)-BUS
            if struct.unpack_from("<I",original,field)[0]!=target:raise ValueError("GAMECTRL reference differs")
            regions["gamectrl_pointer_"+str(i)]=(field,4)
    if digest == PORTRAIT_PROJECT:
        slot = 0x8acc34
        high, = struct.unpack_from("<I",original,slot)
        if high != 0x0a047f18:
            raise ValueError("Portrait metadata differs")
        regions.update(portrait_slot=(slot,4), portrait=(high-BUS,4100))
    result.update(project_sha256=digest,input_size=len(original),linear_copy_size=rom.stat().st_size,
                  entry=hex(BUS+entry),symbol_file=None)
    entry_name=None
    if args.elf:
        result["symbol_file"]=matching_elf(args.elf,original)
        entry_name=find_entry_symbol(args.elf,args.arm_bin,BUS+entry,result["symbol_file"]["matched_rom_code_sections"])
        result["entry_symbol"]=entry_name
        for i,section in enumerate(result["symbol_file"]["matched_rom_code_sections"]):
            regions["elf_section_"+str(i)]=(int(section["address"],16)-BUS,section["bytes"])
    library = args.runner or work/"ProjectTests.dll"
    if not args.runner: build_library(library,args.exe)
    pidfile=work/"mgba.pid"
    deadline=time.monotonic()+90
    while True:
        try:
            with socket.socket() as port:
                port.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
                port.bind(("127.0.0.1",2345))
            break
        except OSError as error:
            if getattr(error,"winerror",None)!=10048 or time.monotonic()>=deadline: raise
            time.sleep(.5)
    with (work/"host.log").open("wb") as log:
        host=subprocess.Popen(runner_command(library,"project-debugger",rom,pidfile,args.exe,args.mgba),
                              cwd=args.exe.parent,stdout=log,stderr=subprocess.STDOUT)
        try:
            end=time.monotonic()+65
            while not pidfile.exists() or not pidfile.stat().st_size:
                if host.poll() is not None or time.monotonic()>end:
                    raise RuntimeError("The detailed menu did not register mGBA")
                time.sleep(.1)
            pid=int(pidfile.read_text())
            while True:
                ports=subprocess.check_output(["netstat","-ano","-p","tcp"]).decode(errors="replace").splitlines()
                if any(re.search(r":2345\s+\S+\s+\S+\s+"+str(pid)+r"\s*$",line) for line in ports): break
                if host.poll() is not None or time.monotonic()>end: raise RuntimeError("GDB port owner differs")
                time.sleep(.2)
            target=entry_name or f"{BUS+entry:#x}"
            commands=["set pagination off","set confirm off","set architecture armv4t","set remotetimeout 6",
                      "target remote 127.0.0.1:2345","hbreak *"+target,"continue",
                      'printf "HIT %x\\n", $pc',"delete breakpoints","x/2i $pc","stepi",'printf "STEP %x\\n", $pc']
            for key,(offset,size) in regions.items():
                commands.append(f"dump binary memory {key}.bin {BUS+offset:#x} {BUS+offset+size:#x}")
            commands.append("disconnect")
            script=work/"commands.gdb"
            script.write_text("\n".join(commands)+"\n",encoding="ascii")
            elf=[args.elf] if args.elf else []
            proc=subprocess.run([args.arm_bin/"arm-none-eabi-gdb.exe","-nx","-batch","-x",script.name,*elf],
                                cwd=work,capture_output=True,timeout=40)
            output=(proc.stdout+proc.stderr).decode(errors="replace").replace("\r\n","\n")
            result["gdb_output"]=output
            step=re.search(r"^STEP ([0-9a-f]+)$",output,re.M)
            if proc.returncode or f"HIT {BUS+entry:x}" not in output or not step or int(step[1],16)==BUS+entry:
                raise RuntimeError("The project's reset target did not execute under GDB")
            if entry_name and not re.search(r"\b"+re.escape(entry_name)+r"\b",output):
                raise ValueError("GDB did not resolve the selected entry symbol")
            if original[entry:entry+4]==bytes.fromhex("1200a0e3") and int(step[1],16)!=BUS+entry+4:
                raise RuntimeError("The reset MOV instruction did not advance by four bytes")
            result["reads"]={}
            for key,(offset,size) in regions.items():
                data=(work/(key+".bin")).read_bytes()
                if data!=original[offset:offset+size]: raise ValueError("Different cartridge bytes in "+key)
                result["reads"][key]=dict(address=hex(BUS+offset),bytes=size,sha256=hashlib.sha256(data).hexdigest())
            result["emulator_copy_sha256"]=sha(work/"project.emulator2.gba")
            if result["emulator_copy_sha256"]!=expected.hexdigest() or sha(args.rom)!=digest:
                raise ValueError("Project or emulator copy differs")
        finally:
            (work/"mgba.pid.stop").touch()
            try: host.wait(timeout=20)
            except subprocess.TimeoutExpired:
                subprocess.run(["taskkill","/F","/T","/PID",str(host.pid)],capture_output=True)
                host.wait(timeout=10)
            log.flush()
            if host.returncode or not pidfile.exists():
                result["launch_log"]=(work/"host.log").read_bytes().decode(errors="replace")[-2200:]
        if host.returncode: raise RuntimeError("Project menu test failed")
    result["passed"]=True


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    for name in ("exe","rom","mgba","arm-bin","runner","report"):
        ap.add_argument("--"+name,required=name!="runner",type=lambda s:Path(s).resolve())
    ap.add_argument("--elf",type=lambda s:Path(s).resolve(),help="Matching unstripped project ELF")
    ap.add_argument("--corpus-report",type=Path,help="Matching native report for a 64 MiB template with relocated GAMECTRL")
    args=ap.parse_args()
    result=dict(exe_sha256=sha(args.exe),mgba_sha256=sha(args.mgba),passed=False)
    try:
        with test_directory(args.exe.parent,"feb-project-debug-") as work:
            check(args,work,result)
    except Exception as exc:
        result["error"]=str(exc)
        raise
    finally:
        args.report.write_text(json.dumps(result,indent=2)+"\n",encoding="utf-8")
