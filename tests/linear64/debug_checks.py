"""Run the FEB emulator2 launch path and check high ARM/Thumb execution using GNU GDB."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import socket
import struct
import subprocess
import tempfile
import time
from run_checks import runner_command, sha
from mstest_host import build_library

HERE = Path(__file__).resolve().parent

# Original GAMECTRL script, its size including PROC_END, and the verified Thumb
# literal readers used to start or look up GAMECTRL in each fingerprinted engine.
GAMECTRL = {
    "FE6J": (0x085c4a34, 784, (0x138e2, 0x13938, 0x139e2, 0x13a12, 0x1b01e)),
    "FE7J": (0x08c01744, 1088, (0x131c6, 0x131f2, 0x13242, 0x13266, 0x1328a, 0x1c2de)),
    "FE7U": (0x08b924bc, 1000, (0x12b0e, 0x12b3a, 0x12b8a, 0x12bae, 0x12bd2, 0x1bf3e)),
    "FE8J": (0x085b946c, 1064, (0x9e76, 0x9ea2, 0x9eee, 0x9f12)),
    "FE8U": (0x085916d4, 976, (0x9f16, 0x9f42, 0x9f8e, 0x9fb2)),
}
# Native PROC_CALL callback at GAMECTRL + 24, followed by the game's event dispatcher.
EVENT_ENTRY = {
    "FE6J": (0x080133fd, 0x0800d999), "FE7J": (0x08012c81, 0x0800aea5),
    "FE7U": (0x080125ed, 0x0800af69), "FE8J": (0x080098f1, 0x0800d341),
    "FE8U": (0x08009a01, 0x0800d07d),
}


def write_native_event(f, game, event):
    script, size, readers = GAMECTRL[game]
    f.seek(script-0x08000000)
    commands = bytearray(f.read(size))
    callback, dispatch = EVENT_ENTRY[game]
    if commands[-8:] != bytes(8) or commands[24:32] != struct.pack("<II",2,callback):
        raise ValueError("Unexpected GAMECTRL layout")
    struct.pack_into("<I",commands,28,0x0a011001)
    f.seek(0x2010000)
    f.write(commands)
    for reader in readers:
        f.seek(reader)
        instruction, = struct.unpack("<H",f.read(2))
        slot = ((reader + 4) & ~3) + (instruction & 255)*4
        f.seek(slot)
        if instruction & 0xf800 != 0x4800 or f.read(4) != struct.pack("<I",script):
            raise ValueError("GAMECTRL literal reader differs at "+hex(reader))
        f.seek(slot)
        f.write(struct.pack("<I",0x0a010000))
    f.seek(0x2011000)
    f.write(struct.pack("<4H2I",0x4801,0x2103,0x4b01,0x4718,0x0a012000,dispatch))
    f.seek(0x2012000)
    f.write(event)
    return commands


def verify(args, work, report):
    def arm(tool, *options):
        return subprocess.run([args.arm_bin / ("arm-none-eabi-" + tool + ".exe"), *options],
                              cwd=work, check=True, capture_output=True, timeout=45)

    arm("as", "-mcpu=arm7tdmi", "-g", HERE / "debug_probe.s", "-o", "probe.o")
    arm("ld", "-T", HERE / "debug_probe.ld", "probe.o", "-o", "probe.elf")
    rom = work / "probe.gba"
    digest = sha(args.rom)
    originals = json.loads((HERE/"fixtures.json").read_text(encoding="utf-8"))["originals"]
    game = next((r["game"] for r in originals if r["sha256"] == digest), None)
    if game is None:
        raise ValueError("Expected a verified original")
    report.update(game=game, base_sha256=digest)
    shutil.copyfile(args.rom, rom)
    with rom.open("r+b") as f:
        f.truncate(40 << 20)
        if args.ram:
            if game.startswith("FE8"):
                event = struct.pack("<4I", 0x00020540, 0x36424546, 0x2ee00e20, 0x120)
            elif game.startswith("FE7"):
                event = struct.pack("<4I", 0x00010002, 0x2ee00002, 10, 0)
            else:
                event = struct.pack("<6I", 2, 1, 2, 12000, 6, 0)
            proc_script = write_native_event(f,game,event)
        else:
            f.write(struct.pack("<I", 0xea00002e))
            for name, offset in ((".boot", 0xc0), (".higharm", 0x2001000), (".highthumb", 0x2001040)):
                arm("objcopy", "-j", name, "-O", "binary", "probe.elf", "section.bin")
                f.seek(offset)
                f.write((work / "section.bin").read_bytes())
    if not args.ram:
        from project_debug_checks import matching_elf
        image=bytearray(rom.read_bytes())
        report["symbol_file"]=matching_elf(work/"probe.elf",image)
        image[0x2001000]^=1
        try:
            matching_elf(work/"probe.elf",image)
        except ValueError as exc:
            if "ELF code differs" not in str(exc):
                raise
        else:
            raise ValueError("Mismatched project ELF accepted")
        report["different_high_code_rejected"]=True
        del image
    second = work/"second.gba"
    if args.ram:
        shutil.copyfile(rom, second)
        with second.open("r+b") as f:
            f.seek(0x2019000)
            f.write(proc_script)
            for reader in GAMECTRL[game][2]:
                f.seek(reader)
                instruction, = struct.unpack("<H", f.read(2))
                f.seek(((reader+4)&~3)+(instruction & 255)*4)
                f.write(struct.pack("<I", 0x0a019000))
        other_hash = sha(second)
    before = sha(rom)
    runner = args.runner.resolve() if args.runner else work / "RomChecks.dll"
    if not args.runner:
        build_library(runner, args.exe)
    if not args.ram:
        with socket.socket() as port:
            port.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            port.bind(("127.0.0.1", 2345))
    pidfile = work / "mgba.pid"
    start = time.monotonic()
    launchlog = (work / "launch.log").open("wb")
    while True:
        try:
            emulator = "--bundled" if args.bundled else args.mgba
            host = subprocess.Popen(runner_command(runner, "ram" if args.ram else "debugger", rom, pidfile, args.exe, emulator, second),
                                    cwd=args.exe.parent, stdout=launchlog, stderr=subprocess.STDOUT)
            break
        except PermissionError as e:
            if e.winerror != 32 or time.monotonic() - start > 45:
                raise
            time.sleep(1)
    try:
        if args.ram:
            host.wait(timeout=90)
            output = (work / "launch.log").read_bytes().decode(errors="replace")
            report["observed"] = output.strip()
            report["passed"] = (host.returncode == 0 and "EWRAM/IWRAM verified" in output
                                and "Second GAMECTRL 0A019000" in output and "Unit pane verified" in output
                                and sha(rom) == before and sha(second) == other_hash)
            return
        while not pidfile.exists():
            if host.poll() is not None:
                raise RuntimeError("FEB test host exited before registering mGBA")
            if time.monotonic() - start > 75:
                raise TimeoutError("FEB did not register the debugger instance")
            time.sleep(0.25)
        pid = int(pidfile.read_text())
        deadline = time.monotonic() + 20
        while True:
            listening = subprocess.check_output(["netstat", "-ano", "-p", "tcp"]).decode(errors="replace")
            if any(re.search(r":2345\s+\S+\s+\S+\s+" + str(pid) + r"\s*$", line)
                   for line in listening.splitlines()):
                break
            if host.poll() is not None or time.monotonic() > deadline:
                raise RuntimeError("GDB port is not owned by the process launched by FEB")
            time.sleep(0.25)
        commands = ["set pagination off", "set confirm off", "set tcp connect-timeout 5",
                    "set remotetimeout 6", "target remote 127.0.0.1:2345",
                    'printf "SESSION %x\\n", *(unsigned int*)0x0a00100c',
                    "hbreak arm_fn", "continue",
                    'printf "ARM %x %x %x\\n", $pc, $cpsr, $lr', "delete breakpoints",
                    "stepi", 'printf "ARM_STEP %x %x\\n", $pc, $r0',
                    "stepi", 'printf "ARM_RET %x %x\\n", $pc, &after_arm',
                    "hbreak thumb_fn", "continue",
                    'printf "THUMB %x %x %x\\n", $pc, $cpsr, $lr', "delete breakpoints",
                    "stepi", 'printf "THUMB_STEP %x %x\\n", $pc, $r1',
                    "stepi", 'printf "THUMB_RET %x %x\\n", $pc, &after_thumb',
                    'printf "CODE %x %x\\n", *(unsigned int*)0x0a001000, *(unsigned short*)0x0a001040',
                    "disconnect"]
        (work / "commands.gdb").write_text("\n".join(commands) + "\n", encoding="ascii")
        try:
            proc = subprocess.run([args.arm_bin / "arm-none-eabi-gdb.exe", "-nx", "-batch", "-x", "commands.gdb",
                                   "probe.elf"], cwd=work, capture_output=True, timeout=30)
        except subprocess.TimeoutExpired as error:
            report["gdb_output"] = ((error.stdout or b"") + (error.stderr or b"")).decode(errors="replace")
            raise
        output = (proc.stdout + proc.stderr).decode(errors="replace").replace("\r\n", "\n")
        report["gdb_output"] = output.replace(str(work), "<work>")
        values = {key: [int(word, 16) for word in line.split()] for key, line in
                  re.findall(r"^(SESSION|ARM|ARM_STEP|ARM_RET|THUMB|THUMB_STEP|THUMB_RET|CODE) ([0-9a-f ]+)$",
                             output, re.MULTILINE)}
        report["registers"] = values
        report["breakpoint_symbols"]=["arm_fn","thumb_fn"]
        if proc.returncode or len(values) != 8:
            raise RuntimeError("GDB session did not return all eight observations")
        report["passed"] = (values["SESSION"] == [0x64384246] and values["ARM"][0] == 0x0a001000
                            and not values["ARM"][1] & 32 and values["ARM_STEP"] == [0x0a001004,42]
                            and values["ARM_RET"][0] == values["ARM_RET"][1] == values["ARM"][2]
                            and values["THUMB"][0] == 0x0a001040 and bool(values["THUMB"][1] & 32)
                            and values["THUMB_STEP"] == [0x0a001042,77]
                            and values["THUMB_RET"][0] == values["THUMB_RET"][1] == values["THUMB"][2]
                            and values["CODE"] == [0xe3a0002a,0x214d] and sha(rom) == before
                            and (work / "probe.emulator2.gba").stat().st_size == 64 << 20)
    finally:
        if host.poll() is None:
            (work / "mgba.pid.stop").touch()
            try:
                host.wait(timeout=6)
            except subprocess.TimeoutExpired:
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(host.pid)], capture_output=True)
                host.wait(timeout=10)
        launchlog.close()
        if not report.get("passed"):
            report["launch_log"] = (work / "launch.log").read_bytes()[-3000:].decode(errors="replace")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runner", type=Path, help="Use a previously built x86 RomChecks.dll or .exe")
    parser.add_argument("--ram", action="store_true", help="Test F5 and the real FE8 Proc/event loop")
    parser.add_argument("--bundled", action="store_true", help="Launch through FEB defaults from a different working directory")
    for option in ("exe", "mgba", "rom", "arm-bin", "report"):
        parser.add_argument("--" + option, type=lambda path: Path(path).resolve(), required=True)
    args = parser.parse_args()
    result = {"feb_sha256": sha(args.exe), "mgba_sha256": sha(args.mgba), "passed": False}
    try:
        # mGBA displays a modal "Temporary file loaded" dialog for ROMs under Windows TEMP.
        with tempfile.TemporaryDirectory(prefix="feb-gdb-", dir=args.exe.parent) as temp:
            verify(args, Path(temp), result)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        result["passed"] = False
        result["error"] = str(error)
    args.report.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result["passed"] else 1)
