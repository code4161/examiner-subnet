"""EPO public publication server: questions, known art and settlement for the Examiner subnet.

Source: data.epo.org/publication-server/rest/v1.2, no login. A question is a European application
published without its search report (kind A2). It settles when the examiner's report appears as
kind A3. Citations public in the application's family when the question opened (the parent's
report, for a divisional) are known art and never pay.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import time
import urllib.request
from pathlib import Path

BASE = "https://data.epo.org/publication-server/rest/v1.2"
UA = "examiner-subnet/0.1 (+https://github.com/code4161/examiner-subnet)"
PAUSE = float(os.environ.get("EPO_PAUSE", "3"))
CACHE = Path(os.environ.get("EPO_CACHE", Path(__file__).resolve().parent / ".cache"))


class EPOUnavailable(RuntimeError):
    """The server failed on a document that exists, so an absence cannot be read from it."""


# A document known to exist. The server answers 500 (not 404) for a document that does not exist,
# so a 500 means absent only while this canary still loads.
CANARY = f"{BASE}/patents/EP4141075NWA1/document.xml"
_canary_ok_until = 0.0


def _fetch(url: str) -> tuple[int, str]:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    time.sleep(PAUSE)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, ""


def _server_healthy() -> bool:
    global _canary_ok_until
    if time.time() < _canary_ok_until:
        return True
    code, text = _fetch(CANARY)
    if code == 200 and "<B130>" in text:
        _canary_ok_until = time.time() + 600
        return True
    return False


def _get(url: str, key: str, max_age_s: float | None = None) -> str | None:
    """GET with an on-disk cache. An absent document is cached as an empty file; a server fault raises."""
    path = CACHE / key
    if path.exists() and (max_age_s is None or time.time() - path.stat().st_mtime < max_age_s):
        return path.read_text(encoding="utf-8", errors="replace") or None
    path.parent.mkdir(parents=True, exist_ok=True)
    code, text = _fetch(url)
    if code == 200:
        path.write_text(text)
        return text
    if code in (404, 500) and _server_healthy():
        path.write_text("")
        return None
    raise EPOUnavailable(f"{url}: HTTP {code} and the canary document did not load")


def norm(pub: str) -> str:
    """Kind-free publication key. EPO writes a US application as US + year + 6 digits; search
    engines write year + 7. Both become the 7-digit form."""
    p = re.sub(r"[A-Z]\d?$", "", pub.strip().upper().replace(" ", "").replace("-", "").replace("/", ""))
    m = re.fullmatch(r"US((?:19|20)\d\d)(\d{6})", p)
    return f"US{m.group(1)}0{m.group(2)}" if m else p


def week_list(day: dt.date) -> dict[str, list[str]]:
    """Publication numbers by kind for the weekly list that contains day (EPO publishes on Wednesdays)."""
    wed = day - dt.timedelta(days=(day.weekday() - 2) % 7)
    key = f"weeks/{wed:%Y%m%d}.html"
    max_age = None if (dt.date.today() - wed).days > 14 else 6 * 3600
    text = _get(f"{BASE}/publication-dates/{wed:%Y%m%d}/patents", key, max_age) or ""
    out: dict[str, list[str]] = {}
    for num, kind in re.findall(r'patents/(EP\d+)NW(A1|A2|A3|B1|B2)"', text):
        out.setdefault(kind, []).append(num)
    return out


def document(num: str, kind: str, max_age_s: float | None = None) -> str | None:
    return _get(f"{BASE}/patents/{num}NW{kind}/document.xml", f"docs/{num}NW{kind}.xml", max_age_s)


def _dates(x: str, tag: str) -> list[str]:
    return re.findall(rf"<{tag}>\s*<date>(\d{{8}})</date>", x)


def citations(x: str) -> list[dict]:
    """Search-report citations: number (kind-free), category letters, non-patent flag."""
    out = []
    for c in re.findall(r'<citation id="sr-cit\d+">(.*?)</citation>', x, re.S):
        cat = (re.search(r"<category>(.*?)</category>", c) or [None, ""])[1]
        nums = [norm(d) for d in re.findall(r'dnum="([^"]+)"', c)]
        out.append(dict(numbers=nums, category=cat, npl=not c.lstrip().startswith("<patcit")))
    return out


def question(num: str, as_of: str | None = None) -> dict | None:
    """A question from an A2: claim 1, earliest priority, parent numbers, and the known art public on
    as_of (YYYYMMDD, the day the round opened). Only parent documents published on or before as_of
    count, so any validator that rebuilds the question later gets the same known art.

    Known art covers EP parents (divisionals) only. Citations made on non-EP family members (a US
    or CN priority application's office actions) need a family source this server does not have;
    family_checked=False records that gap per question instead of pretending it was checked."""
    x = document(num, "A2")
    if not x or "<B130>A2</B130>" not in x or "<B870>" in x:
        # A Euro-PCT entry (B870) is published as bibliography only; its WO publication carries
        # an international search report, so it is neither answerable from claim 1 nor unleaked.
        return None
    m = re.search(r'<claim id="c-en-0001"[^>]*>(.*?)</claim>', x, re.S) or re.search(r'<claim [^>]*num="0001"[^>]*>(.*?)</claim>', x, re.S)
    if not m:
        return None
    claim = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", m.group(1))).strip()
    pri = _dates(x, "B320")
    b620 = (re.search(r"<B620>(.*?)</B620>", x, re.S) or [None, ""])[1]
    parents = re.findall(r"<pnum>(\d+)</pnum>", b620)
    known = set()
    for p in parents:  # a divisional: everything the parent's report already cited is known art
        p_num = f"EP{p}" if not p.startswith("EP") else p
        for kind in ("A3", "A1"):
            px = document(p_num, kind)
            pdate = (_dates(px, "B405") or _dates(px, "B430") or [None])[0] if px else None
            if px and (as_of is None or (pdate and pdate <= as_of)):
                for c in citations(px):
                    known.update(c["numbers"])
    return dict(num=num, a2_date=(_dates(x, "B430") or [None])[0], priority=min(pri) if pri else None,
                claim=claim, parents=parents, known=sorted(known), family_checked=False)


def settlement(num: str, max_age_s: float | None = 12 * 3600) -> dict | None:
    """The examiner's report for an A2, or None while it is not published."""
    x = document(num, "A3", max_age_s)
    if not x:
        return None
    cits = citations(x)
    gold = sorted({n for c in cits if ("X" in c["category"] or "Y" in c["category"]) for n in c["numbers"]})
    # The report is mailed to the applicant a median 33 days (19-37) before the A3 publishes, and
    # from then it is in the public file. A question counts only if its round closed before this.
    mailed = (re.search(r"<date-search-report-mailed>\s*<date>(\d{8})", x) or [None, None])[1]
    done = (re.search(r"<date-search-completed>\s*<date>(\d{8})", x) or [None, None])[1]
    return dict(num=num, a3_date=(_dates(x, "B405") or [None])[0], mailed=mailed, search_completed=done,
                citations=cits, gold=gold)


def direct(num: str) -> bool:
    """A direct European filing: claims published, not a divisional (B620), not a Euro-PCT entry (B870).
    Measured 2026-12-11: 89% of these get an X or Y citation; a divisional's citations repeat its
    parent's report 87% of the time."""
    x = document(num, "A2") or ""
    return "<B130>A2</B130>" in x and "<B620>" not in x and "<B870>" not in x and 'num="0001"' in x


def open_questions(since: dt.date, until: dt.date, limit: int, direct_only: bool = True) -> list[str]:
    """A2s published in [since, until] with no A3 yet, oldest first."""
    nums, day = [], since
    while day <= until:
        nums += week_list(day).get("A2", [])
        day += dt.timedelta(days=7)
    out = []
    for n in nums:
        if len(out) >= limit:
            break
        if direct_only and not direct(n):
            continue
        if document(n, "A3", 12 * 3600) is None:
            out.append(n)
    return out


def replay_questions(since: dt.date, until: dt.date, limit: int) -> list[str]:
    """Settled cases for REPLAY rounds: A2s published in [since, until] whose A3 is already out.
    Replay shows the mechanism end to end on chain; it measures nothing about search skill,
    because the answer is public, and the validator labels every replay result as such."""
    nums, day = [], since
    while day <= until:
        nums += week_list(day).get("A2", [])
        day += dt.timedelta(days=7)
    out = []
    for n in nums:
        if len(out) >= limit:
            break
        if direct(n) and document(n, "A3") is not None:
            out.append(n)
    return out


if __name__ == "__main__":
    import sys
    print(json.dumps(question(sys.argv[1]) if len(sys.argv) > 1 else {}, indent=1)[:2000])
