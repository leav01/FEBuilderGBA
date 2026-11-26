"""Check selected real projects' named resources two pages below the ROM limit."""
import argparse
from pathlib import Path
import json
from types import SimpleNamespace
import shutil
import struct
import subprocess
import tempfile

from real_corpus_checks import debug, digest, load, release_record, save


OFFSET = 0x03ffe000


def place(args, source, result_dir, key, info):
    e = info["edit"]
    with tempfile.TemporaryDirectory(dir=result_dir) as temp:
        layout = Path(temp) / "layout.gba"
        shutil.copyfile(source, layout)
        if digest(layout) != info["saved_sha256"]:
            raise ValueError("Input is not the verified 64 MiB resource relocation")
        with layout.open("r+b") as stream:
            stream.seek(e["at"])
            raw = stream.read(e["size"])
            stream.seek(OFFSET)
            if stream.read(len(raw)) != b"\xff" * len(raw):
                raise ValueError("Upper test slot is occupied")
            stream.seek(OFFSET)
            stream.write(raw)
            stream.seek(e["slot"])
            stream.write(struct.pack("<I", (0x08000000 + OFFSET) | (e["originalWord"] & 0x80000000)))
        output = result_dir / "edited.gba"
        run = subprocess.run([args.runner, "real-rename", args.exe, layout, output],
                             cwd=args.exe.parent, capture_output=True, timeout=120)
        lines = run.stdout.decode("utf8", "replace").splitlines()
        if run.returncode:
            raise RuntimeError(run.stderr.decode("utf8", "replace"))
        name = json.loads(next(line[10:] for line in lines if line.startswith("RENAME_OK ")))
        if name["written"] != OFFSET or name["initial"] != OFFSET:
            raise ValueError("Text editor did not edit the upper slot in place")
        with output.open("rb") as stream:
            stream.seek(OFFSET)
            encoded = stream.read(len(raw))
            if encoded == raw:
                raise ValueError("No encoded bytes changed")
            stream.seek(OFFSET - (32 << 20))
            if encoded[:64] == stream.read(64):
                raise ValueError("Upper text sample is indistinguishable from the 32 MiB mirror")
        return {"sha256": key, "saved_sha256": digest(output), "name": name,
                "edit": {**e, "at": OFFSET}, "source_sha256": info["saved_sha256"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["prepare", "debug"])
    for key in ("corpus", "work", "exe", "runner", "gdb"):
        parser.add_argument("--"+key, required=True, type=lambda s: Path(s).resolve())
    parser.add_argument("--hash", required=True, action="append")
    a = parser.parse_args()
    for sub in ("edited", "debug", "names"):
        (a.work/sub).mkdir(exist_ok=True, parents=True)
    if release_record(a.work, a.exe, a.runner) != load(a.corpus/"release.json"):
        raise ValueError("Different editor builds")
    for k in a.hash:
        row = load(a.corpus/"edits"/(k+".json"))
        if row["status"] != "edited" or row["sha256"] != k:
            raise ValueError("Expected a verified real project")
        directory = a.work/"edited"/k
        directory.mkdir(exist_ok=True)
        receipt = a.work/"names"/(k+".json")
        if a.mode == "prepare":
            save(receipt, place(a, a.corpus/"edited"/k/"edited.gba", directory, k, row))
        else:
            if debug(SimpleNamespace(**vars(a), retry=True), k, load(receipt)) != "passed":
                raise RuntimeError(load(a.work/"debug"/receipt.name))
        print(k, a.mode, flush=True)


if __name__ == "__main__":
    main()
