"""Open image editors from the detailed menu and compare rendered pixels with two relocated tables."""
import argparse
import json
import shutil
import struct
from pathlib import Path

from menu_checks import detail_routes
from run_checks import build_library, run_case, sha, test_directory


FORMS = {
    "ImageBGForm": ("bg_pointer", "X_BG_PIC"),
    "ImagePortraitForm": ("portrait_pointer", "X_MAP_PIC"),
    "ImagePortraitFE6Form": ("portrait_pointer", "X_MAP_PIC"),
    "ImageItemIconForm": ("icon_pointer", "X_ICON_PIC"),
    "ImageUnitMoveIconFrom": ("unit_move_icon_pointer", "X_PIC"),
    "ImageUnitWaitIconFrom": ("unit_wait_icon_pointer", "X_PIC"),
    "ImageBattleTerrainForm": ("battle_terrain_pointer", "X_BG_PIC"),
    "ImageBattleBGForm": ("battle_bg_pointer", "X_BG_PIC"),
    "ImageGenericEnemyPortraitForm": ("generic_enemy_portrait_pointer", "X_BG_PIC"),
}


def read_forms(args, folder, source, stage, runner, spec):
    output = folder / (stage + ".tsv")
    Path(str(output) + ".tables").write_text("\n".join("\t".join(row) for row in spec), encoding="utf-8")
    before = sha(source)
    proc = run_case(runner, "graphic-previews", source, output, args.exe)
    if proc.returncode:
        raise RuntimeError((proc.stdout + proc.stderr).decode("utf-8", errors="replace")[-4200:])
    rows = {}
    for line in output.read_text(encoding="utf-8-sig").splitlines():
        control, form, index, root, start, size, record, width, height, digest = line.split("\t")
        row = rows.setdefault(form, dict(control=control, root=int(root), start=int(start), bytes=int(size), images=[]))
        row["images"].append(dict(index=int(index), relative_record=int(record)-int(start), width=int(width),
                                  height=int(height), argb_sha256=digest))
    if len(rows) != len(spec) or sha(source) != before:
        raise ValueError("Missing editor or modified input")
    return rows


def check(args, work, result):
    fixtures = json.loads(Path(__file__).with_name("fixtures.json").read_text(encoding="utf-8"))
    game = next(f["game"] for f in fixtures["originals"] if f["sha256"] == result["original_sha256"])
    runner = args.runner or work / "GraphicTests.dll"
    if not args.runner:
        build_library(runner, args.exe)
    spec = detail_routes(game, FORMS)
    stock, extended = work / "stock.gba", work / "linear.gba"
    shutil.copyfile(args.rom, stock)
    stock_rows = read_forms(args, work, stock, "stock", runner, spec)
    raw = stock.read_bytes()
    shutil.copyfile(stock, extended)
    previous = {}
    for stage, first in (("first", 0x02100000), ("second", 0x03100000)):
        targets = {}
        with extended.open("r+b") as f:
            f.truncate(64 << 20)
            for i, (form, row) in enumerate(stock_rows.items()):
                start, size, root = row["start"], row["bytes"], row["root"]
                target = first + 0x40000 * i
                if not 0 < size < 0x40000 or start + size > len(raw) or struct.unpack_from("<I", raw, root)[0] != start + 0x08000000:
                    raise ValueError("Incorrect source table for " + form)
                targets[form] = target
                if form in previous:
                    f.seek(previous[form])
                    f.write(b"\xff" * size)
                f.seek(target)
                f.write(raw[start:start + size])
                f.seek(root)
                f.write(struct.pack("<I", 0x08000000 + target))
        current = read_forms(args, work, extended, stage, runner, spec)
        for form, row in current.items():
            if row["start"] != targets[form] or row["images"] != stock_rows[form]["images"]:
                raise ValueError("Preview selection, pixel data or root changed for " + form)
        previous = targets
        result["stages"][stage] = dict(sha256=sha(extended), table_offsets=targets)
    result["editors"] = stock_rows
    result["passed"] = sha(args.rom) == result["original_sha256"]


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    for arg in ("rom", "exe", "report", "runner"):
        ap.add_argument("--" + arg, required=arg != "runner", type=lambda x: Path(x).resolve())
    args = ap.parse_args()
    result = dict(passed=False, exe_sha256=sha(args.exe), original_sha256=sha(args.rom), stages={})
    try:
        with test_directory(args.exe.parent, "feb-graphic-previews-") as work:
            check(args, work, result)
    except Exception as error:
        result["error"] = str(error)
        raise
    finally:
        args.report.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
