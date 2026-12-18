# RHTP State Focus Area Explorer

Live at **<https://www.civicoperator.com/work/rht/focus-areas/>**.

A static, unofficial browser for CMS's Rural Health Transformation Program
(RHTP) **State Focus Area Documents**: eight PDFs describing what each state
planned for Budget Period 1, organized by focus area › topic › subtopic, with
one paragraph per state. There's no backend.

Source: <https://www.medicaid.gov/resources-for-states/rural-health/state-data-maps/state-focus-area-documents>
(verified by states as of 2026-09-25; PDFs retrieved 2026-12-18).

Not affiliated with CMS. CMS wording is kept verbatim. Every entry links to its
source PDF page.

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
  data/families.json         CMS topic -> seller-facing search family (+ subtopic overrides)
  data/aliases.json          search synonym groups (editable)
  data/known_discrepancies.json  CMS count errors, checked by hand and allowlisted
  data/validation_report.txt the parser's report from the last run
  scripts/parse.py           PDFs -> JSON/CSV; exits non-zero on any validation failure
  scripts/changelog.py       diff a new parse against the last committed one
  scripts/build_site.py      site/ + data -> work/rht/focus-areas/
  scripts/make_fake_overlay.py  FAKE overlay for local UI work (gitignored output)
  site/                      the explorer source (plain HTML/CSS/JS + vendored MiniSearch 7.2, MIT)
  tests/                     pytest: totals, counts, spot checks, keys, families, build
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
python scripts/build_site.py --dev-overlay --out dist-dev
python -m http.server 8781 --directory dist-dev
```

The site has to be served over HTTP (it fetches `data/*.json`); opening
`index.html` from disk won't work. After changing anything in `site/` or
`data/`, rerun `build_site.py` and commit `work/rht/focus-areas/` too; CI
fails if the committed folder doesn't match a fresh build.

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
- requires totals of 8 / 43 / 176 / 2,328, unique entry keys, known state
  names, and a family for every topic.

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

Derived fields:

- `family`: from `families.json`; the topic's family unless the subtopic is
  overridden.
- `family_primary`: true on exactly one entry per state per family (the lowest
  key). Use it to count states per family. Never sum entries.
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
   update `CMS_AS_OF` in `scripts/parse.py` and the footer in `site/index.html`.
3. Run `python scripts/parse.py`. If it fails, read the report:
   - a count mismatch: check the PDF page by hand. If it's CMS's error,
     add it to `known_discrepancies.json`; otherwise fix the parser;
   - an unmapped topic: add it to `families.json`;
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
links. There's also a matrix "Colour by evidence" toggle and four extra CSV
columns. Every overlay element stays hidden unless `data/overlay.json` sits
next to `explorer.json` in the built site.

**This repo is public and its `main` branch is the live site, so a real overlay
must never be committed here.** RFP counts, open dollars and deadlines are the
live procurement feed: the newsletter's paid core and the RHTP Alerts input.
The civicoperator public pages deliberately don't enumerate procurements, and
this explorer follows the same rule. The safeguards:

- `build_site.py` never includes an overlay by default, and refuses to
  write one into `work/rht/focus-areas/`;
- `data/overlay.json` and `dev/` are gitignored;
- `tests/test_build.py` fails if the committed public folder contains `overlay.json`.

An overlay-enabled edition belongs in a private build, for example for
paying subscribers or client deliverables:
`python scripts/build_site.py --overlay /path/to/overlay.json --out <private dir>`.

Format, keyed by entry key:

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
