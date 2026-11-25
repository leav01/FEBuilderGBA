"""Build and run the x86 WinForms regression tests using Visual Studio's test platform."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent


def platform():
    vswhere = Path(os.environ["ProgramFiles(x86)"]) / "Microsoft Visual Studio/Installer/vswhere.exe"
    listing = subprocess.check_output([vswhere, "-latest", "-products", "*", "-find",
                                       "Common7/IDE/Extensions/TestPlatform/vstest.console.exe", "-utf8"])
    paths = listing.decode("utf-8-sig").strip().splitlines()
    if not paths:
        raise FileNotFoundError("Visual Studio Test Platform is required for the x86 checks")
    return Path(paths[0])


def build_library(output, exe):
    csc = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework/v4.0.30319/csc.exe"
    framework = platform().with_name("Microsoft.VisualStudio.QualityTools.UnitTestFramework.dll")
    subprocess.run([csc, "/nologo", "/target:library", "/platform:x86", "/r:System.Drawing.dll",
                    "/r:System.Windows.Forms.dll", "/r:" + str(framework), "/r:" + str(exe.resolve()),
                    "/out:" + str(output), HERE / "RomChecks.cs", HERE / "RomTests.cs"], check=True)


def main():
    library, *args = sys.argv[1:]
    with tempfile.TemporaryDirectory(prefix="vstest-", dir=Path(args[1]).parent) as temp:
        folder = Path(temp)
        options, log = folder / "arguments.txt", folder / "observed.txt"
        options.write_text("\n".join(args), encoding="utf-8")
        env = dict(os.environ, FEB64_TEST_ARGS=str(options), FEB64_TEST_LOG=str(log))
        proc = subprocess.run([platform(), library, "/Platform:x86", "/Tests:CheckRom",
                               "/ResultsDirectory:" + str(folder)], cwd=folder, env=env, capture_output=True)
        if log.exists():
            sys.stdout.buffer.write(log.read_bytes())
        if proc.returncode or not log.exists():
            sys.stderr.buffer.write(proc.stdout + proc.stderr)
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
