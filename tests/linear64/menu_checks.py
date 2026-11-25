"""Open five actual simple-menu editors in normal and relocated five-region projects."""
import argparse
import json
import shutil
import tempfile
from pathlib import Path

from run_checks import build_library, run_case, sha


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    for name in ("exe", "rom", "report"):
        ap.add_argument("--"+name, required=True, type=lambda value: Path(value).resolve())
    ap.add_argument("--runner", type=lambda value: Path(value).resolve())
    args = ap.parse_args()
    fingerprint = sha(args.rom)
    originals = json.loads(Path(__file__).with_name("fixtures.json").read_text())["originals"]
    game = next(item["game"] for item in originals if item["sha256"] == fingerprint)
    result = {"game":game, "exe_sha256":sha(args.exe), "original_sha256":fingerprint, "cases":[], "passed":False}
    try:
        with tempfile.TemporaryDirectory(prefix="feb-menu-",dir=args.exe.parent) as temp:
            folder = Path(temp)
            runner = args.runner or folder/"MenuTests.dll"
            if not args.runner: build_library(runner,args.exe)
            for linear in (False, True):
                source = folder/("linear.gba" if linear else "normal.gba")
                shutil.copyfile(args.rom,source)
                if linear:
                    with source.open("r+b") as stream: stream.truncate(64<<20)
                before = sha(source)
                output = folder/(source.stem+".tsv")
                proc = run_case(runner,"menus",source,output,args.exe)
                if proc.returncode:
                    result["error"] = (proc.stdout+proc.stderr).decode("utf-8",errors="replace")
                    raise RuntimeError(result["error"])
                routes = []
                for row in output.read_text(encoding="utf-8-sig").splitlines():
                    control,form,base,selected,count = row.split("\t")
                    routes.append(dict(control=control,form=form,table_offset=base,selected_offset=selected,count=int(count)))
                if len(routes)!=5 or sha(source)!=before: raise ValueError("Incomplete menu observations or input changed")
                result["cases"].append(dict(input_bytes=source.stat().st_size,routes=routes))
            for normal,high in zip(*(case["routes"] for case in result["cases"])):
                if normal["count"]!=high["count"] or normal["form"]!=high["form"]:
                    raise ValueError("Menu observations differ between normal and relocated tables")
                if int(normal["table_offset"],16)>=32<<20 or int(high["table_offset"],16)<32<<20:
                    raise ValueError("Menu forms did not resolve both table address ranges")
                if (int(normal["selected_offset"],16)-int(normal["table_offset"],16) !=
                        int(high["selected_offset"],16)-int(high["table_offset"],16)):
                    raise ValueError("Selected record moved to a different index")
            if sha(args.rom)!=fingerprint:
                raise ValueError("Original ROM changed during menu checks")
            result["passed"] = True
    finally:
        args.report.write_text(json.dumps(result,indent=2)+"\n",encoding="utf-8")
