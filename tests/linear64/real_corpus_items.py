"""Check ordinary item editing when the original project's text list has no entries."""
import argparse
from pathlib import Path
import json
import shutil
import subprocess
import tempfile
from types import SimpleNamespace
from real_corpus_checks import debug, digest, load, release_record, save


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for arg in ("inventory", "corpus", "work", "exe", "runner", "gdb"):
        p.add_argument("--"+arg, type=lambda v: Path(v).resolve(), required=True)
    p.add_argument("--hash", required=True, action="append")
    a = p.parse_args()
    for folder in (a.work/"edited", a.work/"debug", a.corpus/"items"):
        folder.mkdir(parents=True, exist_ok=True)
    if release_record(a.work,a.exe,a.runner) != load(a.corpus/"release.json"):
        raise ValueError("Different editor build")
    files = load(a.inventory/"index.json")["items"] + load(a.inventory/"archives.json")["members"]
    sources = {r["sha256"]: Path(r["path"]) for r in files}
    for key in a.hash:
        result = load(a.corpus/"edits"/(key+".json"))
        if result["status"] != "edited":
            raise ValueError("Sample has not passed ordinary open and expansion")
        image = a.corpus/"edited"/key/"edited.gba"
        if digest(image) != result["saved_sha256"]:
            raise ValueError("Expanded sample changed")
        folder = a.work/"edited"/key
        folder.mkdir(exist_ok=True)
        out = folder/"edited.gba"
        with tempfile.TemporaryDirectory(dir=a.work) as td:
            low = Path(td)/"original.gba"
            shutil.copyfile(sources[key],low)
            if digest(low) != key:
                raise ValueError("Original image changed")
            run=subprocess.run([a.runner,"real-item",a.exe,low,image,out],cwd=a.exe.parent,
                               capture_output=True,timeout=120)
            if run.returncode:
                raise RuntimeError(run.stderr.decode("utf8","replace"))
            data=json.loads(next(line[8:] for line in run.stdout.decode("utf8","replace").splitlines()
                                 if line.startswith("ITEM_OK ")))
        edited = {"saved_sha256":digest(out),"edit":dict(at=data["at"],slot=data["root"],size=data["size"])}
        if debug(SimpleNamespace(**vars(a),retry=True),key,edited) != "passed":
            raise RuntimeError(load(a.work/"debug"/(key+".json")))
        g=load(a.work/"debug"/(key+".json"))
        offset=data["address"]-data["at"]
        read=bytes.fromhex(g["reads"]["text"])
        if not 0<=offset<len(read) or read[offset]!=data["after"]:
            raise ValueError("Debugger did not read the new durability")
        save(a.corpus/"items"/(key+".json"),dict(sha256=key,status="passed",text_count_before=0,
             text_count_after=0,item=data,saved_sha256=g["saved_sha256"],gdb_pc=g["entry"],gdb_step=g["step"]))
        print("Item changed, saved, reopened and read back through GDB",key)


if __name__=="__main__":
    main()
