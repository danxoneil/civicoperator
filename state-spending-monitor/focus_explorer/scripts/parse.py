#!/usr/bin/env python3
"""Parse CMS's eight RHTP "State Focus Area Documents" into structured data.

Reads   data/raw/*.pdf, data/raw/manifest.json, data/families.json
Writes  data/focus_areas.json, data/cms_activities.csv, data/validation_report.txt

Exits non-zero (fails the build) when any check fails: a subtopic whose parsed
entry count differs from its printed "(K states)", a body heading that does not
match the table of contents, an unknown state name, an unmapped topic, a
duplicate key, or totals that differ from the expected ones.

Classification is by font, not by line shape: CMS's Word export uses one style
per element, which is what makes wrapped headings safe to rejoin.
    Aptos-Bold 18      topic heading
    Aptos-Bold 15      subtopic heading "N. Title (K states)"
    Aptos-BoldItalic   subtopic definition
    Aptos-Bold 11      state name
    Aptos 11           entry text
"""
from __future__ import annotations

import csv
import difflib
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
DATA = ROOT / "data"

CMS_AS_OF = "2026-09-25"
# 2,328 entries = CMS's printed counts (sum 2,327) + 1 for the allowlisted
# Grow-Your-Own discrepancy in data/known_discrepancies.json.
EXPECTED = {"focus_areas": 8, "topics": 43, "subtopics": 176, "entries": 2328}
# Similarity at or above which one state's entry "substantially repeats" its
# own text under another subtopic.
REPEAT_THRESHOLD = 0.80

STATES = {
    "Alabama": "AL", "Alaska": "AK", "Arizona": "AZ", "Arkansas": "AR", "California": "CA",
    "Colorado": "CO", "Connecticut": "CT", "Delaware": "DE", "District of Columbia": "DC",
    "Florida": "FL", "Georgia": "GA", "Hawaii": "HI", "Hawaiʻi": "HI", "Idaho": "ID",
    "Illinois": "IL", "Indiana": "IN", "Iowa": "IA", "Kansas": "KS", "Kentucky": "KY",
    "Louisiana": "LA", "Maine": "ME", "Maryland": "MD", "Massachusetts": "MA",
    "Michigan": "MI", "Minnesota": "MN", "Mississippi": "MS", "Missouri": "MO",
    "Montana": "MT", "Nebraska": "NE", "Nevada": "NV", "New Hampshire": "NH",
    "New Jersey": "NJ", "New Mexico": "NM", "New York": "NY", "North Carolina": "NC",
    "North Dakota": "ND", "Ohio": "OH", "Oklahoma": "OK", "Oregon": "OR",
    "Pennsylvania": "PA", "Puerto Rico": "PR", "Rhode Island": "RI",
    "South Carolina": "SC", "South Dakota": "SD", "Tennessee": "TN", "Texas": "TX",
    "Utah": "UT", "Vermont": "VT", "Virginia": "VA", "Washington": "WA",
    "West Virginia": "WV", "Wisconsin": "WI", "Wyoming": "WY",
}
CODE_TO_STATE = {}
for _name, _code in STATES.items():
    CODE_TO_STATE.setdefault(_code, _name)

LIGATURES = {"ﬁ": "fi", "ﬂ": "fl", "ﬀ": "ff", "ﬃ": "ffi", "ﬄ": "ffl"}
SUB_HEAD = re.compile(r"^(\d+)\.\s+(.*?)\s*\((\d+)\s+states?\)$")
# Dot leader then page number; the leader can be one dot or missing entirely.
TOC_TAIL = re.compile(r"(?:\.{2,}|\s\.|\s)\s*(\d+)\s*$")


def clean(s: str) -> str:
    for a, b in LIGATURES.items():
        s = s.replace(a, b)
    s = s.replace("\u00a0", " ")
    return re.sub(r"\s+", " ", s).strip()


def join_wrapped(a: str, b: str) -> str:
    """Rejoin a heading that wrapped; a line ending in '-' wrapped inside a
    compound ("Hub-" / "and-Spoke", "D-" / "SNP"), so no space is added."""
    a, b = a.rstrip(), b.strip()
    return a + b if a.endswith("-") else a + " " + b


def words(s: str) -> set[str]:
    return set(re.findall(r"\w+", norm_title(s)))


def toc_matches(toc: str, body: str) -> bool:
    """The TOC often abbreviates what the body heading spells out
    ("CCBHCs" vs "Certified Community Behavioral Health Clinics (CCBHCs)").
    Accept when every TOC word appears in the body heading."""
    return norm_title(toc) == norm_title(body) or words(toc) <= words(body)


def norm_title(s: str) -> str:
    """Comparison key for titles: wrapped lines rejoined, case/space/dash-insensitive."""
    s = clean(s).lower().replace("—", "-").replace("–", "-").replace("’", "'")
    s = re.sub(r"\s*/\s*", "/", s)
    return re.sub(r"\s+", " ", s)


# ---------------------------------------------------------------- line model
class Line:
    __slots__ = ("kind", "text", "page", "y0", "y1")

    def __init__(self, kind, text, page, y0, y1):
        self.kind, self.text, self.page, self.y0, self.y1 = kind, text, page, y0, y1

    def __repr__(self):
        return f"<{self.kind} p{self.page} {self.text[:50]!r}>"


def classify(span) -> str | None:
    font, size, color = span["font"], round(span["size"], 1), span["color"]
    if size >= 20:
        return "title"
    if font == "Aptos" and size == 12 and color == 0:
        return "filler"  # spacer runs, incl. some TOC dot leaders
    if font == "Aptos-Bold" and size == 18:
        return "topic"
    if font == "Aptos-Bold" and size == 16:
        return "title"
    if font == "Aptos-Bold" and size == 15:
        return "subtopic"
    if font == "Aptos-BoldItalic":
        return "definition"
    if font == "Aptos-Bold" and size in (10.5, 10.6):
        return "toc_topic"
    if font == "Aptos" and size in (10.5, 10.6):
        return "toc_sub"
    if font == "Aptos-Bold" and size == 11 and color == 26267:
        return "state"
    if size == 11 and color == 3355443:  # Aptos body (+ an ArialMT ʻokina)
        return "body"
    return None


def read_lines(pdf: Path) -> list[Line]:
    doc = pymupdf.open(pdf)
    out: list[Line] = []
    for pno in range(1, doc.page_count):  # page 1 is the CMS note
        page = doc[pno]
        height = page.rect.height
        for block in page.get_text("dict")["blocks"]:
            for line in block.get("lines", []):
                spans = [s for s in line["spans"] if s["text"].strip()]
                if not spans:
                    continue
                y0, y1 = line["bbox"][1], line["bbox"][3]
                text = "".join(s["text"] for s in line["spans"])
                # Footer "<Focus Area> | <page>": black (color 0) text in the
                # bottom margin, sometimes split across several lines.
                if y0 > height - 60 and all(s["color"] == 0 for s in spans):
                    continue
                # A visual line can hold two styles: in a few places the end of
                # one state's paragraph and the next state's name share a line
                # ("...in rural Delaware. Georgia"). Split it into one run per
                # style; whitespace spans join the run they follow.
                runs: list[list] = []
                for s in line["spans"]:
                    if not s["text"].strip() or classify(s) == "filler":
                        if runs:
                            runs[-1][1] += s["text"]
                        continue
                    k = classify(s)
                    if k is None:
                        raise SystemExit(f"{pdf.name} p{pno+1}: unclassified span {s['text']!r} "
                                         f"{(s['font'], s['size'], s['color'])} in {text!r}")
                    if runs and runs[-1][0] == k:
                        runs[-1][1] += s["text"]
                    else:
                        runs.append([k, s["text"]])
                for k, t in runs:
                    out.append(Line(k, t, pno + 1, y0, y1))
    return out


# ------------------------------------------------------------- body text join
class Joiner:
    """Rejoins wrapped body lines, deciding per break whether a trailing hyphen
    is a real compound ("brick-and-mortar") or a line-break hyphenation."""

    def __init__(self, vocab: Counter):
        self.vocab = vocab

    def join(self, lines: list[str]) -> str:
        out = ""
        for ln in lines:
            ln = clean(ln)
            if not out:
                out = ln
                continue
            if out.endswith("-") and not out.endswith(" -") and ln[:1].isalpha():
                left = re.search(r"([A-Za-z]+)-$", out)
                right = re.match(r"([A-Za-z]+)", ln)
                if left and right:
                    joined = (left.group(1) + right.group(1)).lower()
                    hyph = (left.group(1) + "-" + right.group(1)).lower()
                    if self.vocab[joined] > self.vocab[hyph] and self.vocab[joined] > 0:
                        out = out[:-1] + ln  # hyphenation break: drop it
                        continue
                out = out + ln  # keep compound hyphen
            else:
                out = out + " " + ln
        return out


def build_vocab(all_lines: list[list[Line]]) -> Counter:
    v = Counter()
    for lines in all_lines:
        for ln in lines:
            for w in re.findall(r"[A-Za-z]+(?:-[A-Za-z]+)*", clean(ln.text)):
                v[w.lower()] += 1
    return v


# ------------------------------------------------------------------ TOC parse
def parse_toc(lines: list[Line]):
    """Returns [(topic_title, [(num, sub_title, page)])]. Wrapped items are
    rejoined: an item is complete when a line ends with its dot leader + page."""
    toc, buf, buf_kind = [], [], None
    for ln in lines:
        if ln.kind not in ("toc_topic", "toc_sub"):
            continue
        if not buf:
            buf_kind = ln.kind
        buf.append(ln.text)
        m = TOC_TAIL.search(ln.text)
        if m and ln.kind == "toc_sub" and not re.match(r"^\d+\.\s", clean(" ".join(buf))):
            m = None  # guard: a stray number cannot close an unnumbered item
        if not m:
            continue
        joined = buf[0]
        for part in buf[1:]:
            joined = join_wrapped(joined, part)
        text = clean(TOC_TAIL.sub("", joined))
        page = int(m.group(1))
        if buf_kind == "toc_topic":
            toc.append([text, []])
        else:
            n = re.match(r"^(\d+)\.\s+(.*)$", text)
            if not n:
                raise SystemExit(f"TOC subtopic without number: {text!r}")
            toc[-1][1].append((int(n.group(1)), n.group(2), page))
        buf = []
    if buf:
        raise SystemExit(f"TOC item never closed: {buf!r}")
    return toc


# ----------------------------------------------------------------- body parse
def parse_body(lines: list[Line], joiner: Joiner, pdf_name: str):
    """Returns [{title, page, subtopics:[{num,title,count,page,definition,entries}]}]."""
    body = [ln for ln in lines if ln.kind in ("topic", "subtopic", "definition", "state", "body")]
    # Merge consecutive heading/definition lines of the same kind (wrapped).
    merged: list[Line] = []
    for ln in body:
        prev = merged[-1] if merged else None
        if prev and ln.kind == prev.kind and ln.kind in ("topic", "subtopic", "definition"):
            # A subtopic heading is complete once it ends "(K states)".
            if ln.kind == "subtopic" and SUB_HEAD.match(clean(prev.text)):
                merged.append(Line(ln.kind, ln.text, ln.page, ln.y0, ln.y1))
                continue
            prev.text = join_wrapped(prev.text, ln.text)
            prev.y1 = ln.y1
            continue
        merged.append(Line(ln.kind, ln.text, ln.page, ln.y0, ln.y1))

    topics, cur_t, cur_s, cur_e = [], None, None, None
    for ln in merged:
        if ln.kind == "topic":
            cur_t = {"title": clean(ln.text), "page": ln.page, "subtopics": []}
            topics.append(cur_t)
            cur_s = cur_e = None
        elif ln.kind == "subtopic":
            m = SUB_HEAD.match(clean(ln.text))
            if not m:
                raise SystemExit(f"{pdf_name} p{ln.page}: bad subtopic heading {clean(ln.text)!r}")
            cur_s = {"num": int(m.group(1)), "title": m.group(2), "count": int(m.group(3)),
                     "page": ln.page, "definition": "", "entries": []}
            cur_t["subtopics"].append(cur_s)
            cur_e = None
        elif ln.kind == "definition":
            cur_s["definition"] = joiner.join([ln.text]) if not cur_s["definition"] else \
                cur_s["definition"] + " " + clean(ln.text)
        elif ln.kind == "state":
            name = clean(ln.text)
            if name not in STATES:
                raise SystemExit(f"{pdf_name} p{ln.page}: unknown state {name!r}")
            cur_e = {"state": name, "state_code": STATES[name], "page": ln.page,
                     "_paras": [[]], "_last": None}
            cur_s["entries"].append(cur_e)
        elif ln.kind == "body":
            if cur_e is None:
                raise SystemExit(f"{pdf_name} p{ln.page}: body text before any state: {ln.text!r}")
            last = cur_e["_last"]
            # New paragraph when the vertical gap on the same page exceeds a line.
            if last and last.page == ln.page and ln.y0 - last.y1 > 6 and cur_e["_paras"][-1]:
                cur_e["_paras"].append([])
            cur_e["_paras"][-1].append(ln.text)
            cur_e["_last"] = ln
    for t in topics:
        for s in t["subtopics"]:
            for e in s["entries"]:
                paras = [joiner.join(p) for p in e.pop("_paras") if p]
                e.pop("_last")
                e["paragraphs"] = paras
                e["text"] = "\n\n".join(paras)
    return topics


# --------------------------------------------------------------------- main
def main() -> int:
    manifest = json.loads((RAW / "manifest.json").read_text(encoding="utf-8"))
    families_cfg = json.loads((DATA / "families.json").read_text(encoding="utf-8"))
    errors: list[str] = []
    report: list[str] = []
    toc_notes: list[str] = []
    known = {d["key"]: d for d in json.loads(
        (DATA / "known_discrepancies.json").read_text(encoding="utf-8"))["count_mismatches"]}
    known_hit: set[str] = set()

    files = sorted(manifest["files"], key=lambda f: f["file"])
    per_pdf_lines = [read_lines(RAW / f["file"]) for f in files]
    joiner = Joiner(build_vocab(per_pdf_lines))

    focus_areas = []
    for fi, (meta, lines) in enumerate(zip(files, per_pdf_lines), start=1):
        doc = pymupdf.open(RAW / meta["file"])
        fa_title = clean(next(read_title(doc)).text)
        toc = parse_toc(lines)
        body = parse_body(lines, joiner, meta["file"])
        # TOC and body must agree, title for title, in order.
        if len(toc) != len(body):
            errors.append(f"{meta['file']}: TOC has {len(toc)} topics, body has {len(body)}")
        for ti, ((tt, tsubs), bt) in enumerate(zip(toc, body), start=1):
            bt["toc_title"] = tt
            if not toc_matches(tt, bt["title"]):
                errors.append(f"{meta['file']}: topic {ti} TOC {tt!r} != body {bt['title']!r}")
            elif norm_title(tt) != norm_title(bt["title"]):
                toc_notes.append(f"topic   {tt!r} -> {bt['title']!r}")
            if len(tsubs) != len(bt["subtopics"]):
                errors.append(f"{meta['file']}: {tt}: TOC {len(tsubs)} subtopics, body {len(bt['subtopics'])}")
            for (num, stitle, spage), bs in zip(tsubs, bt["subtopics"]):
                bs["toc_title"] = stitle
                if num != bs["num"] or not toc_matches(stitle, bs["title"]):
                    errors.append(f"{meta['file']}: TOC '{num}. {stitle}' != body '{bs['num']}. {bs['title']}'")
                elif norm_title(stitle) != norm_title(bs["title"]):
                    toc_notes.append(f"subtopic {stitle!r} -> {bs['title']!r}")
                if spage != bs["page"]:
                    errors.append(f"{meta['file']}: '{stitle}' TOC page {spage} != body page {bs['page']}")
        fa = {"id": f"{fi:02d}", "title": fa_title, "pdf": meta["file"], "url": meta["url"],
              "topics": []}
        for ti, bt in enumerate(body, start=1):
            t = {"id": f"{fi:02d}.{ti:02d}", "title": bt["title"], "toc_title": bt.get("toc_title"),
                 "page": bt["page"], "subtopics": []}
            for si, bs in enumerate(bt["subtopics"], start=1):
                if bs["num"] != si:
                    errors.append(f"{t['id']}: subtopic numbered {bs['num']} at position {si}")
                key = f"{t['id']}.{si:02d}"
                states_seen = Counter(e["state_code"] for e in bs["entries"])
                for code, n in states_seen.items():
                    if n > 1:
                        errors.append(f"{key}: state {code} listed {n} times")
                kd = known.get(key)
                if kd and kd["printed"] == bs["count"] and kd["listed"] == len(bs["entries"]):
                    known_hit.add(key)
                elif len(bs["entries"]) != bs["count"]:
                    errors.append(f"{key} {bs['title']!r}: printed {bs['count']} states, parsed {len(bs['entries'])}")
                st = {"key": key, "num": si, "title": bs["title"], "toc_title": bs.get("toc_title"),
                      "definition": bs["definition"],
                      "state_count": bs["count"], "page": bs["page"], "entries": []}
                for e in bs["entries"]:
                    st["entries"].append({
                        "key": f"{key}-{e['state_code']}", "state": CODE_TO_STATE[e["state_code"]],
                        "state_code": e["state_code"], "text": e["text"], "page": e["page"]})
                t["subtopics"].append(st)
            fa["topics"].append(t)
        focus_areas.append(fa)

    for k in set(known) - known_hit:
        errors.append(f"known_discrepancies.json lists {k} but that mismatch no longer occurs as recorded")

    # ---- families
    topic_family = {norm_title(k): v for k, v in families_cfg["topics"].items()}
    sub_family = {norm_title(k): v for k, v in families_cfg.get("subtopic_overrides", {}).items()}
    fam_names = [f["name"] for f in families_cfg["families"]]
    used_overrides = set()
    for fa in focus_areas:
        for t in fa["topics"]:
            fam = topic_family.get(norm_title(t["title"])) or topic_family.get(norm_title(t["toc_title"] or ""))
            if fam is None:
                errors.append(f"unmapped topic {t['id']} {t['title']!r}")
            elif fam not in fam_names:
                errors.append(f"topic {t['title']!r} maps to unknown family {fam!r}")
            t["family"] = fam
            for st in t["subtopics"]:
                ov = sub_family.get(norm_title(st["title"])) or sub_family.get(norm_title(st["toc_title"] or ""))
                if ov:
                    used_overrides.update({norm_title(st["title"]), norm_title(st["toc_title"] or "")})
                    if ov not in fam_names:
                        errors.append(f"override {st['title']!r} -> unknown family {ov!r}")
                st["family"] = ov or fam
                for e in st["entries"]:
                    e["family"] = st["family"]
    for k in set(sub_family) - used_overrides:
        errors.append(f"subtopic override matched nothing: {k!r}")
    for k in set(topic_family) - {norm_title(x) for fa in focus_areas for t in fa["topics"]
                                  for x in (t["title"], t["toc_title"] or "")}:
        errors.append(f"families.json topic matched nothing: {k!r}")

    entries = [(fa, t, st, e) for fa in focus_areas for t in fa["topics"]
               for st in t["subtopics"] for e in st["entries"]]

    # ---- keys unique
    kc = Counter(e["key"] for *_, e in entries)
    for k, n in kc.items():
        if n > 1:
            errors.append(f"duplicate entry key {k}")

    # ---- family_primary: lowest key per (state, family)
    seen = set()
    for *_, e in sorted(entries, key=lambda x: x[3]["key"]):
        k = (e["state_code"], e["family"])
        e["family_primary"] = k not in seen
        seen.add(k)

    # ---- repeated_text
    by_state = defaultdict(list)
    for *_, e in entries:
        by_state[e["state_code"]].append(e)
    pairs = []
    for code, es in by_state.items():
        for e in es:
            e["repeated_text"] = False
            e["repeats"] = []
        for i in range(len(es)):
            a = es[i]
            for j in range(i + 1, len(es)):
                b = es[j]
                sm = difflib.SequenceMatcher(None, a["text"], b["text"], autojunk=False)
                if sm.real_quick_ratio() < REPEAT_THRESHOLD or sm.quick_ratio() < REPEAT_THRESHOLD:
                    continue
                r = sm.ratio()
                if r >= REPEAT_THRESHOLD:
                    a["repeated_text"] = b["repeated_text"] = True
                    a["repeats"].append(b["key"]); b["repeats"].append(a["key"])
                    pairs.append((round(r, 3), a["key"], b["key"]))

    # ---- totals
    totals = {"focus_areas": len(focus_areas),
              "topics": sum(len(fa["topics"]) for fa in focus_areas),
              "subtopics": sum(len(t["subtopics"]) for fa in focus_areas for t in fa["topics"]),
              "entries": len(entries)}
    for k, v in EXPECTED.items():
        if totals[k] != v:
            errors.append(f"total {k}: expected {v}, parsed {totals[k]}")

    # The note is the same in all eight PDFs, but PyMuPDF segments its blocks
    # differently per file; compare word sets, publish PDF 01's blocks.
    notes = [read_cms_note(RAW / f["file"]) for f in files]

    def sentences(n):  # word multiset; block order and footnote placement vary
        return sorted(re.findall(r"[A-Za-z]+", " ".join(n["paragraphs"] + [n["footnote"]])))
    if any(sentences(n) != sentences(notes[0]) for n in notes):
        errors.append("CMS page-1 note differs between PDFs")
    out = {"source": {"index": manifest["source_index"], "retrieved": manifest["retrieved"],
                      "cms_as_of": CMS_AS_OF, "files": manifest["files"]},
           "cms_note": notes[0],
           "totals": totals, "repeat_threshold": REPEAT_THRESHOLD,
           "focus_areas": focus_areas}
    (DATA / "focus_areas.json").write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n",
                                           encoding="utf-8", newline="\n")

    with open(DATA / "cms_activities.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")  # LF everywhere, so CI's drift check is byte-exact
        w.writerow(["CMS Key", "State", "State Code", "Focus Area", "CMS Topic", "CMS Subtopic",
                    "Search Family", "Family Primary", "Repeated Text", "CMS Text",
                    "CMS Definition", "CMS As-Of", "Source PDF"])
        for fa, t, st, e in entries:
            w.writerow([e["key"], e["state"], e["state_code"], fa["title"], t["title"], st["title"],
                        e["family"], "Yes" if e["family_primary"] else "No",
                        "Yes" if e["repeated_text"] else "No", e["text"], st["definition"],
                        CMS_AS_OF, f"{fa['url']}#page={e['page']}"])

    # ---- report
    R = report.append
    R("RHTP State Focus Area Documents: parser validation report")
    R(f"PDFs retrieved {manifest['retrieved']}; CMS as-of {CMS_AS_OF}")
    R("")
    R(f"{'Totals':<14}{'expected':>10}{'parsed':>10}")
    for k in EXPECTED:
        R(f"{k:<14}{EXPECTED[k]:>10}{totals[k]:>10}  {'OK' if EXPECTED[k] == totals[k] else 'FAIL'}")
    R("")
    R("Per focus area")
    for fa in focus_areas:
        ns = sum(len(t["subtopics"]) for t in fa["topics"])
        ne = sum(len(st["entries"]) for t in fa["topics"] for st in t["subtopics"])
        R(f"  {fa['id']} {fa['title']:<32} topics {len(fa['topics']):>2}  subtopics {ns:>3}  entries {ne:>4}")
    mism = [(st["key"], st["title"], st["state_count"], len(st["entries"]))
            for fa in focus_areas for t in fa["topics"] for st in t["subtopics"]
            if st["state_count"] != len(st["entries"])]
    R("")
    R(f"Subtopics whose parsed count != printed (K states): {len(mism)} of {totals['subtopics']}")
    for m in mism:
        R(f"  {m}  {'ALLOWLISTED (CMS discrepancy)' if m[0] in known_hit else 'FAIL'}")
    R("")
    R("Spot checks")
    idx = {st["title"]: st for fa in focus_areas for t in fa["topics"] for st in t["subtopics"]}
    for title in ["Grow-Your-Own / Local Pipeline Models", "New Rural Residency Program Establishment",
                  "EMS Integration with Health Information Exchange (HIE), Telehealth & Data Systems",
                  "Mobile Clinics & Vans for Primary, Preventive & Specialty Care",
                  "Mobile Integrated Health (MIH) / Community Paramedicine"]:
        st = idx.get(title)
        if not st:
            R(f"  MISSING {title!r}"); errors.append(f"spot check: missing {title!r}"); continue
        R(f"  {st['key']} {title}: printed {st['state_count']}, parsed {len(st['entries'])}")
        if "Community Paramedicine" in title:
            R(f"    states: {', '.join(e['state'] for e in st['entries'])}")
    ct = sum(1 for *_, e in entries if e["state_code"] == "CT")
    R(f"  Connecticut entries: {ct}")
    mc = idx.get("Mobile Clinics & Vans for Primary, Preventive & Specialty Care")
    R(f"  05.01.02 is Mobile Clinics & Vans: {mc and mc['key'] == '05.01.02'}")
    R("")
    R("Titles that wrap across lines (rejoined)")
    for fa in focus_areas:
        for t in fa["topics"]:
            for st in t["subtopics"]:
                if len(st["title"]) > 70:
                    R(f"  {st['key']} {st['title']}")
    R("")
    R(f"TOC abbreviations accepted (TOC title -> body heading; body heading is canonical): {len(toc_notes)}")
    for n in toc_notes:
        R(f"  {n}")
    R("")
    R(f"States: {len(by_state)}  ({', '.join(sorted(by_state))})")
    R("Entries per state: " + ", ".join(f"{c} {len(v)}" for c, v in sorted(by_state.items())))
    R("")
    nrep = sum(1 for *_, e in entries if e["repeated_text"])
    R(f"repeated_text (similarity >= {REPEAT_THRESHOLD}): {nrep} entries in {len(pairs)} pairs")
    nonfirst = sum(1 for *_, e in entries if e["repeated_text"] and any(r < e["key"] for r in e["repeats"]))
    R(f"  of which repeat an earlier-keyed entry: {nonfirst}")
    fam_counts = Counter(e["family"] for *_, e in entries)
    R("")
    R(f"Families used: {len(fam_counts)} of {len(fam_names)} defined")
    for f in fam_names:
        prim = sum(1 for *_, e in entries if e["family"] == f and e["family_primary"])
        R(f"  {f:<42} entries {fam_counts.get(f, 0):>4}  states {prim:>2}")
    R(f"family_primary true: {sum(1 for *_, e in entries if e['family_primary'])}")
    R("")
    R(f"ERRORS: {len(errors)}")
    for e in errors:
        R(f"  {e}")
    text = "\n".join(report) + "\n"
    (DATA / "validation_report.txt").write_text(text, encoding="utf-8", newline="\n")
    sys.stdout.buffer.write(text.encode("utf-8"))
    return 1 if errors else 0


def read_cms_note(pdf: Path) -> dict:
    """CMS's page-1 note, verbatim (ligatures and line wraps undone).
    Block 0-2 are the report title; the footnote is returned separately."""
    doc = pymupdf.open(pdf)
    blocks = [clean(b[4]) for b in doc[0].get_text("blocks") if b[4].strip()][3:]
    blocks = [re.sub(r"resources-for- states", "resources-for-states", b) for b in blocks]
    foot = [b for b in blocks if re.match(r"^1 The information", b)]
    paras = [b for b in blocks if b not in foot]
    paras[0] = re.sub(r"(2026\.)1$", r"\1", paras[0])  # footnote marker
    return {"paragraphs": paras, "footnote": re.sub(r"^1 ", "", foot[0]) if foot else ""}


def read_title(doc):
    for block in doc[1].get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            for s in line["spans"]:
                if s["font"] == "Aptos-Bold" and round(s["size"]) == 24:
                    yield Line("title", s["text"], 2, 0, 0)


if __name__ == "__main__":
    sys.exit(main())
