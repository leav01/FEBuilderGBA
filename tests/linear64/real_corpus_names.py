"""Rename a real record with FEBuilder's text editor after saving and reopening the converted project."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import json
import shutil
import subprocess
import tempfile
import time

from real_corpus_checks import digest, load, release_record, save


def rename(key, source, args):
    admission = args.work / "edits" / (key + ".json")
    while not admission.is_file():
        time.sleep(1)
    if load(admission)["status"] != "edited":
        return "skipped"
    receipt = args.work / "names" / admission.name
    if receipt.is_file() and not args.retry:
        return load(receipt)["status"]
    result = {"sha256": key}
    with tempfile.TemporaryDirectory(dir=args.work / "scratch") as temp:
        stage = Path(temp) / "base.gba"
        out = Path(temp) / "renamed.gba"
        shutil.copyfile(source, stage)
        if digest(stage) != key:
            raise ValueError("Source differs from inventory")
        try:
            run = subprocess.run([args.runner, "real-rename-project", args.exe, stage, out],
                                 cwd=args.exe.parent, capture_output=True, timeout=150)
            line = next((s for s in run.stdout.decode("utf-8", "replace").splitlines()
                         if s.startswith("RENAME_OK ")), "")
            if run.returncode or not line:
                raise ValueError(run.stderr.decode("utf-8", "replace")[-1800:] or "No renamed record")
            if out.stat().st_size != 64 << 20:
                raise ValueError("Renamed image length differs")
            result.update(status="passed", data=json.loads(line[10:]), saved_sha256=digest(out))
        except (ValueError, subprocess.TimeoutExpired) as exc:
            result.update(status="failed-rename", error=str(exc))
        if digest(stage) != key:
            raise ValueError("Converter modified its input")
    save(receipt, result)
    return result["status"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("inventory", "exe", "runner", "work"):
        parser.add_argument("--" + arg, type=lambda s: Path(s).resolve(), required=True)
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--hash", action="append")
    parser.add_argument("--retry", action="store_true")
    args = parser.parse_args()
    release_record(args.work, args.exe, args.runner)
    (args.work / "names").mkdir(exist_ok=True)
    rows = load(args.inventory / "index.json")["items"] + load(args.inventory / "archives.json")["members"]
    paths = {}
    for row in rows:
        paths.setdefault(row["sha256"], Path(row["path"]))
    counts = Counter()
    with ThreadPoolExecutor(args.jobs) as pool:
        runs = [pool.submit(rename, key, paths[key], args) for key in (args.hash or sorted(paths))]
        for i, future in enumerate(as_completed(runs), 1):
            counts[future.result()] += 1
            if i % 25 == 0:
                print(i, dict(counts), flush=True)
    print(dict(counts), flush=True)
    return int(bool(counts["failed-rename"]))


if __name__ == "__main__":
    raise SystemExit(main())
