#!/usr/bin/env python3
"""Build the Timeliner event pool from Wikidata.

Queries Wikidata for well-known events (battles, wars, disasters, treaties,
spaceflights, ...) that have a year-precise date and an English Wikipedia
article. Popularity is approximated by the number of Wikipedia language
editions that cover the event (Wikidata "sitelinks") and, to keep events
English-speaking players will know, by English Wikipedia pageviews.

Usage:
    python3 tools/timeliner/build_events.py [--min-sitelinks 35] [--min-views 500] [--cached]

Writes timeliner/data/events.json. Only the Python standard library is used.
Manual fixes (excluded items, better titles) live in overrides.json next to
this script.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

ENDPOINT = "https://query.wikidata.org/sparql"
USER_AGENT = "timeliner-event-builder/1.0 (static web game data build)"
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = ROOT / "timeliner" / "data" / "events.json"
OVERRIDES = HERE / "overrides.json"
CACHE = HERE / ".cache" / "raw.json"
VIEWS_CACHE = HERE / ".cache" / "views.json"
DETAILS_CACHE = HERE / ".cache" / "details.json"
WIKI_API = "https://en.wikipedia.org/w/api.php"

# Minimum average daily English Wikipedia pageviews (last 60 days).
# This keeps events that English-speaking players are likely to recognise.
MIN_DAILY_VIEWS = 300

# Events lasting longer than this many years are too fuzzy to place.
MAX_SPAN_YEARS = 30

# Raw-results key for the hand-picked "include" list in overrides.json.
INCLUDED = "hand-picked"

# Wikidata classes to pull events from (instances of the class or any subclass).
CATEGORIES = {
    "Q178561": "battle",
    "Q188055": "siege",
    "Q198": "war",
    "Q10931": "revolution",
    "Q45382": "coup",
    "Q131569": "treaty",
    "Q8065": "natural disaster",
    "Q3839081": "disaster",
    "Q7944": "earthquake",
    "Q744913": "aviation accident",
    "Q179057": "explosion",
    "Q168983": "fire",
    "Q2223653": "terrorist attack",
    "Q3882219": "assassination",
    "Q3199915": "massacre",
    "Q5916": "spaceflight",
    "Q209715": "coronation",
    "Q12184": "pandemic",
    "Q44512": "epidemic",
    "Q290178": "economic crisis",
    "Q645883": "military operation",
    "Q273120": "protest",
    "Q124757": "riot",
    "Q13418847": "historical event",
    "Q41397": "genocide",
    "Q124734": "rebellion",
    "Q852190": "shipwreck",
    "Q891854": "bombing",
    "Q4688003": "bombing",
    "Q750215": "massacre",
    "Q1371150": "hostage crisis",
    "Q752783": "spaceflight",
    "Q8016240": "trial",
}

# Date of an event, in order of preference: start time, point in time,
# spacecraft launch date and (for hand-picked items only) inception.
def _date_body(props: list[str]) -> str:
    parts, ts, ps = [], [], []
    for i, prop in enumerate(props):
        parts.append(
            f"OPTIONAL {{ ?item p:{prop}/psv:{prop} "
            f"[ wikibase:timeValue ?t{i} ; wikibase:timePrecision ?p{i} ] . }}"
        )
        ts.append(f"?t{i}")
        ps.append(f"?p{i}")
    return "\n  ".join(
        parts
        + [
            f"BIND(COALESCE({', '.join(ts)}) AS ?t)",
            f"BIND(COALESCE({', '.join(ps)}) AS ?prec)",
            "FILTER(BOUND(?t) && ?prec >= 9)",
        ]
    )


COMMON = """
  ?article schema:about ?item ;
           schema:isPartOf <https://en.wikipedia.org/> ;
           schema:name ?title .
  OPTIONAL { ?item p:P582/psv:P582 [ wikibase:timeValue ?end ; wikibase:timePrecision ?endprec ] . }
  ?item rdfs:label ?label . FILTER(lang(?label) = "en")
  OPTIONAL { ?item schema:description ?desc . FILTER(lang(?desc) = "en") }
  OPTIONAL { ?item wdt:P18 ?img . }
"""

QUERY = (
    """
SELECT ?item ?label ?desc ?links ?t ?prec ?end ?img ?title WHERE {
  ?item wdt:P31/wdt:P279* wd:%(cls)s .
  ?item wikibase:sitelinks ?links .
  FILTER(?links >= %(min)d)
  """
    + _date_body(["P580", "P585", "P619"]).replace("%", "%%")
    + COMMON
    + "}"
)

INCLUDE_QUERY = (
    """
SELECT ?item ?label ?desc ?links ?t ?prec ?end ?img ?title WHERE {
  VALUES ?title { %(titles)s }
  """
    + COMMON
    + "  ?item wikibase:sitelinks ?links .\n  "
    + _date_body(["P580", "P585", "P619", "P571", "P577"])
    + "\n}"
)

CENTURY = re.compile(
    r"\b\d{1,2}(st|nd|rd|th)[- ]century\b|\bcentury\b|\b(BC|BCE|AD|CE)\b", re.I
)
NUMBER = re.compile(r"(?<![\w.])(\d{2,4})(?:s)?(?![\w.])")


def run_query(query: str, retries: int = 4) -> list[dict]:
    data = urllib.parse.urlencode({"query": query}).encode()
    req = urllib.request.Request(
        ENDPOINT,
        data=data,
        headers={
            "Accept": "application/sparql-results+json",
            "User-Agent": USER_AGENT,
            "Content-Type": "application/x-www-form-urlencoded",
        },
    )
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=90) as resp:
                return json.load(resp)["results"]["bindings"]
        except Exception as exc:  # noqa: BLE001 - network errors of all kinds
            wait = 5 * (attempt + 1)
            print(f"  query failed ({exc}); retrying in {wait}s", file=sys.stderr)
            time.sleep(wait)
    print("  giving up on this category", file=sys.stderr)
    return []


def parse_year(value: str) -> int | None:
    """Wikidata RDF uses astronomical years: 0 = 1 BC, -479 = 480 BC."""
    m = re.match(r"^([+-]?\d+)-", value)
    return int(m.group(1)) if m else None


def _gives_away(text: str, year: int, strict: bool = False) -> bool:
    """True if text contains the year (or something close to it).

    strict also rejects decades and any number within 60 years of the event.
    """
    if CENTURY.search(text):
        return True
    near = 60 if strict else 10
    if strict and re.search(r"\b\d{2,4}s\b", text):
        return True
    for m in NUMBER.finditer(text):
        n = int(m.group(1))
        if abs(n - year) <= near or (year <= 0 and abs(n - (1 - year)) <= near):
            return True
    return False


def clean_label(label: str, year: int) -> str | None:
    """Strip the year from a title such as '1906 San Francisco earthquake'.

    Returns None if the title still gives the date away afterwards.
    Other numbers (e.g. 'Flight 1549') are kept.
    """
    y = str(year if year > 0 else 1 - year)
    yr = rf"{y}(?:\s*[–-]\s*\d{{2,4}})?"
    text = re.sub(rf"^{yr}\s+", "", label)
    text = re.sub(
        rf"\s*(?:\(|,\s*|\bof\s+|\bin\s+)?\b{yr}\)?$", "", text
    ).strip(" ,")
    if len(text) < 4 or _gives_away(text, year):
        return None
    return text[0].upper() + text[1:]


def clean_desc(desc: str | None, year: int) -> str | None:
    if not desc or _gives_away(desc, year):
        return None
    return desc[0].upper() + desc[1:]


def commons_thumb(url: str | None, width: int = 480) -> str | None:
    if not url:
        return None
    name = urllib.parse.unquote(url.rsplit("/", 1)[-1])
    return (
        "https://commons.wikimedia.org/wiki/Special:FilePath/"
        + urllib.parse.quote(name)
        + f"?width={width}"
    )


def fetch_views(titles: list[str], refresh: bool) -> dict[str, int]:
    """Average daily English Wikipedia pageviews over the last 60 days.

    Uses the Action API, which answers for 50 titles per request.
    Redirected titles are followed back to the requested name.
    """
    cache = {} if refresh or not VIEWS_CACHE.exists() else json.loads(VIEWS_CACHE.read_text())
    for _round in range(4):
        todo = sorted({t for t in titles if t not in cache})
        if not todo:
            break
        _fetch_view_batches(todo, cache)
    VIEWS_CACHE.parent.mkdir(parents=True, exist_ok=True)
    VIEWS_CACHE.write_text(json.dumps(cache))
    return cache


def _fetch_view_batches(todo: list[str], cache: dict[str, int]) -> None:
    for i in range(0, len(todo), 50):
        batch = todo[i : i + 50]
        params = {
            "action": "query", "format": "json", "formatversion": "2",
            "prop": "pageviews", "pvipdays": "60", "redirects": "1",
            "titles": "|".join(batch),
        }
        url = WIKI_API + "?" + urllib.parse.urlencode(params)
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        data = None
        for attempt in range(5):
            try:
                with urllib.request.urlopen(req, timeout=60) as resp:
                    data = json.load(resp)
                break
            except Exception as exc:  # noqa: BLE001
                print(f"  pageviews batch failed ({exc}); retrying", file=sys.stderr)
                time.sleep(2 ** attempt)
        if data is None:
            continue
        q = data.get("query", {})
        back = {}
        for m in q.get("normalized", []) + q.get("redirects", []):
            back[m["to"]] = back.get(m["from"], m["from"])
        for page in q.get("pages", []):
            if "pageviews" not in page and not page.get("missing"):
                continue  # not returned in this batch (API limit); retry next run
            days = [v for v in (page.get("pageviews") or {}).values() if v is not None]
            avg = sum(days) // len(days) if days else 0
            name = page["title"]
            while name in back and name not in batch:
                name = back[name]
            cache[name] = avg
        print(f"  pageviews {min(i + 50, len(todo))}/{len(todo)}", file=sys.stderr)
        time.sleep(1)


MONTH = (
    r"(?:January|February|March|April|May|June|July|August|September|"
    r"October|November|December|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\.?"
)
ERA = r"(?:\s*(?:BC|BCE|AD|CE)\b)?"
WEEKDAY = r"(?:(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday),?\s+)?"
# A year: not part of a bigger number such as "8,000", not a day before a month.
YEAR = rf"(?:AD\s+)?(?<![\d,.])\d{{1,4}}(?!\d|,\d|\s+{MONTH})" + ERA
DAY_MONTH = rf"{WEEKDAY}(?:\d{{1,2}}(?:st|nd|rd|th)?\s+{MONTH}|{MONTH}\s+\d{{1,2}}(?:st|nd|rd|th)?)"
DATE = rf"(?:(?:early|mid|late)[- ]?)?(?:{DAY_MONTH},?\s*|{MONTH}\s+)?{YEAR}"
SPAN_START = rf"(?:{DATE}|{DAY_MONTH}|{MONTH}|{YEAR})"
DATE_RANGE = rf"{SPAN_START}(?:\s*(?:–|-|to|and|until|through)\s*{SPAN_START})*"
PREP = r"(?:on|in|from|between|during|by|since|until|of|around|circa|c\.|commenced|began|beginning|starting|ending)"
DATE_PHRASES = [
    re.compile(r"\s*\([^()]*\)"),  # parentheticals: dates, pronunciations
    re.compile(r"\b(?:in\s+)?the\s+(?:early\s+|late\s+)?(?:morning|evening|night|afternoon)\s+of\s+", re.I),
    # clock times: "At about 11:30 a.m. local time,"
    re.compile(r"\b(?:at\s+)?(?:about\s+|around\s+|approximately\s+)?\d{1,2}[:.]\d{2}\s*(?:a\.m\.|p\.m\.|am\b|pm\b)?(?:\s*\([^)]*\))?(?:\s+[A-Z]{2,4}\b)?(?:\s+local\s+time)?,?"),
    # alternative names: ", also known as the Kargil conflict," (possibly a list)
    re.compile(r",\s*\b(?:also|or simply|sometimes|commonly|officially|formally)\s+(?:known|called|referred to|named)\b[^.;]*?,\s*(?=(?:was|were|is|are|began|took|occurred)\b)", re.I),
    re.compile(r",?\s*\b(?:also|or simply|or|sometimes|commonly|officially|formally)\s+(?:known|called|referred to|named)\s+(?:as\s+)?[^,.;]*(?:,|(?=\s+(?:was|were|is|are)\b))", re.I),
    re.compile(rf",?\s*\b{PREP}\s+(?:the\s+)?(?:years?\s+)?{DATE_RANGE}(?=[\s,.;:]|$),?", re.I),
    re.compile(rf",?\s*\b(?:in|during|of|from)\s+(?:the\s+)?(?:early|mid|late|first|second)?[- ]?(?:\d{{1,2}}(?:st|nd|rd|th)|\d{{2,4}}s)(?:\s+century)?{ERA}\b,?", re.I),
    # any remaining full date or bare year-like number next to a month
    re.compile(rf"\s*\b(?:{DAY_MONTH},?\s*{YEAR}|{MONTH}\s+{YEAR})\b,?", re.I),
    re.compile(rf"^{WEEKDAY}(?:{DAY_MONTH}),?\s*", re.I),
]
LEAD_SUBJECT = re.compile(r"^.{0,120}?\b(?:was|were|is|are)\s+(?=(?:a|an|the|one)\b)", re.I)
MAX_DESC = 150
DANGLING = {
    "that", "which", "who", "took", "place", "occurring", "occurred", "commenced",
    "began", "beginning", "to", "from", "and", "on", "in", "lasting", "between",
    "of", "the", "until", "during", "was", "were", "is", "it", "by", "at",
    "lasted", "struck", "early", "late", "mid", "around", "since",
}


def fetch_details(titles: list[str], refresh: bool) -> dict[str, dict]:
    """English Wikipedia intro sentence, short description and lead image."""
    cache = {} if refresh or not DETAILS_CACHE.exists() else json.loads(DETAILS_CACHE.read_text())
    todo = sorted({t for t in titles if t not in cache})
    for i in range(0, len(todo), 20):  # the extracts API allows 20 intros a call
        batch = todo[i : i + 20]
        params = {
            "action": "query", "format": "json", "formatversion": "2",
            "prop": "extracts|description|pageimages",
            "exintro": "1", "explaintext": "1", "exsentences": "2", "exlimit": "20",
            "piprop": "thumbnail", "pithumbsize": "320", "pilimit": "20",
            "redirects": "1", "titles": "|".join(batch),
        }
        url = WIKI_API + "?" + urllib.parse.urlencode(params)
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        data = None
        for attempt in range(5):
            try:
                with urllib.request.urlopen(req, timeout=60) as resp:
                    data = json.load(resp)
                break
            except Exception as exc:  # noqa: BLE001
                print(f"  details batch failed ({exc}); retrying", file=sys.stderr)
                time.sleep(2 ** attempt)
        if data is None:
            continue
        q = data.get("query", {})
        back = {}
        for m in q.get("normalized", []) + q.get("redirects", []):
            back[m["to"]] = back.get(m["from"], m["from"])
        for page in q.get("pages", []):
            name = page["title"]
            while name in back and name not in batch:
                name = back[name]
            cache[name] = {
                "extract": page.get("extract") or "",
                "shortdesc": page.get("description") or "",
                "thumb": (page.get("thumbnail") or {}).get("source"),
            }
        print(f"  details {min(i + 20, len(todo))}/{len(todo)}", file=sys.stderr)
        time.sleep(0.5)
    DETAILS_CACHE.parent.mkdir(parents=True, exist_ok=True)
    DETAILS_CACHE.write_text(json.dumps(cache))
    return cache


def _first_sentence(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    # a full stop that ends a sentence, not "U.S." / "a.m." / "St." / "Dr."
    m = re.search(
        r"(?<!\b[A-Z])(?<!\.[A-Za-z])(?<!\bSt)(?<!\bMr)(?<!\bDr)(?<!\bvs)\.\s+(?=[A-Z])", text
    )
    return text[: m.start() + 1] if m else text


def _shorten(text: str, limit: int = MAX_DESC) -> str:
    text = text.rstrip(" .")
    if len(text) <= limit:
        return text
    cut = max(text.rfind(",", 0, limit), text.rfind(";", 0, limit))
    if cut >= limit * 0.55:
        return text[:cut]
    return text[: text.rfind(" ", 0, limit - 1)].rstrip(" ,;") + "…"


def desc_from_extract(extract: str, year: int, title: str = "") -> str | None:
    """Turn a Wikipedia intro into a short description with the date removed."""
    text = _first_sentence(extract)
    # Keep the event's own name intact ("Coup of 18 Brumaire").
    if title and re.search(r"\d", title) and title in text:
        text = text.replace(title, "\x00")
    for pat in DATE_PHRASES:
        text = pat.sub(" ", text)
    text = text.replace("\x00", title)
    # The event's own year anywhere else ("a 1921 insurrection").
    y = str(year) if year > 0 else f"{1 - year} BC"
    text = re.sub(rf"\b(?:in |of |on )?{re.escape(y)}\b", " ", text)
    text = re.sub(r"\s+([,.;:])", r"\1", re.sub(r"\s{2,}", " ", text)).strip(" ,;")
    text = re.sub(r",\s*,", ",", text)
    text = LEAD_SUBJECT.sub("", text, count=1)
    # "a insurrection" -> "an insurrection" (but not "an European")
    text = re.sub(r"\b([Aa]) (?=[aeiouAEIOU])(?!Eu|eu|Uni|uni|Use|use|One|one|Uk)", r"\1n ", text)
    # Drop dangling words left where a date clause was cut off.
    words = text.rstrip(" ,;.").split()
    while words and words[-1].lower().strip(",") in DANGLING:
        words.pop()
    text = " ".join(words).rstrip(" ,;:")
    text = re.sub(r"^(?:On|In|During|From),?\s+", "", text)
    if not text:
        return None
    text = _shorten(text[0].upper() + text[1:])
    if len(text) < 25 or _gives_away(text, year, strict=True):
        return None
    return text


def best_desc(
    candidates: list[str | None], extract: str, year: int, title: str = ""
) -> str | None:
    """Prefer a clean, informative short description; else use the intro."""
    for c in candidates:
        d = clean_desc(c, year)
        if d and len(d) >= 30:
            return _shorten(d)
    return desc_from_extract(extract, year, title) or next(
        (clean_desc(c, year) for c in candidates if clean_desc(c, year)), None
    )


def fetch_raw(min_links: int) -> dict[str, list[dict]]:
    raw = {}
    for cls, cat in CATEGORIES.items():
        print(f"{cat} ({cls})...", file=sys.stderr)
        raw[cls] = run_query(QUERY % {"cls": cls, "min": min_links})
        print(f"  {len(raw[cls])} rows", file=sys.stderr)
        time.sleep(1)
    titles = list(load_overrides().get("include", {}))
    if titles:
        print(f"hand-picked ({len(titles)})...", file=sys.stderr)
        values = " ".join(json.dumps(t) + "@en" for t in titles)
        raw[INCLUDED] = run_query(INCLUDE_QUERY % {"titles": values})
        found = {r["title"]["value"] for r in raw[INCLUDED]}
        for t in titles:
            if t not in found:
                print(f"  not found or undated: {t}", file=sys.stderr)
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(json.dumps(raw))
    return raw


def load_overrides() -> dict:
    return json.loads(OVERRIDES.read_text()) if OVERRIDES.exists() else {}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-sitelinks", type=int, default=35)
    ap.add_argument("--min-views", type=int, default=MIN_DAILY_VIEWS,
                    help="minimum average daily English Wikipedia pageviews")
    ap.add_argument(
        "--cached", action="store_true", help="reuse the last raw query results"
    )
    args = ap.parse_args()

    raw = json.loads(CACHE.read_text()) if args.cached else fetch_raw(args.min_sitelinks)

    items: dict[str, dict] = {}
    for key, rows in raw.items():
        cat = CATEGORIES.get(key, key)
        for r in rows:
            if cat != INCLUDED and int(r["links"]["value"]) < args.min_sitelinks:
                continue
            qid = r["item"]["value"].rsplit("/", 1)[-1]
            it = items.setdefault(
                qid,
                {
                    "id": qid,
                    "label": r["label"]["value"],
                    "desc": r.get("desc", {}).get("value"),
                    "links": int(r["links"]["value"]),
                    "title": r["title"]["value"],
                    "years": set(),
                    "ends": set(),
                    "img": None,
                    "categories": set(),
                    "included": False,
                },
            )
            if cat == INCLUDED:
                it["included"] = True
            it["years"].add(parse_year(r["t"]["value"]))
            if "end" in r and parse_year(r["end"]["value"]) is not None:
                it["ends"].add(parse_year(r["end"]["value"]))
            it["categories"].add("historical event" if cat == INCLUDED else cat)
            if not it["img"] and "img" in r:
                it["img"] = r["img"]["value"]

    overrides = load_overrides()
    exclude = set(overrides.get("exclude", {}))
    relabel = overrides.get("titles", {})
    this_year = datetime.now(timezone.utc).year

    events = []
    dropped: dict[str, int] = defaultdict(int)
    for it in items.values():
        if it["id"] in exclude:
            dropped["excluded by overrides"] += 1
            continue
        years = it["years"] - {None}
        if len(years) != 1:
            dropped["ambiguous date"] += 1
            continue
        year = years.pop()
        end = max(it["ends"]) if it["ends"] else None
        if end is not None and end - year > MAX_SPAN_YEARS:
            dropped["spans too long"] += 1
            continue
        if year >= this_year:
            dropped["too recent"] += 1
            continue
        title = relabel.get(it["id"]) or clean_label(it["label"], year)
        if not title:
            dropped["year in title"] += 1
            continue
        events.append(
            {
                "id": it["id"],
                "title": title,
                "desc": None,  # filled in from Wikipedia below
                "year": year,
                "end": end if end is not None and end > year else None,
                "pop": it["links"],
                "wiki": "https://en.wikipedia.org/wiki/"
                + urllib.parse.quote(it["title"].replace(" ", "_")),
                "img": commons_thumb(it["img"]),
                "cat": sorted(it["categories"])[0],
            }
        )

    views = fetch_views([it["title"] for it in items.values()], refresh=not args.cached)
    kept = []
    for e in events:
        e["views"] = views.get(items[e["id"]]["title"], 0)
        if e["views"] < args.min_views and not items[e["id"]]["included"]:
            dropped["few English pageviews"] += 1
        else:
            kept.append(e)
    events = kept

    # A cleaned title shared by several events (e.g. many "FIFA World Cup"s)
    # can't be told apart. If exactly one of them had that title to begin with
    # ("French Revolution" vs "French Revolution of 1848"), keep that one;
    # otherwise drop them all.
    by_title = defaultdict(list)
    for e in events:
        by_title[e["title"].lower()].append(e)
    kept = []
    for group in by_title.values():
        if len(group) == 1:
            kept.extend(group)
            continue
        original = [e for e in group if items[e["id"]]["label"].lower() == e["title"].lower()]
        if len(original) == 1:
            kept.extend(original)
        dropped["duplicate title"] += len(group) - (len(original) == 1)
    events = kept

    # Every card needs a description and an image. Use Wikidata's where they
    # are good, otherwise the Wikipedia article's short description, intro
    # sentence (with dates removed) and lead image. Drop what's still missing.
    details = fetch_details([items[e["id"]]["title"] for e in events], refresh=not args.cached)
    descs = overrides.get("descriptions", {})
    kept = []
    for e in events:
        it = items[e["id"]]
        d = details.get(it["title"], {})
        e["desc"] = descs.get(e["id"]) or best_desc(
            [it["desc"], d.get("shortdesc")], d.get("extract", ""), e["year"], it["title"]
        )
        e["img"] = d.get("thumb") or e["img"]
        if not e["desc"]:
            dropped["no usable description"] += 1
        elif not e["img"]:
            dropped["no image"] += 1
        else:
            kept.append(e)
    events = kept

    events.sort(key=lambda e: (e["year"], e["id"]))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(
        json.dumps(
            {
                "generated": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
                "source": "Wikidata (CC0), linking to English Wikipedia",
                "events": events,
            },
            ensure_ascii=False,
            separators=(",", ":"),
        )
        + "\n"
    )
    print(f"\nwrote {len(events)} events to {OUT}", file=sys.stderr)
    for k, v in sorted(dropped.items()):
        print(f"  dropped {v}: {k}", file=sys.stderr)


if __name__ == "__main__":
    main()
