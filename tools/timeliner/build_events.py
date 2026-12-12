#!/usr/bin/env python3
"""Build the Timeliner event pool from Wikidata.

Takes every Wikidata item that has a year-precise date (start time, point in
time or launch date) and an English Wikipedia article, minus classes that
aren't events (calendar years, sports seasons, TV series, species, ...; see
EXCLUDE_ROOTS). Popularity is approximated by the number of Wikipedia language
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

# QLever's Wikidata mirror answers whole-Wikidata scans that time out on
# query.wikidata.org.
ENDPOINT = "https://qlever.dev/api/wikidata"
USER_AGENT = "timeliner-event-builder/1.0 (static web game data build)"
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = ROOT / "timeliner" / "data" / "events.json"
OVERRIDES = HERE / "overrides.json"
CACHE = HERE / ".cache" / "raw.json"
VIEWS_CACHE = HERE / ".cache" / "views.json"
DETAILS_CACHE = HERE / ".cache" / "details.json"
WIKI_API = "https://en.wikipedia.org/w/api.php"

# Minimum average daily English Wikipedia pageviews. Low enough for a pool of
# thousands (Unlimited should rarely repeat); the game's popularity weighting
# still deals famous events more often.
MIN_DAILY_VIEWS = 50

# Events lasting longer than this many years are too fuzzy to place.
MAX_SPAN_YEARS = 30


# Everything on Wikidata with a year-precise date is a candidate, except items
# that are instances of these classes (or any of their subclasses): things
# that have dates but aren't events a player could place on a timeline.
EXCLUDE_ROOTS = {
    "Q577": "year", "Q3186692": "calendar year", "Q29964144": "year BC",
    "Q47150325": "calendar day of a given year", "Q47018478": "calendar month of a given year",
    "Q39911": "decade", "Q578": "century", "Q18340514": "events in a specific year",
    "Q11514315": "historical period", "Q24706": "Japanese era name", "Q568683": "age",
    "Q465299": "archaeological culture", "Q754897": "epoch", "Q392928": "period",
    "Q968159": "art movement",
    "Q27020041": "sports season", "Q114609228": "recurring sporting event edition",
    "Q27968055": "recurring event edition", "Q15275719": "recurring event",
    "Q18608583": "recurring sporting event",
    "Q26213387": "Olympic delegation", "Q18536594": "Olympic sporting event",
    "Q26132862": "Olympic sports discipline event", "Q167170": "multi-sport event",
    "Q51031626": "sport competition at a multi-sport event", "Q3890208": "Olympic medal table",
    "Q47345468": "tennis tournament edition", "Q46190676": "tennis event",
    "Q2122052": "qualification event", "Q53945096": "group during sports competition",
    "Q28089258": "knockout stage", "Q1478437": "association football competition",
    "Q17317604": "professional wrestling event", "Q11924610": "Formula One Grand Prix",
    "Q20153194": "rally championship season", "Q101246533": "rally edition",
    "Q622521": "NBA draft", "Q1123245": "stage",
    "Q33881": "Tour de France", "Q33861": "Giro d'Italia", "Q33937": "Vuelta a España",
    "Q33992": "Paris–Roubaix", "Q506424": "UCI Road World Championships", "Q32096": "Super Bowl",
    "Q799469": "Badminton World Championships", "Q50393009": "Paralympic sports discipline event",
    "Q65770283": "association football final", "Q109623729": "association football club match",
    "Q17315159": "international association football match",
    "Q26540": "artificial satellite", "Q26529": "space probe", "Q148578": "space telescope",
    "Q18819669": "flyby probe", "Q2705481": "Soyuz-TM",
    "Q3918": "university", "Q34442": "road", "Q46622": "controlled-access highway",
    "Q130262462": "same-sex marriage in a geographic region", "Q111161": "synod",
    # Organisation types (not "organization" itself: Wikidata files terrorist
    # attacks under it).
    "Q4830453": "business", "Q891723": "public company", "Q6881511": "enterprise",
    "Q484652": "international organization", "Q215380": "musical group", "Q46970": "airline",
    "Q1788992": "criminal organization", "Q17127659": "terrorist organization",
    "Q163740": "nonprofit organization", "Q7278": "political party", "Q640506": "cabinet",
    "Q1137109": "video game publisher", "Q210167": "video game developer",
    "Q94579592": "defunct association football club", "Q25178247": "professional wrestling stable",
    "Q20642011": "guerrilla organization", "Q25424534": "military junta",
    "Q1127126": "military alliance", "Q772547": "armed forces", "Q3233801": "hate group",
    "Q1637913": "non-standard cosmology", "Q4167410": "Wikimedia disambiguation page",
    "Q15221623": "bilateral relation",
    "Q56061": "administrative territorial entity", "Q3024240": "historical country",
    "Q1620908": "historical region", "Q3502482": "cultural region",
    "Q40080": "beach", "Q39614": "cemetery", "Q1248784": "airport", "Q2583015": "Nazi ghetto",
    "Q10929058": "product model", "Q61697632": "video game console generation",
    "Q113813711": "coin type", "Q431289": "brand", "Q40218": "spacecraft",
    "Q21605492": "NASA program", "Q13226541": "human spaceflight program", "Q60054001": "space program",
    "Q170584": "project", "Q95074": "fictional character",
    "Q20127274": "certain aspects of a person's life", "Q15284636": "presidential term",
    "Q3558349": "presidency", "Q294414": "public office", "Q4164871": "position",
    "Q12909644": "political ideology", "Q3144351": "scientific hypothesis", "Q17737": "theory",
    "Q1039303": "food preparation technique", "Q33384": "dialect", "Q42470": "motto",
    "Q1406161": "artistic theme", "Q355567": "noble title", "Q113561882": "Internet aesthetic",
    "Q17444909": "astronomical object type", "Q113145171": "type of chemical entity",
    "Q2325038": "state church", "Q1616075": "television station", "Q223371": "stock market index",
    "Q25631158": "highway system", "Q158218": "truss bridge", "Q3362987": "four funnel liner",
    "Q16334295": "group of humans", "Q17544377": "history of a country or state",
    "Q63313685": "history of a geographic region", "Q74817647": "aspect in a geographic region",
    "Q17537576": "creative work", "Q5398426": "television series", "Q15416": "television program",
    "Q3464665": "television series season", "Q506240": "television film",
    "Q21198342": "manga series", "Q41298": "magazine", "Q1573906": "concert tour",
    "Q4504495": "award ceremony", "Q618779": "award", "Q107655869": "group of awards",
    "Q27787439": "film festival edition", "Q62391930": "beauty pageant edition",
    "Q2558684": "world day", "Q3887": "solar eclipse",
    "Q16521": "taxon", "Q5": "human", "Q8142": "currency", "Q3231690": "car model",
    "Q13406463": "Wikimedia list article", "Q4167836": "Wikimedia category",
    "Q80096233": "Wikimedia information list", "Q98645843": "Wikimedia music-related list",
    "Q137424753": "list of participants in sport tournament", "Q76853179": "group of elections",
}

PREFIXES = """
PREFIX wd: <http://www.wikidata.org/entity/>
PREFIX wdt: <http://www.wikidata.org/prop/direct/>
PREFIX p: <http://www.wikidata.org/prop/>
PREFIX wikibase: <http://wikiba.se/ontology#>
PREFIX schema: <http://schema.org/>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
"""

# Candidate items: enough Wikipedia editions, an English article, and a date.
CANDIDATES = """
  ?item wikibase:sitelinks ?links . FILTER(?links >= %(min)d)
  ?article schema:about ?item ; schema:isPartOf <https://en.wikipedia.org/> ; schema:name ?title .
"""

# Dates with their precision. Preference: start time, point in time, launch.
DATE_PROPS = ["P580", "P585", "P619"]
# Hand-picked items may also be dated by inception or publication.
INCLUDE_DATE_PROPS = DATE_PROPS + ["P571", "P577"]

DATES_QUERY = PREFIXES + """
SELECT ?item ?links ?title ?prop ?t ?prec WHERE {
  %(candidates)s
  VALUES ?prop { %(props)s }
  ?item ?prop ?st .
  ?st ?psv ?v . ?v wikibase:timeValue ?t ; wikibase:timePrecision ?prec .
}
"""

META_QUERY = PREFIXES + """
SELECT DISTINCT ?item ?label ?desc ?img ?end WHERE {
  %(candidates)s
  { ?item wdt:P580 ?x } UNION { ?item wdt:P585 ?x } UNION { ?item wdt:P619 ?x }
  OPTIONAL { ?item rdfs:label ?label . FILTER(LANG(?label) = "en") }
  OPTIONAL { ?item schema:description ?desc . FILTER(LANG(?desc) = "en") }
  OPTIONAL { ?item wdt:P18 ?img }
  OPTIONAL { ?item wdt:P582 ?end }
}
"""

CLASSES_QUERY = PREFIXES + """
SELECT DISTINCT ?item ?c ?cl WHERE {
  %(candidates)s
  { ?item wdt:P580 ?x } UNION { ?item wdt:P585 ?x } UNION { ?item wdt:P619 ?x }
  ?item wdt:P31 ?c .
  OPTIONAL { ?c rdfs:label ?cl . FILTER(LANG(?cl) = "en") }
}
"""

# Core event types that must never be excluded. The build stops if one is a
# subclass of an EXCLUDE_ROOTS entry (e.g. "aspect of history" once removed
# every battle, war and treaty).
MUST_KEEP = {
    "Q178561": "battle", "Q198": "war", "Q131569": "treaty", "Q8065": "natural disaster",
    "Q7944": "earthquake", "Q744913": "aviation accident", "Q3882219": "assassination",
    "Q10931": "revolution", "Q5916": "spaceflight", "Q273120": "protest",
    "Q2223653": "terrorist attack", "Q3199915": "massacre", "Q45382": "coup d'état",
    "Q188055": "siege", "Q124734": "rebellion", "Q41397": "genocide", "Q852190": "shipwreck",
}

# Direct classes (no subclass closure) of things that are not events: buildings,
# places, foods, vehicle families, genres, concepts. An item carrying one is
# dropped unless another of its classes is an EVENT_ROOTS type, because a few
# real events also carry e.g. "aerial warfare" or "building".
DIRECT_EXCLUDE = {
    "Q59773381": "car model series",
    "Q71266741": "smartphone model series",
    "Q20888711": "camera product line",
    "Q15056993": "aircraft family",
    "Q15057020": "engine family",
    "Q109542585": "rocket family",
    "Q22999537": "vehicle family",
    "Q811701": "model series",
    "Q4056355": "automotive engine",
    "Q6405028": "automotive part",
    "Q60673395": "vehicle component",
    "Q3959904": "multiple unit",
    "Q20650761": "tender locomotive",
    "Q12162186": "tram system",
    "Q15079663": "rapid transit line",
    "Q41176": "building",
    "Q11303": "skyscraper",
    "Q34627": "synagogue",
    "Q751876": "château",
    "Q56242215": "Catholic cathedral",
    "Q4857090": "banqueting house",
    "Q474": "aqueduct",
    "Q89753": "dungeon",
    "Q870455": "bagno",
    "Q23442": "island",
    "Q34763": "peninsula",
    "Q25391": "dune",
    "Q159954": "caldera",
    "Q3240715": "crater",
    "Q2912558": "hypersaline lake",
    "Q3957": "town",
    "Q82794": "region",
    "Q272888": "red-light district",
    "Q1076486": "sports venue",
    "Q2338524": "motorsport racing track",
    "Q749622": "Antarctic research station",
    "Q1664720": "institute",
    "Q1241025": "research group",
    "Q4959031": "appellate court",
    "Q190752": "supreme court",
    "Q746549": "dish",
    "Q40050": "drink",
    "Q2095": "food",
    "Q1628963": "appetizer",
    "Q183440": "caramel",
    "Q227790": "Type of sugar",
    "Q12045585": "cattle breed",
    "Q190": "God",
    "Q4190839": "Doro",
    "Q719524": "Our Lady of Fátima",
    "Q1509831": "title of Mary, mother of Jesus",
    "Q183770": "Christian creed",
    "Q3062294": "Latin phrase",
    "Q335806": "abugida",
    "Q1288568": "modern language",
    "Q1371427": "ethnophaulism",
    "Q11862829": "academic discipline",
    "Q1792379": "art genre",
    "Q20087698": "comic genre",
    "Q3100808": "photography genre",
    "Q24017852": "pottery style",
    "Q107357104": "type of dance",
    "Q1437680": "design language",
    "Q3333480": "interface metaphor",
    "Q151885": "concept",
    "Q1799072": "method",
    "Q1398821": "rule of thumb",
    "Q841154": "plot device",
    "Q8269924": "taxonomy",
    "Q80071": "symbol",
    "Q167270": "trademark",
    "Q1426546": "loyalty program",
    "Q17155032": "software category",
    "Q134995802": "type of website",
    "Q716676": "class of computers",
    "Q13407144": "computer system",
    "Q121182": "information system",
    "Q584529": "humanoid robot",
    "Q11019": "machine",
    "Q751997": "astronomical instrument",
    "Q17004698": "astronomical interferometer",
    "Q4360": "pulsar",
    "Q827989": "iron meteorite",
    "Q22675015": "type of quantum particle",
    "Q1522115": "energy source",
    "Q379333": "penetrating oil",
    "Q47179108": "photographic printing process",
    "Q5088917": "cheat cartridge",
    "Q123330346": "book distribution format",
    "Q126286955": "philatelic term",
    "Q4029724": "1 United States dollar",
    "Q138337663": "alphanumeric identifier",
    "Q35456": "WHO essential medicines",
    "Q92483361": "subscription television channel",
    "Q841645": "Internet television",
    "Q80793969": "ranked list",
    "Q18697071": "fictional submarine",
    "Q18421675": "alleged alien being",
    "Q21070568": "human whose existence is disputed",
    "Q7188": "government",
    "Q320501": "Landtag",
    "Q43229": "organization",
    "Q2716508": "political international",
    "Q2298435": "futures exchange",
    "Q1416617": "financial system",
    "Q107658553": "company division",
    "Q1189842": "crown",
    "Q170984": "crown",
    "Q1570005": "clay tablet",
    "Q66018222": "cuneiform clay tablet",
    "Q2424752": "product",
    "Q63981612": "product category",
    "Q1744559": "classification in sports",
    "Q2312410": "sports discipline",
    "Q355813": "military order",
    "Q12578182": "cognitive perspective",
    "Q12359532": "argument against the existence of God",
    "Q18812508": "space station module",
    "Q5508783": "Functional Cargo Block",
    "Q12832168": "artificial satellite of the Earth",
    "Q12413618": "international border",
    "Q1292279": "political border",
    "Q903658": "demarcation line",
    "Q3537504": "Conditional cash transfer",
    "Q186081": "time interval",
    "Q12132": "calendar system",
    "Q182034": "hegemony",
    "Q207645": "military tactics",
    "Q2920921": "management",
    "Q28872924": "designation for an administrative territorial entity of a single country",
    "Q6056014": "Internet phenomenon",
}

# Core event types; an item with a class under one of these is never dropped
# by DIRECT_EXCLUDE.
EVENT_ROOTS = dict(MUST_KEEP, **{
    "Q40231": "election", "Q645883": "military operation", "Q3839081": "disaster",
    "Q83267": "crime", "Q171558": "accident", "Q1656682": "event",
})

EXCLUDED_QUERY = PREFIXES + """
SELECT DISTINCT ?c WHERE { VALUES ?root { %(roots)s } ?c wdt:P279* ?root . }
"""

INCLUDE_QUERY = PREFIXES + """
SELECT ?item ?links ?title ?prop ?t ?prec ?label ?desc ?img ?end WHERE {
  VALUES ?title { %(titles)s }
  ?article schema:about ?item ; schema:isPartOf <https://en.wikipedia.org/> ; schema:name ?title .
  ?item wikibase:sitelinks ?links .
  VALUES ?prop { %(props)s }
  ?item ?prop ?st .
  ?st ?psv ?v . ?v wikibase:timeValue ?t ; wikibase:timePrecision ?prec .
  OPTIONAL { ?item rdfs:label ?label . FILTER(LANG(?label) = "en") }
  OPTIONAL { ?item schema:description ?desc . FILTER(LANG(?desc) = "en") }
  OPTIONAL { ?item wdt:P18 ?img }
  OPTIONAL { ?item wdt:P582 ?end }
}
"""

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
            with urllib.request.urlopen(req, timeout=600) as resp:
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


def wiki_get(params: dict) -> dict | None:
    """GET the Wikipedia API politely: honour Retry-After, back off on 429."""
    url = WIKI_API + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    for attempt in range(8):
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as exc:
            wait = int(exc.headers.get("Retry-After") or 0) or min(60, 5 * 2 ** attempt)
            print(f"  HTTP {exc.code}; waiting {wait}s", file=sys.stderr)
            time.sleep(wait)
        except Exception as exc:  # noqa: BLE001 - transient network errors
            print(f"  {exc}; retrying", file=sys.stderr)
            time.sleep(5 * (attempt + 1))
    return None


DUMP_URL = (
    "https://dumps.wikimedia.org/other/pageview_complete/monthly/"
    "{y}/{y}-{m:02d}/pageviews-{y}{m:02d}-user.bz2"
)


def views_from_dump(titles: list[str], year: int, month: int) -> dict[str, int]:
    """Average daily English Wikipedia views for a month, from the public
    pageview dump. Streams the file (about 4 GB) without saving it, and stops
    after the English Wikipedia block, so it avoids API rate limits."""
    import bz2
    import calendar

    wanted = {t.replace(" ", "_"): t for t in titles}
    totals: dict[str, int] = defaultdict(int)
    url = DUMP_URL.format(y=year, m=month)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    decomp = bz2.BZ2Decompressor()
    buf = b""
    seen_en = False
    after_en = 0
    read = 0
    with urllib.request.urlopen(req, timeout=120) as resp:
        while True:
            chunk = resp.read(1 << 20)
            if not chunk:
                break
            read += len(chunk)
            data = b""
            while chunk:
                data += decomp.decompress(chunk)
                if decomp.eof:  # multi-stream bz2: start the next stream
                    chunk = decomp.unused_data
                    decomp = bz2.BZ2Decompressor()
                else:
                    chunk = b""
            lines = (buf + data).split(b"\n")
            buf = lines.pop()
            done = False
            for line in lines:
                if not line.startswith(b"en.wikipedia "):
                    # The dump is sorted by wiki: stop well after the English block.
                    if seen_en:
                        after_en += 1
                        if after_en > 2_000_000:
                            done = True
                            break
                    continue
                seen_en, after_en = True, 0
                parts = line.split(b" ")
                title = parts[1].decode("utf-8", "replace")
                if title in wanted and len(parts) >= 5 and parts[4].isdigit():
                    totals[wanted[title]] += int(parts[4])
            if read % (200 << 20) < (1 << 20):
                print(f"  dump: {read >> 20} MB read, {len(totals)} titles found", file=sys.stderr)
            if done:
                break
    days = calendar.monthrange(year, month)[1]
    return {t: totals.get(t, 0) // days for t in titles}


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
        data = wiki_get(params)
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
        if (i // 50) % 10 == 0:  # checkpoint so an interrupted run can resume
            VIEWS_CACHE.parent.mkdir(parents=True, exist_ok=True)
            VIEWS_CACHE.write_text(json.dumps(cache))
        time.sleep(2)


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
        data = wiki_get(params)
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
        if (i // 20) % 10 == 0:  # checkpoint so an interrupted run can resume
            DETAILS_CACHE.parent.mkdir(parents=True, exist_ok=True)
            DETAILS_CACHE.write_text(json.dumps(cache))
        time.sleep(1.5)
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
    # Square brackets (IPA, "[O.S. 1 March]", footnotes "[a]") and nested
    # parentheses, innermost first.
    text = re.sub(r"\s*\[[^\[\]]*\]", " ", text)
    while re.search(r"\([^()]*\)", text):
        text = re.sub(r"\s*\([^()]*\)", " ", text)
    # Foreign-name glosses left after the brackets go: "(Dutch: ...)" already
    # removed; a bare "in Dutch and ... in German" lead is rare enough to leave.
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


def _finish(d: str | None, year: int) -> str | None:
    """Last checks on any description: tidy brackets, reject junk or leaks."""
    if not d:
        return None
    d = re.sub(r"\s*\(\s*\)", "", d)
    if d.count("(") > d.count(")"):  # cut off mid-parenthesis by the shortener
        d = d[: d.rindex("(")].rstrip(" ,;:")
    if "_" in d or "||" in d or _gives_away(d, year) or len(d) < 12:
        return None
    return d


def best_desc(
    candidates: list[str | None], extract: str, year: int, title: str = ""
) -> str | None:
    """Prefer a clean, informative short description; else use the intro."""
    for c in candidates:
        d = clean_desc(c, year)
        d = _finish(_shorten(d), year) if d and len(d) >= 30 else None
        if d and len(d) >= 30:
            return d
    d = _finish(desc_from_extract(extract, year, title), year)
    if d:
        return d
    return next((d for c in candidates if (d := _finish(clean_desc(c, year), year))), None)


def fetch_raw(min_links: int) -> dict:
    cand = CANDIDATES % {"min": min_links}
    props = " ".join(f"p:{p}" for p in DATE_PROPS)
    raw = {}
    for name, query in [
        ("dates", DATES_QUERY % {"candidates": cand, "props": props}),
        ("meta", META_QUERY % {"candidates": cand}),
        ("classes", CLASSES_QUERY % {"candidates": cand}),
        ("excluded", EXCLUDED_QUERY % {"roots": " ".join(f"wd:{q}" for q in EXCLUDE_ROOTS)}),
        ("event_classes", EXCLUDED_QUERY % {"roots": " ".join(f"wd:{q}" for q in EVENT_ROOTS)}),
    ]:
        print(f"{name}...", file=sys.stderr)
        raw[name] = run_query(query)
        print(f"  {len(raw[name])} rows", file=sys.stderr)
    titles = list(load_overrides().get("include", {}))
    if titles:
        print(f"hand-picked ({len(titles)})...", file=sys.stderr)
        values = " ".join(json.dumps(t) + "@en" for t in titles)
        include_props = " ".join(f"p:{p}" for p in INCLUDE_DATE_PROPS)
        raw["include"] = run_query(INCLUDE_QUERY % {"titles": values, "props": include_props})
        found = {r["title"]["value"] for r in raw["include"]}
        for t in titles:
            if t not in found:
                print(f"  not found or undated: {t}", file=sys.stderr)
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(json.dumps(raw))
    return raw


def check_exclusions(raw: dict) -> None:
    excluded = {_qid(r["c"]) for r in raw["excluded"]}
    bad = {q: name for q, name in MUST_KEEP.items() if q in excluded}
    if bad:
        sys.exit(f"EXCLUDE_ROOTS removes core event types: {bad}")


def _qid(binding: dict) -> str:
    return binding["value"].rsplit("/", 1)[-1]


def collect_items(raw: dict, min_links: int) -> dict[str, dict]:
    """Merge the raw query rows into one record per Wikidata item."""
    excluded = {_qid(r["c"]) for r in raw["excluded"]}
    items: dict[str, dict] = {}

    def item_for(r: dict, included: bool) -> dict:
        qid = _qid(r["item"])
        return items.setdefault(qid, {
            "id": qid, "title": r["title"]["value"], "links": int(r["links"]["value"]),
            "label": None, "desc": None, "img": None, "ends": set(),
            "dates": {}, "classes": {}, "included": included,
        })

    def add_date(it: dict, r: dict) -> None:
        prop = _qid(r["prop"])
        year = parse_year(r["t"]["value"])
        if year is not None:
            it["dates"].setdefault(prop, set()).add((year, int(r["prec"]["value"])))

    def add_meta(it: dict, r: dict) -> None:
        if "label" in r and not it["label"]:
            it["label"] = r["label"]["value"]
        if "desc" in r and not it["desc"]:
            it["desc"] = r["desc"]["value"]
        if "img" in r and not it["img"]:
            it["img"] = r["img"]["value"]
        if "end" in r and parse_year(r["end"]["value"]) is not None:
            it["ends"].add(parse_year(r["end"]["value"]))

    for r in raw["dates"]:
        if int(r["links"]["value"]) >= min_links:
            add_date(item_for(r, False), r)
    for r in raw["meta"]:
        if _qid(r["item"]) in items:
            add_meta(items[_qid(r["item"])], r)
    for r in raw["classes"]:
        it = items.get(_qid(r["item"]))
        if it is not None:
            it["classes"][_qid(r["c"])] = r.get("cl", {}).get("value")
    for r in raw.get("include", []):
        it = item_for(r, True)
        it["included"] = True
        add_date(it, r)
        add_meta(it, r)

    # Drop non-events (unless hand-picked).
    event_classes = {_qid(r["c"]) for r in raw.get("event_classes", [])}

    def non_event(it: dict) -> bool:
        if any(c in excluded for c in it["classes"]):
            return True
        return (any(c in DIRECT_EXCLUDE for c in it["classes"])
                and not any(c in event_classes for c in it["classes"]))

    for qid in [q for q, it in items.items() if not it["included"] and non_event(it)]:
        del items[qid]
    return items


def pick_year(it: dict) -> int | None:
    """The event's year: first date property in order of preference, which
    must be precise to the year and must agree if given more than once."""
    for prop in INCLUDE_DATE_PROPS:
        values = it["dates"].get(prop)
        if values:
            years = {y for y, prec in values if prec >= 9}
            return years.pop() if len(years) == 1 else None
    return None


def category(it: dict) -> str:
    labels = sorted(l for l in it["classes"].values() if l)
    return labels[0] if labels else "historical event"


def load_overrides() -> dict:
    return json.loads(OVERRIDES.read_text()) if OVERRIDES.exists() else {}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-sitelinks", type=int, default=12)
    ap.add_argument("--min-views", type=int, default=MIN_DAILY_VIEWS,
                    help="minimum average daily English Wikipedia pageviews")
    ap.add_argument(
        "--views-dump", metavar="YYYY-MM",
        help="read pageviews from that month's public dump instead of the API "
        "(use this for big pools; the API rate-limits)",
    )
    ap.add_argument(
        "--cached", action="store_true", help="reuse the last raw query results"
    )
    args = ap.parse_args()

    raw = json.loads(CACHE.read_text()) if args.cached else fetch_raw(args.min_sitelinks)
    check_exclusions(raw)
    items = collect_items(raw, args.min_sitelinks)
    print(f"{len(items)} candidate items after excluding non-events", file=sys.stderr)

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
        year = pick_year(it)
        if year is None:
            dropped["no single year-precise date"] += 1
            continue
        end = max(it["ends"]) if it["ends"] else None
        if end is not None and end - year > MAX_SPAN_YEARS:
            dropped["spans too long"] += 1
            continue
        if year >= this_year:
            dropped["too recent"] += 1
            continue
        title = relabel.get(it["id"]) or clean_label(it["label"] or it["title"], year)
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
                # English Wikipedia article name; the game adds the URL prefix.
                "wiki": it["title"].replace(" ", "_"),
                "img": commons_thumb(it["img"]),
                "cat": category(it),
            }
        )

    titles = [items[e["id"]]["title"] for e in events]
    if args.views_dump:
        y, m = (int(x) for x in args.views_dump.split("-"))
        views = views_from_dump(titles, y, m)
        VIEWS_CACHE.parent.mkdir(parents=True, exist_ok=True)
        VIEWS_CACHE.write_text(json.dumps(views))
    else:
        views = fetch_views(titles, refresh=False)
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
        original = [
            e for e in group
            if (items[e["id"]]["label"] or items[e["id"]]["title"]).lower() == e["title"].lower()
        ]
        if len(original) == 1:
            kept.extend(original)
        dropped["duplicate title"] += len(group) - (len(original) == 1)
    events = kept

    # Every card needs a description and an image. Use Wikidata's where they
    # are good, otherwise the Wikipedia article's short description, intro
    # sentence (with dates removed) and lead image. Drop what's still missing.
    details = fetch_details([items[e["id"]]["title"] for e in events], refresh=False)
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
    # Keep the file small: drop empty fields.
    events = [{k: v for k, v in e.items() if v is not None} for e in events]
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
