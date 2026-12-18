#!/usr/bin/env python3
"""Write dev/overlay.sample.json (gitignored): FAKE overlay data for UI development only.

Deterministic (hash of the entry key), covers about a third of entries, links
point at example.invalid, and _meta.fake is true so the UI shows a warning
banner. build_site.py uses it only with --dev-overlay, and refuses to write it into
the public work/rht/focus-areas/ folder.
"""
import hashlib
import sys
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EVIDENCE = ["Awarded", "Procured", "Signaled", "None found"]


def main():
    doc = json.loads((ROOT / "data" / "focus_areas.json").read_text(encoding="utf-8"))
    out = {}
    for fa in doc["focus_areas"]:
        for t in fa["topics"]:
            for st in t["subtopics"]:
                for e in st["entries"]:
                    h = int(hashlib.sha256(e["key"].encode()).hexdigest(), 16)
                    if h % 3:
                        continue
                    ev = EVIDENCE[(h >> 8) % 4]
                    rfps = 0 if ev in ("Signaled", "None found") else 1 + (h >> 12) % 4
                    rec = {"evidence": ev, "rfp_count": rfps,
                           "open_dollars": ((h >> 16) % 40) * 125000 if ev == "Procured" else 0,
                           "next_deadline": f"2027-{1 + (h >> 24) % 6:02d}-{1 + (h >> 28) % 28:02d}"
                           if ev == "Procured" else None,
                           "links": [{"label": f"Fake source {i + 1}",
                                      "url": f"https://example.invalid/{e['key']}/{i + 1}"}
                                     for i in range(min(rfps, 2))]}
                    out[e["key"]] = rec
    path = ROOT / "dev" / "overlay.sample.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps({"_meta": {"fake": True, "generated_by": "scripts/make_fake_overlay.py",
                                          "note": "FAKE DATA for development. Not for deployment."},
                                "entries": out}, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {path} ({len(out)} fake entries)", file=sys.stderr)
    return path


if __name__ == "__main__":
    main()
