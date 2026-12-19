#!/usr/bin/env python3
"""Generate the static CMS Focus Areas explorer.

    python scripts/build_site.py                                 # -> work/rht/focus-areas/ (public, committed)
    python scripts/build_site.py --dev-overlay --out dist-dev    # + FAKE overlay, local only

Every view is a real HTML page (so search engines and AI crawlers read the CMS
text without running JavaScript), each with a Markdown companion (index.md),
structured data and a canonical URL:

    /work/rht/focus-areas/                                 home: states, laid out roughly by geography
    /work/rht/focus-areas/states/{state}/                  every CMS listing for one state
    /work/rht/focus-areas/states/                          redirect to home (was the state map)
    /work/rht/focus-areas/matrix/                          the 8 focus areas and their topics, with state counts
    /work/rht/focus-areas/activities/                      every subtopic, by focus area and topic
    /work/rht/focus-areas/{focus-area}/                    one CMS focus area (matrix: states x its topics)
    /work/rht/focus-areas/{focus-area}/{topic}/            one CMS topic (matrix: states x its subtopics)
    /work/rht/focus-areas/{focus-area}/{topic}/{subtopic}/ one subtopic: every state's CMS text
    /work/rht/focus-areas/about/                           about the data
    /work/rht/focus-areas/search/, compare/                JavaScript tools (noindex)

civicoperator.com is served straight from this public repo's main branch, so
the default output IS the deployed site. It never includes an overlay: tracker
evidence (RFP counts, dollars, deadlines) is paid-tier data and must not be
published here. --overlay PATH exists for a private build outside this repo;
--dev-overlay generates fake data for UI work and must never be committed.
"""
from __future__ import annotations

import argparse
import datetime
import email.utils
import html
import json
import re
import shutil
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
ROOT = Path(__file__).resolve().parent.parent          # state-spending-monitor/focus_explorer/
REPO = ROOT.parent.parent                               # civicoperator repo root (= site root)
SITE, DATA = ROOT / "site", ROOT / "data"
PUBLIC_OUT = REPO / "work" / "rht" / "focus-areas"
SITE_URL = "https://www.civicoperator.com"
BASE_URL = f"{SITE_URL}/work/rht/focus-areas/"
FIRST_PUBLISHED = "2026-12-18"                          # the explorer's first public build
PROFILE_URL = "/work/rht/states/"                       # Civic Operator's state profiles

NAME = "CMS Rural Health Transformation Program State Focus Area Explorer"
SHORT = "CMS Focus Areas"
FOOTER = ("Built by the Rural Health Transformation Grant Tracker (<a href=\"https://ruralhealthtransformation.life\">"
          "ruralhealthtransformation.life</a>). Data: CMS State Focus Area Documents, verified by states as of "
          "2026-09-25. Not affiliated with CMS.")
RESERVED = {"states", "activities", "about", "search", "compare", "data", "vendor", "matrix", "dates"}

# Rough geographic placement for the state picker: (row, column) on a 12-wide grid.
TILE = {
    "AK": (0, 0), "ME": (0, 11),
    "WI": (1, 6), "VT": (1, 10), "NH": (1, 11),
    "WA": (2, 1), "ID": (2, 2), "MT": (2, 3), "ND": (2, 4), "MN": (2, 5), "IL": (2, 6), "MI": (2, 7),
    "NY": (2, 9), "MA": (2, 10),
    "OR": (3, 1), "NV": (3, 2), "WY": (3, 3), "SD": (3, 4), "IA": (3, 5), "IN": (3, 6), "OH": (3, 7),
    "PA": (3, 8), "NJ": (3, 9), "CT": (3, 10), "RI": (3, 11),
    "CA": (4, 1), "UT": (4, 2), "CO": (4, 3), "NE": (4, 4), "MO": (4, 5), "KY": (4, 6), "WV": (4, 7),
    "VA": (4, 8), "MD": (4, 9), "DE": (4, 10),
    "AZ": (5, 2), "NM": (5, 3), "KS": (5, 4), "AR": (5, 5), "TN": (5, 6), "NC": (5, 7), "SC": (5, 8),
    "OK": (6, 4), "LA": (6, 5), "MS": (6, 6), "AL": (6, 7), "GA": (6, 8),
    "HI": (7, 0), "TX": (7, 4), "FL": (7, 9),
}
EV_ORDER = ["Awarded", "Procured", "Signaled", "None found"]


def esc(s) -> str:
    return html.escape(str(s if s is not None else ""), quote=True)


SLUG_STOP = {"and", "the", "of", "for", "to", "in", "with", "a", "an", "or", "on"}


def slugify(title: str, maxlen: int = 72) -> str:
    """Short, readable URL slug. Kept short so the deepest page path stays well
    under Windows' 260-character limit in a clone."""
    s = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode()
    s = s.lower().replace("'", "").replace("\u2019", "")
    words = [w for w in re.split(r"[^a-z0-9]+", s) if w and w not in SLUG_STOP]
    out = ""
    for w in words:
        if out and len(out) + 1 + len(w) > maxlen:
            break
        out = f"{out}-{w}" if out else w
    return out[:maxlen]


def and_list(items) -> str:
    items = list(items)
    if len(items) <= 2:
        return " and ".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def plural(n: int, word: str, many: str | None = None) -> str:
    return f"{n:,} {word if n == 1 else (many or word + 's')}"


def anchor(key: str) -> str:
    return key.replace(".", "-")


# --------------------------------------------------------------------- model
def long_date(iso: str) -> str:
    """2026-09-25 -> September 25, 2026"""
    d = datetime.date.fromisoformat(iso)
    return f"{d.strftime('%B')} {d.day}, {d.year}"


class Model:
    def __init__(self, doc: dict):
        self.as_of = doc["source"]["cms_as_of"]
        self.retrieved = doc["source"]["retrieved"]
        # CMS prints no publication date; the PDFs' Last-Modified on medicaid.gov is the best evidence.
        self.posted = max(email.utils.parsedate_to_datetime(f["last_modified"]).date()
                          for f in doc["source"]["files"]).isoformat()
        self.index_url = doc["source"]["index"]
        self.note = doc["cms_note"]
        self.totals = doc["totals"]
        self.fas, self.topics, self.subs, self.entries = [], [], [], []
        for fa in doc["focus_areas"]:
            f = {"id": fa["id"], "title": fa["title"], "url": fa["url"], "slug": slugify(fa["title"]), "topics": []}
            assert f["slug"] not in RESERVED, f["slug"]
            f["path"] = f"{f['slug']}/"
            self.fas.append(f)
            for t in fa["topics"]:
                tp = {"id": t["id"], "title": t["title"], "fa": f, "slug": slugify(t["title"], 28), "subs": []}
                tp["path"] = f"{f['path']}{tp['slug']}/"
                f["topics"].append(tp)
                self.topics.append(tp)
                for st in t["subtopics"]:
                    s = {"key": st["key"], "title": st["title"], "def": st["definition"], "count": st["state_count"],
                         "page": st["page"], "topic": tp, "fa": f, "slug": slugify(st["title"], 40), "entries": []}
                    s["path"] = f"{tp['path']}{s['slug']}/"
                    tp["subs"].append(s)
                    self.subs.append(s)
                    for e in st["entries"]:
                        x = {"key": e["key"], "code": e["state_code"], "state": e["state"], "text": e["text"],
                             "page": e["page"], "rep": e["repeats"], "sub": s}
                        s["entries"].append(x)
                        self.entries.append(x)
        groups = [[f["slug"] for f in self.fas]] + [[t["slug"] for t in f["topics"]] for f in self.fas] \
            + [[s["slug"] for s in t["subs"]] for t in self.topics]
        for g in groups:
            assert len(g) == len(set(g)), f"slug collision in {g}"
        names = sorted({(e["code"], e["state"]) for e in self.entries}, key=lambda x: x[1])
        self.states = [{"code": c, "name": n, "slug": slugify(n), "entries": []} for c, n in names]
        self.state = {s["code"]: s for s in self.states}
        for e in self.entries:
            self.state[e["code"]]["entries"].append(e)
        for s in self.states:
            s["path"] = f"states/{s['slug']}/"
            assert s["code"] in TILE, s["code"]
        self.sub_by_key = {s["key"]: s for s in self.subs}
        self.cell = defaultdict(list)  # (state code, topic id) -> entries
        for e in self.entries:
            self.cell[(e["code"], e["sub"]["topic"]["id"])].append(e)

    def topic_states(self, tp):
        return sorted({e["code"] for s in tp["subs"] for e in s["entries"]}, key=lambda c: self.state[c]["name"])


# --------------------------------------------------------------------- pages
class Builder:
    def __init__(self, m: Model, out: Path, overlay: dict | None):
        self.m, self.out, self.ov = m, out, overlay
        self.pages: dict[str, str] = {}   # path -> HTML

    @staticmethod
    def rel(cur: str, target: str) -> str:
        return ("../" * cur.count("/") + target) or "./"

    def pdf(self, s, page=None):
        return f"{s['fa']['url']}#page={page or s['page']}"

    def ev_of(self, e):
        if not self.ov:
            return None
        o = self.ov["entries"].get(e["key"])
        return (o.get("evidence") or "None found") if o else None

    def best_ev(self, es):
        evs = [v for v in (self.ev_of(e) for e in es) if v]
        return min(evs, key=EV_ORDER.index) if evs else None

    # chrome ----------------------------------------------------------
    def write(self, path: str, *, title: str, description: str, h1: str, body: str,
              crumbs: list, eyebrow: str = "", lede: str = "", graph: list | None = None,
              nav: str = "", wide: bool = False, page_kind: str = "", index: bool = True, badge: bool = False):
        r = lambda t: self.rel(path, t)  # noqa: E731
        url = BASE_URL + path
        items = [("Home", "/"), ("RHT", "/work/rht")] + crumbs
        crumb_html = '<span class="sep">&rsaquo;</span>'.join(
            (f'<a href="{esc(h if h.startswith("/") else r(h))}">{esc(n)}</a>' if h is not None else f"<span>{esc(n)}</span>")
            for n, h in items)
        bc = {"@type": "BreadcrumbList", "itemListElement": [
            {"@type": "ListItem", "position": i + 1, "name": n,
             "item": (SITE_URL + h) if h is not None and h.startswith("/") else (BASE_URL + h if h is not None else url)}
            for i, (n, h) in enumerate(items)]}
        webpage = {"@type": "WebPage", "@id": url, "url": url, "name": title, "description": description,
                   "isPartOf": {"@type": "WebSite", "@id": f"{SITE_URL}/", "name": "Civic Operator"},
                   "inLanguage": "en-US", "dateModified": self.m.retrieved,
                   "publisher": {"@type": "Organization", "name": "Civic Operator LLC", "url": f"{SITE_URL}/"},
                   "breadcrumb": bc}
        ld = json.dumps({"@context": "https://schema.org", "@graph": [webpage] + (graph or [])},
                        ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
        browse = "".join(
            f'<a href="{r(h)}"' + (' aria-current="page"' if nav == k else "") + f">{lbl}</a>"
            for k, lbl, h in (("states", "State", ""), ("matrix", "Matrix", "matrix/"), ("activities", "Activity", "activities/")))
        fake = bool(self.ov and self.ov.get("_meta", {}).get("fake"))
        devbanner = ('<div class="devbanner" role="alert">Development build: the tracker overlay shown here is FAKE '
                     'sample data. Do not use or deploy.</div>\n') if fake else ""
        badge_html = (' <span class="badge" title="Not affiliated with CMS, HHS or Medicaid.gov">Unofficial</span>'
                      if badge else "")
        robots = "" if index else '<meta name="robots" content="noindex, follow">\n'
        eyebrow_html = f'<p class="eyebrow">{eyebrow}</p>\n  ' if eyebrow else ""
        doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
<!-- Google tag (gtag.js) -->
<script async src="https://www.googletagmanager.com/gtag/js?id=G-H2EB005NB5"></script>
<script>
window.dataLayer = window.dataLayer || [];
function gtag(){{dataLayer.push(arguments);}}
gtag('js', new Date());
gtag('config', 'G-H2EB005NB5', {{ page_type: 'reference_tool' }});
</script>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)} · Civic Operator</title>
<meta name="description" content="{esc(description)}">
{robots}<link rel="canonical" href="{url}">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(description)}">
<meta property="og:type" content="website">
<meta property="og:url" content="{url}">
<link rel="icon" href="/favicon.ico">
<link rel="stylesheet" href="{r('fonts.css')}">
<link rel="stylesheet" href="{r('style.css')}">
<script type="application/ld+json">{ld}</script>
</head>
<body data-root="{r('')}" data-page="{page_kind}">
<a class="skip" href="#main">Skip to content</a>
<header class="sitebar">
  <a class="brand" href="/"><img src="/img/Civic-Operator-Logo-Transparent.png" alt="Civic Operator"></a>
  <nav aria-label="Civic Operator">
    <a href="/work">Work</a>
    <a href="/about/">About</a>
    <a class="book" href="https://calendar.app.google/XruT8HoUjnKLCkwD8">Book a call</a>
  </nav>
</header>
<nav class="rht-subnav" aria-label="Rural Health Transformation section">
  <a href="/work/rht">RHT</a>
  <a href="/work/rht/states">State profiles</a>
  <a class="active" href="{r('')}" aria-current="page">{SHORT}</a>
  <a href="https://www.ruralhealthtransformation.life/" target="_blank" rel="noopener">Newsletter</a>
  <a href="/work/rht/brief">Consulting</a>
  <a href="/work/rht/intelligence">Intelligence</a>
  <span class="arch-sep" aria-hidden="true">&middot;</span>
  <a class="arch" href="/work/rht/quarterly/">Quarterly Reports</a>
</nav>
{devbanner}<div class="ai{' wide' if wide else ''}">
  <nav class="crumbs" aria-label="Breadcrumb">{crumb_html}</nav>
  {eyebrow_html}<h1>{h1}{badge_html}</h1>
  {lede}
  <div class="browse">
    <nav class="browse-by" aria-label="Browse the CMS focus areas"><span class="lbl">Browse by</span>{browse}</nav>
    <form class="search" role="search" action="{r('search/')}" method="get">
      <label for="q" class="sr">Search the CMS focus areas</label>
      <input id="q" name="q" type="search" autocomplete="off" spellcheck="false" placeholder="Search CMS text: try MIH, cybersecurity, doulas">
      <button type="submit">Search</button>
    </form>
  </div>
  <main id="main" tabindex="-1">
{body}
  </main>
  <p class="gov">Maintained by <strong>Civic Operator LLC</strong>. CMS's wording is quoted word for word from its <a href="{esc(self.m.index_url)}" rel="noopener">State Focus Area Documents</a>; focus areas, topics and subtopics are CMS's own. &middot; <a href="{r('about/')}">About the data</a> &middot; <a href="{PROFILE_URL}">State profiles</a></p>
  <footer class="foot">
    {FOOTER}
  </footer>
</div>
<script src="{r('vendor/minisearch.js')}" defer></script>
<script src="{r('explorer.js')}" defer></script>
</body>
</html>
"""
        f = self.out / path / "index.html"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(doc, encoding="utf-8", newline="\n")
        self.pages[path] = doc

    # shared fragments ------------------------------------------------
    @staticmethod
    def stats(items):
        return '<div class="stats">' + "".join(
            f'<div class="stat"><div class="num">{esc(n)}</div><div class="lbl">{esc(l)}</div></div>'
            for n, l in items) + "</div>"

    @staticmethod
    def qa(pairs, graph):
        graph.append({"@type": "FAQPage", "mainEntity": [
            {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in pairs]})
        return '<section class="qa" aria-label="Questions and answers">' + "".join(
            f'<div class="q"><h2>{esc(q)}</h2><p>{esc(a)}</p></div>' for q, a in pairs) + "</section>"

    @staticmethod
    def itemlist(name, items):
        return {"@type": "ItemList", "name": name, "itemListElement": [
            {"@type": "ListItem", "position": i + 1, "name": n, "url": BASE_URL + p} for i, (n, p) in enumerate(items)]}

    def overlay_line(self, e):
        if not self.ov:
            return ""
        o = self.ov["entries"].get(e["key"])
        if not o:
            return '<div class="ov"><span class="note">Overlay: no record for this entry</span></div>'
        ev = o.get("evidence") or "None found"
        parts = [f'<span class="ev ev-{esc(ev.split()[0])}">{esc(ev)}</span>']
        if o.get("rfp_count") is not None:
            parts.append(plural(o["rfp_count"], "RFP"))
        if o.get("open_dollars"):
            parts.append(f"${o['open_dollars'] / 1e6:,.1f}M open")
        if o.get("next_deadline"):
            parts.append(f"next deadline {esc(o['next_deadline'])}")
        for ln in o.get("links") or []:
            parts.append(f'<a href="{esc(ln["url"])}" rel="noopener">{esc(ln.get("label") or "link")}</a>')
        return '<div class="ov" aria-label="Tracker overlay">' + "".join(f"<span>{p}</span>" for p in parts) + "</div>"

    def repeats(self, cur, e):
        if not e["rep"]:
            return ""
        slug = self.m.state[e["code"]]["slug"]
        links = ", ".join(
            f'<a href="{self.rel(cur, self.m.sub_by_key[k[:8]]["path"])}#{slug}">{esc(k[:8])}</a>' for k in e["rep"])
        return (f'<span class="tag rep" title="This state\'s text substantially repeats its text under another '
                f'subtopic, so the same work is listed more than once.">Repeats text: {links}</span>')

    def matrix(self, rows, cols, caption, cell_fn, total_label="Topics", corner="State", foot_label="States"):
        """rows: [(label, href, code)]; cols: [(label, href, title, group_html|None)]."""
        groups: list[list] = []
        for c in cols:
            if groups and groups[-1][0] == c[3]:
                groups[-1][1] += 1
            else:
                groups.append([c[3], 1])
        head1 = ""
        if any(g for g, _ in groups):
            head1 = '<tr class="grp"><td class="corner"></td>' + "".join(
                f'<th scope="colgroup" colspan="{n}">{g}</th>' for g, n in groups) + "<td></td></tr>"
        h = [f'<div class="mwrap"><table class="matrix">'
             f'<caption class="sr">{esc(caption)}</caption><thead>{head1}<tr><th class="corner row" scope="col">{esc(corner)}</th>']
        for label, href, title, _g in cols:
            h.append(f'<th class="col" scope="col"><a href="{href}" title="{esc(title)}">'
                     f'<span>{esc(label)}</span></a></th>')
        h.append(f'<th class="col tot" scope="col"><span>{esc(total_label)}</span></th></tr></thead><tbody>')
        col_tot = Counter()
        for label, href, code in rows:
            h.append(f'<tr><th class="row" scope="row"><a href="{href}">{esc(label)}</a></th>')
            n = 0
            for i in range(len(cols)):
                cell = cell_fn(code, i)
                if not cell:
                    h.append("<td></td>")
                    continue
                n += 1
                col_tot[i] += 1
                cls, txt, link, aria = cell
                h.append(f'<td class="{cls}"><a href="{link}" aria-label="{esc(aria)}" title="{esc(aria)}">{txt}</a></td>')
            h.append(f'<td class="tot">{n}</td></tr>')
        h.append(f'</tbody><tfoot><tr><th class="row" scope="row">{esc(foot_label)}</th>'
                 + "".join(f"<td>{col_tot[i]}</td>" for i in range(len(cols))) + "<td></td></tr></tfoot></table></div>")
        return "".join(h)

    def legend(self, kind="count"):
        if self.ov:
            return ('<div class="legend" aria-label="Legend">' + "".join(
                f'<span><span class="sw ev-{e.split()[0]}"></span>{esc(e)}</span>' for e in EV_ORDER)
                + '<span><span class="sw lv1"></span>CMS entry, no overlay record</span><span>Blank: not listed</span></div>')
        if kind == "check":
            return ('<div class="legend" aria-label="Legend"><span><span class="sw lv3">&#10003;</span>CMS lists the state '
                    'under this subtopic</span><span>Blank: not listed</span></div>')
        return ('<div class="legend" aria-label="Legend"><span class="lbl">Subtopics listed</span>'
                '<span><span class="sw lv1">1</span></span><span><span class="sw lv2">2</span></span>'
                '<span><span class="sw lv3">3</span></span><span><span class="sw lv4">4+</span></span>'
                '<span>Blank: CMS does not list the state under that topic</span></div>')

    def level(self, n, es):
        if self.ov:
            b = self.best_ev(es)
            return f"ev-{b.split()[0]}" if b else "lv1"
        return f"lv{min(n, 4)}"

    def entry(self, cur, e, *, heading: str, hid: str):
        s = e["sub"]
        return (f'<article class="entry" id="{hid}"><header>{heading}<span class="key">{esc(e["key"])}</span>'
                f'{self.repeats(cur, e)}</header><p class="text">{esc(e["text"])}</p>'
                f'<footer><a href="{esc(self.pdf(s, e["page"]))}" rel="noopener">CMS PDF, page {e["page"]}</a></footer>'
                f'{self.overlay_line(e)}</article>')

    # pages -----------------------------------------------------------
    def tilemap(self, cur):
        tiles = []
        for s in self.m.states:  # DOM order is alphabetical; grid position is geographic
            r_, c_ = TILE[s["code"]]
            n = len(s["entries"])
            name = esc(s["name"]).replace("Massachusetts", "Massa&shy;chusetts").replace("Pennsylvania", "Pennsyl&shy;vania")
            tiles.append(f'<li style="grid-row:{r_ + 1};grid-column:{c_ + 1}"><a href="{self.rel(cur, s["path"])}" '
                         f'aria-label="{esc(s["name"])}: {plural(n, "CMS subtopic")}">'
                         f'<span class="nm">{name}</span><span class="cd">{s["code"]}</span>'
                         f'<span class="n">{n}</span></a></li>')
        return f'<ul class="tilemap">{"".join(tiles)}</ul>'

    def home(self):
        m, cur = self.m, ""
        t = m.totals
        lede = f"""<div class="intro">
    <p><a href="{esc(m.index_url)}" rel="noopener">CMS's eight <strong>State Focus Area Documents</strong></a> list what every state planned for Budget Period 1 of the Rural Health Transformation Program, sorted into focus areas, topics and subtopics. This explorer puts them in one place: browse by state, by focus area or by activity, and read each state's CMS text word for word, linked to its page in the source PDF. <a href="{self.rel(cur, 'dates/')}">Dates and limits</a>.</p>
  </div>
  {self.stats([(f"{t['entries']:,}", "state entries"), (len(m.states), "states"), (t['subtopics'], "subtopics"), (t['topics'], "CMS topics"), (t['focus_areas'], "focus areas")])}"""
        body = f"""
    <h2 class="sr">Pick a state</h2>
    <p class="lede">Pick a state to read every CMS listing for it. States sit roughly where they are on the map; the number is how many of CMS's {t['subtopics']} subtopics list the state. To see which states share a focus area, use the <a href="{self.rel(cur, 'matrix/')}">Matrix</a>; to compare two or three states, <a href="{self.rel(cur, 'compare/')}">compare states</a>.</p>
    {self.tilemap(cur)}"""
        graph = [{"@type": "Dataset", "@id": BASE_URL + "#dataset", "name": NAME,
                  "description": ("Every state's listing in CMS's Rural Health Transformation Program State Focus Area "
                                  "Documents (Budget Period 1), quoted verbatim and organized by CMS focus area, topic and "
                                  "subtopic. Unofficial; not affiliated with CMS."),
                  "url": BASE_URL, "creator": {"@type": "Organization", "name": "Civic Operator LLC", "url": f"{SITE_URL}/"},
                  "isBasedOn": [f["url"] for f in m.fas], "spatialCoverage": "United States",
                  "temporalCoverage": "2026", "datePublished": FIRST_PUBLISHED, "dateModified": m.retrieved,
                  "isAccessibleForFree": True,
                  "keywords": ["Rural Health Transformation Program", "RHTP", "CMS", "state focus areas"]
                  + [f["title"] for f in m.fas],
                  "variableMeasured": "CMS listing of a state under a focus-area subtopic"},
                 self.itemlist("States in CMS's State Focus Area Documents", [(s["name"], s["path"]) for s in m.states])]
        self.write(cur, title=f"{NAME} (Unofficial)",
                   description=(f"Which states plan what under the CMS Rural Health Transformation Program: all "
                                f"{t['entries']:,} state listings from CMS's State Focus Area Documents, by state, focus area, "
                                f"topic and subtopic, quoted word for word. Unofficial; not affiliated with CMS."),
                   h1=NAME, badge=True, lede=lede, body=body, crumbs=[(SHORT, None)], graph=graph, nav="states",
                   wide=True, page_kind="home")

    def dates(self):
        m, cur = self.m, "dates/"
        n_rep = sum(1 for e in m.entries if e["rep"])
        note = "".join(f"<p>{esc(p)}</p>" for p in m.note["paragraphs"])
        mism = [x for x in m.subs if len(x["entries"]) != x["count"]]
        mism_li = "".join(
            f'<li>CMS\'s printed state count is off in <a href="{self.rel(cur, x["path"])}">{esc(x["title"])}</a>: '
            f'it prints {x["count"]} and lists {len(x["entries"])}. Every listing is kept.</li>' for x in mism)
        body = f"""
    <div class="about">
    <h2>States' plans verified: {long_date(m.as_of)}</h2>
    <p>This is CMS's own &ldquo;as of&rdquo; date, printed on every State Focus Area Document. Anything a state changed after it is not reflected here.</p>
    <h2>CMS posted the documents: {long_date(m.posted)}</h2>
    <p>CMS posted the eight documents on <a href="{esc(m.index_url)}" rel="noopener">medicaid.gov</a>. CMS prints no publication date; {long_date(m.posted)} is the date on CMS's files.</p>
    <h2>This explorer: {long_date(FIRST_PUBLISHED)}</h2>
    <p>Built from the PDFs as downloaded on {long_date(m.retrieved)} and first published {long_date(FIRST_PUBLISHED)}. If CMS revises the documents, this explorer lags until it is rebuilt.</p>
    <h2>Limits</h2>
    <ul>
      <li>These are the plans states described for Budget Period 1, sorted by CMS. They are not awards, contracts or spending, and they say nothing about how much money goes to any activity.</li>
      <li>An entry means CMS lists a state under a subtopic. The same work often appears under several subtopics ({n_rep} entries repeat text), so count states and never add entries up.</li>
      {mism_li}
      <li>Unofficial; not affiliated with CMS, HHS or Medicaid.gov. CMS's wording is quoted word for word.</li>
    </ul>
    <h2>CMS's note at the front of each document</h2>
    <blockquote>{note}<p><small>Footnote: {esc(m.note['footnote'])}</small></p></blockquote>
    <p>More on sources and keys: <a href="{self.rel(cur, 'about/')}">About the data</a>.</p>
    </div>"""
        self.write(cur, title="Dates and limits of CMS's RHTP State Focus Area Documents",
                   description=(f"When CMS's Rural Health Transformation Program State Focus Area Documents were verified "
                                f"({long_date(m.as_of)}) and posted ({long_date(m.posted)}), when this unofficial explorer was "
                                f"built, and what the data does and does not show."),
                   h1="Dates and limits", eyebrow=SHORT, body=body, crumbs=[(SHORT, ""), ("Dates and limits", None)])

    def matrix_index(self):
        m, cur = self.m, "matrix/"
        n = len(m.states)
        boxes = []
        for f in m.fas:
            n_states = sum(1 for s in m.states if any(m.cell.get((s["code"], tp["id"])) for tp in f["topics"]))
            rows = []
            for tp in f["topics"]:
                k = len(m.topic_states(tp))
                rows.append(f'<li><a href="{self.rel(cur, tp["path"])}">{esc(tp["title"])}</a>'
                            f'<span class="bar" aria-hidden="true"><span style="width:{100 * k / n:.0f}%"></span></span>'
                            f'<span class="n">{k}</span></li>')
            boxes.append(f'<section class="fa-box"><h2><a href="{self.rel(cur, f["path"])}">{esc(f["title"])}</a></h2>'
                         f'<p class="meta">{plural(len(f["topics"]), "topic")} &middot; {plural(sum(len(t["subs"]) for t in f["topics"]), "subtopic")}'
                         + (f" &middot; {n_states} of {n} states" if n_states < n else "") + '</p>'
                         f'<ul>{"".join(rows)}</ul>'
                         f'<a class="more" href="{self.rel(cur, f["path"])}">Open the {esc(f["title"])} matrix &rarr;</a></section>')
        body = f"""
    <p class="lede">CMS's {len(m.fas)} focus areas and their {len(m.topics)} topics. The number beside each topic is how many states CMS lists under it. Open a focus area for its state-by-topic matrix, or a topic for its state-by-subtopic matrix.</p>
    <div class="fa-grid">{''.join(boxes)}</div>"""
        self.write(cur, title="CMS Rural Health Transformation Program focus areas and topics: state matrix",
                   description=(f"CMS's {len(m.fas)} Rural Health Transformation Program focus areas and {len(m.topics)} topics, "
                                f"with how many states CMS lists under each; open any one for its state-by-topic matrix. "
                                f"Unofficial reference."),
                   h1="CMS focus areas: the matrix", eyebrow=SHORT, body=body,
                   crumbs=[(SHORT, ""), ("Matrix", None)], nav="matrix", wide=True,
                   graph=[self.itemlist("CMS focus areas", [(f["title"], f["path"]) for f in m.fas])])

    def states_redirect(self):
        """states/ was the tile map until the map became the home page; keep old links working."""
        d = self.out / "states"
        d.mkdir(parents=True, exist_ok=True)
        (d / "index.html").write_text(
            '<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8"><title>Moved</title>'
            f'<link rel="canonical" href="{BASE_URL}"><meta http-equiv="refresh" content="0; url=../">'
            '</head><body><a href="../">CMS Focus Areas: browse by state</a></body></html>\n',
            encoding="utf-8", newline="\n")

    def state_page(self, st):
        m, cur = self.m, st["path"]
        es = st["entries"]
        topics, fas = [], []
        for e in es:
            tp = e["sub"]["topic"]
            if tp not in topics:
                topics.append(tp)
            if tp["fa"] not in fas:
                fas.append(tp["fa"])
        missing = [tp for tp in m.topics if tp not in topics]
        top = Counter(e["sub"]["topic"]["title"] for e in es).most_common(3)
        name = st["name"]
        per_fa = {f["id"]: sum(1 for e in es if e["sub"]["fa"] is f) for f in fas}
        a1 = (f"CMS's State Focus Area Documents list {name} under {plural(len(es), 'subtopic')} in "
              f"{plural(len(topics), 'CMS topic')} across {len(fas)} of {len(m.fas)} focus areas: "
              + "; ".join(f"{f['title']} ({per_fa[f['id']]})" for f in fas) + ". "
              + "Topics with the most listings: " + and_list([f"{t} ({n})" for t, n in top]) + ".")
        a2 = (f"CMS lists {name} under every topic." if not missing else
              f"{name} is not listed under {plural(len(missing), 'CMS topic')}: " + and_list([t["title"] for t in missing]) + ".")
        graph: list = []
        qa = self.qa([(f"What did {name} plan under the Rural Health Transformation Program, according to CMS?", a1),
                      (f"Which CMS topics does {name} not appear under?", a2)], graph)
        jump = "".join(f'<a class="chip" href="#fa-{f["id"]}">{esc(f["title"])} <span class="n">{per_fa[f["id"]]}</span></a>'
                       for f in fas)
        parts = []
        for f in fas:
            parts.append(f'<section class="fa-sec" id="fa-{f["id"]}"><h2 class="fa-h"><a href="{self.rel(cur, f["path"])}">'
                         f'{esc(f["title"])}</a></h2>')
            for tp in [t for t in topics if t["fa"] is f]:
                tes = [e for e in es if e["sub"]["topic"] is tp]
                parts.append(f'<section class="tp-sec" id="t-{anchor(tp["id"])}"><h3 class="tp-h"><a href="{self.rel(cur, tp["path"])}">'
                             f'{esc(tp["title"])}</a> <span class="n">{plural(len(tes), "subtopic")}</span></h3>')
                for e in tes:
                    s = e["sub"]
                    head = f'<h4 class="sub-h"><a href="{self.rel(cur, s["path"])}#{st["slug"]}">{esc(s["title"])}</a></h4>'
                    parts.append(self.entry(cur, e, heading=head, hid=f"s-{anchor(s['key'])}"))
                parts.append("</section>")
            parts.append("</section>")
        lede = f"""<p class="lede">Every listing for {esc(name)} in CMS's State Focus Area Documents, quoted word for word. For {esc(name)}'s award, agency, contacts and activity log, see its <a href="{PROFILE_URL}{st['slug']}/">State profile</a>.</p>
  {self.stats([(len(es), 'subtopics'), (len(topics), f"of {len(m.topics)} CMS topics"), (len(fas), f"of {len(m.fas)} focus areas")])}"""
        body = f"""
    {qa}
    <nav class="jump" aria-label="{esc(name)} by focus area">{jump}<a class="chip alt" href="{self.rel(cur, 'compare/')}?s={st['code']}">Compare {esc(name)} with other states</a></nav>
    {''.join(parts)}"""
        graph.append({"@type": "AdministrativeArea", "name": name,
                      "containedInPlace": {"@type": "Country", "name": "United States"}})
        self.write(cur, title=f"{name}: CMS Rural Health Transformation Program focus areas",
                   description=(f"Every CMS Rural Health Transformation Program State Focus Area listing for {name}: "
                                f"{plural(len(es), 'subtopic')} in {plural(len(topics), 'topic')}, quoted word for word "
                                f"from CMS with links to the source PDFs. Unofficial reference."),
                   h1=f"{esc(name)}: CMS focus areas", eyebrow=f"{SHORT} &middot; State", lede=lede, body=body,
                   crumbs=[(SHORT, ""), (name, None)], graph=graph, nav="states")

    def fa_page(self, f):
        m, cur = self.m, f["path"]
        n_states = sum(1 for s in m.states if any(m.cell.get((s["code"], tp["id"])) for tp in f["topics"]))
        rows = [(s["name"], self.rel(cur, s["path"]), s["code"]) for s in m.states]
        cols = [(tp["title"], self.rel(cur, tp["path"]), f"{tp['id']} {tp['title']}", None) for tp in f["topics"]]

        def cell(code, i):
            st, tp = m.state[code], f["topics"][i]
            tid = tp["id"]
            es = m.cell.get((code, tid))
            if not es:
                return None
            return (self.level(len(es), es), str(len(es)), f"{self.rel(cur, st['path'])}#t-{anchor(tid)}",
                    f"{st['name']}, {tp['title']}: {plural(len(es), 'CMS subtopic')}")
        lists = []
        for tp in f["topics"]:
            lists.append(f'<section class="tp-sec"><h3 class="tp-h"><a href="{self.rel(cur, tp["path"])}">{esc(tp["title"])}</a> '
                         f'<span class="n">{plural(len(m.topic_states(tp)), "state")}</span></h3><ul class="toc">')
            for s in tp["subs"]:
                lists.append(f'<li><a href="{self.rel(cur, s["path"])}">{esc(s["title"])}</a> '
                             f'<span class="n">{plural(len(s["entries"]), "state")}</span></li>')
            lists.append("</ul></section>")
        n_sub = sum(len(t["subs"]) for t in f["topics"])
        lede = (f'<p class="lede">CMS lists {n_states} states under its {plural(len(f["topics"]), "topic")} in '
                f'{esc(f["title"])}. Each row below is a state and each column one of those topics; the number is how many '
                f'of the topic\'s subtopics ({n_sub} in all) list the state. '
                f'Source: <a href="{esc(f["url"])}" rel="noopener">CMS PDF</a>.</p>')
        body = f"""
    <h2 class="sr">Which states CMS lists under each {esc(f['title'])} topic</h2>
    {self.legend()}
    {self.matrix(rows, cols, f"States (rows) by CMS topic in {f['title']} (columns)", cell)}
    <h2 class="vh">Topics and subtopics</h2>
    {''.join(lists)}"""
        self.write(cur, title=f"{f['title']}: CMS Rural Health Transformation Program focus area",
                   description=(f"Which states plan {f['title']} work under the CMS Rural Health Transformation Program: "
                                f"{n_states} states across {plural(len(f['topics']), 'topic')} and {plural(n_sub, 'subtopic')}, "
                                f"from CMS's State Focus Area Documents. Unofficial reference."),
                   h1=esc(f["title"]), eyebrow=f"CMS focus area {f['id']}", lede=lede, body=body,
                   crumbs=[(SHORT, ""), ("Matrix", "matrix/"), (f["title"], None)], nav="matrix", wide=True,
                   graph=[self.itemlist(f"Topics in {f['title']}", [(t["title"], t["path"]) for t in f["topics"]])])

    def topic_page(self, tp):
        m, cur = self.m, tp["path"]
        f = tp["fa"]
        codes = m.topic_states(tp)
        rows = [(s["name"], self.rel(cur, s["path"]), s["code"]) for s in m.states]
        cols = [(s["title"], self.rel(cur, s["path"]), f"{s['key']} {s['title']}", None) for s in tp["subs"]]
        by = {(e["code"], s["key"]): e for s in tp["subs"] for e in s["entries"]}

        def cell(code, i):
            st, s = m.state[code], tp["subs"][i]
            e = by.get((code, s["key"]))
            if not e:
                return None
            return (self.level(3, [e]), "&#10003;", f"{self.rel(cur, s['path'])}#{st['slug']}", f"{st['name']}: {s['title']}")
        secs = []
        for s in tp["subs"]:
            pills = "".join(f'<a class="chip" href="{self.rel(cur, s["path"])}#{m.state[e["code"]]["slug"]}">{esc(e["state"])}</a>'
                            for e in s["entries"])
            secs.append(f'<section class="sub-sec"><h3 class="tp-h"><a href="{self.rel(cur, s["path"])}">{esc(s["title"])}</a> '
                        f'<span class="n">{plural(len(s["entries"]), "state")}</span></h3>'
                        f'<p class="def">{esc(s["def"])}</p><div class="chips">{pills}</div></section>')
        graph: list = []
        qa = self.qa([(f"Which states plan {tp['title']} work under the Rural Health Transformation Program?",
                       f"CMS's State Focus Area Documents list {plural(len(codes), 'state')} under {tp['title']}: "
                       + and_list([m.state[c]["name"] for c in codes]) + ".")], graph)
        lede = (f'<p class="lede">CMS lists {plural(len(codes), "state")} under the {plural(len(tp["subs"]), "subtopic")} of '
                f'{esc(tp["title"])}, a topic in focus area <a href="{self.rel(cur, f["path"])}">{esc(f["title"])}</a>. '
                f'In the matrix below each row is a state and each column a subtopic; &#10003; means CMS lists the state.</p>')
        body = f"""
    {qa}
    <h2 class="sr">Which states CMS lists under each {esc(tp['title'])} subtopic</h2>
    {self.legend('check')}
    {self.matrix(rows, cols, f"States (rows) by subtopic in {tp['title']} (columns)", cell, total_label="Subtopics")}
    <h2 class="vh">Subtopics</h2>
    {''.join(secs)}"""
        graph.append(self.itemlist(f"Subtopics in {tp['title']}", [(s["title"], s["path"]) for s in tp["subs"]]))
        self.write(cur, title=f"{tp['title']}: which states, per the CMS Rural Health Transformation Program",
                   description=(f"{plural(len(codes), 'state')} list {tp['title']} work in CMS's Rural Health "
                                f"Transformation Program State Focus Area Documents, across {plural(len(tp['subs']), 'subtopic')}. "
                                f"Unofficial reference."),
                   h1=esc(tp["title"]), eyebrow=f"CMS topic {tp['id']} &middot; {esc(f['title'])}", lede=lede, body=body,
                   crumbs=[(SHORT, ""), ("Matrix", "matrix/"), (f["title"], f["path"]), (tp["title"], None)], graph=graph,
                   nav="matrix", wide=True)

    def sub_page(self, s, prev, nxt):
        m, cur = self.m, s["path"]
        tp, f = s["topic"], s["fa"]
        es = s["entries"]
        names = [e["state"] for e in es]
        graph: list = []
        qa = self.qa([(f"Which states plan {s['title']} under the Rural Health Transformation Program?",
                       f"CMS's State Focus Area Documents list {plural(len(es), 'state')} under {s['title']}: "
                       f"{and_list(names)}.")], graph)
        mismatch = (f'<p class="note"><strong>Note:</strong> CMS\'s heading says {s["count"]} states, but CMS lists '
                    f'{len(es)}. All {len(es)} listings are shown.</p>') if len(es) != s["count"] else ""
        pills = "".join(f'<a class="chip" href="#{m.state[e["code"]]["slug"]}">{esc(e["state"])}</a>' for e in es)
        entries = "".join(self.entry(
            cur, e, hid=m.state[e["code"]]["slug"],
            heading=f'<h3 class="st"><a href="{self.rel(cur, m.state[e["code"]]["path"])}#s-{anchor(s["key"])}">{esc(e["state"])}</a></h3>')
            for e in es)
        pn = []
        if prev:
            pn.append(f'<a href="{self.rel(cur, prev["path"])}">&larr; {esc(prev["title"])}</a>')
        if nxt:
            pn.append(f'<a href="{self.rel(cur, nxt["path"])}">{esc(nxt["title"])} &rarr;</a>')
        lede = (f'<p class="lede">{plural(len(es), "state")} listed &middot; CMS topic <a href="{self.rel(cur, tp["path"])}">'
                f'{esc(tp["title"])}</a> &middot; <a href="{esc(self.pdf(s))}" rel="noopener">CMS PDF, page {s["page"]}</a></p>')
        body = f"""
    <h2 class="vh">CMS definition</h2>
    <blockquote class="def">{esc(s['def'])}</blockquote>
    {mismatch}
    {qa}
    <nav class="jump" aria-label="States listed">{pills}</nav>
    <h2 class="vh">What each state plans, in CMS's words</h2>
    {entries}
    <nav class="pn" aria-label="Previous and next subtopic">{' '.join(pn)}</nav>"""
        graph.append({"@type": "DefinedTerm", "name": s["title"], "description": s["def"], "termCode": s["key"],
                      "inDefinedTermSet": {"@type": "DefinedTermSet", "name": f"CMS RHTP focus area: {f['title']}",
                                           "url": BASE_URL + f["path"]}})
        graph.append(self.itemlist(f"States listed under {s['title']}", [(e["state"], m.state[e["code"]]["path"]) for e in es]))
        self.write(cur, title=f"{s['title']}: states in the CMS Rural Health Transformation Program",
                   description=(f"{plural(len(es), 'state')} list {s['title']} in CMS's Rural Health Transformation "
                                f"Program State Focus Area Documents: {and_list(names)}. Each state's CMS text, word for word."),
                   h1=esc(s["title"]), eyebrow=f"CMS subtopic {s['key']} &middot; {esc(f['title'])} &rsaquo; {esc(tp['title'])}",
                   lede=lede, body=body, graph=graph, nav="activities",
                   crumbs=[(SHORT, ""), (f["title"], f["path"]), (tp["title"], tp["path"]), (s["title"], None)])

    def activities(self):
        m, cur = self.m, "activities/"
        parts = []
        for f in m.fas:
            parts.append(f'<section class="fa-sec"><h2 class="fa-h"><a href="{self.rel(cur, f["path"])}">{esc(f["title"])}</a></h2>')
            for tp in f["topics"]:
                parts.append(f'<h3 class="tp-h"><a href="{self.rel(cur, tp["path"])}">{esc(tp["title"])}</a></h3><ul class="toc">')
                for s in tp["subs"]:
                    codes = " ".join(e["code"] for e in s["entries"])
                    parts.append(f'<li><a href="{self.rel(cur, s["path"])}">{esc(s["title"])}</a> '
                                 f'<span class="n">{plural(len(s["entries"]), "state")}</span> <span class="codes">{codes}</span></li>')
                parts.append("</ul>")
            parts.append("</section>")
        body = f"""
    <p class="lede">All {len(m.subs)} subtopics in CMS's order, with the states CMS lists under each. Open one to read every state's text.</p>
    {''.join(parts)}"""
        self.write(cur, title="Every CMS Rural Health Transformation Program focus area subtopic",
                   description=(f"All {len(m.subs)} subtopics in CMS's Rural Health Transformation Program State Focus "
                                f"Area Documents, by focus area and topic, with the states listed under each. Unofficial reference."),
                   h1="CMS focus areas by activity", eyebrow=SHORT, body=body,
                   crumbs=[(SHORT, ""), ("Activities", None)], nav="activities",
                   graph=[self.itemlist("CMS focus areas", [(f["title"], f["path"]) for f in m.fas])])

    def about(self):
        m, cur = self.m, "about/"
        t = m.totals
        mism = [s for s in m.subs if len(s["entries"]) != s["count"]]
        note = "".join(f"<p>{esc(p)}</p>" for p in m.note["paragraphs"])
        mism_html = ("<p class=\"note\">CMS's printed state count differs from the states CMS lists in: " + "; ".join(
            f'<a href="{self.rel(cur, s["path"])}">{esc(s["title"])}</a> (prints {s["count"]}, lists {len(s["entries"])})'
            for s in mism) + ". Every listing is kept.</p>") if mism else ""
        body = f"""
    <div class="about">
    <p>This explorer reorganizes CMS's eight <a href="{esc(m.index_url)}" rel="noopener">State Focus Area Documents</a> for the Rural Health Transformation Program (RHTP), which describe what each state planned for Budget Period 1. CMS's wording is quoted word for word; nothing is summarized or rewritten, and every grouping (focus area, topic, subtopic) is CMS's own.</p>
    <h2>CMS's note</h2>
    <blockquote>{note}<p><small>{esc(m.note['footnote'])}</small></p></blockquote>
    <h2>What an entry is, and is not</h2>
    <p>An entry is one state listed under one CMS subtopic. It is not a project, a procurement or a dollar figure. CMS lists the same state activity under several subtopics when it fits more than one: {sum(1 for e in m.entries if e['rep'])} entries are flagged &ldquo;Repeats text&rdquo; because the state's paragraph substantially matches its own paragraph elsewhere. Counts are of states, topics or subtopics, never sums of entries.</p>
    <h2>Coverage</h2>
    <table><tbody><tr><th scope="row">Focus areas</th><td>{t['focus_areas']}</td></tr><tr><th scope="row">CMS topics</th><td>{t['topics']}</td></tr>
      <tr><th scope="row">Subtopics</th><td>{t['subtopics']}</td></tr><tr><th scope="row">State entries</th><td>{t['entries']:,}</td></tr>
      <tr><th scope="row">States</th><td>{len(m.states)}</td></tr></tbody></table>
    {mism_html}
    <h2>Keys</h2>
    <p>Subtopic keys are <span class="key">FF.TT.SS</span>: focus area, topic and subtopic number in CMS's table-of-contents order (for example <span class="key">05.01.02</span>, Accessible Care &rsaquo; Mobile Health &rsaquo; Mobile Clinics &amp; Vans). Entry keys add the state code (<span class="key">05.01.02-CT</span>). Keys are never renumbered.</p>
    <h2>Search</h2>
    <p>Search covers subtopic titles, CMS definitions and state text, and also matches common synonyms (for example MIH = mobile integrated health = community paramedicine).</p>
    <h2>Sources</h2>
    <ul>{''.join(f'<li><a href="{esc(f["url"])}" rel="noopener">{esc(f["id"])} {esc(f["title"])} (PDF)</a></li>' for f in m.fas)}</ul>
    <p>PDFs retrieved {esc(m.retrieved)}; verified by states as of {esc(m.as_of)}. Unofficial. Not affiliated with CMS, HHS or Medicaid.gov.</p>
    </div>"""
        self.write(cur, title="About the CMS Focus Areas explorer data",
                   description=("Sources, keys and caveats for the unofficial CMS Rural Health Transformation Program State "
                                "Focus Area Explorer: what an entry is and is not, and how CMS's documents are quoted."),
                   h1="About the data", eyebrow=SHORT, body=body, crumbs=[(SHORT, ""), ("About", None)])

    def tool(self, path, kind, h1, title, desc, nav=""):
        body = f"""
    <div id="tool" aria-live="polite"><p class="loading">Loading&hellip;</p></div>
    <noscript><p class="empty">This tool needs JavaScript. Every state and subtopic also has its own page: <a href="{self.rel(path, '')}">browse by state</a> or <a href="{self.rel(path, 'activities/')}">by activity</a>.</p></noscript>"""
        self.write(path, title=title, description=desc, h1=h1, eyebrow=SHORT, body=body,
                   crumbs=[(SHORT, ""), (h1, None)], page_kind=kind, index=False, nav=nav)

    def build(self):
        m = self.m
        self.home()
        self.matrix_index()
        self.dates()
        self.states_redirect()
        for s in m.states:
            self.state_page(s)
        self.activities()
        for f in m.fas:
            self.fa_page(f)
        for tp in m.topics:
            self.topic_page(tp)
        for i, s in enumerate(m.subs):
            self.sub_page(s, m.subs[i - 1] if i else None, m.subs[i + 1] if i + 1 < len(m.subs) else None)
        self.about()
        self.tool("search/", "search", "Search", "Search the CMS Rural Health Transformation Program focus areas",
                  "Search every state's text in CMS's Rural Health Transformation Program State Focus Area Documents.")
        self.tool("compare/", "compare", "Compare states", "Compare states' CMS Rural Health Transformation Program focus areas",
                  "Compare two or three states' listings in CMS's Rural Health Transformation Program State Focus Area Documents.",
                  nav="states")


def explorer_json(m: Model) -> dict:
    """Compact data for the search and compare tools (paths are relative to the explorer root)."""
    return {
        "meta": {"cms_as_of": m.as_of, "totals": m.totals},
        "states": [{"code": s["code"], "name": s["name"], "path": s["path"], "slug": s["slug"]} for s in m.states],
        "focus_areas": [{"id": f["id"], "title": f["title"], "path": f["path"]} for f in m.fas],
        "topics": [{"id": t["id"], "fa": t["fa"]["id"], "title": t["title"], "path": t["path"]} for t in m.topics],
        "subtopics": [{"key": s["key"], "topic": s["topic"]["id"], "title": s["title"], "def": s["def"],
                       "path": s["path"]} for s in m.subs],
        "entries": [{"key": e["key"], "st": e["code"], "text": e["text"]} for e in m.entries],
    }


MD_DROP_RE = re.compile(r'<div class="mwrap".*?</table></div>|<a class="skip"[^>]*>.*?</a>|<form class="search".*?</form>', re.S)


def write_markdown(out: Path, pages: dict[str, str]) -> None:
    """index.md companions, made with the site's own converter (scripts/generate_markdown.py)."""
    sys.path.insert(0, str(REPO / "scripts"))
    from generate_markdown import html_to_markdown  # noqa: E402
    for p, doc in pages.items():
        # Matrices become huge, unreadable Markdown tables (the same facts are in
        # prose on the state, topic and subtopic pages); the skip link and search
        # box are page furniture. Leave them out.
        page = MD_DROP_RE.sub("", doc)
        (out / p / "index.md").write_text(html_to_markdown(page, BASE_URL + p),
                                          encoding="utf-8", newline="\n")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dev-overlay", action="store_true",
                    help="include FAKE overlay data (scripts/make_fake_overlay.py); never commit the result")
    ap.add_argument("--overlay", help="include this overlay.json (private builds only)")
    ap.add_argument("--out", default=str(PUBLIC_OUT))
    ap.add_argument("--no-markdown", action="store_true", help="skip index.md companions (faster local builds)")
    a = ap.parse_args()
    out = Path(a.out).resolve()
    if (a.dev_overlay or a.overlay) and out == PUBLIC_OUT.resolve():
        sys.exit("refusing to write an overlay into the public site folder; pass --out elsewhere")
    if out.exists():  # clear files, then empty folders; a dev server may hold folders open on Windows
        for f in sorted(out.rglob("*"), reverse=True):
            if f.is_file():
                f.unlink()
        for d in sorted((p for p in out.rglob("*") if p.is_dir()), key=lambda p: len(p.parts), reverse=True):
            try:
                d.rmdir()
            except OSError:
                pass
    out.mkdir(parents=True, exist_ok=True)
    shutil.copytree(SITE, out, dirs_exist_ok=True)
    overlay_path = Path(a.overlay) if a.overlay else None
    if a.dev_overlay:
        import make_fake_overlay
        overlay_path = make_fake_overlay.main()
        print("WARNING: FAKE overlay included; do not commit or deploy this build", file=sys.stderr)
    overlay = json.loads(overlay_path.read_text(encoding="utf-8")) if overlay_path else None
    m = Model(json.loads((DATA / "focus_areas.json").read_text(encoding="utf-8")))
    b = Builder(m, out, overlay)
    b.build()
    (out / "data").mkdir(exist_ok=True)
    (out / "data" / "explorer.json").write_text(
        json.dumps(explorer_json(m), ensure_ascii=False, separators=(",", ":")), encoding="utf-8", newline="\n")
    shutil.copy(DATA / "aliases.json", out / "data" / "aliases.json")
    if not a.no_markdown:
        write_markdown(out, {p: d for p, d in b.pages.items() if p not in ("search/", "compare/")})
    n = sum(1 for _ in out.rglob("*") if _.is_file())
    print(f"built {out} ({len(b.pages)} pages, {n} files, overlay: {'yes' if overlay else 'no'})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
