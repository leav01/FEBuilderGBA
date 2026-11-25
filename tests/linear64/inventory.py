"""Index conventional WinForms entry bindings at the start of the five-ROM audit."""
import argparse
import csv
import io
import json
import re
import subprocess
import tempfile
import time
import shutil
from contextlib import contextmanager
from pathlib import Path
import xml.etree.ElementTree as ET

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
GAMES = ("FE6J", "FE7J", "FE7U", "FE8J", "FE8U")
ROOT_FORMS = {
    "MainFE6Form": GAMES[:1],
    "MainFE7Form": GAMES[1:3],
    "MainFE8Form": GAMES[3:],
    "MainSimpleMenuForm": GAMES,
    "MainSimpleMenuImageSubForm": GAMES,
}
BIND = re.compile(r"this\.(?:(\w+)\.)?(\w+)\s*\+=\s*new\s+[\w.]+\(this\.(\w+)\)")
METHOD = re.compile(r"^\s*(?:(?:private|protected|public|static|override|virtual)\s+)*void\s+(\w+)\s*\(")
COMMAND = re.compile(r'ArgsDic\.ContainsKey\("(--[\w-]+)"\)')
JUMP = re.compile(r'\b(?:InputFormRef\.)?JumpForm(?:Low)?\s*<\s*(\w+)\s*>\s*\(')


def lines(path):
    return path.read_text(encoding="utf-8-sig").splitlines()

@contextmanager
def build_directory():
    folder = tempfile.mkdtemp(prefix="feb-routes-")
    try:
        yield folder
    finally:
        for attempt in range(30):
            try:
                shutil.rmtree(folder)
                break
            except OSError as error:
                if getattr(error, "winerror", None) not in (5, 32, 145) or attempt == 29:
                    raise
                time.sleep(0.5)


def designer_inventory(root):
    src = root / "FEBuilderGBA"
    project = ET.parse(src / "FEBuilderGBA.csproj")
    includes = sorted(n.get("Include").replace("\\", "/") for n in project.iter()
                      if n.tag.endswith("}Compile") and n.get("Include"))
    compiled_types = {Path(name).stem for name in includes if name.lower().endswith(".cs")}
    bindings, jumps = io.StringIO(), io.StringIO()
    events = csv.writer(bindings, lineterminator="\n")
    links = csv.writer(jumps, lineterminator="\n")
    events.writerow(["designer", "line", "control", "event", "handler", "implementation_lines"])
    links.writerow(["source", "line", "target_form"])
    forms = count = edges = 0
    for name in includes:
        path = src / name
        if name.lower().endswith(".designer.cs"):
            implementation = src / (name[:-len(".Designer.cs")] + ".cs")
            if not implementation.exists():
                continue
            forms += 1
            handlers = {}
            for line_no, line in enumerate(lines(implementation), 1):
                m = METHOD.match(line)
                if m:
                    handlers.setdefault(m[1], []).append(str(line_no))
            for line_no, line in enumerate(lines(path), 1):
                for match in BIND.finditer(line.split("//", 1)[0]):
                    control, event, handler = match.groups()
                    events.writerow([name, line_no, control or "this", event, handler,
                                     ",".join(handlers.get(handler, []))])
                    count += 1
        elif path.suffix.lower() == ".cs":
            for line_no, line in enumerate(lines(path), 1):
                for match in JUMP.finditer(line.split("//", 1)[0]):
                    if match[1] not in compiled_types:
                        continue
                    links.writerow([name, line_no, match[1]])
                    edges += 1
    return {"form-events.csv": bindings.getvalue(), "form-links.csv": jumps.getvalue()}, {
        "designer_pairs": forms, "explicit_event_bindings": count, "static_jump_sites": edges}


def inventory(root):
    src = root / "FEBuilderGBA"
    rows = []
    for form in ROOT_FORMS:
        code = lines(src / (form + ".cs"))
        locations = {}
        for number, line in enumerate(code, 1):
            match = METHOD.match(line)
            if match:
                locations.setdefault(match[1], []).append(number)
        for number, line in enumerate(lines(src / (form + ".Designer.cs")), 1):
            for match in BIND.finditer(line):
                control, event, handler = match.groups()
                rows.append({"id": f"{form}/{control or form}/{event}/{handler}",
                             "binding_line": number, "handler_lines": locations.get(handler, [])})
    program = lines(src / "Program.cs")
    start = next(i for i, line in enumerate(program) if "static bool ProcCommandLine()" in line)
    stop = next(i for i in range(start, len(program)) if "static void DebugTESTRunner()" in program[i])
    cli = []
    conditions = []
    for i in range(start, stop):
        line = program[i].strip()
        if line.startswith("#if "):
            conditions.append(line[4:])
        elif line == "#endif":
            conditions.pop()
        for match in COMMAND.finditer(line):
            cli.append({"option": match[1], "line": i + 1, "conditions": conditions.copy()})
    if len({row["id"] for row in rows}) != len(rows):
        raise ValueError("Duplicate binding IDs; review the source before updating the index")
    return {"schema": 1, "scope": "Static GUI root bindings and ProcCommandLine branches",
            "candidate_games_by_form": {form: list(games) for form, games in ROOT_FORMS.items()},
            "status": "inventory_only",
            "remaining": ["Conditional routing and applicability per game",
                          "Child windows, dynamic menus, keyboard and drag/drop paths",
                          "Per-operation expected behavior and runtime evidence"],
            "rows": rows, "cli": cli}


def runtime_matrix(report, directory):
    by_game = {}
    digests = set()
    for game in GAMES:
        proof = json.loads((directory / ("menus-"+game.lower()+".json")).read_text(encoding="utf-8"))
        if not proof["passed"] or proof["game"] != game or len(proof["cases"]) != 2:
            raise ValueError("Missing normal and expanded menu runs for "+game)
        digests.add(proof["exe_sha256"])
        observations = []
        for case in proof["cases"]:
            states = {(form,name):state for form,groups in case["root_controls"].items()
                      for state,names in groups.items() for name in names}
            writes = {route["control"]:route for route in case["routes"] if "reopened_value" in route}
            if len(writes) != 5 or not case["saved_sha256"]:
                raise ValueError("Missing saved and reopened editor observations for "+game)
            observations.append((states,writes))
        by_game[game] = observations
    if len(digests) != 1:
        raise ValueError("Menu reports were generated with different FEB executables")
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(["form","control","event","handler",*GAMES])
    for row in report["rows"]:
        form,control,event,handler = row["id"].split("/")
        cells = []
        for game in GAMES:
            if game not in report["candidate_games_by_form"][form]:
                cells.append("other main window")
                continue
            values = []
            for states,writes in by_game[game]:
                state = states[form,control]
                if form == "MainSimpleMenuForm" and event == "Click" and control in writes:
                    route = writes[control]
                    state += " write/reopen "+route["form"]+"."+route["edited_field"]
                values.append(state)
            cells.append(values[0] if values[0]==values[1] else "normal "+values[0]+" | linear "+values[1])
        writer.writerow([form,control,event,handler,*cells])
    return buffer.getvalue()


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, default=ROOT)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--routes", action="store_true", help="Validate direct menu routes using the .NET SDK")
    ap.add_argument("--runtime", action="store_true", help="Join root event bindings to the five normal/expanded Windows menu reports")
    args = ap.parse_args()
    report = inventory(args.root)
    tables, counts = designer_inventory(args.root)
    report["project_inventory"] = counts
    report["project_inventory"]["scope"] = "Compiled Designer/code pairs and lexical generic JumpForm call sites"
    output = args.root / "tests/linear64/coverage.json"
    if args.check:
        if report != json.loads(output.read_text(encoding="utf-8")):
            raise SystemExit("FEB entry points have changed; regenerate the coverage inventory")
    else:
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.runtime:
        tables["runtime-menus.csv"] = runtime_matrix(report, output.parent/"evidence")
    for name, content in tables.items():
        target = output.with_name(name)
        if args.check:
            if target.read_text(encoding="utf-8") != content:
                raise SystemExit(name + " differs from the compiled project sources")
        else:
            target.write_text(content, encoding="utf-8", newline="\n")
    if args.routes:
        with build_directory() as folder:
            candidate = Path(folder)/"routes.csv"
            build = Path(folder)/"bin"
            subprocess.run(["dotnet", "build", HERE/"EntryRoutes.csproj", "--nologo", "-o", build,
                            "-p:UseSharedCompilation=false", "-nodeReuse:false",
                            "-p:BaseIntermediateOutputPath="+str(Path(folder)/"obj")+"/",
                            "-p:RestoreSources="+folder], check=True, timeout=120)
            subprocess.run(["dotnet", build/"EntryRoutes.dll", args.root.resolve(), candidate],
                           check=True, timeout=120)
            with candidate.open(encoding="utf-8", newline="") as stream:
                rows = list(csv.DictReader(stream))
            bindings = {(r["form"], r["control"], r["event"], r["handler"]) for r in rows}
            if len(bindings) != len(report["rows"]):
                raise ValueError("The regional routes do not cover every root binding")
            map_settings = [r for r in rows if r["form"] == "MainSimpleMenuForm"
                            and r["handler"] == "MapSettingButton_Click"]
            expected = ("MapSettingFE6Form", "MapSettingFE7Form", "MapSettingFE7UForm", "MapSettingForm", "MapSettingForm")
            if any([r["target"] for r in map_settings if r[game] == "candidate"] != [form]
                   for game, form in zip(GAMES, expected)):
                raise ValueError("Regional chapter-settings branches changed; review against the main menu")
            target = output.with_name("root-routes.csv")
            if args.check:
                if target.read_text(encoding="utf-8") != candidate.read_text(encoding="utf-8"):
                    raise SystemExit("Root menu routes differ from the compiled sources")
            else:
                target.write_bytes(candidate.read_bytes())
    print(f"{len(report['rows'])} root bindings; {len(report['cli'])} CLI branches")
    print(counts)
