"""Compare the native game's dialogue buffer and rendered frames after FEB saves a relocated text."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import struct
import subprocess
import time

from PIL import Image
from debug_checks import write_native_event
from rebuild_checks import BUS, TABLES, word
from run_checks import MIB, build_library, run_case, sha, test_directory


DIALOGUES = {"FE6J": (0x951,0x952), "FE7J": (0x7cb,0x7d8), "FE7U": (0x7be,0x7cb),
             "FE8J": (0x8c9,0x8ca), "FE8U": (0x90a,0x90e)}


def read_text(base, game, slot):
    start = word(base,slot)-BUS
    tree_slot = 0x6b8 if game == "FE7U" else 0x6dc
    root = word(base, word(base,tree_slot)-BUS)-BUS
    tree = word(base,tree_slot+4)-BUS
    node = root
    raw = bytearray()
    for size, byte in enumerate(base[start:start+65536],1):
        for j in range(8):
            index, = struct.unpack_from("<H",base,node+2*((byte>>j)&1))
            node = tree + index*4
            value = word(base,node)
            if not value >> 31:
                continue
            if not value & 255:
                return base[start:start+size],bytes(raw)
            raw.append(value & 255)
            if value & 0xff00:
                raw.append(value >> 8 & 255)
            node = root
    raise ValueError("Dialogue did not terminate")


def observe(mgba, rom, raw, game, last_frame=None, keyframes=()):
    prefix = rom.with_suffix("")
    lua = prefix.with_suffix(".lua")
    receipt = prefix.with_suffix(".receipt")
    image = prefix.with_suffix(".png")
    if last_frame is None:
        last_frame = 600 if game == "FE6J" else 300
    lua.write_text("""
local frame, address = 0, nil
local wanted = string.char(%s)
local keys = {%s}
callbacks:add('frame', function()
  frame = frame + 1
  if keys[frame] then emu:setKeys(keys[frame]) end
  if frame %% 10 == 0 and not address then
    local pos = string.find(emu:readRange(0x02000000,0x40000), wanted, 1, true)
    if pos then address = 0x02000000 + pos - 1 end
  end
  if frame %% 30 == 0 and frame <= %d then
    emu:screenshot(%s .. frame .. '.png')
  end
  if frame == %d then
    local f = assert(io.open(%s, 'w'))
    f:write(string.format('%%08X %%d %%08X %%04X %%04X %%04X', address or 0, frame,emu:readRegister('pc'),emu:read16(0x04000000),emu:read16(0x04000050),emu:read16(0x04000054)))
    f:close()
  end
end)
""" % (",".join(map(str,raw[:32])),",".join("[%d]=%d" % pair for pair in keyframes),
       last_frame,json.dumps(image.as_posix()),last_frame,json.dumps(receipt.as_posix())),encoding="utf-8")
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    proc = subprocess.Popen([mgba,"--script",lua,rom],cwd=mgba.parent,startupinfo=startup,
                            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        end = time.monotonic()+25+last_frame/45
        while not receipt.exists() or not receipt.stat().st_size:
            if proc.poll() is not None or time.monotonic()>end:
                raise RuntimeError("mGBA did not complete the dialogue observation")
            time.sleep(.1)
        addr,frame,pc,display,blend,brightness = receipt.read_text().split()
        samples = {}
        for n in range(30,int(frame)+1,30):
            with Image.open(str(image)+str(n)+".png") as source:
                pixels = source.convert("RGB")
                samples[n] = (len(pixels.getcolors(pixels.width*pixels.height)),hashlib.sha256(pixels.tobytes()).hexdigest())
        return dict(ewram=addr,pc=pc,display=display,blend=blend,brightness=brightness,samples=samples)
    finally:
        if proc.poll() is None:
            proc.terminate()
        proc.wait(timeout=10)


def dialogue_event(game, source_id):
    if game.startswith("FE8"):
        return struct.pack("<6I",0x1a20,0x1b20 | source_id<<16,0x1d20,0x1b22,0x2ee00e20,0x120)
    if game.startswith("FE7"):
        return struct.pack("<6I",13,source_id,9,0x2ee00002,10,0)
    return struct.pack("<15I",0x43,16,0x47,3,1,0x44,16,0x48,7,source_id,5,2,12000,6,0)


def check(args, work, report):
    base = args.rom.read_bytes()
    fingerprint = hashlib.sha256(base).hexdigest()
    originals = json.loads(Path(__file__).with_name("fixtures.json").read_text())["originals"]
    game = next(row["game"] for row in originals if row["sha256"]==fingerprint)
    source_id, alternate = DIALOGUES[game]
    table = word(base,TABLES[game][3])-BUS
    slot = table+4*source_id
    event = dialogue_event(game, source_id)
    runner = args.runner or work/"Dialogues.dll"
    if not args.runner:
        build_library(runner,args.exe)
    report.update(game=game,original_sha256=fingerprint,slot=hex(BUS+slot),cases={})
    for name, high, id_ in (("original",False,source_id),("relocated",True,source_id),("alternate",True,alternate)):
        compressed,raw = read_text(base,game,table+4*id_)
        source,saved = work/(name+"-input.gba"),work/(name+".gba")
        shutil.copyfile(args.rom,source)
        with source.open("r+b") as f:
            f.truncate(40*MIB)
            write_native_event(f,game,event)
            if high:
                target = 0x02107000
                f.seek(slot); f.write(struct.pack("<I",BUS+target))
                f.seek(target); f.write(compressed)
            else:
                target = word(base,slot)-BUS
        p = run_case(runner,"save-fixture",source,saved,args.exe)
        if p.returncode or saved.stat().st_size != 64*MIB:
            raise RuntimeError("FEB save failed: "+(p.stdout+p.stderr).decode("utf-8",errors="replace")[:1600])
        obs = observe(args.mgba,saved,raw,game)
        obs.update(text_id=hex(id_),pointer=hex(BUS+target),compressed_bytes=len(compressed),
                   raw_sha256=hashlib.sha256(raw).hexdigest(),rom_sha256=sha(saved))
        report["cases"][name] = obs
        if int(obs["ewram"],16)==0:
            raise ValueError("Native dialogue buffer missing: "+name)
    low,high,other = [report["cases"][k]["samples"] for k in ("original","relocated","alternate")]
    if low!=high or sha(args.rom)!=fingerprint:
        raise ValueError("Original and relocated rendering diverged")
    frame = next((n for n in low if min(low[n][0],other[n][0])>=3 and low[n]!=other[n]),None)
    if frame is None:
        raise ValueError("Alternate dialogue did not produce a distinct visible frame")
    for obs in report["cases"].values():
        obs["frame"] = frame
        obs["colors"],obs["screen_sha256"] = obs.pop("samples")[frame]
    report["passed"] = True


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    for name in ("exe","rom","mgba","report","runner"):
        ap.add_argument("--"+name,required=name!="runner",type=lambda s:Path(s).resolve())
    args=ap.parse_args()
    result={"passed":False,"exe_sha256":sha(args.exe),"mgba_sha256":sha(args.mgba)}
    try:
        with test_directory(args.exe.parent,"feb-dialogue-") as folder:
            check(args,folder,result)
    finally:
        args.report.write_text(json.dumps(result,indent=2)+"\n",encoding="utf-8")
