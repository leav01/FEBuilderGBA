"""Audit each normal-open admission, FEB 64 MiB save, and native capture. Export rows without game data."""
import argparse
import collections
import csv
import gzip
import json
from pathlib import Path
from corpus_checks import records,digest,PROTECTED
from corpus_native_checks import MARKER


def native_ok(r,g,exe,mgba):
    assert r["rom_sha256"]==g and r["exe_sha256"]==exe and r["mgba_sha256"]==mgba and r["source_preserved"]
    base=r["original_frames"];assert len(base)>=2
    live=[];visible=any(s["colors"]>2 for s in base)
    for stage in r["stages"].values():
        frames=stage["frames"]
        assert len(frames)==len(base)
        found=[]
        for old,new in zip(base,frames):
            assert (old["frame"],old["pixels"])==(new["frame"],new["pixels"])
            assert int(new["tail"],16)==MARKER and new["tail"]!=new["mirror"]
            if not int(old["proc"],16):continue
            assert old["proc"]==new["proc"] and int(old["current"],16)-int(r["gamectrl_original"],16)==int(new["current"],16)-int(stage["target"],16)
            found.append(new["frame"])
        assert found==stage["matched_live_proc_frames"]
        live.append(bool(found))
    assert r["passed"] and "end-bank" in r["stages"]
    return all(live),visible


def audit(args):
    out=args.output;out.mkdir(exist_ok=True,parents=True)
    groups=records(args)
    exe=digest(args.exe);mgba=digest(args.mgba);work=args.work
    direct=json.loads(args.index.read_text(encoding="utf8"));archives=json.loads(args.archives.read_text(encoding="utf8"))
    excluded_paths={name for name,reason in direct.get("skips",[]) if reason=="protection-indication"}
    counts=collections.Counter();regions=collections.defaultdict(collections.Counter);rows=[];proof=[]
    errors=[]
    for g,aliases in sorted(groups.items()):
        record=json.loads((work/"final"/(g+".json")).read_text(encoding="utf8"))
        row=aliases[0];status=record["status"]
        assert record["sha256"]==g
        assert record.get("exe_sha256")==exe or ("admission_exe" in record and status.startswith("skip-"))
        names=[str(x.get("source",x["path"])) for x in aliases]
        if any(name in excluded_paths or PROTECTED.search(name) for name in names):
            assert status=="skip-protection-indication"
        title=Path(names[0].rsplit("!",1)[-1]).name
        summary=dict(sha256=g,name=title,header=row["header"] if row["header"].isprintable() else repr(row["header"]),
                     input_bytes=row["size"],aliases=len(aliases),status=status,output_bytes="",text="",native="",live="",visible="")
        receipt=dict(editor=record)
        counts[status]+=1;regions[summary["header"]][status]+=1
        if status=="passed":
            assert record["saved_bytes"]==64<<20
            summary.update(output_bytes=record["saved_bytes"],text=record["relocated_text"])
            counts[record["relocated_text"]]+=1
            native=json.loads((work/"native-all"/(g+".json")).read_text(encoding="utf8"))
            receipt["native"]=native
            try:
                live,visible=native_ok(native,g,exe,mgba)
                counts["native"]+=1;counts["live"]+=int(live);counts["visible"]+=int(visible)
                summary.update(native="matched",live=str(live),visible=str(visible))
                regions[summary["header"]]["live"]+=int(live)
            except (KeyError,TypeError,ValueError,AssertionError) as e:
                errors.append(g);summary["native"]="unresolved"
        elif not status.startswith("skip-"):errors.append(g)
        proof.append(receipt);rows.append(summary)
    deep=[]
    for p in sorted((work/"native").glob("*.json")):
        r=json.loads(p.read_text());live,_=native_ok(r,p.stem,exe,mgba)
        assert len(r["original_frames"])==6 and set(r["stages"])=={"end-bank","first-bank"} and live
        deep.append(r)
    extended=[]
    for path in sorted((work/"extended").glob("*.json")):
        capture=json.loads(path.read_text(encoding="utf8"))
        native_ok(capture,path.stem,exe,mgba)
        assert len(capture["original_frames"])==30
        extended.append(capture)
    glyphs=[json.loads(p.read_text(encoding="utf8")) for p in sorted(work.glob("glyph-*.json"))]
    assert len(glyphs)==2 and all(r["passed"] and r["exe_sha256"]==exe and r["mgba_sha256"]==mgba
        and r["pixel_difference"]["count"]>0 and len(r["cases"])==7 for r in glyphs)
    trans=json.loads((work/"translate.json").read_text());portable=json.loads((work/"portable.json").read_text())
    installed=json.loads((work/"installed.json").read_text())
    assert trans["passed"] and len(trans["cases"])==4 and all(r["exe_sha256"]==exe for r in trans["cases"][1:])
    assert portable["passed"] and portable["exe_sha256"]==exe and portable["package_sha256"]==digest(args.package)
    assert installed["passed"] and installed["exe_sha256"]==exe and installed["rom_unchanged"]
    local=[]
    debugger=[]
    for p in sorted((work/"examples").glob("*.json")):
        v=json.loads(p.read_text());native_ok(v,p.stem,exe,mgba)
        sample=work/"playable"/p.stem[:12]/"linear64.gba"
        assert sample.stat().st_size==64<<20 and digest(sample)==v["stages"]["end-bank"]["exported_rom_sha256"]
        check=json.loads((work/("debug-"+p.stem[:12]+".json")).read_text())
        assert check["passed"] and check["exe_sha256"]==exe and check["project_sha256"]==digest(sample)
        assert check["emulator_copy_sha256"]==check["project_sha256"] and check["mgba_sha256"]==mgba
        assert check["reads"]["gamectrl"]["address"]==v["stages"]["end-bank"]["target"]
        assert check["reads"]["end_of_rom"]["address"]=="0xbfffffc"
        local.append(v)
        debugger.append(check)
    report=dict(passed=not errors,exe_sha256=exe,mgba_sha256=mgba,package_sha256=digest(args.package),
                loose_files=len(direct["items"]),direct_by_root=dict(collections.Counter(x["root"] for x in direct["items"])),
                archives=len(archives["archives"]),archive_gba_names=sum(x["members"] for x in archives["archives"]),
                archive_candidates=len(archives["members"]),archive_skips=len(archives["skips"]),
                unavailable_archives=sum("skip" in a for a in archives["archives"]),
                distinct=len(groups),counts=dict(counts),regions=dict(regions),deep_projects=len(deep),examples=len(local),errors=errors,
                glyph_pixels={r["project"]:r["pixel_difference"] for r in glyphs},
                extended_observations=[dict(sha256=r["rom_sha256"],last_frame=r["original_frames"][-1]["frame"],
                    live_frames=r["stages"]["end-bank"]["matched_live_proc_frames"]) for r in extended])
    (out/"summary.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    for name,result in (("translate",trans),("portable",portable)):
        (out/(name+".json")).write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    with (out/"projects.csv").open("w",encoding="utf-8-sig",newline="") as f:
        writer=csv.DictWriter(f,fieldnames=rows[0].keys());writer.writeheader()
        for r in rows:
            if r["name"].startswith(("=","@","+","-")):r["name"]="'"+r["name"]
            writer.writerow(r)
    bundle=dict(projects=proof,deep=deep,extended=extended,playable=local,debugger=debugger,translation=trans,
                visible_glyphs=glyphs,portable=portable,installed=installed)
    data=json.dumps(bundle,ensure_ascii=False,separators=(",",":")).encode("utf8")
    (out/"receipts.json.gz").write_bytes(gzip.compress(data,mtime=0))
    print(json.dumps(report,ensure_ascii=False,indent=2))
    return int(bool(errors))


if __name__=="__main__":
    if not __debug__:raise RuntimeError("Run this audit with Python assertions enabled")
    ap=argparse.ArgumentParser(description=__doc__)
    for n in ("index","archives","work","exe","mgba","package","output"):
        ap.add_argument("--"+n,required=True,type=lambda p:Path(p).resolve())
    raise SystemExit(audit(ap.parse_args()))
