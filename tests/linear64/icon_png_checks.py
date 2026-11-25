"""Export, edit and drop an indexed PNG through the item-icon window, checking every saved byte."""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import time

from PIL import Image
import win32con
import win32gui

from archive_checks import file_dialog
from run_checks import build_library, runner_command, sha, test_directory


def tiles(image):
    if image.mode != "P" or image.size != (16, 16):
        raise ValueError("Expected an indexed 16 by 16 icon")
    pixels = image.load()
    data = bytearray()
    for top in (0, 8):
        for left in (0, 8):
            for y in range(top, top + 8):
                for x in range(left, left + 8, 2):
                    lo, hi = pixels[x, y], pixels[x + 1, y]
                    if max(lo, hi) > 15: raise ValueError("Pixel outside the GBA palette")
                    data.append(lo | hi << 4)
    return bytes(data)


def roundtrip(exe, runner, source, dest, address):
    png = dest.with_suffix(".png")
    log_path = dest.with_suffix(".log")
    with log_path.open("wb") as log:
        proc = subprocess.Popen(runner_command(runner, "icon-png", source, dest, exe), cwd=exe.parent,
                                stdout=log, stderr=subprocess.STDOUT)
        try:
            end = time.monotonic() + 85
            accepted = False
            edited = None
            while proc.poll() is None and time.monotonic() < end:
                marker = Path(str(dest) + ".pid")
                if not accepted and marker.is_file():
                    raw = marker.read_text(encoding="ascii").strip()
                    dialog = file_dialog(int(raw), "save") if raw else None
                    if dialog:
                        handle, field = dialog
                        win32gui.SendMessage(field, win32con.WM_SETTEXT, 0, str(png))
                        win32gui.PostMessage(win32gui.GetDlgItem(handle, win32con.IDOK), win32con.BM_CLICK, 0, 0)
                        accepted = True
                if accepted and edited is None and png.exists() and png.stat().st_size:
                    try:
                        with Image.open(png) as loaded:
                            image = loaded.copy()
                    except OSError:
                        time.sleep(.05)
                        continue
                    with source.open("rb") as rom:
                        rom.seek(address)
                        if rom.read(128) != tiles(image): raise ValueError("Exported PNG differs from original tiles")
                    for y in range(16):
                        for x in range(16):
                            image.putpixel((x,y), (int(image.getpixel((x,y))) + 1) % 16)
                    edited = tiles(image)
                    temp = dest.with_suffix(".tmp.png")
                    image.save(temp, bits=8)
                    temp.replace(str(dest) + ".import.png")
                time.sleep(.06)
            if proc.poll() is None: raise TimeoutError("PNG dialog did not complete")
        finally:
            if proc.poll() is None:
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)
                proc.wait(timeout=12)
    if proc.returncode or not accepted or edited is None:
        raise ValueError(log_path.read_bytes().decode("utf-8",errors="replace")[-2000:])
    expected = bytearray(source.read_bytes())
    expected[address:address+128] = edited
    if dest.read_bytes() != expected:
        raise ValueError("PNG import differs from independent full ROM comparison")
    return dict(file_offset=address, png_sha256=sha(png), tile_sha256=hashlib.sha256(edited).hexdigest(), saved_sha256=sha(dest))


def check(args, work, result):
    gallery = json.loads(args.previews.read_text(encoding="utf-8"))
    if not gallery["passed"] or gallery["exe_sha256"] != result["exe_sha256"] or gallery["original_sha256"] != result["original_sha256"]:
        raise ValueError("Preview report differs from the icon test inputs")
    icon = gallery["editors"]["ImageItemIconForm"]
    root, start = icon["root"], icon["start"]
    original = args.rom.read_bytes()
    if struct.unpack_from("<I", original, root)[0] != start + 0x08000000:
        raise ValueError("Wrong icon table")
    runner = args.runner or work / "Icons.dll"
    if not args.runner: build_library(runner, args.exe)
    source, previous = work / "source.gba", start
    source.write_bytes(original)
    for stage, target in enumerate((start, 0x02160000, 0x03160000)):
        if stage:
            with source.open("r+b") as rom:
                rom.truncate(64 << 20)
                rom.seek(previous)
                data = rom.read(icon["bytes"])
                if stage == 2:
                    rom.seek(previous)
                    rom.write(b"\xff" * len(data))
                rom.seek(target)
                rom.write(data)
                rom.seek(root)
                rom.write(struct.pack("<I", 0x08000000 + target))
        before = sha(source)
        dest = work / f"stage-{stage}.gba"
        result["stages"].append(roundtrip(args.exe, runner, source, dest, target + 128))
        if sha(source) != before: raise ValueError("FEB modified the source")
        dest.replace(source)
        previous = target
    result["passed"] = sha(args.rom) == result["original_sha256"]


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    for name in ("rom","exe","runner","report","previews"):
        ap.add_argument("--"+name, type=lambda p: Path(p).resolve(), required=name!="runner")
    args=ap.parse_args()
    result=dict(passed=False,exe_sha256=sha(args.exe),original_sha256=sha(args.rom),stages=[])
    try:
        with test_directory(args.exe.parent,"feb-icon-png-") as work:
            check(args,work,result)
    except Exception as error:
        result["error"]=str(error)
        raise
    finally:
        args.report.write_text(json.dumps(result,indent=2)+"\n",encoding="utf-8")
