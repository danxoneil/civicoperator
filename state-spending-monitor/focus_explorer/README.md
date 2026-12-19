# RHTP State Focus Area Explorer

Live at **<https://www.civicoperator.com/work/rht/focus-areas/>**.

A static, unofficial browser for CMS's Rural Health Transformation Program
(RHTP) **State Focus Area Documents**: eight PDFs describing what each state
planned for Budget Period 1, organized by focus area › topic › subtopic, with
one paragraph per state. Every view is a real static page (no backend), so
search engines and AI answer engines can read all of it.

Topics, subtopics and their grouping are CMS's own; nothing is re-categorized.

Source: <https://www.medicaid.gov/resources-for-states/rural-health/state-data-maps/state-focus-area-documents>
(verified by states as of 2026-09-25; PDFs retrieved 2026-12-18).

Not affiliated with CMS. CMS wording is kept verbatim. Every entry links to its
source PDF page.

## Pages and URLs

All under `/work/rht/focus-areas/`. The section nav calls it "CMS Focus Areas".

| URL | What it is |
|---|---|
| `/` | Home: the state map (tile map, states roughly where they sit geographically), with each state's subtopic count. |
| `states/<state>/` | Every listing for one state, by focus area › topic › subtopic. Anchors `#fa-FF`, `#t-FF-TT`, `#s-FF-TT-SS`. Links to compare. |
| `states/` | Redirects to the home page (it was the state map before the map became the home page). |
| `matrix/` | The 8 focus areas as boxes, each listing its topics with how many states CMS lists under each. |
| `<focus-area>/` | Matrix: 50 states × that focus area's topics (number = subtopics listed), then its topics and subtopics. |
| `<focus-area>/<topic>/` | Matrix: 50 states × that topic's subtopics (✓ = listed), then each subtopic's states. |
| `activities/` | Table of contents: every subtopic with its state count. |
| `<focus-area>/<topic>/<subtopic>/` | CMS definition and every state's text; anchor `#<state>`. 176 of these. |
| `dates/` | Dates and limits: when states verified their plans, when CMS posted the PDFs, when this explorer was built, and what the data is not. Linked at the end of the home intro. |
| `about/` | Source, caveats, method. |
| `search/?q=&state=` | Client-side full-text search (MiniSearch). noindex. |
| `compare/?s=CO,IA,NV` | Two or three states side by side. noindex. |

Browse bar on every page: State · Matrix · Activity, plus the search box.
Matrices have states as rows and only a handful of columns that share the full
page width, so they need no scroll box: the page scrolls and the header row
sticks. On phones the column headings turn sideways so the table still fits. There is deliberately no
single 50 × 43 matrix; it needed a scroll window and was hard to read.
Old single-page links (`#v=sub&key=…`, `#v=state&code=…`, etc.) redirect from
the home page to the matching static page.

For generative engine optimization (GEO), each indexable page has a JSON-LD
`@graph` (WebPage + BreadcrumbList; Dataset, FAQPage, DefinedTerm or ItemList
where they fit), a short Q&A block written from the data, a canonical URL, and
an `index.md` Markdown companion. The companions are written by `build_site.py`
itself (using the repo's `scripts/generate_markdown.py`, minus the matrices),
because the nightly site job only commits Markdown for `work/rht/states`. The
nightly sitemap and llms.txt generators pick the pages up; llms.txt lists them
under "CMS focus areas, by state, topic and subtopic". Pages marked noindex are
left out of both.

Slugs are capped (topic 28 characters, subtopic 40, filler words dropped) so
paths stay under Windows' 260-character limit. Changing a CMS title changes
its slug, and therefore its URL.

## Where things live

This source folder sits under `state-spending-monitor/`, which the site's
sitemap, markdown and llms.txt generators already skip. The built site is
committed at `work/rht/focus-areas/`. civicoperator.com is GitHub Pages served
straight from `main` (with `.nojekyll`), so **whatever is committed there is
what's live**.

```
state-spending-monitor/focus_explorer/
  data/raw/                  the 8 CMS PDFs + manifest.json (URL, size, sha256, Last-Modified, retrieval date)
  data/focus_areas.json      parsed output: focus areas > topics > subtopics > entries
  data/cms_activities.csv    one row per entry, for the Monday.com board load
  data/aliases.json          search synonym groups (editable)
  data/known_discrepancies.json  CMS count errors, checked by hand and allowlisted
  data/validation_report.txt the parser's report from the last run
  scripts/parse.py           PDFs -> JSON/CSV; exits non-zero on any validation failure
  scripts/changelog.py       diff a new parse against the last committed one
  scripts/build_site.py      data + site/ assets -> static pages in work/rht/focus-areas/
  scripts/make_fake_overlay.py  FAKE overlay for local UI work (gitignored output)
  site/                      shared assets: style.css, fonts.css, explorer.js (search, compare,
                             old-link redirects), vendored MiniSearch 7.2 (MIT)
  tests/                     pytest: totals, counts, spot checks, keys, build, links, JSON-LD
work/rht/focus-areas/        the built, deployed site (generated; don't edit by hand)
.github/workflows/focus-explorer-check.yml   CI checks (no deploy step; Pages serves main)
```

## Run locally

```
cd state-spending-monitor/focus_explorer
pip install -r requirements.txt
python scripts/parse.py                      # prints the validation report
python scripts/build_site.py                 # rebuilds work/rht/focus-areas/
python -m pytest tests -q
# UI work with fake overlay data, outside the public folder:
python scripts/build_site.py --dev-overlay --no-markdown --out dist-dev
# preview from the repo root so the site-wide /css and nav links resolve:
python -m http.server 8782 --directory ../..   # then open /work/rht/focus-areas/
```

Search and compare fetch `data/*.json`, so serve over HTTP rather than opening
files from disk. After changing anything in `site/`, `data/` or
`build_site.py`, rerun `build_site.py` and commit `work/rht/focus-areas/` too;
CI fails if the committed HTML/JSON doesn't match a fresh build byte for byte
(Markdown companions are only checked for presence, since their exact bytes
depend on the markdownify version). `--no-markdown` skips the companions for
quick local builds; don't commit a build made with it.

## What the parser checks

The parser classifies text by font, which is how it rejoins headings that wrap
across lines and splits the few lines where one state's paragraph ends and the
next state's name begins. CMS's Word export uses one style per element: topic
Aptos-Bold 18, subtopic Aptos-Bold 15, definition Aptos-BoldItalic, state
Aptos-Bold 11, body Aptos 11. It also:

- strips page footers ("<Focus Area> | <page>"), normalizes ligatures, and
  rejoins hyphenated line breaks while keeping real compounds;
- checks each body heading against the table of contents, title by title and
  page by page (the TOC abbreviates 16 titles, which are accepted when every TOC
  word appears in the body heading; the body heading is canonical);
- requires every subtopic's parsed entry count to equal its printed
  "(K states)", unless the mismatch is listed in `known_discrepancies.json`;
  a listed mismatch that stops occurring is also an error;
- requires totals of 8 / 43 / 176 / 2,328, unique entry keys and known state
  names.

**Known CMS discrepancy.** 02.02.02 *Grow-Your-Own / Local Pipeline Models*
prints "(14 states)" but lists 15 (AK, CA, CO, DE, ID, MT, ND, NE, NM, NV, OR,
RI, TX, UT, WV). All 15 are kept. That's why the entry total is 2,328 while
CMS's printed counts add up to 2,327.

## How the keys work

- **Subtopic key** `FF.TT.SS`: focus area (01–08, in CMS's file order), topic,
  and subtopic, each numbered in CMS's table-of-contents order.
  For example, `05.01.02` = Accessible Care › Mobile Health › Mobile Clinics & Vans.
- **Entry key** `FF.TT.SS-ST`: the subtopic key plus the USPS state code, e.g. `05.01.02-CT`.

These keys are also used on the Monday.com board, so **never renumber them**.
They are positional: if CMS inserts, removes or reorders a topic or subtopic in
a reissue, the numbers would shift. `changelog.py` flags any subtopic whose
title changed under the same key. If that happens, keep the old keys for
existing subtopics and give new subtopics the next free number. Do that with an
explicit key map in the parser, not by renumbering.

Derived field:

- `repeated_text`: true when the state's text is at least 80% similar (difflib
  ratio) to that state's text under another subtopic. 145 entries, 77 pairs.
  `repeats` lists the other keys.

## Refreshing when CMS reissues the PDFs

medicaid.gov's CDN (Akamai) returns 403 to scripted downloads (curl, requests).
Download the PDFs in a normal browser instead:

1. Open the source page and save all eight PDFs into `data/raw/`, using the same
   file names.
2. Update `data/raw/manifest.json`: `retrieved`, and each file's `size`,
   `sha256` and `last_modified`. If CMS changed the "verified as of" date,
   update `CMS_AS_OF` in `scripts/parse.py` and `FOOTER` in `scripts/build_site.py`.
3. Run `python scripts/parse.py`. If it fails, read the report:
   - a count mismatch: check the PDF page by hand. If it's CMS's error,
     add it to `known_discrepancies.json`; otherwise fix the parser;
   - a new topic or subtopic: check the slugs it gets (`build_site.py` asserts they're unique);
   - expected totals: update `EXPECTED` in `parse.py` after you've verified the new numbers.
4. Run `python scripts/changelog.py --out changelog-YYYY-MM.md` to see entries
   added or removed per state and subtopic, changed text (word diff), and
   changed subtopic titles, definitions and counts. By default it compares
   against git `HEAD`; use `--base-ref` or `--base file.json` to choose.
5. Run `python scripts/build_site.py` and `python -m pytest tests -q`, then
   commit `data/` and `work/rht/focus-areas/`. Pushing to `main` publishes.
6. Reload `data/cms_activities.csv` into Monday.com, matching on **CMS Key**.

## Overlay: a slot only, never published here

The explorer has a slot for per-entry tracker evidence: evidence (Awarded /
Procured / Signaled / None found), RFP count, open dollars, next deadline and
links. When a build is given an overlay, matrix cells are coloured by evidence
and entries carry an evidence line; the overlay is rendered into the HTML and
never written out as a data file.

**This repo is public and its `main` branch is the live site, so a real overlay
must never be committed here.** RFP counts, open dollars and deadlines are the
live procurement feed: the newsletter's paid core and the RHTP Alerts input.
The civicoperator public pages deliberately don't enumerate procurements, and
this explorer follows the same rule. The safeguards:

- `build_site.py` never includes an overlay by default, and refuses to
  write one into `work/rht/focus-areas/`;
- `data/overlay.json` and `dev/` are gitignored;
- `tests/test_build.py` fails if the public build contains any overlay file,
  CSV or dev banner.

An overlay-enabled edition belongs in a private build, for example for
paying subscribers or client deliverables:
`python scripts/build_site.py --overlay /path/to/overlay.json --out <private dir>`.

Families (seller-facing groupings of CMS topics) were dropped from the public
site in Dec 2026 because they were our own categories, not CMS's. They're kept
privately in the RHT repo.

Overlay format, keyed by entry key:

```json
{
  "_meta": {"generated": "2027-01-15", "source": "..."},
  "entries": {
    "05.01.02-CT": {
      "evidence": "Awarded | Procured | Signaled | None found",
      "rfp_count": 2,
      "open_dollars": 1500000,
      "next_deadline": "2027-03-01",
      "links": [{"label": "RFP 2026-114", "url": "https://..."}]
    }
  }
}
```

It would be produced from the tracker's Monday.com boards (RFPs, RFP Watch,
Awards), which carry the CMS Key once `cms_activities.csv` is loaded:

- `evidence`: the strongest linked item. Awarded (an award), Procured (an
  open or closed RFP), Signaled (an RFP Watch forecast), or None found.
- `rfp_count`: linked RFP items.
- `open_dollars` / `next_deadline`: from linked RFPs still open.

`--dev-overlay` generates fake data (`_meta.fake: true` shows a red
banner) for UI work in a scratch output folder.
