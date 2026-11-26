"""Package the tested Windows FEB build with the repository's tracked runtime resources."""
import argparse
import hashlib
from pathlib import Path
import shutil
import subprocess
import tempfile
import zipfile


def package(repo, build, destination, git):
    runtime=repo/"FEBuilderGBA/bin/Debug"
    records=subprocess.check_output([git,"-C",str(repo),"ls-files","-z","--","FEBuilderGBA/bin/Debug/config",
                                     "FEBuilderGBA/bin/Debug/7-zip32.dll"]).decode("utf-8").split("\0")
    entries={ (repo/path).relative_to(runtime).as_posix():repo/path for path in records if path }
    for name in ("FEBuilderGBA.exe","FEBuilderGBA.exe.config","FEBuilderGBA.pdb","FEBuilderGBA64-Expand.exe"):
        entries[name]=build/name
    ea=build/"tools/EventAssembler64"
    if not (ea/"ColorzCore.exe").is_file() or not (ea/"ColorzCore-LICENSE").is_file():
        raise FileNotFoundError("Run prepare-linear64-ea.ps1 first")
    for path in ea.rglob("*"):
        if path.is_file():
            entries[path.relative_to(build).as_posix()]=path
    # Only ship pristine upstream files. A used portable emulator also contains personal settings and game history.
    mgba = build / "tools/mGBA-rom64"
    for line in (repo / "tools/mgba-rom64-files.sha256").read_text(encoding="utf8").splitlines():
        expected, name = line.split("  ", 1)
        path = mgba / name
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError("Bundled emulator file differs from rom64-netlink-9: " + name)
        entries[path.relative_to(build).as_posix()] = path
    guide = repo / "docs/FEBuilderGBA64-用户指南.docx"
    entries[guide.name] = guide
    for name in ("README.md","README.7-zip32.dll.md"):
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
    args=parser.parse_args()
    package(Path(__file__).resolve().parents[1],args.build.resolve(),args.output.resolve(),args.git)
