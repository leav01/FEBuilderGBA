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


def shortcuts(root):
    config = lines(root / "FEBuilderGBA" / "Config.cs")
    dispatch = lines(root / "FEBuilderGBA" / "InputFormRef.cs")
    defaults = {}
    for line in config:
        match = re.search(r'SetDefaultIfEmpty\("ShortCut(Key|Value)(\d+)", (.*?)\);', line)
        if match:
            value = match[3].replace('U.GetCtrlKeyName() + "+', '"Ctrl+').strip('"')
            defaults[match[1], int(match[2])] = value
    for i, line in enumerate(config, 1):
        key = re.search(r'CheckKeys\(Program.Config.at\("ShortCutKey(\d+)"\), out ShortCutKeys\[(\d+)\]', line)
        if key:
            slot = int(key[1])
            if slot != 1 + int(key[2]):
                raise ValueError("Shortcut slot index differs")
            yield ("shortcut slot", "Config.cs", i, "Config", "ShortCutKey"+str(slot), "configuration",
                   "ShortCutValue"+str(slot), f"default key={defaults['Key',slot]} action={defaults['Value',slot]}")
    start = next(i for i,line in enumerate(dispatch) if 'switch (U.atoi(Program.Config.at("ShortCutValue"' in line)
    end = next(i for i in range(start+1, len(dispatch)) if dispatch[i].strip() == "};")
    for i in range(start+1, end):
        action = re.match(r"\s*case (0x[0-9A-Fa-f]+|\d+):", dispatch[i])
        if action:
            first = dispatch[i+1].strip().rstrip(";")
            yield ("shortcut action", "InputFormRef.cs", i+1, "InputFormRef", "ShortCutValue", "KeyDown",
                   action[1], first)


def runtime_matrix(report, directory):
    from menu_checks import MORE_FIELDS, detail_routes
    by_game = {}
    digests = set()
    for game in GAMES:
        proof = json.loads((directory / ("menus-"+game.lower()+".json")).read_text(encoding="utf-8"))
        if not proof["passed"] or proof["game"] != game or len(proof["cases"]) != 2:
            raise ValueError("Missing normal and expanded menu runs for "+game)
        digests.add(proof["exe_sha256"])
        details = json.loads((directory / ("details-"+game.lower()+".json")).read_text(encoding="utf-8"))
        if not details["passed"] or details["game"] != game or len(details["cases"]) != 2:
            raise ValueError("Missing normal and expanded detailed editor runs for "+game)
        digests.add(details["exe_sha256"])
        more = json.loads((directory / ("more-tables-"+game.lower()+".json")).read_text(encoding="utf-8"))
        if not more["passed"] or more["game"] != game or len(more["cases"]) != 2:
            raise ValueError("Missing regional table runs for "+game)
        digests.add(more["exe_sha256"])
        observations = []
        for case, primary, secondary in zip(proof["cases"],details["cases"],more["cases"]):
            states = {(form,name):state for form,groups in case["root_controls"].items()
                      for state,names in groups.items() for name in names}
            if not all(c["input_bytes"]==case["input_bytes"] and c["saved_sha256"] for c in (case,primary,secondary)):
                raise ValueError("Mismatched menu inputs or unsaved output for "+game)
            writes = {("MainSimpleMenuForm",r["control"]):r for r in case["routes"] if "reopened_value" in r}
            if len(writes) != 5:
                raise ValueError("Missing saved and reopened editor observations for "+game)
            detailed_routes = primary["routes"]+secondary["routes"]
            for route in detailed_routes:
                if "reopened_value" in route:
                    writes["MainFE"+game[2]+"Form",route["control"]] = route
            expected = {(name, form_name, field) for name, form_name, _, field in detail_routes(game)+detail_routes(game,MORE_FIELDS)}
            observed = {(r["control"], r["form"], r["edited_field"]) for r in detailed_routes if "reopened_value" in r}
            if not expected or observed != expected or len(writes) != 5 + len(expected):
                raise ValueError("Missing detailed editor observations for "+game)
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
                if event == "Click" and (form,control) in writes:
                    route = writes[form,control]
                    state += " "+route.get("operation","write/reopen")+" "+route["form"]+"."+route["edited_field"]
                values.append(state)
            cells.append(values[0] if values[0]==values[1] else "normal "+values[0]+" | linear "+values[1])
        writer.writerow([form,control,event,handler,*cells])
    return buffer.getvalue()


def entry_evidence(report, output, tables):
    """Include every indexed action, keeping untested child events visible in the five columns."""
    proof_dir = output.parent/"evidence"
    roots = {}
    for r in csv.DictReader(io.StringIO(tables["runtime-menus.csv"])):
        roots[r["form"],r["control"],r["event"],r["handler"]] = r
    observed = {}
    shown = {}
    designer_actions = {}
    for game in GAMES:
        for mode in ("menus","details","more-tables"):
            name = f"{mode}-{game.lower()}.json"
            data = json.loads((proof_dir/name).read_text(encoding="utf8"))
            for r in data["cases"][1]["routes"]:
                shown[r["form"], game] = f"window loaded, selected record verified after reopening [evidence/{name}]"
                observed.setdefault((r["form"],"WriteButton","Click"),{})[game] = (
                    f"write/reopen {r['edited_field']} [evidence/{name}]")
        name=f"shops-{game.lower()}.json"
        shops=json.loads((proof_dir/name).read_text(encoding="utf-8"))
        if not shops["passed"] or len(shops["stages"])!=2: raise ValueError(name)
        outcome=f"two relocated shop catalogs, write/reopen B0 [evidence/{name}]"
        observed.setdefault(("ItemShopForm","WriteButton","Click"),{})[game]=outcome
        observed.setdefault(("MainFE"+game[2]+"Form","ItemShopButton","Click"),{})[game]=outcome
        shown["ItemShopForm",game] = f"shop window loaded, catalogs reopened [evidence/{name}]"
        designer_actions["ItemShopForm","B0","ValueChanged",game] = f"changed item ID, checked persisted catalog [evidence/{name}]"
        if all(len(s["shops"])>1 for s in shops["stages"]):
            designer_actions["ItemShopForm","SHOP_LIST","SelectedIndexChanged",game] = f"selected different catalogs and checked base address and goods [evidence/{name}]"
        name=f"ai-operands-{game.lower()}.json"
        ai=json.loads((proof_dir/name).read_text(encoding="utf-8"))
        if not ai["passed"] or not ai["saved_operands"]: raise ValueError(name)
        for control in ("UpdateButton","AllWriteButton"):
            designer_actions["AIScriptForm",control,"Click",game]=f"high operands applied and saved, independently read from disk [evidence/{name}]"
        for operand in ai["saved_operands"]:
            shown[operand["dialog"],game]=f"modal window visible, checked initial and returned operand [evidence/{name}]"
        name = f"resource-pointers-{game.lower()}.json"
        pointer_proof = json.loads((proof_dir / name).read_text(encoding="utf-8"))
        if not pointer_proof["passed"] or len(pointer_proof["cases"]) != 2: raise ValueError(name)
        observed.setdefault(("CStringForm","WriteButton","Click"),{})[game] = f"edited C string, checked pointer and bytes [evidence/{name}]"
        name = f"graphic-previews-{game.lower()}.json"
        previews = json.loads((proof_dir / name).read_text(encoding="utf-8"))
        if not previews["passed"] or set(previews["stages"]) != {"first","second"}: raise ValueError(name)
        for form, editor in previews["editors"].items():
            outcome = f"opened {form}, rendered {len(editor['images'])} selections at three addresses [evidence/{name}]"
            observed.setdefault(("MainFE"+game[2]+"Form",editor["control"],"Click"),{})[game] = outcome
            shown[form,game] = outcome
        name = f"icon-png-{game.lower()}.json"
        icon = json.loads((proof_dir / name).read_text(encoding="utf-8"))
        if not icon["passed"] or len(icon["stages"]) != 3: raise ValueError(name)
        observed.setdefault(("ImageItemIconForm","ExportButton","Click"),{})[game] = f"indexed PNG saved and tile bytes checked at three table addresses [evidence/{name}]"
        name = f"graphics-dump-{game.lower()}.json"
        exports = json.loads((proof_dir/name).read_text(encoding="utf-8"))
        if not exports["passed"] or [r["mode"] for r in exports["cases"]] != [0,2,4]: raise ValueError(name)
        outcome = f"last pointer found, recommended palette checked, three PNG and binary exports verified [evidence/{name}]"
        shown["GraphicsToolForm",game] = outcome
        designer_actions["MainFE"+game[2]+"Form","GraphicsToolStripMenuItem","Click",game] = outcome
        designer_actions["GraphicsToolForm","DataDumpButton","Click",game] = outcome
        if game in ("FE6J","FE7J","FE8J"):
            trans = output.parent/"zh-evidence"
            label = game.lower()
            for layout in ("original","linear"):
                for kind in ("dialogue","item"):
                    receipt = json.loads((trans/f"zh-{layout}-{kind}-{label}.json").read_text(encoding="utf-8"))
                    if not receipt["passed"] or receipt["exe_sha256"]!=exports["exe_sha256"]:
                        raise ValueError("Different or incomplete ZH_TBL editor receipt: "+game)
            source = f"[zh-evidence/zh-linear-dialogue-{label}.json] [zh-evidence/zh-linear-item-{label}.json]"
            result = "Japanese ROM with recognized ZH_TBL selector, both fixed-size glyph records searched, imported, saved and read back "+source
            shown["FontZHForm",game] = result
            designer_actions["MainFE"+game[2]+"Form","FontButton","Click",game] = result
            for control in ("ImportButton","SearchButton"):
                designer_actions["FontZHForm",control,"Click",game] = result
            designer_actions["FontZHForm","WriteButton","Click",game] = "invoked by single-glyph PNG import; complete undo and redo "+source
            designer_actions["FontZHForm","FontType","SelectedIndexChanged",game] = result
        if game == "FE8U":
            utf8=json.loads((output.parent/"zh-evidence"/"utf8-project-fe8u.json").read_text(encoding="utf-8"))
            if not utf8["passed"] or utf8["exe_sha256"]!=exports["exe_sha256"]: raise ValueError("UTF-8 project receipt")
            gua=json.loads((output.parent/"zh-evidence"/"utf8-gua-v311-fe8u.json").read_text(encoding="utf-8"))
            if not gua["passed"] or gua["exe_sha256"]!=exports["exe_sha256"]: raise ValueError("Gua v3.11 editor receipt")
            result="UTF-8 projects (including Gua v3.11): both glyphs selected at three addresses, dialogue advance written and observed in game [zh-evidence/utf8-gua-v311-fe8u.json; zh-evidence/utf8-project-fe8u.json]"
            shown["FontForm",game]=result
            designer_actions["MainFE8Form","FontButton","Click",game]=result
            for control in ("SearchButton","WriteButton"):
                designer_actions["FontForm",control,"Click",game]=result
            designer_actions["FontForm","FontType","SelectedIndexChanged",game]=result
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer,lineterminator="\n")
    writer.writerow(["binding","source","line","owner","control","event","handler","conditions",*GAMES])
    indexed=set()
    for r in csv.DictReader(io.StringIO(tables["form-events.csv"])):
        owner = r["designer"].removesuffix(".Designer.cs")
        control = owner if r["control"]=="this" else r["control"]
        key = owner,control,r["event"]
        indexed.add(key)
        state = roots.get((*key,r["handler"]),{})
        proof = dict(observed.get(key,{}))
        for game in GAMES:
            if (*key,game) in designer_actions:
                proof[game] = designer_actions[(*key,game)]
            if control == owner and r["event"] == "Load" and (owner,game) in shown:
                proof[game] = shown[owner,game]
        cells=[]
        for game in GAMES:
            value=proof.get(game,state.get(game,"unverified"))
            if owner=="FontZHForm" and game in ("FE7U","FE8U"):
                value="unavailable on this base: every FontZHForm menu branch requires is_multibyte and ZH_TBL [root-routes.csv]"
            if game in proof and "write/reopen" in state.get(game,"") and owner in ROOT_FORMS:
                value=state[game]+" | "+value
            cells.append(value)
        writer.writerow(["designer",r["designer"],r["line"],owner,control,r["event"],r["handler"],"",*cells])
    registrations=output.with_name("form-registrations.csv")
    with registrations.open(encoding="utf-8",newline="") as f:
        generic=next(r for r in csv.DictReader(f) if r["owner"]=="InputFormRef" and r["receiver"]=="this.WriteButton"
                     and r["event_or_helper"]=="Click" and r["handler_or_arguments"]=="WriteHandler")
    for (owner,control,event),proof in sorted(observed.items()):
        if (owner,control,event) not in indexed:
            if (control,event) != ("WriteButton","Click"):
                raise ValueError(f"Missing Designer binding for {owner}.{control}.{event}")
            writer.writerow(["observed control",generic["source"],generic["line"],owner,control,event,"WriteHandler","",
                             *[proof.get(g,"unverified") for g in GAMES]])
    with registrations.open(encoding="utf-8",newline="") as f:
        for r in csv.DictReader(f):
            states = ["unverified"]*len(GAMES)
            if (r["owner"], r["method"], r["event_or_helper"]) == ("InputFormRef","MakeInjectionAddrCallback","MouseDoubleClick"):
                states=[f"double click returned a low/high cartridge pointer [evidence/resource-pointers-{g.lower()}.json]" for g in GAMES]
            if (r["owner"],r["event_or_helper"]) == ("ImageItemIconForm","AllowDropFilename"):
                states=[f"edited PNG dropped, saved ROM checked at three addresses [evidence/icon-png-{g.lower()}.json]" for g in GAMES]
            if (r["owner"],r["event_or_helper"],r["handler_or_arguments"])==("AIScriptForm","Click","ParamLabel_Clicked"):
                for i,game in enumerate(GAMES):
                    name = f"ai-operands-{game.lower()}.json"
                    proof = json.loads((proof_dir/name).read_text(encoding="utf-8"))
                    if not proof["passed"] or not proof["saved_operands"]: raise ValueError(name)
                    states[i]=f"{len(proof['saved_operands'])} operand dialogs saved/reopened [evidence/{name}]"
            writer.writerow(["runtime registration",r["source"],r["line"],r["owner"],r["receiver"],r["event_or_helper"],
                             r["handler_or_arguments"],r["conditions"],*states])
    for row in report["cli"]:
        states=["unverified"]*len(GAMES)
        for i,game in enumerate(GAMES):
            if row["option"]=="--lint": states[i]=f"FELint [evidence/{game.lower()}-candidate-lint.json]"
            if row["option"]=="--rebuild": states[i]=f"move/replay/conflict [evidence/rebuild-{game.lower()}.json]"
            if row["option"]=="--pointercalc":
                name = f"pointer-cli-{game.lower()}.json"
                proof = json.loads((proof_dir/name).read_text(encoding="utf-8"))
                if not proof["passed"] or len(proof["cases"]) != 4: raise ValueError(name)
                states[i] = f"low/high in both ROMs: data and reference matched [evidence/{name}]"
            if row["option"]=="--makeups":
                name=f"ups-cli-{game.lower()}.json"
                proof=json.loads((proof_dir/name).read_text(encoding="utf-8"))
                if not proof["passed"] or proof["target_bytes"] != 64 << 20: raise ValueError(name)
                states[i]=f"created UPS, independently replayed 64 MiB [evidence/{name}]"
            if row["option"]=="--songexchange":
                name = f"song-exchange-{game.lower()}.json"
                proof = json.loads((proof_dir / name).read_text(encoding="utf-8"))
                if not proof["passed"] or len(proof["cases"]) != 2: raise ValueError(name)
                states[i] = f"two imported songs, relocated track jumps and shared wave checked [evidence/{name}]"
            if row["option"]=="--disasm":
                name = f"disasm-{game.lower()}.json"
                d = json.loads((proof_dir / name).read_text(encoding="utf-8"))
                if not d["passed"] or len(d["cases"]) != 2: raise ValueError(name)
                states[i] = f"full listing with expected normal/high Thumb instructions [evidence/{name}]"
        writer.writerow(["CLI","Program.cs",row["line"],"Program",row["option"],"command","ProcCommandLine",
                         " && ".join(row["conditions"]),*states])
    keys = {}
    for g in GAMES:
        name=f"keys-{g.lower()}.json"
        proof=json.loads((proof_dir/name).read_text(encoding="utf-8"))
        if not proof["passed"] or [len(c["routes"]) for c in proof["cases"]] != [3,3]: raise ValueError(name)
        keys[g] = proof["shortcuts"]
    for row in shortcuts(output.parents[2]):
        states=[]
        for g in GAMES:
            if row[0]=="shortcut slot":
                tested=row[4].removeprefix("ShortCutKey") in keys[g]
            else:
                tested=any(int(row[6],0) in slot["actions"] for slot in keys[g].values())
            states.append(f"KeyDown, write/close/reopen [evidence/keys-{g.lower()}.json]" if tested else "unverified")
        writer.writerow([*row,*states])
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
            registrations = Path(folder)/"registrations.csv"
            build = Path(folder)/"bin"
            subprocess.run(["dotnet", "build", HERE/"EntryRoutes.csproj", "--nologo", "-o", build,
                            "-p:UseSharedCompilation=false", "-nodeReuse:false",
                            "-p:BaseIntermediateOutputPath="+str(Path(folder)/"obj")+"/",
                            "-p:RestoreSources="+folder], check=True, timeout=120)
            subprocess.run(["dotnet", build/"EntryRoutes.dll", args.root.resolve(), candidate, registrations],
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
            target = output.with_name("form-registrations.csv")
            if args.check:
                if target.read_text(encoding="utf-8") != registrations.read_text(encoding="utf-8"):
                    raise SystemExit("Runtime control registrations differ from the project sources")
            else:
                target.write_bytes(registrations.read_bytes())
    if args.runtime:
        target=output.with_name("entry-evidence.csv")
        contents=entry_evidence(report,output,tables)
        if args.check:
            if target.read_text(encoding="utf-8")!=contents:
                raise SystemExit("Entry evidence differs from source and run reports")
        else:
            target.write_text(contents,encoding="utf-8",newline="\n")
    print(f"{len(report['rows'])} root bindings; {len(report['cli'])} CLI branches")
    print(counts)
