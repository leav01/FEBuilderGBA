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
                    "/out:" + str(output), HERE / "RomChecks.cs", HERE / "EmulatorChecks.cs", HERE / "FontChecks.cs", HERE / "ShopChecks.cs", HERE / "PointerChecks.cs",
                    HERE / "EventFlowChecks.cs", HERE / "RomTests.cs"], check=True)


def main():
    library, *args = sys.argv[1:]
    with tempfile.TemporaryDirectory(prefix="vstest-", dir=Path(args[1]).parent) as temp:
        folder = Path(temp)
        options, log = folder / "arguments.txt", folder / "observed.txt"
        options.write_text("\n".join(args), encoding="utf-8")
        env = dict(os.environ, FEB64_TEST_ARGS=str(options), FEB64_TEST_LOG=str(log))
        command = [platform(), library, "/Platform:x86", "/Tests:CheckRom", "/ResultsDirectory:" + str(folder)]
        marker = folder/"observed.txt.passed"
        for attempt in range(2):
            marker.unlink(missing_ok=True)
            log.unlink(missing_ok=True)
            with subprocess.Popen(command,cwd=Path(args[3]).resolve().parent,env=env,
                                  stdout=subprocess.PIPE,stderr=subprocess.PIPE) as host:
                try:
                    output,errors = host.communicate(timeout=180 if args[0].startswith(("menus", "details")) else 100)
                except subprocess.TimeoutExpired:
                    subprocess.run(["taskkill","/F","/T","/PID",str(host.pid)],capture_output=True)
                    host.communicate(timeout=10)
                    if log.exists(): sys.stderr.buffer.write(log.read_bytes()[-2000:])
                    print("Timed out waiting for the isolated FEB test: "+args[0],file=sys.stderr)
                    return 1
                proc = subprocess.CompletedProcess(command,host.returncode,output,errors)
            # Some Windows hosts close their result socket after the STA test has finished.
            # Repeat an isolated ROM check only if its assertions completed before that failure.
            transport = b"TestPlatform.CommunicationUtilities.LengthPrefixCommunicationChannel"
            if (not proc.returncode or not marker.exists() or attempt or args[0] in ("debugger","ram","archive-save")
                    or transport not in proc.stderr + proc.stdout):
                break
            print("Repeating completed test after a Visual Studio result-channel failure.", flush=True)
        if log.exists():
            sys.stdout.buffer.write(log.read_bytes())
        if proc.returncode or not log.exists() or not marker.exists():
            sys.stderr.buffer.write(proc.stdout + proc.stderr)
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
