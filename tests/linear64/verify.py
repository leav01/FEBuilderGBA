"""Run the five-region regression suite on a single Windows FEB build."""
import argparse
import concurrent.futures
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from mstest_host import build_library
from run_checks import sha

HERE = Path(__file__).resolve().parent


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    for name in ("exe", "fixtures", "project", "portrait-rom", "mgba", "arm-bin", "reports"):
        ap.add_argument("--" + name, required=True, type=lambda x: Path(x).resolve())
    ap.add_argument("--baseline-exe", type=lambda x: Path(x).resolve())
    args = ap.parse_args()
    fixture_list = json.loads((HERE / "fixtures.json").read_text(encoding="utf-8"))["originals"]
    roms = {item["game"]: args.fixtures / (item["game"] + ".gba") for item in fixture_list}
    for item in fixture_list:
        if sha(roms[item["game"]]) != item["sha256"]:
            raise ValueError("Incorrect original: " + item["game"])
    args.reports.mkdir(parents=True, exist_ok=True)

    def check(tool, name, exe, *options):
        target = args.reports / (name + ".json")
        cmd = [sys.executable, HERE / (tool + ".py"), "--exe", exe, "--report", target, *options]
        result = subprocess.run(cmd, capture_output=True, cwd=HERE, timeout=600)
        if result.returncode:
            diagnostic = (result.stdout + result.stderr).decode(errors="replace")[-700:]
            raise RuntimeError(f"{name} failed, see {target}\n{diagnostic}")
        data = json.loads(target.read_text(encoding="utf-8"))
        if not data["passed"] or data.get("exe_sha256", data.get("feb_sha256")) != sha(exe):
            raise ValueError("Evidence does not match the executable: " + name)
        print(name, "passed", flush=True)

    def inspect_feb():
        for game, rom in roms.items():
            code = game.lower()
            check("baseline", code + "-candidate-lint", args.exe, "--rom", rom)
            check("gui_checks", "gui-" + code, args.exe, "--rom", rom, "--extended")
            check("cli_checks", code + "-extended-cli", args.exe, "--project", rom)
        check("cli_checks", "project-cli", args.exe, "--project", args.project)

    def inspect_baseline():
        for game, rom in roms.items():
            check("baseline", game.lower() + "-baseline", args.baseline_exe, "--rom", rom)
            check("gui_checks", "gui-" + game.lower() + "-baseline", args.baseline_exe, "--rom", rom)

    with tempfile.TemporaryDirectory(prefix="feb-suite-") as temp:
        library = Path(temp) / "FEB64Tests.dll"
        build_library(library, args.exe)

        def inspect_io(game):
            extra = ["--portrait-rom", args.portrait_rom] if game == "FE8U" else []
            check("run_checks", "io-" + game.lower(), args.exe, "--runner", library, "--rom", roms[game], *extra)

        def inspect_mgba():
            opts = ["--runner", library, "--rom", roms["FE8U"], "--mgba", args.mgba, "--arm-bin", args.arm_bin]
            check("debug_checks", "debug-fe8u", args.exe, *opts)
            check("debug_checks", "ram-fe8u", args.exe, "--ram", *opts)

        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            jobs = [pool.submit(inspect_feb), pool.submit(inspect_mgba)]
            if args.baseline_exe:
                jobs.append(pool.submit(inspect_baseline))
            jobs.extend(pool.submit(inspect_io, game) for game in roms)
            errors = []
            for future in concurrent.futures.as_completed(jobs):
                try:
                    future.result()
                except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
                    errors.append(str(exc))
            if errors:
                raise RuntimeError("\n".join(errors))


if __name__ == "__main__":
    main()
