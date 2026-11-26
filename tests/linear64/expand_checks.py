"""Exercise the standalone converter and reopen its outputs in the normal FEB editor."""
import argparse
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

MIB = 1 << 20
HERE = Path(__file__).resolve().parent


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def convert(tool, source):
    return subprocess.run([tool, "--convert", source], capture_output=True, timeout=45).returncode


def roundtrip(args, probe, work, game, length):
    source = work / "游戏 副本.gba"
    shutil.copyfile(args.fixtures / (game + ".gba"), source)
    if length:
        with source.open("r+b") as stream:
            stream.truncate(length)
            stream.seek(-1, 2)
            stream.write(b'X')  # A non-FF last byte must survive.
    original = digest(source)
    size = source.stat().st_size
    assert convert(args.converter, source) == 0
    result = work / "游戏 副本_64MiB" / source.name
    used = max(size, 32 * MIB)
    with result.open("rb") as stream, source.open("rb") as src:
        assert result.stat().st_size == 64 * MIB
        while part := src.read(MIB):
            assert stream.read(len(part)) == part
        while part := stream.read(MIB):
            assert part.count(255) == len(part)
    checksum = digest(result)
    record = Path(str(result) + ".feb64") / f"{checksum.upper()}-{used:08X}.space"
    assert record.is_file() and record.stat().st_size == 0
    assert convert(args.converter, result) == 0 and not (result.parent / (result.stem + "_64MiB")).exists()
    assert convert(args.converter, source) != 0 and digest(result) == checksum
    observation = subprocess.run([probe,args.exe,result,work/"edited.gba","--allocated-text"],
                                 capture_output=True,timeout=65)
    allocation = f"ALLOCATED {(used+3)&~3:08X}".encode()
    assert observation.returncode == 0 and allocation in observation.stdout, (observation.stdout,observation.stderr)
    assert digest(source) == original and digest(result) == checksum and record.is_file()
    return dict(game=game,source_bytes=size,output_bytes=result.stat().st_size,
                first_allocated_offset=hex((used+3)&~3),text_saved_and_reopened=True)


def failure_cases(args, work):
    source = work / "sample.gba"
    shutil.copyfile(args.fixtures/"FE8U.gba",source)
    destination = work / "sample_64MiB"
    guard = work / "sample_ProtectionCode1.bin"
    guard.touch()
    assert convert(args.converter,source) != 0 and not destination.exists()
    guard.unlink()
    with concurrent.futures.ThreadPoolExecutor(2) as threads:
        exits = list(threads.map(lambda _: convert(args.converter,source),range(2)))
    assert sorted(exits)==[0,1] and not list(work.glob(".feb64-expand-*"))
    full = work/"existing.gba"
    shutil.copyfile(destination/source.name,full)
    assert convert(args.converter,full)==0 and not Path(str(full)+".feb64").exists()
    with full.open("r+b") as stream:
        stream.truncate(64*MIB+1)
    assert convert(args.converter,full)!=0 and not (work/"existing_64MiB").exists()
    for name, id_bytes, size in [("unknown",b"TEST01",16*MIB),("short",b"BE8E01",MIB)]:
        invalid = work/(name+".gba")
        with invalid.open("wb") as stream:
            stream.seek(0xac)
            stream.write(id_bytes)
            stream.truncate(size)
        assert convert(args.converter,invalid)!=0 and not (work/(name+"_64MiB")).exists()


if __name__ == "__main__":
    if not __debug__: raise RuntimeError("Enable assertions for verification")
    ap=argparse.ArgumentParser(description=__doc__)
    for name in ("converter","exe","fixtures","report"):
        ap.add_argument("--"+name,type=lambda p:Path(p).resolve(),required=True)
    ap.add_argument("--probe",type=lambda p:Path(p).resolve(),help="Published .NET 10 CorpusProbe.exe")
    args=ap.parse_args()
    results=[]
    with tempfile.TemporaryDirectory(dir=args.report.parent) as directory:
        root=Path(directory)
        probe=args.probe
        if probe is None:
            probe=root/"CorpusProbe.exe"
            compiler=Path(os.environ["WINDIR"])/"Microsoft.NET/Framework/v4.0.30319/csc.exe"
            subprocess.run([compiler,"/nologo","/platform:x86","/optimize+","/target:exe","/r:System.Drawing.dll",
                            "/r:System.Windows.Forms.dll","/r:"+str(args.exe),"/out:"+str(probe),HERE/"CorpusProbe.cs"],check=True)
        cases=[(game,None) for game in ("FE6J","FE7J","FE7U","FE8J","FE8U")]
        cases.extend(("FE8U",size) for size in (32*MIB,32*MIB+1,40*MIB,48*MIB,60*MIB))
        for game,length in cases:
            with tempfile.TemporaryDirectory(dir=root) as case:
                results.append(roundtrip(args,probe,Path(case),game,length))
        failure_cases(args,root)
    result=dict(passed=True,converter_sha256=digest(args.converter),feb_sha256=digest(args.exe),cases=results,
                protected_rejected=True,race_preserves_winner=True,unchanged_existing_64=True,invalid_rejected=True)
    args.report.write_text(json.dumps(result,indent=2)+"\n",encoding="utf8")
    print(len(results),"expansion, allocation and reopen cases passed")
