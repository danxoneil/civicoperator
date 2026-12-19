"""The public build (work/rht/focus-areas/) is a set of static pages. It must
never carry overlay (paid-tier) data, must match a fresh build, and every page
must carry the footer, a canonical URL and parseable JSON-LD."""
import filecmp
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PUBLIC = ROOT.parent.parent / "work" / "rht" / "focus-areas"
BUILD = [sys.executable, str(ROOT / "scripts" / "build_site.py")]
BASE = "https://www.civicoperator.com/work/rht/focus-areas/"
FOOTER = ("Built by the Rural Health Transformation Grant Tracker (<a href=\"https://ruralhealthtransformation.life\">"
          "ruralhealthtransformation.life</a>). Data: CMS State Focus Area Documents, verified by states as of "
          "2026-09-25. Not affiliated with CMS.")
TOOLS = {"search/", "compare/"}   # client-side tools: noindex, no Markdown companion


def build(out, *flags, check=True):
    return subprocess.run([*BUILD, "--out", str(out), *flags], check=check, capture_output=True, text=True)


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    out = tmp_path_factory.mktemp("site")
    build(out)
    return out


def is_redirect(f):
    return 'http-equiv="refresh"' in f.read_text(encoding="utf-8")[:600]


def pages(out):
    """Real pages only (redirect stubs left out), keyed by path relative to the explorer root."""
    return {("" if p.parent == out else p.parent.relative_to(out).as_posix() + "/"): p
            for p in out.rglob("index.html") if not is_redirect(p)}


def test_page_counts(site):
    d = json.loads((site / "data" / "explorer.json").read_text(encoding="utf-8"))
    ps = pages(site)
    assert len(d["entries"]) == 2328 and len(d["subtopics"]) == 176
    for s in d["subtopics"]:
        assert s["path"] in ps, s["path"]
    assert len([p for p in ps if p.startswith("states/") and p != "states/"]) == 50
    for p in ("", "matrix/", "activities/", "about/", "search/", "compare/"):
        assert p in ps, p
    for f in d["focus_areas"] + d["topics"]:
        assert f["path"] in ps, f["path"]


def test_home_is_the_state_map_and_states_redirects(site):
    home = (site / "index.html").read_text(encoding="utf-8")
    assert home.count('<li style="grid-row:') == 50
    assert 'class="mwrap"' not in home          # the matrices live on the focus-area and topic pages
    stub = site / "states" / "index.html"
    assert is_redirect(stub) and 'url=../"' in stub.read_text(encoding="utf-8")


def test_no_overlay_csv_or_families_in_public_build(site):
    files = [p.relative_to(site).as_posix() for p in site.rglob("*") if p.is_file()]
    assert not any("overlay" in f for f in files)
    assert not any(f.endswith(".csv") for f in files)
    assert not any("famil" in f for f in files)
    home = (site / "index.html").read_text(encoding="utf-8")
    assert "devbanner" not in home and ".csv" not in home


def test_every_page_has_footer_canonical_and_jsonld(site):
    for rel, f in pages(site).items():
        html = f.read_text(encoding="utf-8")
        assert FOOTER in html, rel
        assert f'<link rel="canonical" href="{BASE}{rel}">' in html, rel
        blocks = re.findall(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)
        assert blocks, rel
        for b in blocks:
            json.loads(b)
        noindex = 'name="robots" content="noindex' in html
        assert noindex == (rel in TOOLS), rel
        assert (f.parent / "index.md").exists() == (rel not in TOOLS), rel


def test_internal_links_resolve(site):
    href = re.compile(r'href="([^"#?]*)(?:[#?][^"]*)?"')
    for rel, f in pages(site).items():
        for h in href.findall(f.read_text(encoding="utf-8")):
            if not h or h.startswith(("http", "/", "mailto:")):
                continue
            target = (f.parent / h).resolve()
            if target.is_dir():
                target = target / "index.html"
            assert target.exists(), f"{rel}: broken link {h}"


def test_committed_public_folder_matches_fresh_build(site):
    if not PUBLIC.exists():
        pytest.skip("public folder not built yet")
    fresh = sorted(p.relative_to(site).as_posix() for p in site.rglob("*") if p.is_file())
    committed = sorted(p.relative_to(PUBLIC).as_posix() for p in PUBLIC.rglob("*") if p.is_file())
    assert fresh == committed
    # Markdown companions depend on the installed markdownify/bs4 versions, so
    # only their presence is checked; everything else must be byte-exact.
    for rel in fresh:
        if rel.endswith(".md"):
            continue
        assert filecmp.cmp(site / rel, PUBLIC / rel, shallow=False), f"stale: work/rht/focus-areas/{rel}"


def test_overlay_refused_for_public_folder():
    r = subprocess.run([*BUILD, "--dev-overlay", "--no-markdown"], capture_output=True, text=True)
    assert r.returncode != 0 and "refusing" in r.stderr


def test_dev_build_renders_fake_overlay(tmp_path):
    out = tmp_path / "dev"
    build(out, "--dev-overlay", "--no-markdown")
    assert "devbanner" in (out / "index.html").read_text(encoding="utf-8")
    assert not (out / "data" / "overlay.json").exists()


def test_dates_and_limits_page(site):
    home = (site / "index.html").read_text(encoding="utf-8")
    assert '<a href="dates/">Dates and limits</a>' in home
    assert 'class="dates"' not in home
    page = (site / "dates" / "index.html").read_text(encoding="utf-8")
    for text in ("September 25, 2026", "December 9, 2026", "December 18, 2026",
                 "They are not awards, contracts or spending"):
        assert text in page, text
    assert "<details" not in page
