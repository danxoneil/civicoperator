#!/usr/bin/env python3
"""Generate /sitemap.xml from the committed HTML tree.

The site is static GitHub Pages served at https://www.civicoperator.com.
This walks the repo, keeps only real public pages, and writes a canonical
sitemap per https://www.sitemaps.org/protocol.html.

URL rules (match what the live site actually serves without a redirect):
  - foo/index.html      -> https://www.civicoperator.com/foo/   (trailing slash)
  - index.html (root)   -> https://www.civicoperator.com/
  - foo.html            -> https://www.civicoperator.com/foo.html
  - redirect stubs (files with <meta http-equiv="refresh">) are skipped,
    because their URL 301/refreshes elsewhere and the target is listed instead.

Run from the repo root:  python scripts/generate_sitemap.py
Re-run whenever pages are added or removed (e.g. in the nightly state build).
"""

from __future__ import annotations

import datetime
import re
import subprocess
import sys
from pathlib import Path

BASE = "https://www.civicoperator.com"

# Directories that are not part of the public site (tooling, data, archives).
EXCLUDE_DIRS = {
    ".git",
    ".github",
    "old-site",
    "state-spending-monitor",
    "pdf-find-parse",
    "scripts",
    "css",
    "img",
}

REFRESH_RE = re.compile(r'http-equiv=["\']?refresh', re.IGNORECASE)
# Pages that ask not to be indexed (e.g. the focus-area search and compare tools).
NOINDEX_RE = re.compile(r'<meta\s+name=["\']robots["\']\s+content=["\'][^"\']*noindex', re.IGNORECASE)


def is_redirect_stub(path: Path) -> bool:
    """True if the file is a client-side redirect (meta refresh) rather than a page."""
    try:
        head = path.read_text(encoding="utf-8", errors="ignore")[:2048]
    except OSError:
        return False
    return bool(REFRESH_RE.search(head) or NOINDEX_RE.search(head))


def url_for(rel: Path) -> str:
    """Map a repo-relative .html path to its canonical public URL."""
    parts = rel.as_posix()
    if parts == "index.html":
        return f"{BASE}/"
    if parts.endswith("/index.html"):
        return f"{BASE}/{parts[:-len('index.html')]}"  # keeps trailing slash
    return f"{BASE}/{parts}"


def collect(root: Path) -> list[str]:
    urls: set[str] = set()
    for path in root.rglob("*.html"):
        rel = path.relative_to(root)
        if any(part in EXCLUDE_DIRS for part in rel.parts):
            continue
        if is_redirect_stub(path):
            continue
        urls.add(url_for(rel))
    # Sort with the homepage first, then lexicographically.
    return sorted(urls, key=lambda u: (u != f"{BASE}/", u))


def _git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True,
                          text=True, check=True).stdout


def lastmod_by_url(root: Path) -> dict[str, str]:
    """URL -> YYYY-MM-DD of the last commit that touched its .html file.

    Crawlers (Google, Bing) use <lastmod> to decide what to recrawl first, and
    distrust it when it is wrong, so it comes from git history, never from
    "today". Files modified but not yet committed (the nightly build writes the
    pages, then runs this, then commits) get today's date, since they are about
    to be committed. Returns {} -- no <lastmod> at all -- outside git or in a
    shallow clone, where every file would wrongly share one commit date.
    """
    try:
        if _git(root, "rev-parse", "--is-shallow-repository").strip() != "false":
            print("Shallow or unknown git history: writing sitemap without <lastmod>.")
            return {}
        log = _git(root, "log", "--format=%x00%cs", "--name-only", "--", "*.html")
        dirty = _git(root, "status", "--porcelain", "--", "*.html")
    except (OSError, subprocess.CalledProcessError):
        print("git unavailable: writing sitemap without <lastmod>.")
        return {}
    dates: dict[str, str] = {}
    current = ""
    for line in log.splitlines():  # newest commit first, so keep the first date seen
        if line.startswith("\x00"):
            current = line[1:]
        elif line.strip():
            dates.setdefault(url_for(Path(line.strip())), current)
    today = datetime.date.today().isoformat()
    for line in dirty.splitlines():
        path = line[3:].strip().strip('"')
        if path:
            dates[url_for(Path(path))] = today
    return dates


def render(urls: list[str], lastmod: dict[str, str] | None = None) -> str:
    lastmod = lastmod or {}
    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for u in urls:
        lm = f"<lastmod>{lastmod[u]}</lastmod>" if u in lastmod else ""
        lines.append(f"  <url><loc>{u}</loc>{lm}</url>")
    lines.append("</urlset>")
    return "\n".join(lines) + "\n"


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    urls = collect(root)
    out = root / "sitemap.xml"
    lastmod = lastmod_by_url(root)
    out.write_text(render(urls, lastmod), encoding="utf-8")
    print(f"Wrote {out.relative_to(root)} with {len(urls)} URLs "
          f"({sum(u in lastmod for u in urls)} with <lastmod>)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
