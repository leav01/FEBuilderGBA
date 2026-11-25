"""Create a UPS using the Windows --makeups command and reconstruct its target independently."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import struct
import subprocess
import zlib

from run_checks import sha, test_directory


def number(stream):
    value, unit = 0, 1
    for _ in range(5):
        b = stream.read(1)
        if not b:
            break
        value += (b[0] & 127) * unit
        if b[0] & 128:
            return value
        unit *= 128
        value += unit
    raise ValueError("Invalid UPS integer")


def check(exe, original, folder):
    base = original.read_bytes()
    target = bytearray(64 << 20)
    target[:len(base)] = base
    for pos in (len(base)-8, 0x01fffffc, 0x02018000, len(target)-4):
        target[pos:pos+4] = b"FEB!"
    rom, patch = folder/"target.gba", folder/"output.ups"
    rom.write_bytes(target)
    proc = subprocess.run([exe, "--rom="+str(rom), "--makeups="+str(patch), "--fromrom="+str(original)],
                          cwd=exe.parent, capture_output=True, timeout=120)
    if proc.returncode or not patch.is_file():
        raise ValueError(f"--makeups exit {proc.returncode}: {proc.stdout[-500:]!r}")
    encoded = patch.read_bytes()
    if encoded[:4] != b"UPS1" or len(encoded) < 18:
        raise ValueError("Missing UPS header")
    crc = struct.unpack("<III", encoded[-12:])
    if crc != (zlib.crc32(base), zlib.crc32(target), zlib.crc32(encoded[:-4])):
        raise ValueError("UPS footer does not match the two inputs and patch")
    stream = io.BytesIO(encoded[4:-12])
    if (number(stream), number(stream)) != (len(base), len(target)):
        raise ValueError("Incorrect UPS sizes")
    rebuilt = bytearray(len(target))
    rebuilt[:len(base)] = base
    position = runs = 0
    while stream.tell() < len(encoded)-16:
        position += number(stream)
        while True:
            value = stream.read(1)
            if not value:
                raise ValueError("Incomplete UPS change")
            if not value[0]:
                break
            rebuilt[position] ^= value[0]
            position += 1
        position += 1
        runs += 1
    expected = hashlib.sha256(target).hexdigest()
    if rebuilt != target or sha(rom) != expected:
        raise ValueError("UPS replay or source preservation failed")
    return dict(target_bytes=len(target), target_sha256=expected, patch_bytes=len(encoded), patch_sha256=sha(patch),
                xor_runs=runs, crc32=[f"{c:08X}" for c in crc])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("exe", "rom", "report"):
        parser.add_argument("--"+name, required=True, type=lambda p: Path(p).resolve())
    args = parser.parse_args()
    result = dict(passed=False, exe_sha256=sha(args.exe), original_sha256=sha(args.rom))
    try:
        with test_directory(args.exe.parent, "feb-ups-cli-") as folder:
            result.update(check(args.exe, args.rom, folder))
        result["passed"] = sha(args.rom) == result["original_sha256"]
        if not result["passed"]:
            raise ValueError("Original ROM changed")
    except Exception as exc:
        result["error"] = str(exc)
        raise
    finally:
        args.report.write_text(json.dumps(result, indent=2)+"\n", encoding="utf-8")
