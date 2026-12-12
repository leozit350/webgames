import {
  CARDS_PER_GAME,
  formatYear,
  isCorrectGap,
  localDateString,
  puzzleNumber,
  selectEvents,
} from "./puzzle.js?v=__VERSION__";

const $ = (sel) => document.querySelector(sel);
const today = localDateString();
// "daily": everyone gets the same events each day.
// "unlimited": a fresh random set whenever you like.
const mode = new URLSearchParams(location.search).get("mode") === "unlimited"
  ? "unlimited"
  : "daily";
const STATE_KEY = mode === "daily" ? `timeliner:day:${today}` : "timeliner:unlimited";
const STATS_KEY = mode === "daily" ? "timeliner:stats:daily" : "timeliner:stats:unlimited";
// Every event you have been shown, in either mode. Unlimited games avoid these.
const SEEN_KEY = "timeliner:seen";

const CAT_ICON = {
  battle: "⚔️", siege: "🏰", war: "🎖️", revolution: "✊", coup: "🏛️",
  treaty: "📜", "natural disaster": "🌋", disaster: "⚠️", earthquake: "🌍",
  "aviation accident": "✈️", explosion: "💥", fire: "🔥",
  "terrorist attack": "🕯️", assassination: "🗡️", massacre: "🕯️",
  spaceflight: "🚀", coronation: "👑", pandemic: "🦠", epidemic: "🦠",
  "economic crisis": "📉", "military operation": "🎯", protest: "📣",
  riot: "📣", "historical event": "📅",
};

let pool = [];           // every event
let byId = {};
let state = null;        // { ids, moves: [{id, ok}], started? }
let drag = null;

// ---------- persistence ----------

function loadJSON(key, fallback) {
  try { return JSON.parse(localStorage.getItem(key)) ?? fallback; } catch { return fallback; }
}
function saveState() { localStorage.setItem(STATE_KEY, JSON.stringify(state)); }

// ---------- derived state ----------

const anchor = () => byId[state.ids[0]];
const placedEvents = () => [anchor(), ...state.moves.map((m) => byId[m.id])]
  .sort((a, b) => a.year - b.year);
const currentEvent = () => byId[state.ids[state.moves.length + 1]];
const total = () => state.ids.length - 1; // cards to place (first is free)
const isDone = () => state.moves.length === total();
const score = () => state.moves.filter((m) => m.ok).length;

// ---------- rendering ----------

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") node.className = v;
    else if (k === "style") node.style.cssText = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else if (v !== false && v != null) node.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) if (c != null) node.append(c);
  return node;
}

function wikiUrl(e) {
  return e.wiki.startsWith("http")
    ? e.wiki
    : `https://en.wikipedia.org/wiki/${encodeURIComponent(e.wiki).replace(/%2F/g, "/")}`;
}

function cardNode(e, { reveal, status, current } = {}) {
  const thumb = el("div", { class: "thumb", "aria-hidden": "true" });
  if (e.img) thumb.style.backgroundImage = `url("${e.img}")`;
  else thumb.textContent = CAT_ICON[e.cat] || "📅";

  const title = reveal
    ? el("a", { class: "title", href: wikiUrl(e), target: "_blank", rel: "noopener" }, e.title)
    : el("div", { class: "title" }, e.title);

  const yearText = reveal ? formatYear(e.year) : "?";
  const year = el("div", { class: "year" }, yearText);
  if (reveal && e.end != null && e.end !== e.year) {
    year.replaceChildren(formatYear(e.year), el("small", {}, `to ${formatYear(e.end)}`));
  }

  return el(
    "div",
    { class: ["card", status, current && "current"].filter(Boolean).join(" ") },
    thumb,
    el("div", { class: "body" }, title, e.desc ? el("div", { class: "desc" }, e.desc) : null),
    year,
  );
}

function render(justPlacedId) {
  // progress pips
  $("#progress").replaceChildren(
    ...Array.from({ length: total() }, (_, i) => {
      const m = state.moves[i];
      const cls = m ? (m.ok ? "good" : "bad") : i === state.moves.length && !isDone() ? "now" : "";
      return el("i", { class: cls });
    }),
  );

  // deck
  const deck = $("#deck");
  const hint = $("#hint");
  $("#deck-area").hidden = isDone();
  $("#result").hidden = !isDone();
  if (isDone()) {
    deck.replaceChildren();
    hint.textContent = "";
  } else {
    // The next card is always face up: no flip step.
    const left = total() - state.moves.length;
    const card = cardNode(currentEvent(), { current: true });
    card.addEventListener("pointerdown", startDrag);
    card.setAttribute("aria-label", `${currentEvent().title}. Choose a gap on the timeline.`);
    deck.replaceChildren(card);
    hint.textContent = state.moves.length === 0
      ? `Drag the card into the timeline, or tap a gap. ${left} cards to place.`
      : `${left} card${left === 1 ? "" : "s"} left`;
  }

  // timeline
  const placed = placedEvents();
  const moveFor = Object.fromEntries(state.moves.map((m) => [m.id, m]));
  const tl = $("#timeline");
  tl.classList.toggle("active", !isDone());
  tl.classList.toggle("dense", placed.length >= 8);
  const items = [];
  const gap = (i) => {
    const edge = i === 0 ? "Earlier" : i === placed.length ? "Later" : "Here";
    return el("li", { class: "gap-li" },
      el("button", {
        class: `gap${i === 0 || i === placed.length ? " edge" : ""}`,
        "data-index": i,
        "aria-label": `Place ${edge === "Here" ? `between ${placed[i - 1].title} and ${placed[i].title}` : edge.toLowerCase() + " than everything"}`,
        tabindex: isDone() ? -1 : 0,
        onclick: () => !isDone() && place(i),
      }, el("span", { class: "label" }, edge)));
  };
  placed.forEach((e, i) => {
    items.push(gap(i));
    const m = moveFor[e.id];
    const status = m ? (m.ok ? "good" : "bad") : "anchor";
    const card = cardNode(e, { reveal: true, status });
    if (e.desc) card.title = e.desc;
    if (e.id === justPlacedId) card.classList.add("just-placed");
    items.push(el("li", { class: `item ${status}` }, card));
  });
  items.push(gap(placed.length));
  tl.replaceChildren(...items);

  // result
  if (isDone()) showResult();
}

function emojiGrid() {
  const squares = state.moves.map((m) => (m.ok ? "🟩" : "🟥"));
  const rows = [];
  for (let i = 0; i < squares.length; i += 10) rows.push(squares.slice(i, i + 10).join(""));
  return rows.join("\n");
}

function shareText() {
  const label = mode === "daily" ? `Timeliner #${puzzleNumber(today)}` : "Timeliner Unlimited";
  const url = location.href.split("#")[0];
  return `${label} ${score()}/${total()}\n${emojiGrid()}\n${url}`;
}

function verdict(s, max) {
  const r = s / max;
  if (r === 1) return "Perfect timeline!";
  if (r >= 0.9) return "So close to perfect!";
  if (r >= 0.75) return "Great work!";
  if (r >= 0.6) return "Solid.";
  if (r >= 0.4) return "Not bad.";
  if (r >= 0.2) return "A start!";
  return "Rough day for history.";
}

function showResult() {
  const s = score();
  $("#result-title").textContent = `${s}/${total()}: ${verdict(s, total())}`;
  $("#result-grid").textContent = emojiGrid();
  $("#result").hidden = false;
  $("#new-game-btn").hidden = mode !== "unlimited";
  $("#next-in").hidden = mode !== "daily";
  if (mode === "daily") updateCountdown();
}

function updateCountdown() {
  const now = new Date();
  const mid = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1);
  const mins = Math.max(0, Math.round((mid - now) / 60000));
  $("#next-in").textContent = `Next puzzle in ${Math.floor(mins / 60)}h ${mins % 60}m`;
}

function toast(msg) {
  const t = $("#toast");
  t.textContent = msg;
  t.classList.add("show");
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => t.classList.remove("show"), 2200);
}

// ---------- actions ----------

function place(gapIndex) {
  const e = currentEvent();
  const years = placedEvents().map((p) => p.year);
  const ok = isCorrectGap(years, gapIndex, e.year);
  state.moves.push({ id: e.id, ok });
  markSeen([e.id]);
  saveState();
  if (!ok) toast(`Not quite: ${e.title} was ${formatYear(e.year)}`);
  render(e.id);
  if (isDone()) {
    recordStats();
    $("#result").scrollIntoView({ block: "center", behavior: "smooth" });
  } else {
    document.querySelector(".card.just-placed")
      ?.scrollIntoView({ block: "nearest", inline: "nearest", behavior: "smooth" });
  }
}

// Stats: { games: [{ key, score, total }] }. For daily games the key is the
// date, so replaying a day can't count twice.
function loadStats() {
  return loadJSON(STATS_KEY, { games: [] });
}

function recordStats() {
  const stats = loadStats();
  const key = mode === "daily" ? today : String(state.started);
  if (!stats.games.some((g) => g.key === key)) {
    stats.games.push({ key, score: score(), total: total() });
    localStorage.setItem(STATS_KEY, JSON.stringify(stats));
  }
}

function loadSeen() {
  return new Set(loadJSON(SEEN_KEY, []));
}

function markSeen(ids) {
  const seen = loadSeen();
  const before = seen.size;
  ids.forEach((id) => seen.add(id));
  if (seen.size !== before) localStorage.setItem(SEEN_KEY, JSON.stringify([...seen]));
}

function newUnlimitedGame() {
  const seed = `${Date.now()}-${Math.random()}`;
  let seen = loadSeen();
  const unseen = pool.filter((e) => !seen.has(e.id)).length;
  if (unseen < CARDS_PER_GAME * 2) {
    // Seen (nearly) everything: start the cycle again.
    localStorage.removeItem(SEEN_KEY);
    seen = new Set();
    toast(`You've seen all ${pool.length} events! Starting a new cycle.`);
  }
  state = {
    ids: selectEvents(pool, seed, CARDS_PER_GAME, seen).map((e) => e.id),
    moves: [],
    started: Date.now(),
  };
  markSeen([state.ids[0]]);
  saveState();
  render();
  window.scrollTo({ top: 0, behavior: "smooth" });
}

// ---------- drag and drop ----------

function startDrag(ev) {
  if (ev.button !== undefined && ev.button !== 0) return;
  const card = ev.currentTarget;
  const rect = card.getBoundingClientRect();
  drag = {
    card,
    ghost: null,
    dx: ev.clientX - rect.left,
    dy: ev.clientY - rect.top,
    startX: ev.clientX,
    startY: ev.clientY,
    x: ev.clientX,
    y: ev.clientY,
    width: rect.width,
    over: null,
    raf: 0,
  };
  card.setPointerCapture(ev.pointerId);
  card.addEventListener("pointermove", moveDrag);
  card.addEventListener("pointerup", endDrag);
  card.addEventListener("pointercancel", cancelDrag);
}

function moveDrag(ev) {
  if (!drag) return;
  drag.x = ev.clientX;
  drag.y = ev.clientY;
  if (!drag.ghost) {
    if (Math.hypot(drag.x - drag.startX, drag.y - drag.startY) < 6) return;
    drag.ghost = drag.card.cloneNode(true);
    drag.ghost.classList.add("drag-ghost");
    drag.ghost.style.width = `${drag.width}px`;
    document.body.append(drag.ghost);
    drag.card.classList.add("lifted");
    drag.raf = requestAnimationFrame(dragFrame);
  }
  positionGhost();
  updateOver();
}

function positionGhost() {
  drag.ghost.style.left = `${drag.x - drag.dx}px`;
  drag.ghost.style.top = `${drag.y - drag.dy}px`;
}

// Desktop lays the timeline out left to right; phones top to bottom.
const horizontal = matchMedia("(min-width: 900px)");

function updateOver() {
  const gaps = [...document.querySelectorAll(".gap")];
  const tlRect = $("#timeline").getBoundingClientRect();
  const inRange = horizontal.matches
    ? drag.y > tlRect.top - 120 && drag.y < tlRect.bottom + 80
    : drag.y > tlRect.top - 60;
  let best = null;
  if (inRange) {
    let bestDist = Infinity;
    for (const g of gaps) {
      const r = g.getBoundingClientRect();
      const d = horizontal.matches
        ? Math.abs(drag.x - (r.left + r.width / 2))
        : Math.abs(drag.y - (r.top + r.height / 2));
      if (d < bestDist) { bestDist = d; best = g; }
    }
  }
  if (best !== drag.over) {
    drag.over?.classList.remove("over");
    best?.classList.add("over");
    drag.over = best;
  }
}

// Auto-scroll when dragging near the edges: the page vertically on phones,
// the timeline sideways on desktop when it is wider than the screen.
function dragFrame() {
  if (!drag || !drag.ghost) return;
  const edge = 70;
  if (horizontal.matches) {
    const tl = $("#timeline");
    const r = tl.getBoundingClientRect();
    let dx = 0;
    if (drag.x < r.left + edge) dx = -Math.ceil((r.left + edge - drag.x) / 5);
    else if (drag.x > r.right - edge) dx = Math.ceil((drag.x - (r.right - edge)) / 5);
    if (dx) {
      tl.scrollLeft += dx;
      updateOver();
    }
  } else {
    const h = window.innerHeight;
    const top = $("#deck-area").getBoundingClientRect().bottom;
    let dy = 0;
    if (drag.y < top + edge) dy = -Math.ceil((top + edge - drag.y) / 6);
    else if (drag.y > h - edge) dy = Math.ceil((drag.y - (h - edge)) / 6);
    if (dy) {
      window.scrollBy(0, dy);
      updateOver();
    }
  }
  drag.raf = requestAnimationFrame(dragFrame);
}

function cleanupDrag() {
  if (!drag) return;
  cancelAnimationFrame(drag.raf);
  drag.ghost?.remove();
  drag.over?.classList.remove("over");
  drag.card.classList.remove("lifted");
  drag.card.removeEventListener("pointermove", moveDrag);
  drag.card.removeEventListener("pointerup", endDrag);
  drag.card.removeEventListener("pointercancel", cancelDrag);
  drag = null;
}

function endDrag() {
  if (!drag) return;
  const target = drag.ghost ? drag.over : null;
  const wasTap = !drag.ghost;
  cleanupDrag();
  if (target) place(Number(target.dataset.index));
  else if (wasTap) toast("Drag the card, or tap a gap in the timeline");
}

function cancelDrag() { cleanupDrag(); }

// ---------- dialogs ----------

function openStats() {
  const games = loadStats().games;
  const pct = (g) => g.score / g.total;
  $("#stats-title").textContent = mode === "daily" ? "Daily statistics" : "Unlimited statistics";
  $("#st-played").textContent = games.length;
  $("#st-avg").textContent = games.length
    ? `${Math.round((games.reduce((a, g) => a + pct(g), 0) / games.length) * 100)}%`
    : "–";

  if (mode === "daily") {
    // streaks of consecutive days played
    const days = games.map((g) => Date.parse(g.key + "T00:00:00Z")).sort((a, b) => a - b);
    let best = 0, run = 0, prev = null;
    for (const t of days) {
      run = prev !== null && t - prev === 86400000 ? run + 1 : 1;
      best = Math.max(best, run);
      prev = t;
    }
    const todayT = Date.parse(today + "T00:00:00Z");
    $("#st-third").textContent = prev !== null && todayT - prev <= 86400000 ? run : 0;
    $("#st-fourth").textContent = best;
    $("#st-third-label").textContent = "Streak";
    $("#st-fourth-label").textContent = "Best streak";
  } else {
    $("#st-third").textContent = games.filter((g) => g.score === g.total).length;
    $("#st-fourth").textContent = games.length
      ? Math.max(...games.map((g) => g.score))
      : "–";
    $("#st-seen").textContent =
      `You've seen ${loadSeen().size} of ${pool.length} events. New games skip the ones you've seen.`;
    $("#st-third-label").textContent = "Perfect";
    $("#st-fourth-label").textContent = "Best score";
  }

  const buckets = [
    ["100%", (r) => r === 1],
    ["90–99%", (r) => r >= 0.9 && r < 1],
    ["75–89%", (r) => r >= 0.75 && r < 0.9],
    ["50–74%", (r) => r >= 0.5 && r < 0.75],
    ["Under 50%", (r) => r < 0.5],
  ];
  const counts = buckets.map(([, test]) => games.filter((g) => test(pct(g))).length);
  const top = Math.max(1, ...counts);
  const last = games.at(-1);
  $("#st-dist").replaceChildren(
    ...buckets.map(([label, test], i) => el("div", {},
      el("span", { class: "bucket" }, label),
      el("span", {
        class: `bar${last && isDone() && test(pct(last)) ? " today" : ""}`,
        style: `width:${Math.max(8, (counts[i] / top) * 100)}%`,
      }, String(counts[i])))),
  );
  $("#stats").showModal();
}

async function share() {
  const text = shareText();
  try {
    if (navigator.share && matchMedia("(pointer: coarse)").matches) {
      await navigator.share({ text });
      return;
    }
    await navigator.clipboard.writeText(text);
    toast("Result copied to clipboard");
  } catch {
    toast("Couldn't share. Try copying manually.");
  }
}

// ---------- boot ----------

async function init() {
  document.body.dataset.mode = mode;
  $(`#tab-${mode}`).setAttribute("aria-current", "page");
  $("#puzzle-no").textContent = mode === "daily" ? `#${puzzleNumber(today)}` : "";
  $("#help-btn").addEventListener("click", () => $("#help").showModal());
  $("#stats-btn").addEventListener("click", openStats);
  $("#share-btn").addEventListener("click", share);
  $("#new-game-btn").addEventListener("click", newUnlimitedGame);
  for (const d of document.querySelectorAll("dialog")) {
    d.addEventListener("click", (ev) => { if (ev.target === d) d.close(); });
  }

  const res = await fetch("data/events.json?v=__VERSION__");
  pool = (await res.json()).events;
  byId = Object.fromEntries(pool.map((e) => [e.id, e]));

  state = loadJSON(STATE_KEY, null);
  // Reuse the saved game if it is still valid for the current pool and size.
  const valid = state?.ids?.length === CARDS_PER_GAME && state.ids.every((id) => byId[id]);
  if (!valid) {
    if (mode === "daily") {
      state = { ids: selectEvents(pool, today).map((e) => e.id), moves: [] };
      saveState();
      markSeen([state.ids[0]]);
    } else {
      newUnlimitedGame();
    }
  }

  render();
  const deckArea = $("#deck-area");
  addEventListener("scroll", () => {
    deckArea.classList.toggle("stuck", deckArea.getBoundingClientRect().top <= 0 && scrollY > 0);
  }, { passive: true });
  if (!localStorage.getItem("timeliner:seen-help")) {
    localStorage.setItem("timeliner:seen-help", "1");
    $("#help").showModal();
  }
  if (mode === "daily") {
    setInterval(() => {
      if (localDateString() !== today) location.reload();
      else if (isDone()) updateCountdown();
    }, 60000);
  }
}

init().catch((err) => {
  console.error(err);
  $("#hint").textContent = "Couldn't load the events. Please refresh.";
});
