"""Index conventional WinForms entry bindings at the start of the five-ROM audit."""
import argparse
import json
import re
from pathlib import Path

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


def lines(path):
    return path.read_text(encoding="utf-8-sig").splitlines()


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


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, default=ROOT)
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    report = inventory(args.root)
    output = args.root / "tests/linear64/coverage.json"
    if args.check:
        if report != json.loads(output.read_text(encoding="utf-8")):
            raise SystemExit("FEB entry points have changed; regenerate the coverage inventory")
    else:
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{len(report['rows'])} root bindings; {len(report['cli'])} CLI branches")
