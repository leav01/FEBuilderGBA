"""Exercise the shipping rebuild command on one fingerprinted original and verify every byte."""
import argparse
import hashlib
import json
import re
import shutil
import struct
import subprocess
import tempfile
import time
from pathlib import Path

from run_checks import MIB, sha
from music_checks import SONG_ROOT

BUS = 0x08000000
# Independent fixture locations in the original engines.
TABLES = {"FE6J": (0x7fd8, 16, 231, 0x13b10), "FE7J": (0x69c0, 28, 229, 0x13370),
          "FE7U": (0x6b30, 28, 229, 0x12cb8), "FE8J": (0x542c, 28, 175, 0xa000),
          "FE8U": (0x5524, 28, 173, 0xa2a0)}
MAP_SLOTS = {"FE6J": (0x6643c0, 0x6643d0), "FE7J": (0xd64914, 0xd64928),
             "FE7U": (0xc9c9e8, 0xc9c9fc), "FE8J": (0x907be8, 0x907bf4),
             "FE8U": (0x8b365c, 0x8b3668)}
TERRAIN_TABLES = {"FE6J": 0x7ea008, "FE7J": 0xfc0008, "FE7U": 0xfc0008,
                  "FE8J": 0xee0008, "FE8U": 0xee0008}


def word(data, pos):
    return struct.unpack_from("<I", data, pos)[0]


def pointer(data, pos, target):
    struct.pack_into("<I", data, pos, BUS + target)


def lz_size(data, start):
    header = word(data, start)
    if header & 255 != 0x10:
        raise ValueError("Expected a GBA LZ77 image")
    length = header >> 8
    cursor, produced = start+4, 0
    while produced < length:
        flags = data[cursor]
        cursor += 1
        for bit in range(7, -1, -1):
            if flags & (1 << bit):
                produced += 3 + (data[cursor] >> 4)
                cursor += 2
            else:
                produced += 1
                cursor += 1
            if produced >= length:
                break
    return cursor-start


def filled_image(prefix, length):
    """Encode a small map or minimug, filling the remaining bytes with one tile value."""
    tokens = [(False, bytes([byte])) for byte in prefix]
    rest = length-len(prefix)
    while rest:
        count = min(rest, 18)
        if count < 3:
            tokens.append((False, prefix[-1:]))
            count = 1
        else:
            tokens.append((True, bytes([(count-3) << 4, 0])))
        rest -= count
    result = bytearray(struct.pack("<I", length << 8 | 0x10))
    for n in range(0, len(tokens), 8):
        group = tokens[n:n+8]
        result.append(sum(int(copy) << (7-i) for i,(copy, _) in enumerate(group)))
        for _, payload in group:
            result.extend(payload)
    return bytes(result)


def text_length(data, start, game):
    root_slot = 0x6b8 if game == "FE7U" else 0x6dc
    root = word(data, word(data, root_slot) - BUS) - BUS
    table = word(data, root_slot + 4) - BUS
    node = root
    for size, byte in enumerate(memoryview(data)[start:start+65536], 1):
        for i in range(8):
            branch = struct.unpack_from("<H", data, node + ((byte >> i) & 1)*2)[0]
            node = table + branch * 4
            value = word(data, node)
            if value >> 31:
                if value & 255 == 0:
                    return size
                node = root
    raise ValueError("Unterminated baseline text")


def boot(mgba, rom, slot, expected, colors):
    folder = rom.parent
    receipt = folder/(rom.stem+".frame")
    image = folder/(rom.stem+".png")
    script = folder/(rom.stem+".lua")
    status = folder/(rom.stem+".progress")
    script.write_text("""
local frames = 0
local function state(msg)
  local f = assert(io.open(%s, 'w')); f:write(msg); f:close()
end
state('loaded')
callbacks:add('frame', function()
  frames = frames + 1
  if frames == 65 or frames == 305 or frames == 545 then emu:setKeys(8) end
  if frames == 69 or frames == 309 or frames == 549 then emu:setKeys(0) end
  if frames %% 30 == 0 and frames < 240 then state(tostring(frames)) end
  if frames %% 120 == 0 and frames <= 1200 then
    local ok, err = pcall(function()
    local pointer = emu:read32(%d)
    emu:screenshot(%s .. '.' .. frames .. '.png')
    local out = assert(io.open(%s, 'wb'))
    out:write(string.format('%%08X %%08X %%d %%d\\n', pointer, emu:readRegister('pc'), emu:romSize(), frames))
    out:write(emu:readRange(pointer, %d))
    out:close()
    end)
    state(ok and 'captured' or tostring(err))
  end
end)
""" % (json.dumps(status.as_posix()), BUS+slot, json.dumps(image.as_posix()), json.dumps(receipt.as_posix()), len(colors)), encoding="utf-8")
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    proc = subprocess.Popen([mgba, "--script", script, rom], cwd=mgba.parent, startupinfo=startup,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        start = time.monotonic()
        from PIL import Image
        last_frame = 0
        observations = []
        while True:
            if proc.poll() is not None or time.monotonic()-start > 50:
                progress = status.read_text() if status.exists() else "script not loaded"
                from gui_checks import windows
                raise RuntimeError(f"mGBA {rom.name}: {progress}, samples={observations}, exit={proc.poll()}, windows={windows(proc.pid)}")
            if receipt.exists() and receipt.stat().st_size >= 50:
                header, data = receipt.read_bytes().split(b"\n", 1)
                if len(data) != len(colors):
                    time.sleep(0.05)
                    continue
                addr, pc, length, frame_no = header.decode().split()
                if int(addr,16) != BUS+expected or data != colors or int(length) != 64*MIB:
                    raise ValueError("mGBA cartridge read differs: "+str(header))
                if int(frame_no) != last_frame:
                    last_frame = int(frame_no)
                    with Image.open(str(image)+"."+frame_no+".png") as frame:
                        pixels = frame.convert("RGB")
                        histogram = pixels.getcolors(pixels.width * pixels.height)
                        foreground = pixels.width * pixels.height - max(count for count, color in histogram)
                        observations.append((last_frame, pc, len(histogram), foreground))
                        if foreground >= 150:
                            return {"frame":last_frame, "pc":pc, "pointer":addr,
                                    "colors":len(histogram), "non_background_pixels":foreground,
                                    "screen_sha256":hashlib.sha256(pixels.tobytes()).hexdigest()}
            time.sleep(0.1)
    finally:
        if proc.poll() is None: proc.terminate()
        proc.wait(timeout=10)


def check(exe, original, mgba, workdir, result, project=None, detailed_conflicts=False):
    fixtures = json.loads(Path(__file__).with_name("fixtures.json").read_text())["originals"]
    game = next(row["game"] for row in fixtures if row["sha256"] == sha(original))
    result.update(game=game, base_sha256=sha(original), exe_sha256=sha(exe))
    base = original.read_bytes()
    root, stride, count, text = TABLES[game]
    table = word(base, root) - BUS
    slots = [table + i*stride + 8 for i in (1, 2, 3, 4)]
    early, late, duplicate, stream = (0x02001200, 0x03008000, 0x03c00000, 0x03ff0000)
    text_slot = word(base, text) - BUS + 0x200*4
    vanilla_text = word(base, text_slot) - BUS
    size = text_length(base, vanilla_text, game)
    data = bytearray(base) + bytearray(b"\xff")*(64*MIB-len(base))
    custom = bytes((i*11+5) & 255 for i in range(32))
    vanilla_pal = word(base, slots[0])-BUS
    colors = base[vanilla_pal:vanilla_pal+32]
    equivalents = [word(base, table+i*stride+8)-BUS for i in range(1,count)]
    equivalent = next(p for p in reversed(equivalents) if p >= 0 and base[p:p+32] == colors)
    for slot, offset, payload in zip(slots, (early, late, late, duplicate), (colors, custom, custom, custom)):
        pointer(data, slot, offset)
        data[offset:offset+32] = payload
    pointer(data, text_slot, stream)
    data[stream:stream+size] = base[vanilla_text:vanilla_text+size]
    mini_slot = table + stride + 4
    original_image = word(base, mini_slot)-BUS
    image_size = 512 if game == "FE6J" else lz_size(base, original_image)
    image_high = 0x02883000
    pointer(data, mini_slot, image_high)
    data[image_high:image_high+image_size] = base[original_image:original_image+image_size]
    second_mini = mini_slot+stride
    second_original = word(base, second_mini)-BUS
    changed_mini = bytes([0x22])*512 if game == "FE6J" else filled_image(b"\x22", word(base, second_original) >> 8)
    mini_late = 0x03220000
    pointer(data, second_mini, mini_late)
    data[mini_late:mini_late+len(changed_mini)] = changed_mini
    face_slot = table + stride
    second_face = face_slot + stride
    original_face = word(base,face_slot)-BUS
    next_face = word(base,second_face)-BUS
    face_high, face_late = 0x029c0000, 0x034c0000
    compressed_face = base[original_face] == 0x10
    face_size = lz_size(base,original_face) if compressed_face else 0x1004
    original_sheet = base[original_face:original_face+face_size]
    if compressed_face:
        changed_face = filled_image(b"\x25",word(base,next_face) >> 8)
    else:
        assert word(base,original_face) == word(base,next_face) == 0x00100400
        changed_face = base[next_face:next_face+4] + b"\x25"*4096
    assert len(changed_face) <= face_size
    pointer(data,face_slot,face_high)
    pointer(data,second_face,face_late)
    data[face_high:face_high+face_size] = original_sheet
    data[face_late:face_late+len(changed_face)] = changed_face
    map_slot, second_map = MAP_SLOTS[game]
    map_original = word(base, map_slot)-BUS
    map_size = lz_size(base, map_original)
    map_early, map_late = 0x02910000, 0x03310000
    changed_map = filled_image(bytes((15, 10, 0)), 2+15*10*2)
    assert len(changed_mini) <= image_size and len(changed_map) <= map_size
    pointer(data, map_slot, map_early)
    pointer(data, second_map, map_late)
    data[map_early:map_early+map_size] = base[map_original:map_original+map_size]
    data[map_late:map_late+len(changed_map)] = changed_map
    terrain_table = TERRAIN_TABLES[game]
    tile_slot, changed_slot, terrain_pal = terrain_table+24+12, terrain_table+48+12, terrain_table+48+16
    tile_original = word(base, tile_slot)-BUS
    tile_size = lz_size(base, tile_original)
    tile_early, tile_late = 0x02b40000, 0x03640000
    changed_tiles = filled_image(bytes([0x36]), 4096)
    assert len(changed_tiles) <= tile_size
    pointer(data, tile_slot, tile_early)
    pointer(data, changed_slot, tile_late)
    pointer(data, terrain_pal, late)  # shared with portrait palettes
    data[tile_early:tile_early+tile_size] = base[tile_original:tile_original+tile_size]
    data[tile_late:tile_late+len(changed_tiles)] = changed_tiles
    song_table = word(base, SONG_ROOT[game]) - BUS
    song_slots = sorted((song_table + 8, song_table + 16), key=lambda s: base[word(base, s)-BUS], reverse=True)
    song_positions = (0x02c00000, 0x03680000)
    song_heads = []
    for slot, pos in zip(song_slots, song_positions):
        original_song = word(base, slot) - BUS
        tracks = base[original_song]
        assert 0 < tracks <= 16 and base[original_song+1] == 0
        head = bytearray(base[original_song:original_song+8+4*tracks])
        if song_heads:
            head[2] ^= 1
        song_heads.append(head)
        pointer(data, slot, pos)
        data[pos:pos+len(head)] = head
    text_table = word(base, text)-BUS
    edited_slots = [text_table+4*i for i in (0x201,0x202)]
    for donor_id in range(0x300,0x380):
        donor = word(base,text_table+4*donor_id)-BUS
        donor_size = text_length(base,donor,game)
        edited = base[donor:donor+donor_size]
        if all(edited != base[word(base,s)-BUS:word(base,s)-BUS+donor_size] for s in edited_slots):
            break
    else:
        raise ValueError("Could not construct two modified, shared strings")
    edited_positions = [0x02ea0000,0x02eb0000]
    for slot, pos in zip(edited_slots,edited_positions):
        pointer(data,slot,pos)
        data[pos:pos+len(edited)] = edited

    # mGBA pauses on its "Temporary file loaded" dialog for ROMs under Windows TEMP.
    with tempfile.TemporaryDirectory(prefix="feb-rebuild-", dir=workdir) as temp:
        root = Path(temp)
        source, output, record = [root/name for name in ("project.gba", "project.R.gba", "project.R.rebuild")]
        source.write_bytes(data)
        source_digest = sha(source)
        expected = data.copy()
        song_early, song_late = song_positions
        pointer(expected, song_slots[0], word(base, song_slots[0])-BUS)
        pointer(expected, song_slots[1], song_early)
        expected[song_early:song_early+len(song_heads[0])] = song_heads[1] + b"\xff"*(len(song_heads[0])-len(song_heads[1]))
        expected[song_late:song_late+len(song_heads[1])] = b"\xff"*len(song_heads[1])
        pointer(expected,face_slot,original_face)
        pointer(expected,second_face,face_high)
        expected[face_high:face_high+face_size] = changed_face + b"\xff"*(face_size-len(changed_face))
        expected[face_late:face_late+len(changed_face)] = b"\xff"*len(changed_face)
        for slot, target in zip(slots, (equivalent, early, early, early)):
            pointer(expected, slot, target)
        expected[early:early+32] = custom
        pointer(expected, terrain_pal, early)
        pointer(expected, tile_slot, tile_original)
        pointer(expected, changed_slot, tile_early)
        expected[tile_late:tile_late+len(changed_tiles)] = b"\xff"*len(changed_tiles)
        expected[tile_early:tile_early+tile_size] = changed_tiles+b"\xff"*(tile_size-len(changed_tiles))
        expected[late:late+32] = expected[duplicate:duplicate+32] = b"\xff"*32
        pointer(expected, text_slot, vanilla_text)
        expected[stream:stream+size] = b"\xff"*size
        pointer(expected, mini_slot, original_image)
        expected[image_high:image_high+image_size] = b"\xff"*image_size
        for slot, old_high, new_high, image in ((second_mini, mini_late, image_high, changed_mini),
                                                (second_map, map_late, map_early, changed_map)):
            pointer(expected, slot, new_high)
            expected[old_high:old_high+len(image)] = b"\xff"*len(image)
            expected[new_high:new_high+len(image)] = image
        pointer(expected, map_slot, map_original)
        expected[map_early+len(changed_map):map_early+map_size] = b"\xff"*(map_size-len(changed_map))
        pointer(expected,edited_slots[1],edited_positions[0])
        expected[edited_positions[1]:edited_positions[1]+len(edited)] = b"\xff"*len(edited)
        digest = hashlib.sha256(expected).hexdigest()
        del expected

        def run(rom, *options):
            proc = subprocess.run([exe, "--rom="+str(rom), *options], capture_output=True, cwd=exe.parent, timeout=150)
            return proc.returncode, (proc.stdout+proc.stderr).decode("utf-8", errors="replace").strip()

        rebuild = ["--rebuild", "--original="+str(original)]
        code, log = run(source, *rebuild)
        if code or not output.is_file() or sha(output) != digest or sha(source) != source_digest:
            raise ValueError("Move/read-back failed: " + log)
        result.update(input_sha256=source_digest, output_sha256=digest, output_bytes=output.stat().st_size,
                      text_bytes=size, edited_shared_text_bytes=len(edited), miniportrait_bytes=image_size,
                      edited_miniportrait_bytes=len(changed_mini), portrait_bytes=face_size, edited_portrait_bytes=len(changed_face),
                      map_bytes=map_size, edited_map_bytes=len(changed_map),
                      battle_terrain_bytes=tile_size, edited_battle_terrain_bytes=len(changed_tiles),
                      song_header_bytes=[len(h) for h in song_heads], song_table_slots=[hex(BUS+s) for s in song_slots],
                      move_log=log.replace(str(root),"<fixture>"), record_bytes=record.stat().st_size)
        code, lint = run(output, "--lint")
        if code or "System ALL GREEN!" not in lint:
            raise ValueError("Rebuilt FELint failed: " + lint)
        result["lint"] = "System ALL GREEN!"
        replay = root/"replayed.gba"
        args = ["--rebuild", "--apply-rebuild="+str(record), "--output="+str(replay)]
        code, log = run(original, *args)
        if code or sha(replay) != digest:
            raise ValueError("Manifest replay failed: " + log)
        result["replayed_sha256"] = sha(replay)
        code, lint = run(record, "--original="+str(original), "--lint")
        if code or "System ALL GREEN!" not in lint:
            raise ValueError("Opening the rebuild record through FEB failed: "+lint)
        result["open_record_lint"] = "System ALL GREEN!"
        if mgba:
            before_frame = boot(mgba, source, slots[1], late, custom)
            after_frame = boot(mgba, output, slots[1], early, custom)
            if (before_frame["frame"], before_frame["screen_sha256"]) != (after_frame["frame"], after_frame["screen_sha256"]):
                raise ValueError("Boot frames differ before and after relocation")
            result.update(mgba_sha256=sha(mgba), game_before=before_frame, game_after=after_frame)
        saved_record = record.read_bytes()
        cases = []
        for label, address, content in (("unknown-high", 0x02b03100, struct.pack("<I", BUS+late+6)),
                                        ("unknown-low-code", 0xc0, b"\x13\x42"),
                                        ("overlap", slots[3], struct.pack("<I", BUS+late+4)),
                                        ("bad-map-reference", map_late+4, bytes([128, 0xf0, 0])),
                                        ("wrong-map-dimensions", map_late+5, bytes([5])),
                                        ("wrong-battle-terrain-length", tile_late+2, bytes([15])),
                                        ("wrong-portrait-layout", face_late+2, bytes([0x7e])),
                                        ("wrong-song-track-count", song_late, bytes([17])),
                                        ("unknown-song-bank", song_late+4, struct.pack("<I",BUS+early)),
                                        ("unknown-song-track", song_late+8, struct.pack("<I",BUS+early+4))):
            with source.open("r+b") as stream_file:
                stream_file.seek(address)
                stream_file.write(content)
            before = sha(source)
            names = set(root.iterdir())
            code, log = run(source, *rebuild)
            if (code == 0 or "conflict at 0x" not in log or before != sha(source) or sha(output) != digest
                    or record.read_bytes() != saved_record or set(root.iterdir()) != names):
                raise ValueError(label + " rollback failed: " + log)
            cases.append({"case": label, "diagnostic": log, "input_and_prior_outputs_unchanged": True})
            if detailed_conflicts:
                match=re.search(r"Source \[0x([0-9A-F]{8}), 0x([0-9A-F]{8})\); target (undetermined|0x[0-9A-F]{8}); operation: rebuild high ROM\.",log)
                if not match or not BUS<=int(match[1],16)<int(match[2],16)<=BUS+64*MIB:
                    raise ValueError(label+" lacks a valid conflict range or operation")
                if label in ("unknown-high","unknown-song-bank","unknown-song-track"):
                    expected_target=struct.unpack("<I",content)[0]
                    if (int(match[1],16)!=BUS+address or int(match[2],16)!=BUS+address+4 or
                            match[3]!=f"0x{expected_target:08X}"):
                        raise ValueError(label+" misidentified the reference/target")
                cases[-1].update(source_start=match[1],source_end_exclusive=match[2],target=match[3])
            with source.open("r+b") as stream_file:
                stream_file.seek(address)
                stream_file.write(data[address:address+len(content)])
        # Fail during publication, after successful analysis and staging of the new manifest.
        output.unlink()
        output.mkdir()
        record.write_bytes(b"previous-output-marker")
        names = set(root.iterdir())
        code, log = run(source, *rebuild)
        if (not code or not output.is_dir() or record.read_bytes() != b"previous-output-marker"
                or sha(source) != source_digest or set(root.iterdir()) != names):
            raise ValueError("Failed publication left a partial output: "+log)
        result["failed_publish_restored_prior_record"] = True
        record.write_bytes(saved_record[:-1])
        code, log = run(original, *args)
        if code == 0 or sha(replay) != digest:
            raise ValueError("Truncated record changed the destination")
        result.update(rollback=cases, truncated_record_rejected=True, original_unchanged=sha(original)==result["base_sha256"])
        if project:
            project_digest = sha(project)
            shutil.copyfile(project, source)
            snapshot = {p.name:sha(p) for p in (source, record, replay)}
            code, diagnostic = run(source,*rebuild)
            if (not code or "conflict at 0x" not in diagnostic or sha(project)!=project_digest or
                    snapshot != {p.name:sha(p) for p in (source,record,replay)}):
                raise ValueError("Real-project conflict did not preserve the inputs: "+diagnostic)
            result["real_project"] = {"sha256":project_digest,"diagnostic":diagnostic,"preserved":True}
            if mgba and project_digest == "fbd4c4d9b3f7a1e14669618b3b3887e28a94d084fbd9ccd4766086148a6adf08":
                live = root/"real-project.gba"
                shutil.copyfile(project, live)
                with live.open("rb") as stream_file:
                    stream_file.seek(0x8acc34)
                    target = struct.unpack("<I", stream_file.read(4))[0]-BUS
                    if target != 0x02047f18: raise ValueError("Unexpected real project portrait pointer")
                    stream_file.seek(target)
                    face = stream_file.read(0x1004)
                observed = boot(mgba, live, 0x8acc34, target, face)
                observed.update(slot="088ACC34", bytes=len(face), sha256=hashlib.sha256(face).hexdigest())
                result["real_project"]["live_portrait"] = observed
        result["passed"] = result["original_unchanged"]


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    for name in ("exe", "rom", "report"):
        ap.add_argument("--"+name, required=True, type=lambda p: Path(p).resolve())
    ap.add_argument("--mgba", type=lambda p: Path(p).resolve())
    ap.add_argument("--project", type=lambda p: Path(p).resolve())
    ap.add_argument("--detailed-conflicts", action="store_true")
    a = ap.parse_args()
    result = {"passed": False}
    try:
        check(a.exe, a.rom, a.mgba, a.report.parent, result, a.project, a.detailed_conflicts)
    finally:
        a.report.write_text(json.dumps(result, indent=2, ensure_ascii=False)+"\n", encoding="utf-8")
