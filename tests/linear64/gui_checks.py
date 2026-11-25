"""Open each ROM through the actual FEB executable and inspect its visible main window."""
import argparse
import ctypes
from ctypes import wintypes
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
from run_checks import MIB, sha

user32 = ctypes.WinDLL("user32", use_last_error=True)
CALLBACK = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
user32.EnumWindows.argtypes = (CALLBACK, wintypes.LPARAM)
user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
user32.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
user32.IsWindowVisible.argtypes = (wintypes.HWND,)
user32.PostMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


def windows(pid):
    visible = []

    @CALLBACK
    def collect(handle, unused):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(handle, ctypes.byref(owner))
        if owner.value == pid and user32.IsWindowVisible(handle):
            caption = ctypes.create_unicode_buffer(1024)
            user32.GetWindowTextW(handle, caption, len(caption))
            if caption.value:
                visible.append((handle, caption.value))
        return True

    user32.EnumWindows(collect, 0)
    return visible


def inspect(exe, file, linear):
    before = sha(file)
    console = tempfile.TemporaryFile()
    proc = subprocess.Popen([exe, "--rom=" + str(file), "--force-detail=1"], cwd=exe.parent,
                            stdout=console, stderr=subprocess.STDOUT)
    case = {"bytes": file.stat().st_size, "input_sha256": before, "passed": False}
    found = []
    try:
        deadline = time.monotonic() + 45
        while proc.poll() is None and time.monotonic() < deadline:
            found = windows(proc.pid)
            match = next(((h, title) for h, title in found if file.name.lower() in title.lower()), None)
            if match:
                handle, case["window_title"] = match
                marked = "Linear64" in match[1] and "64 MiB" in match[1]
                # Shown/activation handlers may still be opening child controls.
                time.sleep(1)
                user32.PostMessageW(handle, 0x10, 0, 0)
                case["normal_close"] = proc.wait(timeout=25) == 0
                case["passed"] = marked == linear and case["normal_close"] and sha(file) == before
                break
            time.sleep(0.1)
        if not case["passed"]:
            case["visible_titles"] = [title for _, title in found]
            case["exit"] = proc.poll()
            console.seek(0)
            case["diagnostic"] = console.read()[-2000:].decode("utf-8", errors="replace")
    except subprocess.TimeoutExpired:
        case["error"] = "Window did not close normally"
        case["visible_titles"] = [title for _, title in windows(proc.pid)]
    finally:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=10)
        console.close()
    return case


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for opt in ("exe", "rom", "report"):
        parser.add_argument("--" + opt, type=Path, required=True)
    parser.add_argument("--extended", action="store_true")
    parser.add_argument("--sevenzip", type=Path, help="7z.exe for testing the compressed-project entry point")
    args = parser.parse_args()
    exe, rom = args.exe.resolve(), args.rom.resolve()
    report = {"exe_sha256": sha(exe), "original_sha256": sha(rom), "cases": []}
    with tempfile.TemporaryDirectory(prefix="feb-gui-", dir=exe.parent) as temp:
        file = Path(temp) / (rom.stem + "-GUI.gba")
        shutil.copyfile(rom, file)
        report["cases"].append(inspect(exe, file, False))
        if args.extended:
            with file.open("ab") as fp:
                while fp.tell() < 40 * MIB:
                    fp.write(b"\xff" * min(MIB, 40 * MIB - fp.tell()))
            report["cases"].append(inspect(exe, file, True))
            if args.sevenzip:
                archive = file.with_suffix(".gba.7z")
                subprocess.run([args.sevenzip, "a", "-y", "-mx=1", archive, file.name],
                               cwd=file.parent, check=True, capture_output=True, timeout=120)
                case = inspect(exe, archive, True)
                case["entry"] = "7z virtual project"
                case["unpacked_sha256"] = sha(file)
                report["cases"].append(case)
    report["passed"] = all(case["passed"] for case in report["cases"]) and sha(rom) == report["original_sha256"]
    args.report.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("passed:", report["passed"], "cases:", len(report["cases"]))
    raise SystemExit(0 if report["passed"] else 1)
