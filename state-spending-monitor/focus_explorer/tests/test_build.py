"""The public build (work/rht/focus-areas/) must never carry an overlay, and the
committed copy must match a fresh build."""
import filecmp
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PUBLIC = ROOT.parent.parent / "work" / "rht" / "focus-areas"
BUILD = [sys.executable, str(ROOT / "scripts" / "build_site.py")]


def build(out, *flags, check=True):
    return subprocess.run([*BUILD, "--out", str(out), *flags], check=check, capture_output=True, text=True)


def test_public_build_has_no_overlay(tmp_path):
    out = tmp_path / "site"
    build(out)
    for name in ("index.html", "app.js", "style.css", "vendor/minisearch.js",
                 "data/explorer.json", "data/aliases.json", "data/cms_activities.csv"):
        assert (out / name).exists(), name
    assert not (out / "data" / "overlay.json").exists()
    d = json.loads((out / "data" / "explorer.json").read_text(encoding="utf-8"))
    assert len(d["entries"]) == 2328 and len(d["subtopics"]) == 176


def test_committed_public_folder_matches_fresh_build(tmp_path):
    if not PUBLIC.exists():
        pytest.skip("public folder not built yet")
    out = tmp_path / "site"
    build(out)
    fresh = sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file())
    committed = sorted(p.relative_to(PUBLIC).as_posix() for p in PUBLIC.rglob("*") if p.is_file())
    assert fresh == committed
    assert "data/overlay.json" not in committed
    for rel in fresh:
        assert filecmp.cmp(out / rel, PUBLIC / rel, shallow=False), f"stale: work/rht/focus-areas/{rel}"


def test_overlay_refused_for_public_folder():
    r = subprocess.run([*BUILD, "--dev-overlay"], capture_output=True, text=True)
    assert r.returncode != 0 and "refusing" in r.stderr


def test_dev_build_includes_fake_overlay(tmp_path):
    out = tmp_path / "dev"
    build(out, "--dev-overlay")
    ov = json.loads((out / "data" / "overlay.json").read_text(encoding="utf-8"))
    assert ov["_meta"]["fake"] is True


def test_site_has_unofficial_footer():
    html = (ROOT / "site" / "index.html").read_text(encoding="utf-8")
    assert ("Built by the Rural Health Transformation Grant Tracker (<a href=\"https://ruralhealthtransformation.life\">"
            "ruralhealthtransformation.life</a>). Data: CMS State Focus Area Documents, verified by states as of "
            "2026-09-25. Not affiliated with CMS.") in html
