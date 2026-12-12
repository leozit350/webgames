# Web Games

Small browser games, deployed with GitHub Pages. Everything is static HTML, CSS and JavaScript, with no build step.

> AI coding tools were used extensively in building this project.

## Games

### Timeliner

A history puzzle with 13 well-known events per game. The first one starts on the timeline. The rest appear one at a time; drag each into its place. Wrong guesses move to the right spot and are marked red. Score out of 12, with a shareable emoji grid. The timeline runs left to right on desktop and top to bottom on phones.

Two modes:

- **Daily**: everyone gets the same 13 events on a given date (local time). The pick uses a seeded random generator and favours more popular events.
- **Unlimited** (`timeliner/?mode=unlimited`): a fresh random set whenever you like, with its own stats. The browser remembers every event you've been shown (in either mode), and Unlimited deals only unseen events until the whole pool has been used. Better-known events tend to come first.
- Progress and stats for each mode are kept in `localStorage`.
- Wars and other long events are ordered by the year they began.

## Layout

```
index.html                     landing page listing the games
timeliner/                     the game (served as-is)
  index.html, style.css
  game.js                      UI, drag and drop, stats
  puzzle.js                    event selection and rules (no DOM, testable with Node)
  data/events.json             the event pool (generated)
tools/timeliner/
  build_events.py              builds data/events.json from Wikidata
  overrides.json               hand-picked includes, excludes and title fixes
.github/workflows/pages.yml    deploys to GitHub Pages on push to main
```

## The event data

`tools/timeliner/build_events.py` builds the event pool (Python 3 standard library only):

1. It takes **every** Wikidata item with a date precise to the year and an English Wikipedia article, using the [QLever](https://qlever.dev/wikidata) Wikidata endpoint. The official endpoint times out on a query this large. The date is the start time, or else the point in time or launch date.
2. Items that have dates but aren't events are excluded by type. `EXCLUDE_ROOTS` covers whole type trees: calendar years and days, eras, sports seasons and recurring editions, Olympic entries, TV series, films and other creative works, species, people, organisations, products, places, list pages and award ceremonies. `DIRECT_EXCLUDE` catches a further set of exact types (buildings, car and phone model series, foods, genres, concepts) unless the item is also a core event type such as a battle or election. A safety check stops the build if an exclusion would remove a core event type. Events that last more than 30 years are dropped.
3. Popularity uses two signals:
   - **Wikipedia language editions** covering the event (at least 12 by default).
   - **Average daily English Wikipedia pageviews**, at least 50 by default (`--min-views`). This keeps events that English-speaking players are likely to know. With `--views-dump YYYY-MM` the counts come from Wikimedia's public monthly pageview dump (streamed only as far as the English Wikipedia section; nothing is stored), which avoids API rate limits on big pools. Without it the Wikipedia API is used.
4. Years are stripped from titles ("1906 San Francisco earthquake" becomes "San Francisco earthquake"). Events whose title or description would still give the date away lose that text or are dropped.
5. Every card gets a description and an image. Wikidata's description is used if it is informative and date-free. Otherwise the builder takes the first sentence of the Wikipedia article's intro and strips dates, times and alternative names. The image is the article's lead image, or else the Wikidata image. Events that still lack either are dropped.
6. `overrides.json` adds famous events that Wikidata doesn't class as events (Magna Carta, Apollo 11, ...), removes bad ones, renames confusing ones and can replace any description (`"descriptions": {"Q123": "..."}`).

Rebuild:

```sh
python3 tools/timeliner/build_events.py --views-dump 2026-11   # full run (pageviews and intros are cached)
python3 tools/timeliner/build_events.py --cached         # reuse the last query results
python3 tools/timeliner/build_events.py --min-views 800  # stricter popularity
```

The current pool has about 4,200 events, so Unlimited deals roughly 320 games before anything repeats.

Changing the pool changes which events future days get. A day that is already in progress keeps its saved cards.

Event data comes from Wikidata (CC0). Card images are loaded from Wikimedia Commons, and each card links to its Wikipedia article.

## Run locally

```sh
python3 -m http.server 8000
# open http://localhost:8000/timeliner/
```

## Deploy

The deploy workflow replaces `__VERSION__` in the Timeliner files with the commit hash. File URLs then change on every deploy, so browsers don't keep running old cached code.

In the repository settings, under Pages, set **Source** to **GitHub Actions**. Every push to `main` then deploys the site to `https://<owner>.github.io/webgames/`.
