"""Compare FELint on two copies of a local FE project and test failed-rebuild isolation."""
import argparse
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from run_checks import MIB, sha


def invoke(exe, rom, option):
    return subprocess.run([exe, "--rom=" + str(rom), option], cwd=exe.parent,
                          capture_output=True, timeout=240)


def diagnostics(output):
    # FEB emits through both the UTF-8 stream writer and the Windows console encoding.
    lines = []
    for line in output.splitlines():
        try:
            value = line.decode("utf-8")
        except UnicodeDecodeError:
            value = line.decode("mbcs", errors="replace")
        if not lines or lines[-1] != value:
            lines.append(value)
    return lines


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("exe", "project", "report"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    exe, project = args.exe.resolve(), args.project.resolve()
    if project.stat().st_size > 32 * MIB:
        raise ValueError("Expected a traditional-capacity FE project")
    results = {"exe_sha256": sha(exe), "project_sha256": sha(project),
               "project_bytes": project.stat().st_size}
    with tempfile.TemporaryDirectory(prefix="feb64-cli-") as temp:
        root = Path(temp)
        for capacity in ("original", "linear"):
            folder = root / capacity
            folder.mkdir()
            rom = folder / "project.gba"
            shutil.copyfile(project, rom)
            if capacity == "linear":
                with rom.open("ab") as fp:
                    remaining = 40 * MIB - fp.tell()
                    while remaining:
                        count = min(MIB, remaining)
                        fp.write(b"\xff" * count)
                        remaining -= count
            before = sha(rom)
            proc = invoke(exe, rom, "--lint")
            # Keep diagnostics including their addresses. Ignore only fixture directory names.
            output = (proc.stdout + proc.stderr).replace(str(folder).encode(), b"<fixture>")
            results[capacity] = {"exit": proc.returncode, "bytes": rom.stat().st_size,
                                 "unchanged": sha(rom) == before,
                                 "diagnostics": diagnostics(output)}
        before_files = set(p.relative_to(folder) for p in folder.rglob("*"))
        proc = invoke(exe, rom, "--rebuild")
        extra = set(p.relative_to(folder) for p in folder.rglob("*")) - before_files
        output = (proc.stdout + proc.stderr).decode("utf-8", errors="replace")
        results["rebuild"] = {"exit": proc.returncode, "diagnostic": output.strip(),
                              "unchanged": sha(rom) == before, "created": sorted(map(str, extra))}
    a, b, r = results["original"], results["linear"], results["rebuild"]
    results["passed"] = (a["unchanged"] and b["unchanged"] and sha(project) == results["project_sha256"]
                         and a["exit"] == b["exit"] and bool(a["diagnostics"])
                         and all("FEB assertion:" not in line for line in a["diagnostics"])
                         and a["diagnostics"] == b["diagnostics"] and r["exit"] != 0
                         and "Cannot relocate" in r["diagnostic"] and r["unchanged"] and not r["created"])
    args.report.write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("passed:", results["passed"], "FELint lines:", len(a["diagnostics"]), len(b["diagnostics"]),
          "rebuild exit:", r["exit"], "new files:", r["created"])
    return 0 if results["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
