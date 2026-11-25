"""Run the ordinary FEB opener on isolated, unprotected ROM copies listed in a local manifest."""
import argparse
import collections
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

PROTECTED=re.compile(r"加密|解密|脱壳|加壳|加殼|保护码|保護|防改|防修改|防破解|已保护|保护版|protectioncode|protected|decrypted|encrypted",re.I)
HEADERS={b"AFEJ01":8<<20,b"AE7J01":16<<20,b"AE7E01":16<<20,b"BE8J01":16<<20,b"BE8E01":16<<20}

def digest(path):
    with path.open("rb") as f: return hashlib.file_digest(f,"sha256").hexdigest()

def records(args):
    groups=collections.defaultdict(list)
    for row in json.loads(args.index.read_text(encoding="utf8"))["items"]+json.loads(args.archives.read_text(encoding="utf8"))["members"]:
        groups[row["sha256"]].append(row)
    return groups

def run(args, group, rows, build):
    source=Path(rows[0]["path"])
    report=dict(sha256=group,exe_sha256=build,size=rows[0]["size"],header=rows[0]["header"])
    aliases=[r.get("source",r["path"]) for r in rows]
    sidecar=False
    for r in rows:
        if "source" not in r:
            p=Path(r["path"])
            sidecar |= any(n.name.casefold().startswith(p.stem.casefold()+"_protectioncode") for n in p.parent.glob("*ProtectionCode*.bin"))
    if any(PROTECTED.search(s) for s in aliases) or sidecar:
        return dict(report,status="skip-protection-indication")
    with source.open("rb") as f:
        f.seek(0xac); header=f.read(6)
    if header not in HEADERS or not HEADERS[header]<=source.stat().st_size<=64<<20:
        return dict(report,status="skip-unsupported")
    with tempfile.TemporaryDirectory(dir=args.reports,prefix="isolated-") as temp:
        working=Path(temp)/"source.gba"
        shutil.copyfile(source,working)
        if digest(working)!=group: raise RuntimeError("File changed during staging")
        try:
            proc=subprocess.run([args.runner,args.exe,working],cwd=args.exe.parent,stdin=subprocess.DEVNULL,
                                capture_output=True,timeout=args.timeout)
            stdout=proc.stdout.decode("utf8","replace").splitlines()
            marker=next((l for l in stdout if l.startswith("CORPUS_OK ")),None)
            opened=any(l.startswith("CORPUS_OPEN ") for l in stdout)
            if marker and proc.returncode==0:
                _,report["editor_digest"],report["relocated_text"],out=marker.split()
                report.update(status="passed",saved_bytes=int(out))
            else:
                report.update(status="failed-after-open" if opened else "skip-open-or-editor-unavailable",
                              exit=proc.returncode,error=proc.stderr.decode("utf8","replace")[-450:])
        except subprocess.TimeoutExpired as e:
            opened=b"CORPUS_OPEN " in (e.stdout or b"")
            report.update(status="timeout-after-open" if opened else "skip-open-timeout")
        if digest(working)!=group or digest(source)!=group: raise RuntimeError("Source integrity mismatch")
    return report

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ("index","archives","exe","runner","reports"):
        parser.add_argument("--"+name,required=True,type=lambda s:Path(s).resolve())
    parser.add_argument("--jobs",type=int,default=4)
    parser.add_argument("--timeout",type=int,default=65)
    parser.add_argument("--limit",type=int)
    parser.add_argument("--admitted",type=Path,help="Use the preceding build's normal-open results as the eligibility list")
    parser.add_argument("--ready-only",action="store_true",help="Process admissions already present during a batch run")
    parser.add_argument("--open-remaining",action="store_true",help="Use the current normal opener when there is no earlier decision")
    args=parser.parse_args()
    args.reports.mkdir(exist_ok=True,parents=True)
    if not args.runner.exists():
        args.runner.parent.mkdir(exist_ok=True,parents=True)
        compiler=Path(os.environ["WINDIR"])/"Microsoft.NET/Framework/v4.0.30319/csc.exe"
        subprocess.run([compiler,"/nologo","/target:exe","/platform:x86","/optimize+","/r:System.Drawing.dll",
                        "/r:System.Windows.Forms.dll","/r:"+str(args.exe),"/out:"+str(args.runner),
                        Path(__file__).with_name("CorpusProbe.cs").resolve()],check=True)
    groups=records(args)
    build=digest(args.exe)
    # Check a native extended game first, followed by a mix of header codes.
    selection=sorted(groups,key=lambda g:(not 32<<20<groups[g][0]["size"]<=64<<20,g))
    if args.admitted and args.open_remaining:
        selection.sort(key=lambda g:(args.admitted/(g+".json")).is_file())
    if args.admitted and args.ready_only:selection=[g for g in selection if (args.admitted/(g+".json")).is_file()]
    if args.limit:selection=selection[:args.limit]
    def check(g):
        path=args.reports/(g+".json")
        if args.admitted:
            prior=args.admitted/(g+".json")
            if not prior.exists() and not args.open_remaining: raise FileNotFoundError(prior)
            if prior.is_file():
                admission=json.loads(prior.read_text(encoding="utf8"))
                if admission["status"].startswith("skip-"):
                    result=dict(sha256=g,status=admission["status"],admission_exe=admission["exe_sha256"])
                    path.write_text(json.dumps(result)+"\n",encoding="utf8")
                    return result
        if path.exists():
            old=json.loads(path.read_text(encoding="utf8"))
            if old.get("exe_sha256")==build and old["status"] in ("passed","skip-protection-indication","skip-unsupported"):return old
        result=run(args,g,groups[g],build)
        path.write_text(json.dumps(result,ensure_ascii=True,indent=2)+"\n",encoding="utf8")
        return result
    counts=collections.Counter()
    with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
        futures={pool.submit(check,g):g for g in selection}
        for i,done in enumerate(concurrent.futures.as_completed(futures),1):
            r=done.result();counts[r["status"]]+=1
            if i%25==0 or i==len(selection):print(i,dict(counts),flush=True)
    return int(any("after-open" in status for status in counts))

if __name__=="__main__":raise SystemExit(main())
