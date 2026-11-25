"""Run the five-region regression suite on a single Windows FEB build."""
import argparse
import concurrent.futures
import json
import subprocess
import sys
import threading
from pathlib import Path

from mstest_host import build_library
from run_checks import sha, test_directory

HERE = Path(__file__).resolve().parent


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    for name in ("exe", "fixtures", "project", "portrait-rom", "mgba", "arm-bin", "reports"):
        ap.add_argument("--" + name, required=True, type=lambda x: Path(x).resolve())
    ap.add_argument("--baseline-exe", type=lambda x: Path(x).resolve())
    ap.add_argument("--sevenzip", type=lambda x: Path(x).resolve())
    ap.add_argument("--ea", type=lambda x: Path(x).resolve())
    args = ap.parse_args()
    fixture_list = json.loads((HERE / "fixtures.json").read_text(encoding="utf-8"))["originals"]
    roms = {item["game"]: args.fixtures / (item["game"] + ".gba") for item in fixture_list}
    for item in fixture_list:
        if sha(roms[item["game"]]) != item["sha256"]:
            raise ValueError("Incorrect original: " + item["game"])
    args.reports.mkdir(parents=True, exist_ok=True)
    digests = {args.exe: sha(args.exe)}
    if args.baseline_exe:
        digests[args.baseline_exe] = sha(args.baseline_exe)
    emulator_session = threading.Lock()

    def check(tool, name, exe, *options):
        target = args.reports / (name + ".json")
        cmd = [sys.executable, HERE / (tool + ".py"), "--exe", exe, "--report", target, *options]
        result = subprocess.run(cmd, capture_output=True, cwd=HERE, timeout=600)
        if result.returncode:
            diagnostic = (result.stdout + result.stderr).decode(errors="replace")[-700:]
            raise RuntimeError(f"{name} failed, see {target}\n{diagnostic}")
        data = json.loads(target.read_text(encoding="utf-8"))
        if not data["passed"] or data.get("exe_sha256", data.get("feb_sha256")) != digests[exe]:
            raise ValueError("Evidence does not match the executable: " + name)
        print(name, "passed", flush=True)

    def inspect_feb():
        for game, rom in roms.items():
            code = game.lower()
            check("baseline", code + "-candidate-lint", args.exe, "--rom", rom)
            archive = ["--sevenzip", args.sevenzip] if args.sevenzip else []
            check("gui_checks", "gui-" + code, args.exe, "--rom", rom, "--extended", *archive)
            check("menu_checks", "menus-" + code, args.exe, "--rom", rom, "--runner", library)
            if args.sevenzip:
                check("archive_checks", "archive-" + code, args.exe, "--rom", rom, *archive)
            check("cli_checks", code + "-extended-cli", args.exe, "--project", rom)
            real_project = ["--project", args.portrait_rom] if game == "FE8U" else []
            with emulator_session:
                check("rebuild_checks", "rebuild-" + code, args.exe, "--rom", rom, "--mgba", args.mgba, *real_project)
        check("cli_checks", "project-cli", args.exe, "--project", args.project)

    def inspect_baseline():
        for game, rom in roms.items():
            check("baseline", game.lower() + "-baseline", args.baseline_exe, "--rom", rom)
            check("gui_checks", "gui-" + game.lower() + "-baseline", args.baseline_exe, "--rom", rom)

    with test_directory(None, "feb-suite-") as temp:
        library = Path(temp) / "FEB64Tests.dll"
        build_library(library, args.exe)

        def inspect_io(game):
            extra = ["--portrait-rom", args.portrait_rom] if game == "FE8U" else []
            if args.ea:
                extra += ["--ea",args.ea]
            check("run_checks", "io-" + game.lower(), args.exe, "--runner", library, "--rom", roms[game], *extra)

        def inspect_mgba():
            opts = ["--runner", library, "--mgba", args.mgba, "--arm-bin", args.arm_bin]
            for game, rom in roms.items():
                with emulator_session:
                    check("debug_checks", "debug-" + game.lower(), args.exe, "--rom", rom, *opts)
                    check("debug_checks", "ram-" + game.lower(), args.exe, "--ram", "--rom", rom, *opts)
                    check("dialogue_checks", "dialogue-" + game.lower(), args.exe, "--rom", rom,
                          "--runner", library, "--mgba", args.mgba)
                    check("music_checks", "music-" + game.lower(), args.exe, "--rom", rom,
                          "--runner", library, "--mgba", args.mgba)
                    check("portrait_play_checks", "portrait-play-" + game.lower(), args.exe, "--rom", rom,
                          "--runner", library, "--mgba", args.mgba)

        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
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
    if any(sha(exe) != digest for exe, digest in digests.items()):
        raise RuntimeError("Executable changed during verification")


if __name__ == "__main__":
    main()
