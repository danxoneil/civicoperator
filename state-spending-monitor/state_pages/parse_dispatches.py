#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Substack export -> per-state dispatch index (dispatch_index.json).

Scans a Substack export folder, extracts every story heading, maps it to the
US state(s) it covers (see headline_states), and records a Substack heading deep-anchor
(the confirmed  §<slug>  format) + the live post URL.

Run wherever the export is reachable (the machine/CI that has the Google Drive
export synced). Writes dispatch_index.json next to this script.

    EXPORT_ROOT env  -> folder holding dated export subfolders
                        (default: the RHT "Substack Exports" Drive path below)
    Picks the newest dated subfolder that contains files/posts.csv.
"""
import csv, html, json, os, re, sys

EXPORT_ROOT = os.environ.get("EXPORT_ROOT", r"G:/My Drive/RHT/Substack Exports")
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "dispatch_index.json")

STATES = ["Alabama","Alaska","Arizona","Arkansas","California","Colorado","Connecticut",
"Delaware","Florida","Georgia","Hawaii","Idaho","Illinois","Indiana","Iowa","Kansas",
"Kentucky","Louisiana","Maine","Maryland","Massachusetts","Michigan","Minnesota",
"Mississippi","Missouri","Montana","Nebraska","Nevada","New Hampshire","New Jersey",
"New Mexico","New York","North Carolina","North Dakota","Ohio","Oklahoma","Oregon",
"Pennsylvania","Rhode Island","South Carolina","South Dakota","Tennessee","Texas",
"Utah","Vermont","Virginia","Washington","West Virginia","Wisconsin","Wyoming"]
STATES_BY_LEN = sorted(STATES, key=len, reverse=True)   # "West Virginia" before "Virginia"

def find_latest_export(root):
    best = None
    for d in sorted(os.listdir(root)):
        p = os.path.join(root, d)
        if os.path.isdir(p) and os.path.isfile(os.path.join(p, "files", "posts.csv")):
            best = p
    return best

def slugify(text):
    """Replica of Substack's heading anchor slug (caller prepends §)."""
    t = html.unescape(text).replace("&", " and ").lower()
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")

def strip_tags(s):
    return html.unescape(re.sub(r"<[^>]+>", "", s)).strip()

CODES = {"AL":"Alabama","AK":"Alaska","AZ":"Arizona","AR":"Arkansas","CA":"California",
"CO":"Colorado","CT":"Connecticut","DE":"Delaware","FL":"Florida","GA":"Georgia","HI":"Hawaii",
"ID":"Idaho","IL":"Illinois","IN":"Indiana","IA":"Iowa","KS":"Kansas","KY":"Kentucky",
"LA":"Louisiana","ME":"Maine","MD":"Maryland","MA":"Massachusetts","MI":"Michigan",
"MN":"Minnesota","MS":"Mississippi","MO":"Missouri","MT":"Montana","NE":"Nebraska","NV":"Nevada",
"NH":"New Hampshire","NJ":"New Jersey","NM":"New Mexico","NY":"New York","NC":"North Carolina",
"ND":"North Dakota","OH":"Ohio","OK":"Oklahoma","OR":"Oregon","PA":"Pennsylvania",
"RI":"Rhode Island","SC":"South Carolina","SD":"South Dakota","TN":"Tennessee","TX":"Texas",
"UT":"Utah","VT":"Vermont","VA":"Virginia","WA":"Washington","WV":"West Virginia",
"WI":"Wisconsin","WY":"Wyoming"}
# Phrases that contain a state name but aren't about that state.
NOT_STATES = re.compile(r"Washington,? D\.?C\.?|Washington Post|New York Times|Indian\b")
STATE_ANY = re.compile(r"(?<![A-Za-z])(" + "|".join(map(re.escape, STATES_BY_LEN)) + r")(?![a-zA-Z])")
# A heading that is just a list of postal codes after a label, e.g.
# "Legislation Watch: CA, IL, and the Blue RHT Pattern", "In brief: CO, OK, ND, WY".
CODE_LIST = re.compile(r"(?:^|:|\bin\b|\bWatch\b)\s*((?:[A-Z]{2}\b(?:\s*(?:,|\+|&|\band\b))*\s*)+)")
# Lead-ins that come before the state in an otherwise single-state headline.
LEAD_IN = re.compile(r"^(?:also(?: from)?|icymi|news|update on|in brief|in the news)\s*:?\s*", re.I)

def _edits(a, b):
    """Levenshtein distance, small strings only."""
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]

def leading_state(headline, fuzzy=False):
    """State the headline starts with. fuzzy=True also forgives one typo in a
    longer name ("Tennesse", "llinois", "Alasksa", "Pennslvania")."""
    if NOT_STATES.match(headline):
        return None
    for st in STATES_BY_LEN:
        if re.match(rf"^{re.escape(st)}(?![a-zA-Z])", headline):
            return st
    if not fuzzy:
        return None
    words = re.findall(r"[A-Za-z]+", headline)
    for st in STATES_BY_LEN:
        n = len(st.split())
        if len(st) < 6 or len(words) < n:
            continue
        cand = " ".join(words[:n])
        if cand[0].lower() in (st[0].lower(), st[1].lower()) and _edits(cand.lower(), st.lower()) == 1:
            return st
    return None

def states_mentioned(text):
    """Every state named anywhere in text, in order ("West Virginia" not also "Virginia")."""
    text = NOT_STATES.sub(" ", text)
    out = []
    for st in STATE_ANY.findall(text):
        if st not in out:
            out.append(st)
    for m in CODE_LIST.finditer(text):
        for code in re.findall(r"[A-Z]{2}", m.group(1)):
            st = CODES.get(code)
            if st and st not in out:
                out.append(st)
    return out

def headline_states(level, headline):
    """States a story heading should be filed under.
    h1: the leading state (typos forgiven); if the headline doesn't lead with a
        state ("Legislation Watch: Kentucky and Missouri…", "CMS puts Florida at…",
        "In brief: CO, OK, ND, WY"), every state it names.
    h2/h3: only a leading state (after "Also:" etc.) — deeper headings inside a
        story are often its sub-sections, so they're never matched mid-text."""
    if level == "h1":
        st = leading_state(headline, fuzzy=True)
        return [st] if st else states_mentioned(headline)
    st = leading_state(LEAD_IN.sub("", headline), fuzzy=True)
    return [st] if st else []

def main():
    export = find_latest_export(EXPORT_ROOT)
    if not export:
        print(f"No export with files/posts.csv under {EXPORT_ROOT}", file=sys.stderr)
        sys.exit(1)
    base_url = "https://www.ruralhealthtransformation.life"
    man = os.path.join(export, "manifest.json")
    if os.path.isfile(man):
        base_url = json.load(open(man, encoding="utf-8")).get("base_url", base_url)

    meta = {}
    with open(os.path.join(export, "files", "posts.csv"), encoding="utf-8") as f:
        for row in csv.DictReader(f):
            meta[row["post_id"]] = row

    posts_dir = os.path.join(export, "files", "posts")
    head_re = re.compile(r"<(h[1-3])\b[^>]*>(.*?)</\1>", re.I | re.S)
    by_state = {}
    for fn in os.listdir(posts_dir):
        if not fn.endswith(".html"):
            continue
        post_id = fn[:-5]
        slug = post_id.split(".", 1)[1] if "." in post_id else post_id
        m = meta.get(post_id, {})
        if m.get("is_published") != "true":
            continue
        date = (m.get("post_date") or "")[:10]
        title = m.get("title") or ""
        post_url = f"{base_url}/p/{slug}"
        body = open(os.path.join(posts_dir, fn), encoding="utf-8").read()
        heads = [(lvl.lower(), strip_tags(raw)) for lvl, raw in head_re.findall(body)]
        heads = [(lvl, h) for lvl, h in heads if h]
        found = {}                     # state -> entries from this post, in order

        def add(st, headline, url):
            found.setdefault(st, []).append({
                "date": date, "post_title": title, "headline": headline[:180],
                "url": url, "audience": m.get("audience") or "",
            })

        # Pass 1: top-level story headlines.
        for lvl, h in heads:
            if lvl == "h1":
                for st in headline_states(lvl, h):
                    add(st, h, f"{post_url}#\u00a7{slugify(h)}")
        # Pass 2: deeper headings, only for states the h1s didn't already cover
        # (keeps a single-state story's sub-sections off its own page); one per state.
        for lvl, h in heads:
            if lvl == "h1":
                continue
            for st in headline_states(lvl, h):
                if st in found:
                    continue
                # A bare "Illinois" heading reads badly on its own: show the post title.
                label = title if h.strip() == st and title else h
                add(st, label, f"{post_url}#\u00a7{slugify(h)}")
        # Pass 3: a state the post's title names but no heading filed -> link the post.
        for st in states_mentioned(title):
            if st not in found:
                add(st, title, post_url)

        for st, items in found.items():
            seen = set()
            for it in items:
                if it["url"] in seen:
                    continue
                seen.add(it["url"])
                by_state.setdefault(st, []).append(it)

    for st in by_state:
        by_state[st].sort(key=lambda x: x["date"], reverse=True)

    json.dump(by_state, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"Parsed {os.path.basename(export)}: {len(by_state)} states, "
          f"{sum(len(v) for v in by_state.values())} headlines -> {OUT}")

if __name__ == "__main__":
    main()
