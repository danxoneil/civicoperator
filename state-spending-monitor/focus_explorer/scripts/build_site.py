#!/usr/bin/env python3
"""Assemble the static explorer.

    python scripts/build_site.py                                 # -> work/rht/focus-areas/ (public, committed)
    python scripts/build_site.py --dev-overlay --out dist-dev    # + FAKE overlay, local only

Copies site/ and writes data/explorer.json (a compact, browser-ready form of
data/focus_areas.json), aliases.json and the CSV.

civicoperator.com is served straight from this public repo's main branch, so
the default output IS the deployed site. It never includes an overlay: tracker
evidence (RFP counts, dollars, deadlines) is paid-tier data and must not be
published here. --overlay PATH exists for a private build outside this repo;
--dev-overlay generates fake data for UI work and must never be committed.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
ROOT = Path(__file__).resolve().parent.parent          # state-spending-monitor/focus_explorer/
REPO = ROOT.parent.parent                               # civicoperator repo root (= site root)
SITE, DATA = ROOT / "site", ROOT / "data"
PUBLIC_OUT = REPO / "work" / "rht" / "focus-areas"      # https://www.civicoperator.com/work/rht/focus-areas/


def compact(doc: dict, families: dict) -> dict:
    fam_ids = {f["name"]: f["id"] for f in families["families"]}
    fas, topics, subs, entries = [], [], [], []
    for fa in doc["focus_areas"]:
        fas.append({"id": fa["id"], "title": fa["title"], "url": fa["url"]})
        for t in fa["topics"]:
            topics.append({"id": t["id"], "fa": fa["id"], "title": t["title"],
                           "fam": fam_ids[t["family"]]})
            for st in t["subtopics"]:
                subs.append({"key": st["key"], "topic": t["id"], "title": st["title"],
                             "def": st["definition"], "count": st["state_count"], "page": st["page"],
                             "fam": fam_ids[st["family"]]})
                for e in st["entries"]:
                    entries.append({"key": e["key"], "st": e["state_code"], "text": e["text"],
                                    "page": e["page"], "fam": fam_ids[e["family"]],
                                    "prim": e["family_primary"], "rep": e["repeats"]})
    states = sorted({(e["state_code"], e["state"]) for fa in doc["focus_areas"] for t in fa["topics"]
                     for st in t["subtopics"] for e in st["entries"]}, key=lambda x: x[1])
    return {
        "meta": {"cms_as_of": doc["source"]["cms_as_of"], "retrieved": doc["source"]["retrieved"],
                 "index_url": doc["source"]["index"], "cms_note": doc["cms_note"],
                 "totals": doc["totals"]},
        "families": families["families"],
        "states": [{"code": c, "name": n} for c, n in states],
        "focus_areas": fas, "topics": topics, "subtopics": subs, "entries": entries,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dev-overlay", action="store_true",
                    help="include FAKE overlay data (scripts/make_fake_overlay.py); never commit the result")
    ap.add_argument("--overlay", help="include this overlay.json (private builds only)")
    ap.add_argument("--out", default=str(PUBLIC_OUT))
    a = ap.parse_args()
    out = Path(a.out).resolve()
    if (a.dev_overlay or a.overlay) and out == PUBLIC_OUT.resolve():
        sys.exit("refusing to write an overlay into the public site folder; pass --out elsewhere")
    if out.exists():  # clear files only; a dev server may hold the folders open on Windows
        for f in sorted(out.rglob("*"), reverse=True):
            if f.is_file():
                f.unlink()
    shutil.copytree(SITE, out, dirs_exist_ok=True)
    (out / "data").mkdir(exist_ok=True)
    doc = json.loads((DATA / "focus_areas.json").read_text(encoding="utf-8"))
    families = json.loads((DATA / "families.json").read_text(encoding="utf-8"))
    overlay = Path(a.overlay) if a.overlay else None
    if a.dev_overlay:
        import make_fake_overlay
        overlay = make_fake_overlay.main()
        print("WARNING: FAKE overlay included; do not commit or deploy this build", file=sys.stderr)
    data = compact(doc, families)
    data["meta"]["overlay"] = bool(overlay)
    (out / "data" / "explorer.json").write_text(
        json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    shutil.copy(DATA / "aliases.json", out / "data" / "aliases.json")
    shutil.copy(DATA / "cms_activities.csv", out / "data" / "cms_activities.csv")
    if overlay:
        shutil.copy(overlay, out / "data" / "overlay.json")
    n = sum(1 for _ in out.rglob("*") if _.is_file())
    print(f"built {out} ({n} files, overlay: {'yes' if (out / 'data' / 'overlay.json').exists() else 'no'})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
