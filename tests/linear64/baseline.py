"""Run the existing FEB --lint on an isolated copy of one exact original ROM."""
import argparse
import hashlib
import json
import shutil
import subprocess
import tempfile
import zlib
from pathlib import Path


def digest(data):
    return hashlib.sha256(data).hexdigest()


def run(exe, source, timeout):
    known = json.loads(Path(__file__).with_name("fixtures.json").read_text(encoding="utf-8"))
    data = source.read_bytes()
    identity = (len(data), data[0xac:0xb2].decode("ascii", errors="replace"),
                f"{zlib.crc32(data):08X}")
    record = next((row for row in known["originals"] if
                   (row["bytes"], row["header"], row["crc32"]) == identity), None)
    if record is None or digest(data) != record["sha256"]:
        raise ValueError(f"ROM does not match a pristine baseline: {identity}")
    if not (exe.parent / "config/data").is_dir():
        raise ValueError("Use a FEB build with its runtime config/data directory")
    startinfo = subprocess.STARTUPINFO()
    startinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    with tempfile.TemporaryDirectory(prefix="feb-baseline-") as temp:
        copy = Path(temp) / (record["game"] + ".gba")
        shutil.copyfile(source, copy)
        if digest(copy.read_bytes()) != digest(data):
            raise RuntimeError("Input changed during copying")
        proc = subprocess.run([str(exe), "--rom=" + str(copy), "--lint"], cwd=exe.parent,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              startupinfo=startinfo, timeout=timeout)
        unchanged = digest(data) == digest(copy.read_bytes()) == digest(source.read_bytes())
    green = b"System ALL GREEN!" in proc.stdout
    return {"game": record["game"], "header": identity[1], "bytes": len(data),
            "crc32": identity[2], "rom_sha256": digest(data), "exe_sha256": digest(exe.read_bytes()),
            "command": "--rom=<isolated copy> --lint", "exit_code": proc.returncode,
            "green_marker": green, "rom_unchanged": unchanged,
            "passed": proc.returncode == 0 and green and unchanged}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--exe", required=True, type=Path)
    ap.add_argument("--rom", required=True, type=Path)
    ap.add_argument("--timeout", type=int, default=120)
    ap.add_argument("--report", type=Path)
    args = ap.parse_args()
    result = run(args.exe.resolve(), args.rom.resolve(), args.timeout)
    encoded = json.dumps(result, indent=2) + "\n"
    if args.report:
        args.report.write_text(encoded, encoding="utf-8")
    print(encoded, end="")
    raise SystemExit(0 if result["passed"] else 1)
