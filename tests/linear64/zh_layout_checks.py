"""Compare the published FEB ZH_TBL root assumptions against actual translation projects."""
import argparse
import hashlib
import json
from pathlib import Path


ROOTS = {"FE6J": (0x58ef28, 0x58ef54), "FE7J": (0xbc0698, 0xbc06c4), "FE8J": (0x577ff4, 0x578020)}


def inspect(game, original, translated, known):
    base, cart = original.read_bytes(), translated.read_bytes()
    if hashlib.sha256(base).hexdigest() != known or base[0xac:0xb0] != cart[0xac:0xb0]:
        raise ValueError("Unexpected base or project header for " + game)
    result = dict(game=game, header=cart[0xac:0xb0].decode("ascii"), file=translated.name,
                  rom_sha256=hashlib.sha256(cart).hexdigest(), base_sha256=known, roots=[])
    for root in ROOTS[game]:
        size = (24 * 128 - 1) * 0x54 + 44
        stock, edited = base[root:root+size], cart[root:root+size]
        if len(stock) != size or len(edited) != size: raise ValueError("Missing font search interval")
        result["roots"].append(dict(offset=hex(root), examined_bytes=size, differences=sum(a!=b for a,b in zip(stock,edited)),
                                    section_sha256=hashlib.sha256(edited).hexdigest(),
                                    literal_bus_references=cart.count((0x08000000+root).to_bytes(4,"little"))))
    return result


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    for name in ("fixtures", "fe6j", "fe7j", "fe8j", "output"):
        ap.add_argument("--"+name, required=True, type=Path)
    args=ap.parse_args()
    catalog=json.loads(Path(__file__).with_name("fixtures.json").read_text(encoding="utf-8"))
    fingerprints={row["game"]:row["sha256"] for row in catalog["originals"]}
    rows=[inspect(g,args.fixtures/(g+".gba"),getattr(args,g.lower()),fingerprints[g]) for g in ROOTS]
    args.output.write_text(json.dumps(dict(method="static comparison; runtime glyph roots undetermined",projects=rows),
                                      indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
