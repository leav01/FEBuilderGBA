"""Match data and its reference in a second ROM through FEB's --pointercalc command."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import struct
import subprocess

from run_checks import sha, test_directory


def write_copy(original, target, size, pattern, data_at, ref_at):
    shutil.copyfile(original, target)
    with target.open("r+b") as stream:
        stream.truncate(size)
        stream.seek(data_at)
        stream.write(pattern)
        stream.seek(ref_at)
        stream.write(struct.pack("<I", 0x08000000 + data_at))


def check_location(exe, original, folder, original_at, destination):
    source = folder / "source.gba"
    other = folder / "other.gba"
    source_size = (64 if original_at >= 32 << 20 else 32) << 20
    target_size = (64 if destination >= 32 << 20 else 32) << 20
    ref_at = destination - 0x1000
    pattern = hashlib.shake_256(b"FEB pointer lookup fixture").digest(1024)
    write_copy(original, source, source_size, pattern, original_at, original_at - 0x1000)
    write_copy(original, other, target_size, pattern, destination, ref_at)
    before = [sha(source), sha(other)]
    address = f"{0x08000000 + original_at:08X}"
    proc = subprocess.run([exe, "--rom=" + str(source), "--pointercalc", "--target=" + str(other),
                           "--address=" + address, "--tracelevel=0"], cwd=exe.parent, capture_output=True, timeout=180)
    records = [line.split(b"\t") for line in proc.stdout.splitlines() if line.startswith(address.encode() + b"\t")]
    if proc.returncode or not records or any(len(row) != 5 for row in records):
        raise ValueError(f"Missing pointer search result ({proc.returncode}): {proc.stdout[-800:]!r}")
    for row in records:
        if (int(row[3], 16), int(row[4], 16)) != (ref_at, 0x08000000 + destination):
            raise ValueError(f"Incorrect target or pointer slot: {row!r}")
    if before != [sha(source), sha(other)]:
        raise ValueError("Pointer lookup changed an input")
    return dict(input_bytes=source_size, target_bytes=target_size, source=address, target=f"{0x08000000 + destination:08X}",
                reference_offset=f"{ref_at:08X}", input_sha256=before)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("exe", "rom", "report"):
        parser.add_argument("--" + name, type=lambda x: Path(x).resolve(), required=True)
    args = parser.parse_args()
    result = dict(passed=False, exe_sha256=sha(args.exe), original_sha256=sha(args.rom), cases={})
    try:
        with test_directory(args.exe.parent, "feb-pointer-cli-") as folder:
            for name, src, dst in (("normal", 0x1010000, 0x1012000), ("linear", 0x3010000, 0x3012000),
                                   ("normal-to-linear", 0x1010000, 0x3012000), ("linear-to-normal", 0x3010000, 0x1012000)):
                result["cases"][name] = check_location(args.exe, args.rom, folder, src, dst)
        if sha(args.rom) != result["original_sha256"]:
            raise ValueError("Original ROM changed")
        result["passed"] = True
    except Exception as exc:
        result["error"] = str(exc)
        raise
    finally:
        args.report.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
