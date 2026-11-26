"""Package the tested Windows FEB build with the repository's tracked runtime resources."""
import argparse
import hashlib
from pathlib import Path
import shutil
import subprocess
import tempfile
import zipfile


def tracked(repo, git, *paths):
    output = subprocess.check_output([git, "-C", str(repo), "ls-files", "-z", "--", *paths])
    return [Path(name) for name in output.decode("utf-8").split("\0") if name]


def package(repo, build, destination, git, tools_root):
    import json
    config = json.loads((build / "FEBuilderGBA.runtimeconfig.json").read_text(encoding="utf-8-sig"))
    frameworks = config["runtimeOptions"].get("includedFrameworks", [])
    if not any(f["name"] == "Microsoft.WindowsDesktop.App" and f["version"].startswith("10.") for f in frameworks):
        raise ValueError("Publish the self-contained .NET 10 win-x86 WinForms project first")
    required = ("FEBuilderGBA.exe", "FEBuilderGBA.dll", "FEBuilderGBA.Core.dll", "coreclr.dll",
                "hostfxr.dll", "hostpolicy.dll", "System.Windows.Forms.dll", "FEBuilderGBA.deps.json")
    for name in required:
        if not (build / name).is_file():
            raise FileNotFoundError(build / name)
    entries = {}
    for path in build.rglob("*"):
        rel = path.relative_to(build)
        if not path.is_file() or rel.parts[0].lower() in ("config", "tools"):
            continue
        if path.suffix.lower() in (".dll", ".exe", ".config", ".json", ".pdb", ".dat", ".txt", ".manifest"):
            entries[rel.as_posix()] = path
    for path in tracked(repo, git, "config/data", "config/translate"):
        entries[path.as_posix()] = repo / path
    patches = repo / "config/patch2"
    if not (patches / ".git").exists():
        raise FileNotFoundError("Initialize config/patch2 at the superproject's pinned revision")
    for path in tracked(patches, git, "."):
        entries["config/patch2/" + path.as_posix()] = patches / path
    entries["7-zip32.dll"] = repo / "FEBuilderGBA/lib/7-zip32.dll"
    entries["FEBuilderGBA64-Expand.exe"] = tools_root / "FEBuilderGBA64-Expand.exe"
    ea=tools_root/"tools/EventAssembler64"
    if not (ea/"ColorzCore.exe").is_file() or not (ea/"ColorzCore-LICENSE").is_file():
        raise FileNotFoundError("Run prepare-linear64-ea.ps1 first")
    for path in ea.rglob("*"):
        if path.is_file():
            entries[path.relative_to(tools_root).as_posix()]=path
    # Only ship pristine upstream files. A used portable emulator also contains personal settings and game history.
    mgba = tools_root / "tools/mGBA-rom64"
    for line in (repo / "tools/mgba-rom64-files.sha256").read_text(encoding="utf8").splitlines():
        expected, name = line.split("  ", 1)
        path = mgba / name
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError("Bundled emulator file differs from rom64-netlink-9: " + name)
        entries[path.relative_to(tools_root).as_posix()] = path
    guide = repo / "docs/FEBuilderGBA64-用户指南.docx"
    entries[guide.name] = guide
    for name in ("README.md","README.linear64.md"):
        entries[name]=repo/name
    destination.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=destination.parent,suffix=".tmp",delete=False) as f:
        temp=Path(f.name)
    try:
        with zipfile.ZipFile(temp,"w",zipfile.ZIP_DEFLATED,compresslevel=6) as archive:
            for name,path in sorted(entries.items()):
                if path.suffix.lower() in (".gba",".sav",".srm") or path.is_symlink():
                    raise ValueError("Unexpected runtime file: "+name)
                info=zipfile.ZipInfo(name,(2000,1,1,0,0,0))
                info.compress_type=zipfile.ZIP_DEFLATED
                info.create_system=0
                info.external_attr=0x20
                with archive.open(info,"w") as out, path.open("rb") as src:
                    shutil.copyfileobj(src,out)
        temp.replace(destination)
    finally:
        temp.unlink(missing_ok=True)
    print(f"{len(entries)} files, {destination.stat().st_size} bytes: {destination}")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--git",default="git")
    parser.add_argument("--tools-root",type=Path,help="directory containing the converter and tools/")
    args=parser.parse_args()
    package(Path(__file__).resolve().parents[1],args.build.resolve(),args.output.resolve(),args.git,(args.tools_root or args.build).resolve())
