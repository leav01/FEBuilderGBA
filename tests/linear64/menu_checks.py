"""Open five actual simple-menu editors in normal and relocated five-region projects."""
import argparse
import json
import shutil
from pathlib import Path

from run_checks import build_library, run_case, sha, test_directory


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    for name in ("exe", "rom", "report"):
        ap.add_argument("--"+name, required=True, type=lambda value: Path(value).resolve())
    ap.add_argument("--runner", type=lambda value: Path(value).resolve())
    args = ap.parse_args()
    fingerprint = sha(args.rom)
    originals = json.loads(Path(__file__).with_name("fixtures.json").read_text())["originals"]
    game = next(item["game"] for item in originals if item["sha256"] == fingerprint)
    catalog = json.loads(Path(__file__).with_name("coverage.json").read_text(encoding="utf-8"))
    roots = {name for name, games in catalog["candidate_games_by_form"].items() if game in games}
    bindings = [row["id"].split("/") for row in catalog["rows"] if row["id"].split("/")[0] in roots]
    result = {"game":game, "exe_sha256":sha(args.exe), "original_sha256":fingerprint, "cases":[], "passed":False}
    try:
        with test_directory(args.exe.parent,"feb-menu-") as folder:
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
                persisted = Path(str(output)+".gba")
                reopened = folder/(source.stem+"-reopened.tsv")
                proc = run_case(runner,"menus-reopen",persisted,reopened,args.exe)
                if proc.returncode:
                    raise RuntimeError((proc.stdout+proc.stderr).decode("utf-8",errors="replace")[:2000])
                if reopened.read_bytes()!=output.read_bytes():
                    raise ValueError("A reopened editor resolved a different record or field value")
                routes = []
                with persisted.open("rb") as saved:
                    for row in output.read_text(encoding="utf-8-sig").splitlines():
                        control,form,base,selected,count,field,address,value = row.split("\t")
                        saved.seek(int(address,16))
                        if int.from_bytes(saved.read(4 if field.startswith("D") else 1),"little")!=int(value):
                            raise ValueError("Persisted "+form+" field differs")
                        routes.append(dict(control=control,form=form,table_offset=base,selected_offset=selected,count=int(count),
                                           edited_field=field,file_offset=address,reopened_value=int(value)))
                if len(routes)!=5 or sha(source)!=before: raise ValueError("Incomplete menu observations or input changed")
                observed = {}
                for row in Path(str(output)+".controls").read_text(encoding="utf-8-sig").splitlines():
                    form, control, enabled, visible = row.split("\t")
                    observed[form,control] = ("enabled" if enabled=="True" else "disabled",
                                              "shown" if visible=="True" else "hidden")
                states = {}
                for form, control, event, handler in bindings:
                    state = "/".join(observed[form,control])
                    states.setdefault(form, {}).setdefault(state, set()).add(control)
                states = {form:{state:sorted(names) for state,names in groups.items()} for form,groups in states.items()}
                result["cases"].append(dict(input_bytes=source.stat().st_size,routes=routes,
                                            saved_sha256=sha(persisted),observed_root_bindings=len(bindings),root_controls=states))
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
