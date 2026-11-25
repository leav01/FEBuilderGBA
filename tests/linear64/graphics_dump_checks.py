"""Drive the graphics tool's dump button and compare the PNG, compressed streams and palette."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import struct
import subprocess
import time

from PIL import Image
import win32con
import win32gui

from archive_checks import file_dialog
from icon_png_checks import tiles
from run_checks import build_library, runner_command, sha, test_directory


def literal_stream(data):
    return bytes([0x10])+len(data).to_bytes(3,"little")+b"".join(b"\0"+data[i:i+8] for i in range(0,len(data),8))


def run_file_dialog(exe, runner, mode, rom, output, selected):
    log=output.with_suffix(".log")
    with log.open("wb") as stream:
        proc=subprocess.Popen(runner_command(runner,mode,rom,output,exe),cwd=exe.parent,
                              stdout=stream,stderr=subprocess.STDOUT)
        try:
            deadline=time.monotonic()+150
            while proc.poll() is None and time.monotonic()<deadline:
                pidfile=Path(str(output)+".pid")
                if pidfile.is_file():
                    pid=pidfile.read_text().strip()
                    dialog=file_dialog(int(pid),"save") if pid else None
                    if dialog:
                        handle,field=dialog
                        win32gui.SendMessage(field,win32con.WM_SETTEXT,0,str(selected))
                        win32gui.PostMessage(win32gui.GetDlgItem(handle,win32con.IDOK),win32con.BM_CLICK,0,0)
                        break
                time.sleep(.1)
            proc.wait(timeout=25)
        finally:
            if proc.poll() is None:
                subprocess.run(["taskkill","/F","/T","/PID",str(proc.pid)],capture_output=True)
                proc.wait(timeout=12)
    if proc.returncode or not output.is_file():
        raise ValueError(log.read_bytes().decode("utf-8",errors="replace")[-2400:])


def check(args, work, result):
    runner=args.runner or work/"Graphics.dll"
    if not args.runner: build_library(runner,args.exe)
    for mode,capacity,start in ((0,32,0x01a56000),(2,40,0x02156000),(4,64,0x03156000)):
        path=work/f"graphics-{mode}.gba"
        shutil.copyfile(args.rom,path)
        slot=capacity*(1<<20)-4
        second=start+0x1000
        palette=start+0x2000
        pixels=bytes((i*19+67)%256 for i in range(256 if mode==4 else 128))
        halves=(pixels[:64],pixels[64:]) if mode==2 else (pixels,)
        packed=[literal_stream(s) for s in halves]
        colors=b"".join(struct.pack("<H",(i*211+117)&0x7fff) for i in range(256))
        with path.open("r+b") as f:
            f.truncate(slot+4)
            for addr,data in ((start,packed[0]),(palette,colors),(slot-8,struct.pack("<III",
                    second+0x08000000 if mode==2 else 0,palette+0x08000000,start+0x08000000))):
                f.seek(addr); f.write(data)
            if mode==2:
                f.seek(second); f.write(packed[1])
        original=sha(path)
        dest=work/f"dump-{mode}.png"
        Path(str(dest)+".spec").write_text(f"{mode}\n{slot:X}\n",encoding="ascii")
        run_file_dialog(args.exe,runner,"graphics-dump",path,dest,dest)
        dumps={".dmp":packed[0],".pal.dmp":colors[:512 if mode==4 else 32]}
        if mode==2: dumps[".img2.dmp"]=packed[1]
        for ext,data in dumps.items():
            if Path(str(dest)+ext).read_bytes()!=data: raise ValueError("Different graphics export "+ext)
        with Image.open(dest) as img:
            if img.mode!="P" or img.size!=(16,16): raise ValueError("Wrong indexed PNG layout")
            if mode==4:
                actual=bytes(img.getpixel((x,y)) for top in (0,8) for left in (0,8)
                             for y in range(top,top+8) for x in range(left,left+8))
                if actual!=bytes(v-32 if v>=32 else v for v in pixels): raise ValueError("224-color tile indices differ")
            elif tiles(img)!=pixels: raise ValueError("4bpp pixel indices differ")
        if sha(path)!=original: raise ValueError("Source was modified during export")
        result["cases"].append(dict(mode=mode,input_bytes=slot+4,slot=hex(slot),image=hex(start),palette=hex(palette),
                                    png_sha256=sha(dest),streams={ext:hashlib.sha256(data).hexdigest() for ext,data in dumps.items()}))
    result["passed"]=sha(args.rom)==result["original_sha256"]


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ("exe","rom","runner","report"):
        parser.add_argument("--"+name,required=name!="runner",type=lambda v:Path(v).resolve())
    args=parser.parse_args()
    result=dict(exe_sha256=sha(args.exe),original_sha256=sha(args.rom),cases=[],passed=False)
    try:
        with test_directory(args.exe.parent,"feb-graphics-") as work:
            check(args,work,result)
    except Exception as error:
        result["error"]=str(error)
        raise
    finally:
        args.report.write_text(json.dumps(result,indent=2)+"\n",encoding="utf-8")
