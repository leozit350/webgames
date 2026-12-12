import {
  CARDS_PER_DAY,
  formatYear,
  isCorrectGap,
  localDateString,
  puzzleNumber,
  selectDaily,
} from "./puzzle.js";

const $ = (sel) => document.querySelector(sel);
const today = localDateString();
const STATE_KEY = `timeliner:day:${today}`;
const STATS_KEY = "timeliner:stats";

const CAT_ICON = {
  battle: "⚔️", siege: "🏰", war: "🎖️", revolution: "✊", coup: "🏛️",
  treaty: "📜", "natural disaster": "🌋", disaster: "⚠️", earthquake: "🌍",
  "aviation accident": "✈️", explosion: "💥", fire: "🔥",
  "terrorist attack": "🕯️", assassination: "🗡️", massacre: "🕯️",
  spaceflight: "🚀", coronation: "👑", pandemic: "🦠", epidemic: "🦠",
  "economic crisis": "📉", "military operation": "🎯", protest: "📣",
  riot: "📣", "historical event": "📅",
};

let events = [];         // today's 8 events, in deal order
let byId = {};
let state = null;        // { ids, flipped, moves: [{id, ok}] }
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
const isDone = () => state.moves.length === CARDS_PER_DAY - 1;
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

function cardNode(e, { reveal, status, current } = {}) {
  const thumb = el("div", { class: "thumb", "aria-hidden": "true" });
  if (e.img) thumb.style.backgroundImage = `url("${e.img}")`;
  else thumb.textContent = CAT_ICON[e.cat] || "📅";

  const title = reveal
    ? el("a", { class: "title", href: e.wiki, target: "_blank", rel: "noopener" }, e.title)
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
    ...Array.from({ length: CARDS_PER_DAY - 1 }, (_, i) => {
      const m = state.moves[i];
      const cls = m ? (m.ok ? "good" : "bad") : i === state.moves.length && !isDone() ? "now" : "";
      return el("i", { class: cls });
    }),
  );

  // deck
  const deck = $("#deck");
  const hint = $("#hint");
  if (isDone()) {
    deck.replaceChildren();
    hint.textContent = "";
    $("#deck-area").hidden = true;
  } else if (!state.flipped) {
    const left = CARDS_PER_DAY - 1 - state.moves.length;
    deck.replaceChildren(
      el("button", { class: "flip-btn", onclick: flip }, `Flip next card (${left} left)`),
    );
    hint.textContent = state.moves.length === 0
      ? "The first event is already on the timeline."
      : "";
  } else {
    const card = cardNode(currentEvent(), { current: true });
    card.addEventListener("pointerdown", startDrag);
    card.setAttribute("aria-label", `${currentEvent().title}. Choose a gap on the timeline.`);
    deck.replaceChildren(card);
    hint.textContent = "Drag the card into the timeline, or tap a gap.";
  }

  // timeline
  const placed = placedEvents();
  const moveFor = Object.fromEntries(state.moves.map((m) => [m.id, m]));
  const tl = $("#timeline");
  tl.classList.toggle("active", state.flipped && !isDone());
  const items = [];
  const gap = (i) => {
    const edge = i === 0 ? "Earlier" : i === placed.length ? "Later" : "Here";
    return el("li", { class: "gap-li" },
      el("button", {
        class: `gap${i === 0 || i === placed.length ? " edge" : ""}`,
        "data-index": i,
        "aria-label": `Place ${edge === "Here" ? `between ${placed[i - 1].title} and ${placed[i].title}` : edge.toLowerCase() + " than everything"}`,
        tabindex: state.flipped && !isDone() ? 0 : -1,
        onclick: () => state.flipped && !isDone() && place(i),
      }, el("span", { class: "label" }, edge)));
  };
  placed.forEach((e, i) => {
    items.push(gap(i));
    const m = moveFor[e.id];
    const status = m ? (m.ok ? "good" : "bad") : "anchor";
    const card = cardNode(e, { reveal: true, status });
    if (e.id === justPlacedId) card.classList.add("just-placed");
    items.push(el("li", { class: `item ${status}` }, card));
  });
  items.push(gap(placed.length));
  tl.replaceChildren(...items);

  // result
  if (isDone()) showResult();
}

function shareText() {
  const grid = state.moves.map((m) => (m.ok ? "🟩" : "🟥")).join("");
  return `Timeliner #${puzzleNumber(today)} ${score()}/${CARDS_PER_DAY - 1}\n${grid}\n${location.href.split("#")[0].split("?")[0]}`;
}

function showResult() {
  const s = score();
  const max = CARDS_PER_DAY - 1;
  const words = ["Rough day for history.", "A start!", "Not bad.", "Getting there.", "Solid.", "Great work!", "So close to perfect!", "Perfect timeline!"];
  $("#result-title").textContent = `${s}/${max}: ${words[s]}`;
  $("#result-grid").textContent = state.moves.map((m) => (m.ok ? "🟩" : "🟥")).join("");
  $("#result").hidden = false;
  updateCountdown();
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

function flip() {
  state.flipped = true;
  saveState();
  render();
}

function place(gapIndex) {
  const e = currentEvent();
  const years = placedEvents().map((p) => p.year);
  const ok = isCorrectGap(years, gapIndex, e.year);
  state.moves.push({ id: e.id, ok });
  state.flipped = false;
  saveState();
  if (!ok) toast(`Not quite: ${e.title} was ${formatYear(e.year)}`);
  render(e.id);
  document.querySelector(".card.just-placed")?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  if (isDone()) recordStats();
}

function recordStats() {
  const stats = loadJSON(STATS_KEY, { history: {} });
  stats.history[today] = score();
  localStorage.setItem(STATS_KEY, JSON.stringify(stats));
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

function updateOver() {
  const gaps = [...document.querySelectorAll(".gap")];
  const tlRect = $("#timeline").getBoundingClientRect();
  let best = null;
  if (drag.y > tlRect.top - 60) {
    let bestDist = Infinity;
    for (const g of gaps) {
      const r = g.getBoundingClientRect();
      const d = Math.abs(drag.y - (r.top + r.height / 2));
      if (d < bestDist) { bestDist = d; best = g; }
    }
  }
  if (best !== drag.over) {
    drag.over?.classList.remove("over");
    best?.classList.add("over");
    drag.over = best;
  }
}

// Auto-scroll when dragging near the top or bottom of the screen.
function dragFrame() {
  if (!drag || !drag.ghost) return;
  const edge = 70;
  const h = window.innerHeight;
  let dy = 0;
  if (drag.y < edge + 50) dy = -Math.ceil((edge + 50 - drag.y) / 6);
  else if (drag.y > h - edge) dy = Math.ceil((drag.y - (h - edge)) / 6);
  if (dy) {
    window.scrollBy(0, dy);
    updateOver();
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
  const stats = loadJSON(STATS_KEY, { history: {} });
  const days = Object.keys(stats.history).sort();
  const scores = days.map((d) => stats.history[d]);
  $("#st-played").textContent = days.length;
  $("#st-avg").textContent = scores.length
    ? (scores.reduce((a, b) => a + b, 0) / scores.length).toFixed(1)
    : "0";

  // streaks of consecutive days played
  let best = 0, run = 0, prev = null;
  for (const d of days) {
    const t = Date.parse(d + "T00:00:00Z");
    run = prev !== null && t - prev === 86400000 ? run + 1 : 1;
    best = Math.max(best, run);
    prev = t;
  }
  const lastT = prev;
  const todayT = Date.parse(today + "T00:00:00Z");
  const current = lastT !== null && todayT - lastT <= 86400000 ? run : 0;
  $("#st-streak").textContent = current;
  $("#st-best").textContent = best;

  const max = CARDS_PER_DAY - 1;
  const counts = Array(max + 1).fill(0);
  scores.forEach((s) => counts[s]++);
  const top = Math.max(1, ...counts);
  $("#st-dist").replaceChildren(
    ...counts.map((c, s) => el("div", {}, el("span", {}, String(s)),
      el("span", {
        class: `bar${stats.history[today] === s ? " today" : ""}`,
        style: `width:${Math.max(8, (c / top) * 100)}%`,
      }, String(c)))).reverse(),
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
  $("#puzzle-no").textContent = `#${puzzleNumber(today)}`;
  $("#help-btn").addEventListener("click", () => $("#help").showModal());
  $("#stats-btn").addEventListener("click", openStats);
  $("#share-btn").addEventListener("click", share);
  for (const d of document.querySelectorAll("dialog")) {
    d.addEventListener("click", (ev) => { if (ev.target === d) d.close(); });
  }

  const res = await fetch("data/events.json");
  const pool = (await res.json()).events;
  const poolById = Object.fromEntries(pool.map((e) => [e.id, e]));

  state = loadJSON(STATE_KEY, null);
  // Reuse the saved deal if the event pool still has every card in it.
  if (!state || !state.ids?.every((id) => poolById[id])) {
    state = { ids: selectDaily(pool, today).map((e) => e.id), flipped: false, moves: [] };
    saveState();
  }
  events = state.ids.map((id) => poolById[id]);
  byId = Object.fromEntries(events.map((e) => [e.id, e]));

  render();
  if (!localStorage.getItem("timeliner:seen-help")) {
    localStorage.setItem("timeliner:seen-help", "1");
    $("#help").showModal();
  }
  setInterval(() => {
    if (localDateString() !== today) location.reload();
    else if (isDone()) updateCountdown();
  }, 60000);
}

init().catch((err) => {
  console.error(err);
  $("#hint").textContent = "Couldn't load today's events. Please refresh.";
});
