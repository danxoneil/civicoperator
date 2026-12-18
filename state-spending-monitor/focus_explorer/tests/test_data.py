"""Checks on the parsed CMS data. Run `python scripts/parse.py` first (CI does)."""
import copy
import csv
import json
import sys
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

DATA = json.loads((ROOT / "data" / "focus_areas.json").read_text(encoding="utf-8"))
FAMILIES = json.loads((ROOT / "data" / "families.json").read_text(encoding="utf-8"))
KNOWN = {d["key"]: d for d in json.loads(
    (ROOT / "data" / "known_discrepancies.json").read_text(encoding="utf-8"))["count_mismatches"]}

TOPICS = [t for fa in DATA["focus_areas"] for t in fa["topics"]]
SUBS = [st for t in TOPICS for st in t["subtopics"]]
ENTRIES = [e for st in SUBS for e in st["entries"]]
BY_TITLE = {st["title"]: st for st in SUBS}


def test_totals():
    assert len(DATA["focus_areas"]) == 8
    assert len(TOPICS) == 43
    assert len(SUBS) == 176
    # CMS's printed counts sum to 2,327; Grow-Your-Own lists one more state
    # than it prints (allowlisted in known_discrepancies.json).
    assert sum(st["state_count"] for st in SUBS) == 2327
    assert len(ENTRIES) == 2328


def test_every_subtopic_count_matches_print_or_is_allowlisted():
    for st in SUBS:
        if st["key"] in KNOWN:
            k = KNOWN[st["key"]]
            assert (st["state_count"], len(st["entries"])) == (k["printed"], k["listed"])
        else:
            assert len(st["entries"]) == st["state_count"], st["key"]


@pytest.mark.parametrize("title,n", [
    ("Grow-Your-Own / Local Pipeline Models", 15),  # prints 14; see known_discrepancies.json
    ("New Rural Residency Program Establishment", 16),
    ("EMS Integration with Health Information Exchange (HIE), Telehealth & Data Systems", 13),
    ("Mobile Clinics & Vans for Primary, Preventive & Specialty Care", 30),
])
def test_tricky_subtopics(title, n):
    assert len(BY_TITLE[title]["entries"]) == n


def test_connecticut_47():
    assert sum(1 for e in ENTRIES if e["state_code"] == "CT") == 47


def test_mih_states():
    st = BY_TITLE["Mobile Integrated Health (MIH) / Community Paramedicine"]
    assert sorted(e["state"] for e in st["entries"]) == [
        "Colorado", "Indiana", "Iowa", "Maine", "Michigan", "Nevada",
        "New Hampshire", "South Dakota", "Vermont", "Washington"]


def test_stable_key_examples():
    assert BY_TITLE["Mobile Clinics & Vans for Primary, Preventive & Specialty Care"]["key"] == "05.01.02"
    assert any(e["key"] == "05.01.02-CT" for e in ENTRIES)


def test_entry_keys_unique_and_well_formed():
    keys = [e["key"] for e in ENTRIES]
    assert len(keys) == len(set(keys))
    for st in SUBS:
        for e in st["entries"]:
            assert e["key"] == f"{st['key']}-{e['state_code']}"


def test_every_topic_maps_to_a_family():
    names = {f["name"] for f in FAMILIES["families"]}
    assert len(names) == 28
    for t in TOPICS:
        assert t["family"] in names, t["title"]
    for e in ENTRIES:
        assert e["family"] in names


def test_subtopic_overrides():
    for title in ["Mobile Cancer Screening Units", "Mobile & Teledentistry Access",
                  "Mobile Care Units & Home-Based Care Delivery"]:
        assert BY_TITLE[title]["family"] == "Mobile health & community paramedicine"


def test_family_primary_exactly_one_per_state_family():
    c = Counter((e["state_code"], e["family"]) for e in ENTRIES if e["family_primary"])
    pairs = {(e["state_code"], e["family"]) for e in ENTRIES}
    assert set(c) == pairs and all(v == 1 for v in c.values())
    for (code, fam) in pairs:
        keys = sorted(e["key"] for e in ENTRIES if e["state_code"] == code and e["family"] == fam)
        prim = [e["key"] for e in ENTRIES if e["state_code"] == code and e["family"] == fam and e["family_primary"]]
        assert prim == keys[:1]


def test_repeated_text_in_expected_range():
    n = sum(1 for e in ENTRIES if e["repeated_text"])
    assert 120 <= n <= 170, n


def test_text_is_clean():
    for e in ENTRIES:
        assert e["text"] and not any(c in e["text"] for c in "ﬁﬂ")
        assert "|" not in e["text"], e["key"]  # page footers stripped
    for st in SUBS:
        assert st["definition"]


def test_wrapped_titles_rejoined():
    titles = set(BY_TITLE)
    assert "Obstetric Workforce Development (Midwives, Obstetrics and Gynecology (OB/GYN), Family Medicine Obstetrics (FM-OB))" in titles
    assert "Infectious Disease Comorbidities via Opioid Treatment Programs (OTP) / Substance Use Disorder (SUD) Programs" in titles
    assert "Behavioral Health & Medication-Assisted Treatment (MAT) Hub-and-Spoke Models" in titles
    assert any(t["title"] == "Rural Residency Programs & Rural Graduate Medical Education (GME)" for t in TOPICS)
    assert any(t["title"] == "Medicaid Innovation" for t in TOPICS)


def test_csv_matches_json():
    with open(ROOT / "data" / "cms_activities.csv", encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == len(ENTRIES)
    assert list(rows[0]) == ["CMS Key", "State", "State Code", "Focus Area", "CMS Topic", "CMS Subtopic",
                             "Search Family", "Family Primary", "Repeated Text", "CMS Text",
                             "CMS Definition", "CMS As-Of", "Source PDF"]
    assert all(r["CMS As-Of"] == "2026-09-25" for r in rows)
    assert all("#page=" in r["Source PDF"] for r in rows)


def test_changelog_detects_changes():
    import changelog
    new = copy.deepcopy(DATA)
    st = new["focus_areas"][4]["topics"][0]["subtopics"][1]  # 05.01.02
    removed = st["entries"].pop(0)
    st["entries"][0]["text"] += " Added words."
    text, n = changelog.diff(DATA, new)
    assert f"REMOVED {removed['key']}" in text
    assert "{+Added words.+}" in text or "{+" in text
    assert n == 2
    assert changelog.diff(DATA, DATA)[1] == 0
