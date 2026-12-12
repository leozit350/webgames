// Pure puzzle logic: daily selection and helpers. No DOM access, so it can
// be tested with Node.

export const CARDS_PER_DAY = 8;
export const EPOCH = "2026-12-12"; // puzzle #1
// How strongly to favour popular events (0 = uniform, 1 = by pageviews).
export const WEIGHT_POWER = 0.8;

export function hashString(str) {
  let h = 2166136261 >>> 0;
  for (let i = 0; i < str.length; i++) {
    h ^= str.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return h >>> 0;
}

export function mulberry32(seed) {
  let a = seed >>> 0;
  return function () {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

export function localDateString(d = new Date()) {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

export function puzzleNumber(dateStr) {
  const a = Date.UTC(...EPOCH.split("-").map((n, i) => +n - (i === 1 ? 1 : 0)));
  const b = Date.UTC(...dateStr.split("-").map((n, i) => +n - (i === 1 ? 1 : 0)));
  return Math.round((b - a) / 86400000) + 1;
}

/**
 * Pick the day's events. Constraints, relaxed step by step if the pool
 * can't satisfy them:
 *  - years at least `minGap` apart, so there are no near-ties
 *  - no more than `maxPerCat` of a category (e.g. not 8 battles)
 *  - no more than `maxModern` events from 1900 onwards
 * Popular events (more English Wikipedia pageviews) are picked more often.
 */
export function selectDaily(events, dateStr, n = CARDS_PER_DAY) {
  const rng = mulberry32(hashString("timeliner|" + dateStr));
  const levels = [
    { minGap: 3, maxPerCat: 2, maxModern: 4 },
    { minGap: 2, maxPerCat: 3, maxModern: 5 },
    { minGap: 1, maxPerCat: 8, maxModern: 8 },
  ];
  const weights = events.map((e) => Math.pow(Math.max(e.views || 1, 1), WEIGHT_POWER));
  const total = weights.reduce((a, b) => a + b, 0);

  const pickIndex = () => {
    let r = rng() * total;
    for (let i = 0; i < weights.length; i++) {
      r -= weights[i];
      if (r <= 0) return i;
    }
    return weights.length - 1;
  };

  for (const lvl of levels) {
    const picked = [];
    const used = new Set();
    const perCat = {};
    let modern = 0;
    for (let tries = 0; tries < 4000 && picked.length < n; tries++) {
      const i = pickIndex();
      if (used.has(i)) continue;
      const e = events[i];
      if (picked.some((p) => Math.abs(p.year - e.year) < lvl.minGap)) continue;
      if ((perCat[e.cat] || 0) >= lvl.maxPerCat) continue;
      if (e.year >= 1900 && modern >= lvl.maxModern) continue;
      used.add(i);
      picked.push(e);
      perCat[e.cat] = (perCat[e.cat] || 0) + 1;
      if (e.year >= 1900) modern++;
    }
    if (picked.length === n) return picked;
  }
  throw new Error("event pool too small");
}

/** Is inserting `year` at gap index `i` of the sorted timeline correct? */
export function isCorrectGap(timelineYears, i, year) {
  const before = i > 0 ? timelineYears[i - 1] : -Infinity;
  const after = i < timelineYears.length ? timelineYears[i] : Infinity;
  return before < year && year < after;
}

export function formatYear(y) {
  return y <= 0 ? `${1 - y} BC` : String(y);
}

export function formatSpan(e) {
  if (e.end == null || e.end === e.year) return formatYear(e.year);
  if (e.year > 0) return `${e.year}–${e.end}`;
  return `${formatYear(e.year)}–${formatYear(e.end)}`;
}
