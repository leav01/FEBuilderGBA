"""Export the complete FEB listing and find an injected Thumb function at its cartridge address."""
import argparse
import json
import re
import subprocess
from pathlib import Path

from run_checks import sha, test_directory


def check(exe, rom, folder, result):
    base = rom.read_bytes()
    for linear in (False, True):
        start = (0x03000000 if linear else len(base)) + 0x400
        size = 64 << 20 if linear else start + 0x100
        stop = start + 4
        source = folder / "project.gba"
        output = folder / "project.asm"
        with source.open("wb") as f:
            f.write(base)
            while f.tell() < size:
                f.write(b"\xff" * min(1 << 20, size - f.tell()))
            f.seek(start)
            f.write(bytes.fromhex("2a 20 70 47"))
        fingerprint = sha(source)
        output.unlink(missing_ok=True)
        log_file = folder / "export.log"
        with log_file.open("wb") as log:
            try:
                proc = subprocess.run([exe, "--rom=" + str(source), "--disasm=" + str(output)], cwd=exe.parent,
                                      stdout=log, stderr=subprocess.STDOUT, timeout=900)
            except subprocess.TimeoutExpired:
                tail = log_file.read_bytes()[-900:]
                raise TimeoutError(f"Listing stalled: {tail!r}")
        if proc.returncode or not output.is_file():
            raise RuntimeError(f"Listing failed ({proc.returncode}): {log_file.read_bytes()[-1200:]!r}")
        addresses = tuple(f"{0x08000000 + offset:08X} ".encode() for offset in range(start, stop, 2))
        with output.open("rb") as listing:
            found = [line.strip().decode("utf-8", errors="replace") for line in listing if line.lstrip().startswith(addresses)]
        if len(found) != 2 or not re.search(r"\bmov\w*\s+r0\s*,", found[0], re.I) or not re.search(r"\bbx\s+lr\b", found[1], re.I):
            raise ValueError(f"Expected MOV r0,#42 and BX LR at {start:#x}; listing showed {found}")
        if sha(source) != fingerprint or sha(rom) != result["original_sha256"]:
            raise ValueError("Disassembly modified its input")
        result["cases"].append(dict(linear=linear, source_sha256=fingerprint, listing_sha256=sha(output),
                                    bytes=output.stat().st_size, instructions=found))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    for name in ("rom", "exe", "report"):
        ap.add_argument("--"+name, required=True, type=lambda v: Path(v).resolve())
    args = ap.parse_args()
    result = dict(passed=False, exe_sha256=sha(args.exe), original_sha256=sha(args.rom), cases=[])
    try:
        with test_directory(args.exe.parent,"feb-disasm-") as folder:
            check(args.exe, args.rom, folder, result)
        result["passed"] = True
    except Exception as exc:
        result["error"] = str(exc)
        raise
    finally:
        args.report.write_text(json.dumps(result,indent=2)+"\n",encoding="utf-8")
