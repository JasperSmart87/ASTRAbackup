"""Label decide.py shadow records for calibration (Wren, 27 Oct 2026). Reads logs only; never touches her state.

  python tools/decide_label.py export [--kind web|tool|paper|receipt|addr] [--out decide_labels.csv]
      every shadow record with a p, one row each, plus a proxy label where one can be read off her own logs:
        addr    -> 1 when meta.name is "Astra" and the message mentioned her / was a reply to her / a DM;
                   0 when it was a reply to someone else, or mentioned others and not her
        receipt -> the receipt's own success flag (code)
        tool    -> 1 when a later turn_tools note for the same text used a tool of that group
      The "label" column is left empty for a person to fill with 1 / 0 (blank = skip).
  python tools/decide_label.py merge decide_labels.csv [--use-proxy]
      writes logs/decide/labels.jsonl: {key, kind, question, p, label, source} (hand label wins over proxy).
  python tools/decide_label.py stats
      counts per kind: records, with p, hand labels, proxy labels.
"""
import argparse
import csv
import glob
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG_DIR = os.path.join(ROOT, "logs", "decide")
LABELS = os.path.join(LOG_DIR, "labels.jsonl")
COLS = ["key", "kind", "question", "state_excerpt", "code", "p", "status", "proxy_label", "label"]


def records():
    for path in sorted(glob.glob(os.path.join(LOG_DIR, "shadow-*.jsonl"))):
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                try:
                    yield json.loads(line)
                except ValueError:
                    continue


def _tool_groups():
    try:
        sys.path.insert(0, ROOT)
        import memory_agent  # noqa: PLC0415
        return {k: set(v) for k, v in memory_agent.TOOL_GROUPS.items()}
    except Exception:  # noqa: BLE001
        return {}


def proxy(rec, used_by_text, groups):
    kind, meta = rec.get("kind"), rec.get("meta") or {}
    if kind == "receipt":
        return None if rec.get("code") is None else int(bool(rec.get("code")))
    if kind == "addr":
        if str(meta.get("name", "")).lower() == "astra":
            if meta.get("mentions_me") or meta.get("is_dm") or meta.get("reply_to_author") == "me":
                return 1
            if meta.get("reply_to_author") not in (None, "", "me") or (meta.get("mentions") and not meta.get("mentions_me")):
                return 0
        return None
    if kind == "tool":
        used = used_by_text.get(rec.get("state_sha"))
        if used is None:
            return None
        return int(bool(set(used) & groups.get(meta.get("group"), set())))
    return None


def export(args):
    recs = list(records())
    used = {}
    for r in recs:
        if r.get("kind") == "turn_tools":
            n = r.get("note") or {}
            used.setdefault(n.get("text_sha"), []).extend(n.get("used") or [])
    groups = _tool_groups()
    n = 0
    with open(args.out, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, COLS)
        w.writeheader()
        for r in recs:
            if "p" not in r or r.get("p") is None or (args.kind and r.get("kind") != args.kind):
                continue
            pl = proxy(r, used, groups)
            w.writerow({"key": r.get("key"), "kind": r.get("kind"), "question": r.get("question"),
                        "state_excerpt": " ".join(str(r.get("state") or "").split())[:400], "code": r.get("code"),
                        "p": round(float(r["p"]), 4), "status": r.get("status"),
                        "proxy_label": "" if pl is None else pl, "label": ""})
            n += 1
    print("exported %d rows to %s" % (n, args.out))


def merge(args):
    out = {}
    if os.path.exists(LABELS):
        with open(LABELS, encoding="utf-8") as fh:
            for line in fh:
                try:
                    d = json.loads(line); out[d["key"]] = d
                except (ValueError, KeyError):
                    pass
    added = 0
    with open(args.csv, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            lab, src = row.get("label", "").strip(), "hand"
            if lab == "" and args.use_proxy:
                lab, src = row.get("proxy_label", "").strip(), "proxy"
            if lab not in ("0", "1"):
                continue
            prev = out.get(row["key"])
            if prev and prev.get("source") == "hand" and src == "proxy":
                continue
            out[row["key"]] = {"key": row["key"], "kind": row["kind"], "question": row["question"],
                               "p": float(row["p"]), "label": int(lab), "source": src}
            added += 1
    os.makedirs(LOG_DIR, exist_ok=True)
    tmp = LABELS + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        for d in out.values():
            fh.write(json.dumps(d) + "\n")
    os.replace(tmp, LABELS)
    print("merged %d labels; %d in %s" % (added, len(out), LABELS))


def stats(_args):
    c = {}
    for r in records():
        k = c.setdefault(r.get("kind"), {"records": 0, "with_p": 0, "hand": 0, "proxy": 0})
        k["records"] += 1
        k["with_p"] += int(r.get("p") is not None)
    if os.path.exists(LABELS):
        with open(LABELS, encoding="utf-8") as fh:
            for line in fh:
                try:
                    d = json.loads(line)
                    c.setdefault(d["kind"], {"records": 0, "with_p": 0, "hand": 0, "proxy": 0})[d["source"]] += 1
                except (ValueError, KeyError):
                    pass
    print(json.dumps(c, indent=1))


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("export"); e.add_argument("--kind"); e.add_argument("--out", default="decide_labels.csv")
    m = sub.add_parser("merge"); m.add_argument("csv"); m.add_argument("--use-proxy", action="store_true")
    sub.add_parser("stats")
    a = ap.parse_args(argv)
    {"export": export, "merge": merge, "stats": stats}[a.cmd](a)


if __name__ == "__main__":
    main()
