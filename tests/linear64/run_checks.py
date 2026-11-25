"""Check the compiled Windows FEB loader, writer, F5 writer and portrait renderer."""
import argparse
import hashlib
import json
import sys
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import zlib
from contextlib import contextmanager
from mstest_host import build_library

MIB = 1 << 20
SIZES = (16*MIB, 32*MIB, 32*MIB+1, 40*MIB, 48*MIB, 60*MIB, 64*MIB-1, 64*MIB, 64*MIB+1)


@contextmanager
def test_directory(parent, prefix):
    work = Path(tempfile.mkdtemp(prefix=prefix, dir=parent))
    try:
        yield work
    finally:
        for attempt in range(40):
            try:
                shutil.rmtree(work)
                break
            except OSError as error:
                if getattr(error,"winerror",None) not in (5,32,145) or attempt==39:
                    raise
                time.sleep(.5)


def sha(path):
    with path.open("rb") as stream:
        h = hashlib.sha256()
        for chunk in iter(lambda: stream.read(MIB), b""):
            h.update(chunk)
        return h.hexdigest()


def runner_command(runner, *arguments):
    if runner.suffix.lower() == ".dll":
        return [sys.executable, Path(__file__).with_name("mstest_host.py"), runner, *arguments]
    return [runner, *arguments]


def run_case(runner, mode, source, saved, exe, *extra):
    deadline = time.monotonic() + 60
    while True:
        try:
            return subprocess.run(runner_command(runner, mode, source, saved, exe.resolve(), *extra), cwd=exe.resolve().parent,
                                  capture_output=True, timeout=400 if mode.startswith(("menus", "details")) else 240)
        except PermissionError as exc:
            if exc.winerror != 32 or time.monotonic() >= deadline:
                raise
            time.sleep(1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--rom", type=Path, required=True, help="One pristine ROM listed in fixtures.json")
    parser.add_argument("--runner", type=Path, help="Use a previously built x86 RomChecks.dll or .exe")
    parser.add_argument("--portrait-rom", type=Path, help="FE8_FEB64_final.gba high-portrait fixture")
    parser.add_argument("--ea", type=Path, help="Windows Event Assembler core")
    parser.add_argument("--fonts", action="store_true", help="Relocate complete stock glyph banks and import PNGs")
    parser.add_argument("--rebuild-session", action="store_true", help="Check conflict isolation in an edited session")
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    base = args.rom.read_bytes()
    identity = (len(base), base[0xac:0xb2], zlib.crc32(base))
    fixtures = json.loads(Path(__file__).with_name("fixtures.json").read_text(encoding="utf-8"))
    match = next((f for f in fixtures["originals"]
                  if (f["bytes"], f["header"].encode(), int(f["crc32"], 16)) == identity), None)
    if match is None or hashlib.sha256(base).hexdigest() != match["sha256"]:
        raise ValueError("Input does not match any original fingerprint")
    results = {"game": match["game"], "exe_sha256": sha(args.exe),
               "base_sha256": hashlib.sha256(base).hexdigest(), "cases": []}
    with tempfile.TemporaryDirectory(prefix="feb64-checks-", dir=args.exe.resolve().parent) as temp:
        work = Path(temp)
        runner = args.runner.resolve() if args.runner else work / "RomChecks.dll"
        if not args.runner:
            build_library(runner, args.exe)
        source, saved, f5 = work / "input.gba", work / "save.gba", work / "input.emulator.gba"
        for size in sorted(set(SIZES) | {len(base)}):
            case = {"input_bytes": size, "passed": False}
            results["cases"].append(case)
            try:
                with source.open("wb") as fp:
                    fp.write(base)
                    fp.truncate(size)
                initial = sha(source)
                proc = run_case(runner, "boundary", source, saved, args.exe)
                if proc.returncode:
                    raise RuntimeError(proc.stderr.decode(errors="replace"))
                if sha(source) != initial:
                    raise ValueError("input changed")
                if size <= 64*MIB:
                    # Independent byte oracle, including every padding byte and both edited fields.
                    expected = bytearray(source.read_bytes())
                    expected[-1] = 0x35
                    if size > 32*MIB:
                        expected[0x100:0x104] = (0x0a001001).to_bytes(4, "little")
                        expected.extend(b"\xff" * (64*MIB-size))
                    digest = hashlib.sha256(expected).hexdigest()
                    if sha(saved) != digest or sha(f5) != digest:
                        raise ValueError("saved/F5 bytes differ from expected output")
                    case.update(output_bytes=len(expected), sha256=digest)
                    del expected
                elif saved.exists() or f5.exists():
                    raise ValueError("unexpected output for oversize")
                case["passed"] = True
            except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
                case["error"] = str(exc)
            finally:
                for path in (source, saved, f5):
                    path.unlink(missing_ok=True)
        modes = ["nearfull", "assets", "readers", "changes", "ups", "tables", "text", "dictionary", "discard", "patch-group", "table-resize"]
        if args.fonts:
            modes.append("font-bank")
        if args.rebuild_session:
            modes.append("rebuild-session")
        if args.ea:
            modes.append("ea")
            results["ea_sha256"] = sha(args.ea)
            # This EA version opens its language tables exclusively, even for reading.
            ea_directory = work / "EventAssembler"
            shutil.copytree(args.ea.resolve().parent, ea_directory)
            local_ea = ea_directory / args.ea.name
        for mode in modes:
            with source.open("wb") as fp:
                fp.write(base)
                if mode == "nearfull":
                    while fp.tell() < 32*MIB:
                        fp.write(b"\xa5"*min(MIB,32*MIB-fp.tell()))
                else:
                    fp.truncate((32 if mode in ("changes", "ups", "table-resize") else 40)*MIB)
            options = [local_ea] if mode == "ea" else [args.rom.resolve()] if mode == "rebuild-session" else []
            destination = work/"previous.rebuild" if mode == "rebuild-session" else saved
            proc = run_case(runner, mode, source, destination, args.exe, *options)
            results["cases"].append({"operation": mode, "passed": proc.returncode == 0,
                                     "output": (proc.stdout + proc.stderr).decode(errors="replace").strip()})
        if args.portrait_rom:
            case = {"fixture": "FE8U high portrait", "input_sha256": sha(args.portrait_rom), "passed": False}
            results["cases"].append(case)
            shutil.copyfile(args.portrait_rom, source)
            proc = run_case(runner, "portrait", source, saved, args.exe)
            case.update(passed=proc.returncode == 0 and sha(source) == case["input_sha256"],
                        output=(proc.stdout + proc.stderr).decode(errors="replace").strip())
    results["passed"] = all(case["passed"] for case in results["cases"])
    args.report.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(results, indent=2))
    return 0 if results["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
