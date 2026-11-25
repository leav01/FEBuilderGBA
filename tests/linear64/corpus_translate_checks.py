"""Check CLI translation against an isolated already-opened FE8U project, with and without its prerequisite."""
import argparse
import concurrent.futures
import json
from pathlib import Path
import struct
import subprocess
from run_checks import sha, test_directory

def check(exe,rom,args,tag):
    with test_directory(args.report.parent,"translate-") as tmp:
        project=tmp/"working.gba"
        source=rom.read_bytes()
        if source[0xac:0xb2]!=b"BE8E01" or len(source)>32<<20: raise ValueError("Expected ordinary FE8U")
        field=0x02124320
        with project.open("wb") as f:
            f.write(source); f.truncate(40<<20)
            f.seek(field); f.write(struct.pack("<I",0x0a125f00))
            f.seek(0x02125f00); f.write(b"Old text\0")
        text=tmp/"text.txt"
        text.write_text("[0A124320]\nFEB64 Offline\n",encoding="utf8")
        before=sha(project)
        cmd=[exe,"--rom="+str(project),"--translate","--allow-linear64","--fromrom="+str(args.original),
             "--torom="+str(args.counterpart),"--text="+str(text)]
        if tag=="font-only-denial":cmd.append("--importfont")
        proc=subprocess.run(cmd,cwd=exe.parent,capture_output=True,timeout=240)
        with project.open("rb") as f:
            f.seek(field);ptr,=struct.unpack("<I",f.read(4))
            f.seek(ptr-0x08000000);translated=f.read(14)
        log=(proc.stdout+proc.stderr).decode("utf8","replace")
        result=dict(tag=tag,exe_sha256=sha(exe),rom_sha256=sha(rom),before=before,after=sha(project),source_preserved=source==rom.read_bytes(),
                    code=proc.returncode,field=hex(0x08000000+field),saved_pointer=hex(ptr),wrote_expected_text=translated.startswith(b"FEB64 Offline\0"),
                    missing_patch_reported="--allow-unknown-linear64-patch: Anti-Huffman" in log,
                    changed_files=[p.name for p in tmp.iterdir() if p.name not in ("working.gba","text.txt")],saved_bytes=project.stat().st_size)
        if not result["source_preserved"]:raise ValueError("Source changed")
        return result

if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    for arg in ("previous","exe","without","with-patch","original","counterpart","report"):
        ap.add_argument("--"+arg,required=True,type=lambda p:Path(p).resolve())
    args=ap.parse_args()
    jobs=[(args.previous,args.without,args,"previous-denial"),(args.exe,args.without,args,"fixed-denial"),
          (args.exe,args.with_patch,args,"already-installed"),(args.exe,args.without,args,"font-only-denial")]
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool: cases=[v.result() for v in [pool.submit(check,*job) for job in jobs]]
    old,new,positive,font_only=cases
    passed=(old["code"]==0 and old["before"]!=old["after"] and old["missing_patch_reported"] and new["code"]!=0
            and new["missing_patch_reported"] and new["before"]==new["after"] and not new["changed_files"]
            and positive["code"]==0 and positive["wrote_expected_text"] and positive["saved_bytes"]==64<<20
            and font_only["code"]!=0 and font_only["before"]==font_only["after"] and not font_only["changed_files"])
    args.report.write_text(json.dumps(dict(passed=passed,cases=cases),indent=2)+"\n",encoding="utf8")
    raise SystemExit(0 if passed else 1)
