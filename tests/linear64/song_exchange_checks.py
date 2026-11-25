"""Check two FEB song exchanges, including relocated track jumps and a shared wave sample."""
import argparse
import hashlib
import json
import shutil
import struct
import subprocess
from pathlib import Path

from music_checks import BUS, SONG_ROOT
from run_checks import sha, test_directory


WAVE = hashlib.sha256(b"FEB music exchange wave memory").digest()[:16]
TAIL = bytes.fromhex("7f 20 40 08")


def pointer(data, field):
    value = struct.unpack_from("<I", data, field)[0] - BUS
    if not 0 <= value < len(data):
        raise ValueError(f"Invalid ROM pointer at {field:#x}: {value + BUS:#x}")
    return value


def make_source(base, table, path, high):
    header = (0x02400000 if high else 0x01000000) + 0x400
    voice, wave = header + 0x100, header + 0x200
    tracks = (header + 0x40, header + 0x80)
    with path.open("wb") as f:
        f.write(base)
        f.truncate((40 if high else 32) << 20)
        f.seek(table + 8)
        f.write(struct.pack("<I", BUS + header))
        f.seek(header)
        f.write(struct.pack("<4B3I", 2, 0, 10, 128, BUS + voice, BUS + tracks[0], BUS + tracks[1]))
        for track, branch in zip(tracks, (0xb2, 0xb3)):
            f.seek(track)
            f.write(bytes([0xbd, 2, 0x81, branch]) + struct.pack("<I", BUS + track + 2) + b"\xb1")
        f.seek(voice + 2 * 12)
        f.write(bytes([3, 60, 0, 0]) + struct.pack("<I", BUS + wave) + TAIL)
        f.seek(wave)
        f.write(WAVE)


def exchange(exe, dest, source, slot):
    return subprocess.run([exe, "--rom=" + str(dest), "--songexchange", "--fromrom=" + str(source),
                           "--fromsong=1", "--tosong=" + str(slot)], cwd=exe.parent, capture_output=True, timeout=90)


def inspect(data, table, slot):
    header = pointer(data, table + 8 * slot)
    if data[header:header + 4] != bytes([2, 0, 10, 128]) or struct.unpack_from("<I", data, table + 8 * slot + 4)[0] != 0x10001:
        raise ValueError("Wrong MP2K header or song table priority")
    tracks = [pointer(data, header + offset) for offset in (8, 12)]
    for track, branch in zip(tracks, (0xb2, 0xb3)):
        if data[track:track + 4] != bytes([0xbd, 1, 0x81, branch]) or pointer(data, track + 4) != track + 2 or data[track + 8] != 0xb1:
            raise ValueError("Incorrect track, instrument index or branch destination")
    voices = pointer(data, header + 4)
    instrument = voices + 12
    wave = pointer(data, instrument + 4)
    if data[instrument:instrument + 4] != bytes([3, 60, 0, 0]) or data[instrument + 8:instrument + 12] != TAIL or data[wave:wave + len(WAVE)] != WAVE:
        raise ValueError("Incorrect instrument or wave bytes")
    return dict(header=header, tracks=tracks, voices=voices, wave=wave)


def check(exe, rom, folder, result):
    base = rom.read_bytes()
    catalog = json.loads(Path(__file__).with_name("fixtures.json").read_text(encoding="utf-8"))
    game = next(entry["game"] for entry in catalog["originals"] if entry["sha256"] == result["original_sha256"])
    table = pointer(base, SONG_ROOT[game])
    for high in (False, True):
        case = folder / ("linear" if high else "normal")
        case.mkdir()
        source, dest = case / "source.gba", case / "target.gba"
        make_source(base, table, source, high)
        shutil.copyfile(rom, dest)
        if high:
            with dest.open("r+b") as f:
                f.truncate(40 << 20)
        initial, source_hash = sha(dest), sha(source)
        invalid = exchange(exe, dest, source, 0)
        if invalid.returncode == 0 or sha(dest) != initial:
            raise ValueError("Song zero rejection changed the target or returned success")
        rows = []
        for slot in (2, 3):
            proc = exchange(exe, dest, source, slot)
            if proc.returncode:
                raise RuntimeError(f"Song exchange exited {proc.returncode}: {proc.stdout[-600:]!r}")
            data = dest.read_bytes()
            row = inspect(data, table, slot)
            if high and (len(data) != 64 << 20 or min(row["tracks"] + [row["header"], row["voices"], row["wave"]]) < 32 << 20):
                raise ValueError("Expanded exchange did not produce a fully high-addressed song")
            rows.append(row)
        if inspect(data, table, 2) != rows[0] or rows[0]["header"] == rows[1]["header"] or rows[0]["wave"] != rows[1]["wave"]:
            raise ValueError("Repeat exchange lost the first song or failed to reuse its wave")
        if sha(source) != source_hash or sha(rom) != result["original_sha256"]:
            raise ValueError("Source or original changed during exchange")
        result["cases"].append(dict(linear=high, saved_bytes=len(data), source_sha256=source_hash,
                                    saved_sha256=sha(dest), zero_slot_rejected=True, songs=rows))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    for name in ("exe", "rom", "report"):
        ap.add_argument("--" + name, type=lambda x: Path(x).resolve(), required=True)
    args = ap.parse_args()
    result = dict(passed=False, exe_sha256=sha(args.exe), original_sha256=sha(args.rom), cases=[])
    try:
        with test_directory(args.exe.parent, "feb-song-exchange-") as folder:
            check(args.exe, args.rom, folder, result)
        result["passed"] = True
    except Exception as exc:
        result["error"] = str(exc)
        raise
    finally:
        args.report.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
