"""Extract the delivery ZIP into an empty directory and run FEB through its installed entry points."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import zipfile

from run_checks import sha, test_directory


def smoke(args,folder,report):
    app=folder/"portable"
    app.mkdir()
    with zipfile.ZipFile(args.package) as archive:
        for info in archive.infolist():
            target=(app/info.filename).resolve()
            if not target.is_relative_to(app) or target.suffix.lower() in (".gba",".sav",".srm"):
                raise ValueError("Unexpected archive member: "+info.filename)
        archive.extractall(app)
        report["archive_members"]=len(archive.infolist())
    exe=app/"FEBuilderGBA.exe"
    digest=sha(exe)
    if digest!=sha(args.exe): raise ValueError("Packaged executable differs from the verified build")
    report.update(exe_sha256=digest,ea_sha256=sha(app/"tools/EventAssembler64/ColorzCore.exe"),cases={})
    mgba = app/"tools/mGBA-rom64/mGBA.exe"
    if sha(mgba) != sha(args.mgba):
        raise ValueError("Bundled mGBA differs from the tested emulator")
    report["bundled_mgba_sha256"] = sha(mgba)
    converter = "FEBuilderGBA64-Expand.exe"
    report["converter_sha256"] = sha(app/converter)
    if report["converter_sha256"] != sha(args.exe.parent/converter):
        raise ValueError("Bundled converter differs from the tested executable")
    here=Path(__file__).resolve().parent
    for name,tool,extra in (
            ("editor-write-save-reopen","menu_checks",[]),
            ("f5-game-ram","debug_checks",["--bundled","--ram","--arm-bin",args.arm_bin,"--mgba",mgba]),
            ("ctrl-f5-arm-thumb","debug_checks",["--bundled","--arm-bin",args.arm_bin,"--mgba",mgba])):
        proof=folder/(name+".json")
        out=subprocess.run([sys.executable,here/(tool+".py"),"--rom",args.rom,"--exe",exe,"--report",proof,*extra],
                           cwd=here,capture_output=True,timeout=500)
        if out.returncode:
            raise RuntimeError(name+": "+(out.stdout+out.stderr).decode("utf-8",errors="replace")[-2000:])
        data=json.loads(proof.read_text("utf8"))
        if not data["passed"] or data.get("exe_sha256",data.get("feb_sha256"))!=digest:
            raise ValueError("Wrong build in "+name)
        report["cases"][name]=data
    report["passed"]=True


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ("package","exe","rom","arm-bin","mgba","report"):
        parser.add_argument("--"+name,type=lambda v:Path(v).resolve(),required=True)
    args=parser.parse_args()
    result=dict(passed=False,package_sha256=sha(args.package),game_sha256=sha(args.rom))
    try:
        with test_directory(args.package.parent,"feb-portable-") as folder:
            smoke(args,folder,result)
    except Exception as exc:
        result["error"]=str(exc)
        raise
    finally:
        args.report.write_text(json.dumps(result,indent=2)+"\n",encoding="utf-8")
