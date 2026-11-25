"""Build an FE8U startup symbol ELF from independent assembly and verify it against the original ROM."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

from project_debug_checks import matching_elf
from run_checks import sha


def build(source, arm_bin, original, output):
    source, arm_bin, original, output = (path.resolve() for path in (source,arm_bin,original,output))
    stock = next(r for r in json.loads(Path(__file__).with_name("fixtures.json").read_text(encoding="utf-8"))["originals"]
                 if r["game"] == "FE8U")
    raw = original.read_bytes()
    if hashlib.sha256(raw).hexdigest() != stock["sha256"]:
        raise ValueError("Expected the verified FE8U original")
    expected_sha1 = (source/"checksum.sha1").read_text().split()[0]
    if hashlib.sha1(raw).hexdigest() != expected_sha1:
        raise ValueError("The disassembly source targets a different ROM")
    asm = source/"src/crt0.s"
    output.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        work=Path(temp)
        subprocess.run([arm_bin/"arm-none-eabi-as.exe","-mcpu=arm7tdmi","-I",source/"include",
                        "-o","crt0.o",asm],cwd=work,check=True)
        # Stack symbols and IRQ table come from the stock ldscript and sym_iwram.
        # AgbMain is the stock Thumb entry in asmmap_FE8, with its state bit set.
        subprocess.run([arm_bin/"arm-none-eabi-ld.exe","-Ttext=0x080000C0","-e","crt0",
                        "--defsym=__sp_irq=0x03007FA0","--defsym=__sp_usr=0x03007E00",
                        "--defsym=gIRQHandlers=0x030030F0","--defsym=AgbMain=0x08000A21",
                        "-o","fe8u-startup.elf","crt0.o"],cwd=work,check=True)
        elf=work/"fe8u-startup.elf"
        proof=matching_elf(elf,raw)
        if proof["matched_rom_code_sections"]!=[{"address":"0x80000c0","bytes":360}]:
            raise ValueError("Unexpected footprint for the stock startup unit")
        shutil.copyfile(elf, output)
    return dict(source_sha256=sha(asm),include_sha256=sha(source/"include/gba.inc"),original_sha256=stock["sha256"],
                source_target_sha1=expected_sha1,elf_sha256=sha(output),matched_rom_code_sections=proof["matched_rom_code_sections"])


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    for name in ("source","arm-bin","original","output"):
        ap.add_argument("--"+name,required=True,type=Path)
    args=ap.parse_args()
    print(json.dumps(build(args.source,args.arm_bin,args.original,args.output),indent=2))
