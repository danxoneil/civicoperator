#!/usr/bin/env python3
"""Diff a freshly parsed data/focus_areas.json against the last committed one.

Usage
    python scripts/changelog.py                      # vs git HEAD
    python scripts/changelog.py --base-ref origin/main
    python scripts/changelog.py --base old.json --new data/focus_areas.json
    python scripts/changelog.py --out CHANGELOG-2027-03.md

Reports, by state and by subtopic: entries added, entries removed, entry text
changed (with a word-level diff), and subtopic titles/definitions/counts that
changed. Keys are stable, so an entry that moved subtopic shows as one removal
plus one addition; the script flags those pairs as "possible moves".
"""
from __future__ import annotations

import argparse
import difflib
import json
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REL = "data/focus_areas.json"


def load_git(ref: str) -> dict:
    top = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=ROOT,
                         capture_output=True, text=True, check=True).stdout.strip()
    rel = (ROOT / REL).resolve().relative_to(Path(top).resolve()).as_posix()
    out = subprocess.run(["git", "show", f"{ref}:{rel}"], cwd=ROOT,
                         capture_output=True, check=True).stdout
    return json.loads(out.decode("utf-8"))


def index(doc: dict):
    subs, entries = {}, {}
    for fa in doc["focus_areas"]:
        for t in fa["topics"]:
            for st in t["subtopics"]:
                subs[st["key"]] = {"title": st["title"], "definition": st["definition"],
                                   "count": st["state_count"], "path": f"{fa['title']} > {t['title']}"}
                for e in st["entries"]:
                    entries[e["key"]] = {**e, "subtopic": st["key"]}
    return subs, entries


def word_diff(a: str, b: str) -> str:
    aw, bw = a.split(), b.split()
    out = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, aw, bw).get_opcodes():
        if op == "equal":
            seg = aw[i1:i2]
            out.append(" ".join(seg) if len(seg) <= 8 else " ".join(seg[:3] + ["…"] + seg[-3:]))
        if op in ("delete", "replace"):
            out.append("[-" + " ".join(aw[i1:i2]) + "-]")
        if op in ("insert", "replace"):
            out.append("{+" + " ".join(bw[j1:j2]) + "+}")
    return " ".join(out)


def diff(old: dict, new: dict) -> tuple[str, int]:
    os_, oe = index(old)
    ns, ne = index(new)
    L = []
    R = L.append
    R(f"# CMS State Focus Area changelog")
    R(f"Old: retrieved {old['source'].get('retrieved')}, CMS as-of {old['source'].get('cms_as_of')}  ")
    R(f"New: retrieved {new['source'].get('retrieved')}, CMS as-of {new['source'].get('cms_as_of')}")
    R("")
    added = sorted(set(ne) - set(oe))
    removed = sorted(set(oe) - set(ne))
    changed = sorted(k for k in set(ne) & set(oe) if ne[k]["text"] != oe[k]["text"])
    sub_added = sorted(set(ns) - set(os_))
    sub_removed = sorted(set(os_) - set(ns))
    sub_changed = sorted(k for k in set(ns) & set(os_)
                         if any(ns[k][f] != os_[k][f] for f in ("title", "definition", "count")))
    R(f"Totals: {len(oe)} -> {len(ne)} entries; {len(added)} added, {len(removed)} removed, "
      f"{len(changed)} with changed text; subtopics {len(sub_added)} added, {len(sub_removed)} removed, "
      f"{len(sub_changed)} changed.")
    R("")

    if sub_added or sub_removed or sub_changed:
        R("## Subtopics")
        for k in sub_added:
            R(f"- ADDED {k} {ns[k]['title']} ({ns[k]['count']} states) — {ns[k]['path']}")
        for k in sub_removed:
            R(f"- REMOVED {k} {os_[k]['title']} — {os_[k]['path']}")
        for k in sub_changed:
            o, n = os_[k], ns[k]
            if o["title"] != n["title"]:
                R(f"- {k} title: {o['title']!r} -> {n['title']!r}  ⚠ keys are positional; check the key still means the same thing")
            if o["count"] != n["count"]:
                R(f"- {k} {n['title']}: printed count {o['count']} -> {n['count']}")
            if o["definition"] != n["definition"]:
                R(f"- {k} definition: {word_diff(o['definition'], n['definition'])}")
        R("")

    by_state = defaultdict(lambda: {"added": [], "removed": [], "changed": []})
    for k in added:
        by_state[ne[k]["state"]]["added"].append(k)
    for k in removed:
        by_state[oe[k]["state"]]["removed"].append(k)
    for k in changed:
        by_state[ne[k]["state"]]["changed"].append(k)
    if by_state:
        R("## By state")
        for state in sorted(by_state):
            d = by_state[state]
            R(f"### {state}")
            moves = []
            for a in d["added"]:
                for r in d["removed"]:
                    if difflib.SequenceMatcher(None, ne[a]["text"], oe[r]["text"]).ratio() > 0.8:
                        moves.append((r, a))
            for k in d["added"]:
                R(f"- ADDED {k} {ns[ne[k]['subtopic']]['title']}")
            for k in d["removed"]:
                R(f"- REMOVED {k} {os_[oe[k]['subtopic']]['title']}")
            for r, a in moves:
                R(f"- possible move: {r} -> {a} (text ≥80% similar)")
            for k in d["changed"]:
                R(f"- TEXT {k} {ns[ne[k]['subtopic']]['title']}: {word_diff(oe[k]['text'], ne[k]['text'])}")
        R("")

    if added or removed:
        R("## By subtopic")
        per = defaultdict(lambda: ([], []))
        for k in added:
            per[ne[k]["subtopic"]][0].append(ne[k]["state_code"])
        for k in removed:
            per[oe[k]["subtopic"]][1].append(oe[k]["state_code"])
        for sk in sorted(per):
            a, r = per[sk]
            title = (ns.get(sk) or os_.get(sk))["title"]
            R(f"- {sk} {title}: " + "; ".join(x for x in (
                f"+{', '.join(a)}" if a else "", f"-{', '.join(r)}" if r else "") if x))
        R("")
    if not (added or removed or changed or sub_added or sub_removed or sub_changed):
        R("No changes.")
    n_changes = len(added) + len(removed) + len(changed) + len(sub_added) + len(sub_removed) + len(sub_changed)
    return "\n".join(L) + "\n", n_changes


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", help="old focus_areas.json file (default: git --base-ref)")
    ap.add_argument("--base-ref", default="HEAD", help="git ref for the old file (default HEAD)")
    ap.add_argument("--new", default=str(ROOT / REL))
    ap.add_argument("--out", help="also write the report to this file")
    a = ap.parse_args()
    try:
        old = json.loads(Path(a.base).read_text(encoding="utf-8")) if a.base else load_git(a.base_ref)
    except subprocess.CalledProcessError:
        print(f"No committed {REL} at {a.base_ref}; nothing to compare against.", file=sys.stderr)
        return 2
    new = json.loads(Path(a.new).read_text(encoding="utf-8"))
    text, n = diff(old, new)
    sys.stdout.buffer.write(text.encode("utf-8"))
    if a.out:
        Path(a.out).write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
