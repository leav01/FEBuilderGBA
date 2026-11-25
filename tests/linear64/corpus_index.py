"""Inventory local GBA files and first-level archive members for corpus_checks. Keep all game data outside Git."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import zipfile
from corpus_checks import HEADERS, PROTECTED


def save(path,value):
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")


def zip_name(item):
    if item.flag_bits & 0x800 or item.filename.isascii():
        return item.filename
    try:
        return item.filename.encode("cp437").decode("gbk")
    except UnicodeError:
        return item.filename


def inspect_archive(path, root_id, args, result):
    row=dict(path=str(path),members=0)
    result["archives"].append(row)
    if PROTECTED.search(str(path)):
        row["skip"]="protection-indication"
        return
    with zipfile.ZipFile(path) if path.suffix.lower()==".zip" else PlainArchive(path,args.sevenzip) as archive:
        if isinstance(archive,zipfile.ZipFile):
            entries=[(zip_name(i),i.file_size,bool(i.flag_bits&1),i) for i in archive.infolist()]
        else:
            entries=[(name,size,locked,None) for name,size,locked in archive.entries]
        sidecars=[name.casefold() for name,_,_,_ in entries
                  if "protectioncode" in name.casefold() and name.casefold().endswith(".bin")]
        for name,size,locked,item in entries:
            if not name.lower().endswith(".gba"):continue
            row["members"]+=1
            if (locked or PROTECTED.search(name) or not 8<<20<=size<=64<<20 or
                    any(p.startswith(name[:-4].casefold()+"_protectioncode") for p in sidecars)):
                result["skips"].append([str(path),name,"protected-or-size"])
                continue
            if isinstance(archive,zipfile.ZipFile):
                with archive.open(item) as f:
                    header=f.read(0xc0)
                    if header[0xac:0xb2] not in HEADERS:
                        result["skips"].append([str(path),name,"unsupported-header"])
                        continue
                    data=header+f.read()
            else:
                data=archive.read(name)
            if len(data)!=size:raise ValueError("Archive size mismatch")
            if data[0xac:0xb2] not in HEADERS:
                result["skips"].append([str(path),name,"unsupported-header"])
                continue
            h=hashlib.sha256(data).hexdigest()
            local=args.output/"members"/(h+".gba")
            if not local.exists():local.write_bytes(data)
            result["members"].append(dict(path=str(local),source=str(path)+"!"+name,root=root_id,size=size,
                                          header=data[0xac:0xb0].decode("ascii"),sha256=h))


class PlainArchive:
    def __init__(self,path,sevenzip):
        self.path=path
        self.exe=sevenzip
    def __enter__(self):
        listing=subprocess.run([self.exe,"l","-slt","-ba","-sccUTF-8","--",self.path],stdin=subprocess.DEVNULL,
                               capture_output=True,check=True,timeout=20)
        self.entries=[]
        for block in listing.stdout.decode("utf8","replace").replace("\r","").strip().split("\n\n"):
            fields=dict(l.split(" = ",1) for l in block.splitlines() if " = " in l)
            if "Path" in fields and fields.get("Folder")!="+":self.entries.append(
                (fields["Path"],int(fields.get("Size") or 0),fields.get("Encrypted")!="-"))
        return self
    def __exit__(self,*error):pass
    def read(self,name):
        return subprocess.run([self.exe,"x","-so","-spd","--",self.path,name],stdin=subprocess.DEVNULL,
                              capture_output=True,check=True,timeout=45).stdout


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root",action="append",type=Path,required=True)
    ap.add_argument("--sevenzip",type=Path,required=True)
    ap.add_argument("--output",type=lambda s:Path(s).resolve(),required=True)
    args=ap.parse_args()
    (args.output/"members").mkdir(exist_ok=True,parents=True)
    direct=dict(items=[],archives=[],skips=[])
    archives=dict(archives=[],members=[],skips=[])
    for i,root in enumerate(args.root):
        for folder,_,names in os.walk(root.resolve()):
            protected_sidecars=[n.casefold() for n in names if "protectioncode" in n.casefold() and n.casefold().endswith(".bin")]
            for name in names:
                path=Path(folder)/name
                if path.suffix.lower() in (".7z",".zip",".rar"):
                    direct["archives"].append(str(path))
                    try:inspect_archive(path,i,args,archives)
                    except (OSError,ValueError,RuntimeError,zipfile.BadZipFile,subprocess.SubprocessError) as exc:
                        archives["archives"][-1]["skip"]=type(exc).__name__
                if path.suffix.lower()!=".gba":continue
                if PROTECTED.search(str(path)) or any(n.startswith(path.stem.casefold()+"_protectioncode") for n in protected_sidecars):
                    direct["skips"].append([str(path),"protection-indication"])
                    # Keep the fingerprint in the inventory so the opener can exclude other names for this image.
                with path.open("rb") as f:
                    header=f.read(0xc0);f.seek(0)
                    digest=hashlib.file_digest(f,"sha256").hexdigest()
                direct["items"].append(dict(path=str(path),root=i,size=path.stat().st_size,sha256=digest,
                                            header=header[0xac:0xb0].decode("ascii","backslashreplace")))
    save(args.output/"archives.json",archives)
    save(args.output/"index.json",direct)
