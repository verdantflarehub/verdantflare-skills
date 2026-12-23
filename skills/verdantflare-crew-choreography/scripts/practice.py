"""Read and check the text-only dance practice library. No network or media."""
import argparse
import csv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "references" / "practice"
COUNTS = ("b12", "b34", "b56", "b78")
HEADERS = {
    "moves": "id name low high start end b12 b34 b56 b78 dynamics camera source status",
    "sources": "id title url scope method evidence",
    "phrases": "id name bpm counts steps shape links camera status",
}


def read(root, table):
    result = {}
    with (root / (table + ".tsv")).open(encoding="utf-8", newline="") as stream:
        rows = csv.DictReader(stream, delimiter="\t")
        if rows.fieldnames != HEADERS[table].split():
            raise ValueError(f"{table} 表头错误")
        for row in rows:
            if None in row or not all(v and v.strip() for v in row.values()):
                raise ValueError(f"{table}:{rows.line_num} 缺列、空值或多列")
            if row["id"] in result:
                raise ValueError(f"{table} 重复编号 {row['id']}")
            result[row["id"]] = row
    if not result:
        raise ValueError(f"{table} 空表")
    return result


def load(root=ROOT):
    moves, sources, phrases = (read(root, name) for name in HEADERS)
    seen = set()
    for key, m in moves.items():
        if m["source"] not in sources or not (0 < int(m["low"]) <= int(m["high"])):
            raise ValueError(f"{key} 来源或速度范围错误")
        if {m["start"], m["end"]} - {"左", "右", "双"}:
            raise ValueError(f"{key} 承重标记错误")
        steps = tuple(m[c] for c in COUNTS)
        if steps in seen:
            raise ValueError(f"{key} 八拍全文重复")
        seen.add(steps)
    for key, p in phrases.items():
        ids = p["steps"].split()
        if len(ids) not in (2, 4) or int(p["counts"]) != 8 * len(ids):
            raise ValueError(f"{key} 拍数错误")
        if len([x for x in p["links"].split("／") if x.strip()]) != len(ids) - 1:
            raise ValueError(f"{key} 接续说明缺失或多余")
        last = None
        for mid in ids:
            if mid not in moves:
                raise ValueError(f"{key} 缺少 {mid}")
            m = moves[mid]
            if not int(m["low"]) <= int(p["bpm"]) <= int(m["high"]):
                raise ValueError(f"{key} {mid} 超出建议速度")
            if last and last["end"] != m["start"]:
                raise ValueError(f"{key} {last['id']} → {mid} 承重不接")
            last = m
    return moves, sources, phrases


def select(moves, style=None, bpm=None, start=None, end=None):
    for mid, m in moves.items():
        if style and not mid.startswith("P-" + style):
            continue
        if bpm is not None and not int(m["low"]) <= bpm <= int(m["high"]):
            continue
        if (start and m["start"] != start) or (end and m["end"] != end):
            continue
        yield mid


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("id", nargs="?", help="单组 P-K02 或组合 Q07")
    cli.add_argument("--style", choices=list("HKJWFITG"))
    cli.add_argument("--bpm", type=int)
    for field in ("start", "end"):
        cli.add_argument("--" + field, choices=list("左右双"))
    args = cli.parse_args()
    try:
        moves, sources, phrases = load()
    except (OSError, ValueError) as exc:
        cli.error(str(exc))
    print(f"{len(moves)} 组，{len(phrases)} 串，{len(sources)} 条出处。仅文字校验。")
    if not args.id:
        if any(v is not None for v in vars(args).values()):
            for mid in select(moves, **{k: v for k, v in vars(args).items() if k != "id"}):
                m = moves[mid]
                print(mid, m["name"], m["start"] + "→" + m["end"], m["dynamics"])
        return
    if any(v is not None for k, v in vars(args).items() if k != "id"):
        cli.error("指定编号与条件筛选分开使用")
    if args.id not in moves and args.id not in phrases:
        cli.error("未知编号 " + args.id)
    p = phrases.get(args.id)
    if p:
        print(p["id"], p["name"], p["bpm"], "BPM", p["shape"], p["camera"], p["status"])
    for i, mid in enumerate(p["steps"].split() if p else [args.id]):
        if i:
            print("接续", p["links"].split("／")[i - 1])
        m = moves[mid]
        print(mid, m["name"], m["low"] + "–" + m["high"], "BPM", m["start"] + "→" + m["end"], m["status"])
        for j, count in enumerate(COUNTS):
            n = i * 8 + 2 * j
            print(f"  {n+1}–{n+2}", m[count])
        print(m["dynamics"], m["camera"])
        print(*sources[m["source"]].values())


if __name__ == "__main__":
    main()
