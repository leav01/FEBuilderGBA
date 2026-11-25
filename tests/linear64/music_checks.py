"""Compare the game's own Direct Sound mixer output for original and relocated song headers."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import struct
import subprocess
import time

from debug_checks import write_native_event
from run_checks import MIB, build_library, run_case, sha, test_directory


SONG_ROOT = {"FE6J": 0x3748, "FE7J": 0x3e2c, "FE7U": 0x3f50, "FE8J": 0xd5024, "FE8U": 0x28bc}
BUS = 0x08000000
PCM_SIZE = 1584 * 2


def observe(mgba, rom, header, frames, start_fe8u):
    sound = rom.with_suffix(".pcm")
    script = rom.with_suffix(".lua")
    # Validate the MP2K driver signature at SOUND_INFO_PTR and the player's own
    # songHeader and ident fields. The DMA ring follows the 12 SoundChannels.
    script.write_text("""
local f = assert(io.open(%s, 'wb'))
local frame = 0
local expected = %d
local key = string.pack('<I4', expected)
local function player(base, size)
  local ram, first = emu:readRange(base, size), 1
  while true do
    local p = string.find(ram, key, first, true)
    if not p then return 0 end
    local addr = base + p - 1
    if (addr %% 4 == 0) and (p + 0x38 <= size) and emu:read32(addr + 0x34) == 0x68736d53
       and emu:read32(addr+4) < 0x80000000 then return addr end
    first = p + 1
  end
end
callbacks:add('frame', function()
  frame = frame + 1
  if %s and frame <= 605 then
    if frame %% 120 == 0 then emu:addKey(0)
    elseif frame %% 120 == 5 then emu:clearKey(0) end
  end
  if frame < %d or frame > %d or frame %% 30 ~= 0 then return end
  local s = emu:read32(0x03007ff0)
  local p = player(0x03000000,0x8000)
  if p == 0 then p = player(0x02000000,0x40000) end
  local magic = emu:read32(s)
  f:write(string.pack('<I4I4I4I4',s,p,magic,emu:read32(s+0x10)))
  f:write(emu:readRange(s+0x350,3168))
  if frame == %d then f:close() end
end)
""" % (json.dumps(sound.as_posix()), header, str(start_fe8u).lower(), frames[0], frames[-1], frames[-1]), encoding="utf-8")
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    size = len(frames) * (16 + PCM_SIZE)
    proc = subprocess.Popen([mgba, "--script", script, rom], cwd=mgba.parent, startupinfo=startup,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        end = time.monotonic() + 25 + frames[-1]/40
        while not sound.is_file() or sound.stat().st_size < size:
            if proc.poll() is not None or time.monotonic() > end:
                raise RuntimeError("mGBA did not finish PCM capture")
            time.sleep(.1)
        data = sound.read_bytes()
    finally:
        if proc.poll() is None:
            proc.terminate()
        proc.wait(timeout=10)
    samples = []
    for i, frame in enumerate(frames):
        offset = i * (16 + PCM_SIZE)
        info, player_addr, magic, rate = struct.unpack_from("<4I", data, offset)
        pcm = data[offset+16:offset+16+PCM_SIZE]
        if not (0x02000000 <= info < 0x02040000 or 0x03000000 <= info < 0x03008000):
            raise ValueError(f"Invalid mixer address {info:08X}")
        if not player_addr or magic not in (0x68736d53, 0x68736d54) or not 0 < rate <= 1584:
            raise ValueError(f"Unexpected mixer/player at frame {frame}: {info:08X} {player_addr:08X} {magic:08X} {rate}")
        samples.append(dict(frame=frame, sound_info=hex(info), player=hex(player_addr), samples_per_vblank=rate,
                            distinct_pcm_values=len(set(pcm)), pcm_sha256=hashlib.sha256(pcm).hexdigest()))
    return samples


def check(args, folder, result):
    base = args.rom.read_bytes()
    original = hashlib.sha256(base).hexdigest()
    catalog = json.loads(Path(__file__).with_name("fixtures.json").read_text())["originals"]
    game = next(item["game"] for item in catalog if item["sha256"] == original)
    table = struct.unpack_from("<I", base, SONG_ROOT[game])[0] - BUS
    runner = args.runner or folder / "MusicTests.dll"
    if not args.runner:
        build_library(runner, args.exe)
    song_id = 0x5c if game.startswith("FE7") else 1
    slot = table + 8 * song_id
    first_frame = {"FE6J":120, "FE7J":540, "FE7U":540, "FE8J":540, "FE8U":750}[game]
    frames = range(first_frame, first_frame+150, 30)
    result.update(game=game, original_sha256=original, song_slot=hex(BUS+slot), cases={})
    for name, song, high in (("original", song_id, False), ("relocated", song_id, True), ("alternate", 2, True)):
        addr = struct.unpack_from("<I", base, table+8*song)[0] - BUS
        track_count = base[addr]
        if not 1 <= track_count <= 16:
            raise ValueError("Unexpected MP2K track count")
        header = base[addr:addr+8+4*track_count]
        target = 0x02107000 if high else addr
        source, saved = folder/(name+"-input.gba"), folder/(name+".gba")
        shutil.copyfile(args.rom, source)
        with source.open("r+b") as f:
            f.truncate(40*MIB)
            if game == "FE6J":
                write_native_event(f, game, struct.pack("<6I", 0x36, 1, 2, 12000, 6, 0))
            if high:
                f.seek(slot)
                f.write(struct.pack("<I", BUS+target))
                f.seek(target)
                f.write(header)
        proc = run_case(runner, "save-fixture", source, saved, args.exe)
        if proc.returncode or saved.stat().st_size != 64*MIB:
            raise RuntimeError("FEB did not save the music project")
        samples = observe(args.mgba, saved, BUS+target, frames, game == "FE8U")
        result["cases"][name] = dict(header=hex(BUS+target), tracks=track_count, rom_sha256=sha(saved), samples=samples)
    series = [[s["pcm_sha256"] for s in result["cases"][k]["samples"]] for k in ("original","relocated","alternate")]
    if series[0] != series[1] or series[1] == series[2] or len(set(series[0])) < 2:
        raise ValueError("PCM comparison failed")
    if sha(args.rom) != original:
        raise ValueError("Input ROM changed")
    result["passed"] = True


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    for name in ("exe","rom","mgba","report","runner"):
        ap.add_argument("--"+name, required=name!="runner", type=lambda s: Path(s).resolve())
    args = ap.parse_args()
    result = dict(passed=False, exe_sha256=sha(args.exe), mgba_sha256=sha(args.mgba))
    try:
        with test_directory(args.exe.parent,"feb-music-") as folder:
            check(args, folder, result)
    finally:
        args.report.write_text(json.dumps(result, indent=2)+"\n", encoding="utf-8")
