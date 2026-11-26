"""Check the inventory and per-image evidence, then write portable corpus reports."""
import argparse
from collections import Counter, defaultdict
import csv
import gzip
import hashlib
import json
from pathlib import Path, PureWindowsPath
import struct

from real_corpus_checks import load


def basename(source):
    return "!".join(PureWindowsPath(part).name for part in source.split("!", 1))


def check(condition, message):
    if not condition:
        raise ValueError(message)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("inventory", "work", "output"):
        parser.add_argument("--" + key, type=Path, required=True)
    args = parser.parse_args()
    loose = load(args.inventory / "index.json")
    archives = load(args.inventory / "archives.json")
    groups = defaultdict(list)
    for item in loose["items"] + archives["members"]:
        groups[item["sha256"]].append(item)
    edits, debug, frames, names = (
        {f.stem: load(f) for f in (args.work / subdir).glob("*.json")}
        for subdir in ("edits", "debug", "frames", "names")
    )
    check(groups.keys() == edits.keys(), "Inventory and edit receipts differ")
    accepted = {k for k, e in edits.items() if e["status"] == "edited"}
    check(accepted == debug.keys() == frames.keys() == names.keys(), "Missing or orphaned follow-up receipts")
    item_checks = {p.stem: load(p) for p in (args.work / "items").glob("*.json")}
    check(item_checks.keys() == {k for k in accepted if names[k]["status"] != "passed"},
          "Unresolved text-editor failures or orphaned item-editor receipts")
    counts, bases, editors, sizes, modes = (Counter() for _ in range(5))
    rows, evidence = [], []
    relocated = 0
    for k, items in sorted(groups.items()):
        result = edits[k]
        check(result["sha256"] == k, k)
        label = basename(result["aliases"][0])
        status = result["status"]
        header = result["header"]
        row = dict(sha256=k, name=label, header=header, input_bytes=result["size"], files=len(items),
                   result=status, editor="", output_bytes="", text_offset="", text_write="", rename_offset="",
                   item_write_offset="", gdb_pc="", gdb_step="")
        record = dict(sha256=k, aliases=list(dict.fromkeys(basename(x) for x in result["aliases"])), status=status)
        if status == "edited":
            e, g, f, n = result["edit"], debug[k], frames[k], names[k]
            check(all(x["sha256"] == k and x["status"] == "passed" for x in (g, f)) and n["sha256"] == k, k + " incomplete")
            check(g["saved_sha256"] == result["saved_sha256"] and f["exact_image"] and result["source_unchanged"], k)
            check(0x02000000 <= e["at"] < 0x04000000, k)
            if k in item_checks:
                alternative = item_checks[k]
                field = alternative["item"]
                check(n["status"] == "failed-rename" and " of 0, pointer " in n["error"], k)
                check(alternative["status"] == "passed" and alternative["sha256"] == k and
                      alternative["text_count_before"] == alternative["text_count_after"] == 0, k)
                check(0x02000000 <= field["at"] <= field["address"] < 0x04000000 and field["before"] != field["after"]
                      and alternative["gdb_pc"] != alternative["gdb_step"] and alternative["saved_sha256"] != result["saved_sha256"], k)
                row.update(text_write="unavailable-before-expansion", item_write_offset=hex(field["address"]))
                record.update(text_write="unavailable-before-expansion", item_edit=alternative)
            else:
                check(n["data"]["initial"] == e["at"] and 0x02000000 <= n["data"]["written"] < 0x04000000
                      and n["data"]["replacement"], k)
                check(n["saved_sha256"] != result["saved_sha256"] and len(n["saved_sha256"]) == 64, k)
                row.update(text_write="passed", rename_offset=hex(n["data"]["written"]))
                record.update(name_edit=n["data"], renamed_sha256=n["saved_sha256"])
                relocated += n["data"]["written"] != e["at"]
            reads = g["reads"]
            word, = struct.unpack("<I", bytes.fromhex(reads["pointer"]))
            end, marker = struct.unpack("<II", bytes.fromhex(reads["end"]))
            mirror, = struct.unpack("<I", bytes.fromhex(reads["mirror"]))
            check(word == ((0x08000000 + e["at"]) | (e["originalWord"] & 0x80000000)), k)
            check(end == 0x0bfffffc and marker == e["marker"] and marker ^ mirror == 0xffffffff, k)
            check(g["entry"] != g["step"] and len(bytes.fromhex(reads["text"])) == min(64, e["size"]), k)
            check([(r["frame"],r["pixels"]) for r in f["before"]] == [(r["frame"],r["pixels"]) for r in f["after"]], k)
            check([r["frame"] for r in f["after"]] == [60, 120], k)
            check(all(int(r["tail"],16) == marker and int(r["mirror"],16) == mirror for r in f["after"]), k)
            editor = e.get("editor", "character-item-icon")
            row.update(result="passed", editor=editor, output_bytes=64 << 20, text_offset=hex(e["at"]),
                       gdb_pc=g["entry"], gdb_step=g["step"])
            record.update(status="passed", saved_sha256=g["saved_sha256"], high_edit=e,
                          gdb=dict(entry=g["entry"], step=g["step"], pointer=hex(word),
                          end=hex(end), marker=hex(marker), mirror=hex(mirror),
                          text_sha256=hashlib.sha256(bytes.fromhex(reads["text"])).hexdigest()),
                          startup=[{"frame":r["frame"], "rgb_sha256":r["pixels"], "colors":r["colors"]} for r in f["after"]])
            bases[header] += 1
            editors[editor] += 1
            sizes["over32" if result["size"] > 32 << 20 else "upTo32"] += 1
            modes["flagged" if e["originalWord"] & 0x80000000 else "huffman"] += 1
        else:
            check(status in {"open-unavailable", "editor-unavailable", "skip-unsupported", "skip-protection"}, k + " " + status)
            if status in {"open-unavailable", "editor-unavailable"}:
                check(result["source_unchanged"], k)
        counts[row["result"]] += 1
        # Spreadsheet viewers must treat original filenames as text.
        if row["name"].startswith(("=", "+", "-", "@", "\t", "\r")):
            row["name"] = "'" + row["name"]
        rows.append(row)
        evidence.append(record)
    args.output.mkdir(exist_ok=True, parents=True)
    with (args.output / "projects.csv").open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=rows[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    summary = dict(unique=len(groups), loose=len(loose["items"]), loose_by_root=Counter(x["root"] for x in loose["items"]),
                   archives=len(archives["archives"]), archive_members=len(archives["members"]), archive_skipped_members=len(archives["skips"]),
                   unreadable_archives=[basename(a["path"]) for a in archives["archives"] if a.get("skip")],
                   counts=counts, bases=bases, editors=editors, input_sizes=sizes, source_text=modes,
                   text_writes=len(accepted)-len(item_checks), item_writes_with_unavailable_text=len(item_checks),
                   renamed_at_new_address=relocated, binaries=load(args.work/"release.json"))
    (args.output / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False)+"\n", encoding="utf-8")
    data=json.dumps(evidence, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    (args.output / "receipts.json.gz").write_bytes(gzip.compress(data, mtime=0))
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
