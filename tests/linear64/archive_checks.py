"""Exercise the real archive-open and region-specific Save As dialog in an isolated FEB host."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

import win32con
import win32gui
import win32process

from mstest_host import build_library
from run_checks import MIB, runner_command, sha


def file_dialog(pid, action):
    found = []
    def inspect(handle, unused):
        if (win32process.GetWindowThreadProcessId(handle)[1] == pid and win32gui.IsWindowVisible(handle)
                and win32gui.GetClassName(handle) == "#32770"):
            found.append(handle)
    win32gui.EnumWindows(inspect, None)
    for dialog in found:
        if action in ("approve", "decline"):
            buttons = []
            def inspect_button(handle, unused):
                if win32gui.GetClassName(handle) == "Button":
                    buttons.append(win32gui.GetDlgCtrlID(handle))
            win32gui.EnumChildWindows(dialog, inspect_button, None)
            if win32con.IDYES in buttons and win32con.IDNO in buttons:
                return dialog, None
            continue
        fields = []
        def inspect_child(handle, unused):
            if win32gui.GetClassName(handle) == "Edit" and win32gui.IsWindowVisible(handle):
                parent = win32gui.GetParent(handle)
                if parent and win32gui.GetClassName(parent) == "ComboBox":
                    fields.append(handle)
        win32gui.EnumChildWindows(dialog, inspect_child, None)
        if fields and win32gui.GetDlgItem(dialog, win32con.IDOK):
            return dialog, fields[0]
    return None


def verify(args, work, result):
    rom, archive, output = [work/name for name in ("game.gba", "source.7z", "edited.gba")]
    shutil.copyfile(args.rom, rom)
    with rom.open("ab") as f:
        while f.tell() < 40*MIB:
            f.write(b"\xff"*MIB)
    expected = bytearray(rom.read_bytes())
    expected[0x02002340:0x02002344] = (0x36344246).to_bytes(4,"little")
    expected[0x02002344:0x02002348] = (0x12345678).to_bytes(4,"little")
    expected.extend(b"\xff"*(64*MIB-len(expected)))
    expected_hash = hashlib.sha256(expected).hexdigest()
    del expected
    subprocess.run([args.sevenzip,"a","-y","-mx=1",archive,rom.name], cwd=work,check=True,capture_output=True)
    source_hash = sha(archive)
    runner = args.runner or work/"checks.dll"
    if not args.runner:
        build_library(runner,args.exe)
    marker = work/"edited.gba.dialog"
    done = []
    cmd = runner_command(runner,"archive-save",archive,output,args.exe)
    with (work/"host.log").open("wb") as log:
        host = subprocess.Popen(cmd,cwd=args.exe.parent,stdout=log,stderr=subprocess.STDOUT)
        try:
            deadline = time.monotonic()+90
            while host.poll() is None and time.monotonic()<deadline:
                if marker.exists():
                    parts = marker.read_text().split()
                    if len(parts)==2 and parts[1] not in done:
                        choice = file_dialog(int(parts[0]), parts[1])
                        if choice:
                            dialog, field = choice
                            if parts[1]=="save":
                                win32gui.SendMessage(field,win32con.WM_SETTEXT,0,str(output))
                            button = {"cancel":win32con.IDCANCEL, "save":win32con.IDOK,
                                      "approve":win32con.IDYES, "decline":win32con.IDNO}[parts[1]]
                            win32gui.PostMessage(win32gui.GetDlgItem(dialog,button),win32con.BM_CLICK,0,0)
                            done.append(parts[1])
                time.sleep(0.1)
            if host.poll() is None:
                raise TimeoutError("Timed out during dialog states "+str(done))
        finally:
            if host.poll() is None:
                subprocess.run(["taskkill","/F","/T","/PID",str(host.pid)],capture_output=True)
                host.wait(timeout=15)
    text = (work/"host.log").read_bytes().decode(errors="replace")
    if host.returncode or done!=["cancel","save","decline","approve"] or "reopen verified" not in text:
        raise ValueError(text[-2500:])
    result.update(dialogs=done, archive_preserved=sha(archive)==source_hash, output_bytes=output.stat().st_size,
                  output_sha256=sha(output), expected_sha256=expected_hash)
    result["passed"] = (result["archive_preserved"] and sha(args.rom)==result["base_sha256"]
                        and result["output_bytes"]==64*MIB and sha(output)==expected_hash)


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    for name in ("exe","rom","sevenzip","report"):
        ap.add_argument("--"+name, required=True,type=lambda p:Path(p).resolve())
    ap.add_argument("--runner",type=lambda p:Path(p).resolve())
    args=ap.parse_args()
    result={"exe_sha256":sha(args.exe),"base_sha256":sha(args.rom),"passed":False}
    try:
        with tempfile.TemporaryDirectory(prefix="feb-archive-", ignore_cleanup_errors=True) as directory:
            verify(args,Path(directory),result)
    except (OSError, RuntimeError, ValueError,subprocess.SubprocessError) as err:
        result["error"]=str(err)
    args.report.write_text(json.dumps(result,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
    print(json.dumps(result,ensure_ascii=True))
    raise SystemExit(0 if result["passed"] else 1)
