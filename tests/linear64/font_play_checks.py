"""Compare native dialogue before and after relocating the original font banks."""
import argparse
import json
import shutil
from pathlib import Path

from debug_checks import write_native_event
from dialogue_checks import DIALOGUES, dialogue_event, observe, read_text
from rebuild_checks import BUS, TABLES, word
from run_checks import MIB, build_library, run_case, sha, test_directory


def check(args, work, result):
    digest = sha(args.rom)
    originals = json.loads(Path(__file__).with_name("fixtures.json").read_text())["originals"]
    game = next(item["game"] for item in originals if item["sha256"] == digest)
    base = args.rom.read_bytes()
    text_id = DIALOGUES[game][0]
    _, raw = read_text(base,game,word(base,TABLES[game][3])-BUS+4*text_id)
    source = work/"input.gba"
    shutil.copyfile(args.rom,source)
    with source.open("r+b") as target:
        target.truncate(40*MIB)
        write_native_event(target,game,dialogue_event(game,text_id))
    runner = args.runner or work/"FontTests.dll"
    if not args.runner:
        build_library(runner,args.exe)
    stock, relocated = work/"original.gba", work/"high.gba"
    for mode,dest in (("save-fixture",stock),("font-play",relocated)):
        p = run_case(runner,mode,source,dest,args.exe)
        if p.returncode:
            raise RuntimeError((p.stdout+p.stderr).decode("utf-8",errors="replace"))
    cases = {}
    changed = work/"altered.gba"
    # The observation helper uses the stem for its capture files.
    Path(str(relocated)+".changed.gba").rename(changed)
    for name,rom in (("original",stock),("relocated",relocated),("changed",changed)):
        assert rom.stat().st_size == 64*MIB
        obs = observe(args.mgba,rom,raw,game,last_frame=600)
        if int(obs["ewram"],16)==0:
            raise ValueError("Missing decoded dialogue in "+name)
        obs.update(rom_sha256=sha(rom))
        cases[name]=obs
    low, high, other = [cases[k]["samples"] for k in ("original","relocated","changed")]
    different = [n for n in low if min(low[n][0],other[n][0])>=3 and low[n]!=other[n]]
    result.update(game=game,original_sha256=digest,text_id=hex(text_id),cases=cases)
    if low!=high:
        raise ValueError("Relocation changed frames "+str([n for n in low if low[n]!=high[n]]))
    if not different:
        raise ValueError("Altered glyphs did not change a visible dialogue frame")
    if sha(args.rom)!=digest:
        raise ValueError("Input ROM changed")
    result.update(passed=True,game=game,original_sha256=digest,text_id=hex(text_id),cases=cases,
                  equal_frames=list(low),changed_frames=different)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ("exe","rom","mgba","report","runner"):
        parser.add_argument("--"+name,required=name!="runner",type=lambda s:Path(s).resolve())
    args=parser.parse_args()
    result=dict(passed=False,exe_sha256=sha(args.exe),mgba_sha256=sha(args.mgba))
    try:
        with test_directory(args.exe.parent,"feb-font-play-") as folder:
            check(args,folder,result)
    except Exception as exc:
        result["error"]=str(exc)
        raise
    finally:
        args.report.write_text(json.dumps(result,indent=2)+"\n",encoding="utf-8")
