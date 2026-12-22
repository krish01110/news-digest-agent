// News Digest frontend: talks only to the gateway (/api/*, proxied by nginx).

const $ = (sel) => document.querySelector(sel);

// health key -> [name in the status list, node on the service map]
const SERVICES = [
  ["gateway", "gateway", "gateway"],
  ["agent-service", "agent", "agent"],
  ["news-service", "news", "news"],
  ["summarizer-service", "summarizer", "summarizer"],
  ["sentiment-service", "sentiment", "sentiment"],
  ["rag-service", "rag", "rag"],
  ["gemini", "Gemini", "model"],
  ["openai", "OpenAI", "model"],
  ["ollama", "Ollama", "model"],
  ["redis", "cache", "redis"],
];
const MODEL_NAMES = { gemini: "Gemini", openai: "OpenAI", ollama: "Ollama", anthropic: "Claude" };
const TOOLS = {
  fetch_news: { name: "Read the headlines", node: "news", doing: "Reading live feeds" },
  retrieve_context: { name: "Retrieve passages", node: "rag", doing: "Reading and searching the articles" },
  summarize_headlines: { name: "Write five points", node: "summarizer", doing: "Writing from the passages" },
  tag_sentiment: { name: "Mark the mood", node: "sentiment", doing: "Judging each point" },
};
const LABELS = ["positive", "neutral", "negative"];

// Everything shown comes from live news, so it is always escaped before display.
function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]
  ));
}

function safeUrl(url) {
  return /^https?:\/\//i.test(url || "") ? url : "#";
}

function label(value) {
  return LABELS.includes(value) ? value : "neutral";
}

function capitalise(text) {
  const value = String(text ?? "");
  return value.charAt(0).toUpperCase() + value.slice(1);
}

// The phrase that decided the mood travels inside <m></m>, so a translation keeps its place.
function markPhrase(item) {
  const at = item.phrase ? item.bullet.toLowerCase().indexOf(item.phrase.toLowerCase()) : -1;
  if (at < 0) return item.bullet;
  const end = at + item.phrase.length;
  return `${item.bullet.slice(0, at)}<m>${item.bullet.slice(at, end)}</m>${item.bullet.slice(end)}`;
}

const markedWords = (text) => /<m>(.*?)<\/m>/s.exec(text)?.[1] || "";

function highlight(marked, cls) {
  return esc(marked).replace("&lt;m&gt;", `<span class="phrase ${cls}">`).replace("&lt;/m&gt;", "</span>");
}

function formatLatency(ms, cached) {
  if (cached) return t("from cache in {n} ms", { n: ms ?? 0 });
  if (ms == null) return "";
  return ms >= 1000 ? `${(ms / 1000).toFixed(1)} s` : `${ms} ms`;
}

const seconds = (ms) => `${(ms / 1000).toFixed(1)} s`;
const sleep = (ms) => new Promise((resolve) => { setTimeout(resolve, ms); });
const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");

// Change the page and let the browser glide what stays (title, map, points) to its new place.
async function morph(change) {
  if (!document.startViewTransition || reducedMotion.matches || document.hidden) {
    change();
    return;
  }
  const transition = document.startViewTransition(change);
  transition.ready.catch(() => {}); // skipped when another change follows quickly
  transition.finished.catch(() => {});
  // The change waits for the next frame; if the browser is not drawing, make it without the glide.
  const stalled = setTimeout(() => transition.skipTransition(), 400);
  await transition.updateCallbackDone;
  clearTimeout(stalled);
}

function externalLink(url, text, cls = "") {
  return `<a class="${cls}" href="${esc(safeUrl(url))}" target="_blank" rel="noopener noreferrer">${esc(text)}</a>`;
}

/* ---------- Service status ---------- */

async function refreshHealth() {
  let statuses = {};
  let provider = null;
  try {
    const res = await fetch("/api/health");
    const data = await res.json();
    statuses = { gateway: data.gateway, ...data.services };
    provider = data.llm_provider;
  } catch {
    statuses = { gateway: "down" };
  }
  const known = SERVICES.filter(([key]) => key in statuses);
  const down = known.filter(([key]) => statuses[key] !== "up").length;
  const summary = statuses.gateway !== "up" ? t("Gateway unreachable")
    : down ? t("{down} of {n} services down", { down, n: known.length })
      : t("All {n} services up", { n: known.length });
  $("#status-dot").className = `dot ${down ? "down" : "up"}`;
  $("#system-dot").className = $("#status-dot").className;
  $("#status-text").textContent = summary;
  $("#status-button").setAttribute("aria-label", summary);
  if (mapShowsSystem) $("#map-note").textContent = summary;
  $("#status-list").innerHTML = known.map(([key, name]) => `
    <li><span class="dot ${statuses[key] === "up" ? "up" : "down"}"></span><span>${esc(name)}</span><span>${esc(t(statuses[key] || "unknown"))}</span></li>`).join("");

  if (provider) nodeEl("model").querySelector(".node-name").textContent = MODEL_NAMES[provider] || provider;
  document.querySelectorAll(".node .dot").forEach((dot) => { dot.className = "dot"; });
  known.forEach(([key, , node]) => {
    nodeEl(node).querySelector(".dot").classList.add(statuses[key] === "up" ? "up" : "down");
  });
}

function toggleStatus(open) {
  $("#status-list").hidden = !open;
  $("#status-button").setAttribute("aria-expanded", String(open));
}

/* ---------- Views ---------- */

let currentView = "start";
let mapShowsSystem = true; // the plain system, rather than one run

function show(view) {
  currentView = view;
  ["start", "working", "notice", "result"].forEach((id) => { $(`#${id}`).hidden = id !== view; });
  $("#top-form").hidden = view === "start";
  placeMap();
}

// There is one map. It sits in the page during a run, and in the Live system pop-up otherwise.
function placeMap() {
  const slot = $(`[data-slot="${$("#system").open ? "system" : currentView}"]`) || $('[data-slot="system"]');
  if ($("#map").parentElement !== slot) slot.append($("#map"));
  drawWires();
}

function openSystem() {
  $("#system").showModal();
  // During a run the pop-up follows it; on a digest it shows how that digest was made.
  if (!busy && currentView === "result") {
    renderRunMap(lastResult);
  } else if (!busy) {
    mapShowsSystem = true;
    resetMap();
    $("#map").classList.remove("live");
    $("#trace").hidden = true;
    setMapHead(t("Live system"), $("#status-text").textContent);
    introduceMap();
  }
  placeMap();
}

/* ---------- Digest ---------- */

let busy = false;
let currentTopic = null;
let digestNumbers = new Map(); // article link -> the number shown beside the points
let highestNumber = 0;
let lastResult = null;

function setBusy(value) {
  busy = value;
  $("#language-button").disabled = value; // a run keeps the language it started in
  document.querySelectorAll("#top-form button, #hero-form button").forEach((b) => { b.disabled = value; });
}

let lastNotice = [];

function showNotice(title, text, action) {
  lastNotice = [title, text, action];
  $("#notice").innerHTML = `<h2>${esc(t(title))}</h2><p>${esc(t(text))}</p>${action === "retry"
    ? `<button type="button" class="button" id="retry">${t("Try again")}</button>`
    : `<a href="/">${t("Choose another topic")}</a>`}`;
  show("notice");
}

// The first chunk of an article starts with its headline, often twice; the margin already shows it.
function passageBody(passage) {
  const title = String(passage.title || "");
  let text = String(passage.text || "");
  while (title && text.startsWith(title)) text = text.slice(title.length).replace(/^[.\s]+/, "");
  return text || passage.text;
}

// One source beside a point: where it came from, with the retrieved passage on demand.
function sourceBlock(source, passage, id) {
  const meta = passage ? [
    passage.content_type === "full_text" ? t("Full article") : t("Feed snippet"),
    passage.score != null ? t("similarity {n}", { n: Number(passage.score).toFixed(2) }) : "",
  ].filter(Boolean).join(" · ") : "";
  return `<aside class="source" aria-label="${esc(t("Source {n}", { n: source.n }))}">
    <div class="source-head"><span class="cite">${esc(source.n)}</span><b>${esc(source.source || t("Unknown source"))}</b></div>
    ${externalLink(source.link, news(source.title) || t("Open the article"), "source-title")}
    ${meta ? `<span class="source-meta">${esc(meta)}${passage.score != null ? `<span class="meter"><i style="width:${Math.max(0, Math.min(1, passage.score)) * 100}%"></i></span>` : ""}</span>` : ""}
    ${passage ? `<button type="button" class="text-button" data-passage="${esc(id)}" aria-expanded="false" aria-controls="${esc(id)}">${t("Show passage")}</button>
    <p class="passage" id="${esc(id)}" lang="en" hidden>${esc(passageBody(passage))}</p>` : ""}
  </aside>`;
}

// One digest point. While the run is live the mood is not known yet (`item.sentiment` is missing).
function pointHTML(item, i, byNumber, { prefix, enter }) {
  const mood = item.sentiment ? label(item.sentiment) : null;
  const sources = (item.citations || []).map((c) =>
    sourceBlock(c, byNumber.get(c.n), `${prefix}-${i}-${c.n}`)).join("");
  return `<article class="point ${enter ? "enter" : ""}" id="${prefix}${i + 1}" data-mood="${mood || ""}"
      style="view-transition-name:point-${i + 1}; --delay:${i * 110}ms">
    <div class="claim"><span class="num">${i + 1}</span><div>
      <p>${mood ? highlight(news(markPhrase(item)), mood) : esc(item.bullet)}</p>
      <span class="mood-name"><span class="dot ${mood || ""}"></span>${t(mood ? capitalise(mood) : "Mood to come")}</span>
    </div></div>
    ${sources || `<aside class="source"><span class="source-meta">${t(byNumber.size ? "No source cited" : "No source retrieved")}</span></aside>`}
  </article>`;
}

function renderTrace(steps) {
  const timed = steps.length > 0 && steps.every((s) => s.ms != null && s.started_ms != null);
  $("#trace").hidden = !timed;
  if (!timed) return 0;
  const total = Math.max(...steps.map((s) => s.started_ms + s.ms), 1);
  $("#trace").innerHTML = steps.map((s, i) => `<li>
    <span>${esc(t(TOOLS[s.tool]?.name || s.tool))}</span>
    <span class="lane"><i style="left:${(s.started_ms / total) * 100}%; width:${(s.ms / total) * 100}%; --delay:${i * 120}ms"></i></span>
    <span class="took">${seconds(s.ms)}</span>
    <small>${esc(s.detail)} · ${t(s.called_by === "fallback" ? "run by the fallback" : "chosen by the agent")}</small>
  </li>`).join("");
  return total;
}

function stepResult(tool, data) {
  if (tool === "fetch_news") return plural((data.headlines || []).length, "headline");
  if (tool === "retrieve_context") return (data.passages || []).length ? plural(data.passages.length, "passage") : t("Unavailable, headlines only");
  if (tool === "summarize_headlines") return plural((data.points || data.digest || []).length, "point");
  return data.overall_sentiment ? t(`Overall ${label(data.overall_sentiment)}`) : t("Done");
}

// The finished run on the map: which services worked, on what, for how long.
function renderRunMap(data) {
  const steps = data.steps || [];
  lastResult = data;
  mapShowsSystem = false;
  resetMap();
  $("#map").classList.add("live");
  const total = renderTrace(steps);
  steps.forEach((s) => {
    const tool = TOOLS[s.tool];
    if (!tool) return;
    setNode(tool.node, "done", stepResult(s.tool, data), s.ms != null ? seconds(s.ms) : "");
    setWire("agent", tool.node, "done");
  });
  const fallback = steps.filter((s) => s.called_by === "fallback").length;
  const who = fallback ? t("{n} of {steps} run by the fallback", { n: fallback, steps: plural(steps.length, "step") }) : t("Every step chosen by the agent");
  setNode("agent", "done", plural(steps.length, "tool call"));
  setNode("model", "done");
  setNode("gateway", "done", t(data.cached ? "Answered from the cache" : "Streamed the run"));
  setWire("gateway", "agent", "done");
  setWire("agent", "model", "done");
  if (data.cached) {
    setNode("redis", "done", t("Had this digest"), `${data.latency_ms ?? 0} ms`);
    setWire("gateway", "redis", "done");
    setMapHead(t("How this digest was made"), total ? t("Served from the cache, first made in {time}", { time: seconds(total) }) : t("Served from the cache"));
  } else {
    setMapHead(t("How this digest was made"), who);
  }
}

function renderFilters(counts, total) {
  $("#filters").innerHTML = `<button type="button" data-filter="" aria-pressed="true">${t("All {n}", { n: total })}</button>${LABELS.map((l) =>
    `<button type="button" data-filter="${l}" aria-pressed="false" ${counts[l] ? "" : "disabled"}><span class="dot ${l}"></span>${t(capitalise(l))} ${counts[l]}</button>`).join("")}`;
}

// Everything in a digest that Hindi readers need. Retrieved passages stay in the original: they are the evidence.
function digestTexts(data) {
  const digest = data.digest || [];
  return [
    data.topic,
    ...digest.map(markPhrase),
    ...digest.flatMap((item) => (item.citations || []).map((c) => c.title)),
    ...(data.passages || []).map((p) => p.title),
    ...(data.headlines || []).map((h) => h.title),
  ].filter(Boolean);
}

// A new digest arrives, or (repaint) the one on screen changes language.
async function renderResult(data, repaint = false) {
  const digest = data.digest || [];
  if (!digest.length) {
    showNotice("No digest for this topic", language === "hi" ? "No recent news found." : data.message || "No recent news found.", "home");
    return;
  }
  const passages = data.passages || [];
  const headlines = data.headlines || [];
  const byNumber = new Map(passages.map((p) => [p.n, p]));
  const cited = new Set();
  if (!repaint) {
    digestNumbers = new Map();
    highestNumber = passages.reduce((max, p) => Math.max(max, p.n), 0);
    turns = [];
  }
  const remember = (link, n) => { if (link && !digestNumbers.has(link)) digestNumbers.set(link, n); };
  digest.forEach((item) => (item.citations || []).forEach((c) => { cited.add(c.n); remember(c.link, c.n); }));
  passages.forEach((p) => remember(p.link, p.n));
  const drafted = repaint || $("#draft").childElementCount > 0; // the points are already on screen and glide into place

  currentTopic = data.topic;
  const moods = digest.map((item) => label(item.sentiment));
  const counts = { positive: 0, neutral: 0, negative: 0 };
  moods.forEach((l) => { counts[l] += 1; });
  if (!repaint) saveRecent(data.topic, moods);
  const translated = language === "hi" && digest.some((item) => translations.has(markPhrase(item)));
  const untranslated = language === "hi" && digest.every((item) => needsHindi(markPhrase(item)));

  await morph(() => {
    $("#result").classList.toggle("settled", repaint); // a language change is not a new result: nothing grows in again
    $("#result-topic").textContent = capitalise(news(data.topic));
    $("#result-meta").textContent = [
      new Date().toLocaleDateString(language === "hi" ? "hi-IN" : "en-GB", { day: "numeric", month: "long", year: "numeric" }),
      data.overall_sentiment ? t(`Overall ${label(data.overall_sentiment)}`) : "",
      t("{headlines} read", { headlines: plural(headlines.length, "headline") }),
      formatLatency(data.latency_ms, data.cached),
      translated ? t("Machine translated") : "",
    ].filter(Boolean).join(" · ");

    $("#mood-line").setAttribute("aria-label",
      t("Mood of the points: {positive} positive, {neutral} neutral, {negative} negative", counts));
    $("#mood-line").innerHTML = moods.map((l, i) =>
      `<a class="${l}" href="#p${i + 1}" style="--delay:${i * 90}ms">${i + 1} ${t(capitalise(l))}</a>`).join("");
    renderFilters(counts, digest.length);

    $("#ungrounded").hidden = passages.length > 0;
    $("#untranslated").hidden = !untranslated;
    $("#untranslated").innerHTML = translating ? t("Translating into Hindi")
      : `${t("Couldn’t translate this digest, so it is shown in English")} <button type="button" class="text-button" id="retranslate">${t("Try again")}</button>`;
    $("#points").innerHTML = digest.map((item, i) => pointHTML(item, i, byNumber, { prefix: "p", enter: !drafted })).join("");
    const others = passages.filter((p) => !cited.has(p.n));
    $("#also").hidden = !others.length;
    $("#also").innerHTML = others.length
      ? `<h2>${t("Also retrieved, not cited by any point")}</h2>${others.map((p) => sourceBlock(p, p, `also-${p.n}`)).join("")}`
      : "";

    $("#headline-title").textContent = t("The {headlines} it read", { headlines: plural(headlines.length, "headline") });
    $("#headlines").innerHTML = headlines.map((h) => `
      <li>${externalLink(h.link, news(h.title))}<span>${esc(h.source || "")}</span></li>`).join("");

    if (!repaint) $("#question").value = "";
    renderThread();
    // Follow-ups come from cited points, so the indexed articles can answer them.
    $("#ask-ideas").innerHTML = digest.filter((item) => item.phrase && (item.citations || []).length).slice(0, 3).map((item) =>
      `<button type="button" data-question="${esc(`What more do the articles say about this: ${item.bullet}`.slice(0, 300))}">${esc(t("More on “{phrase}”", { phrase: markedWords(news(markPhrase(item))) || item.phrase }))}</button>`).join("");
    renderRunMap(data);
    if (repaint) return;
    show("result");
    $("#draft").innerHTML = "";
    window.scrollTo(0, 0);
  });
}

/* ---------- Topics to try: today's hot stories, a different handful on every visit ---------- */

const TOPICS_SHOWN = 5;
const STANDBY_TOPICS = ["electric vehicles", "ISRO", "climate change", "stock market", "cybersecurity"];

function pickTopics(pool) {
  let last = [];
  try {
    last = JSON.parse(localStorage.getItem("last-topics")) || [];
  } catch {
    // no memory of the last visit: any pick is fine
  }
  const shuffled = pool.map((t) => [Math.random(), t]).sort((a, b) => a[0] - b[0]).map(([, t]) => t);
  const fresh = shuffled.filter((t) => !last.includes(t.topic));
  const picked = [...fresh, ...shuffled.filter((t) => last.includes(t.topic))].slice(0, TOPICS_SHOWN);
  try {
    localStorage.setItem("last-topics", JSON.stringify(picked.map((t) => t.topic)));
  } catch {
    // storage is off or full: the page works without it
  }
  return picked;
}

let shownTopics = [];

function paintTopics(enter = false) {
  $("#topics").innerHTML = shownTopics.map((item, i) =>
    `<button type="button" class="${enter ? "enter" : ""}" data-topic="${esc(item.topic)}" title="${esc(item.headline)}" style="--delay:${i * 60}ms">${esc(news(item.topic))}</button>`).join("");
}

async function renderTopics() {
  let names = STANDBY_TOPICS;
  try {
    const res = await fetch("/api/trending", { signal: AbortSignal.timeout(6000) });
    const pool = res.ok ? await res.json() : [];
    if (!pool.length) throw new Error("no trending topics");
    shownTopics = pickTopics(pool);
    names = pool.map((item) => item.topic);
  } catch {
    originals.set($("#topics-title"), "Topics to try");
    $("#topics-title").textContent = t("Topics to try");
    shownTopics = STANDBY_TOPICS.map((topic) => ({ topic, headline: "" }));
  }
  if (language !== "hi") {
    paintTopics(true);
    return;
  }
  // The whole pool at once: later visits then find every topic in the cache.
  const ready = loadTranslations([...names, ...loadRecent().map((r) => r.topic)]);
  await Promise.race([ready, sleep(1500)]);
  paintTopics(true);
  await ready;
  paintTopics();
  renderRecent();
}

/* ---------- Recent digests, kept in this browser only ---------- */

function loadRecent() {
  try {
    const saved = JSON.parse(localStorage.getItem("recent-digests"));
    return Array.isArray(saved) ? saved.filter((r) => typeof r?.topic === "string" && Array.isArray(r.moods)) : [];
  } catch {
    return [];
  }
}

function saveRecent(topic, moods) {
  const others = loadRecent().filter((r) => r.topic.toLowerCase() !== topic.toLowerCase());
  try {
    localStorage.setItem("recent-digests", JSON.stringify([{ topic, moods }, ...others].slice(0, 4)));
  } catch {
    // storage is off or full: the page works without it
  }
}

function renderRecent() {
  const recent = loadRecent();
  $("#recent").hidden = !recent.length;
  $("#recent-list").innerHTML = recent.map((r) => `<li><button type="button" data-topic="${esc(r.topic)}">
    ${esc(capitalise(news(r.topic)))}<span class="strip" aria-hidden="true">${r.moods.map((m) => `<i class="${label(m)}"></i>`).join("")}</span>
  </button></li>`).join("");
}

/* ---------- Live run ---------- */

let clock = null;
let running = null; // the step in progress: { node, since }

function startRun(topic, since) {
  mapShowsSystem = false;
  resetMap();
  $("#trace").hidden = true;
  $("#map").classList.add("live");
  $("#working-topic").textContent = capitalise(news(topic));
  $("#draft").innerHTML = "";
  $("#feed").hidden = true;
  setMapHead(t("Live run"), t("Each light is an event from the agent"));
  setNode("gateway", "running", t("Streaming this run"));
  setWire("gateway", "agent", "on");
  think();
  clock = setInterval(() => {
    $("#elapsed").textContent = ((performance.now() - since) / 1000).toFixed(1);
    if (running) nodeEl(running.node).querySelector(".node-time").textContent = seconds(performance.now() - running.since);
  }, 100);
  show("working");
  window.scrollTo(0, 0);
}

function stopRun() {
  clearInterval(clock);
  running = null;
}

// Between steps the language model is choosing the next tool.
function think() {
  running = null;
  setNode("agent", "running", t("Choosing the next tool"));
  setNode("model", "running", t("Thinking"));
  setWire("agent", "model", "on");
  $("#phase").textContent = t("The agent is choosing its next tool");
}

async function onStep(event) {
  const tool = TOOLS[event.tool];
  if (!tool) return;
  const fallback = event.called_by === "fallback";
  if (event.type === "step_started") {
    if (running) setWire("agent", running.node, ""); // the last step failed and is being retried
    running = { node: tool.node, since: performance.now() };
    setNode("agent", "running", t(fallback ? "Fallback is finishing the run" : "Waiting for the tool"));
    setNode("model", "done");
    setWire("agent", "model", "done");
    setNode(tool.node, "running", t(tool.doing), "0.0 s");
    setWire("agent", tool.node, "on");
    $("#phase").textContent = t(tool.doing);
    return;
  }
  setNode(tool.node, "done", stepResult(event.tool, event), seconds(event.ms));
  setWire("agent", tool.node, "done");
  running = null;
  if (event.tool !== "tag_sentiment" && !fallback) think();
  if (event.tool === "fetch_news") showFeed(event.headlines || []);
  if (event.tool === "retrieve_context") markFeed(event.passages || []);
  if (event.tool === "summarize_headlines") await showDraft(event.points || []);
}

let livePassages = [];

function showFeed(headlines) {
  livePassages = [];
  $("#feed").hidden = !headlines.length;
  $("#feed-title").textContent = t("{headlines} from the live feeds", { headlines: plural(headlines.length, "headline") });
  $("#feed-list").innerHTML = headlines.map((h, i) => `<li data-link="${esc(h.link)}" style="--delay:${i * 60}ms">
    <span class="headline">${esc(h.title)}</span><span class="outlet">${esc(h.source || "")}</span><span class="match"></span>
  </li>`).join("");
}

// Retrieval in view: the articles whose passages came back closest to the topic stay lit.
function markFeed(passages) {
  livePassages = passages;
  if (!passages.length) return;
  const best = new Map();
  passages.forEach((p) => { if (!best.has(p.link) || best.get(p.link) < p.score) best.set(p.link, p.score); });
  $("#feed-title").textContent = t("{passages} kept, from {articles}", { passages: plural(passages.length, "passage"), articles: plural(best.size, "article") });
  document.querySelectorAll("#feed-list li").forEach((li) => {
    const score = best.get(li.dataset.link);
    li.classList.toggle("skipped", score == null);
    if (score != null) {
      li.querySelector(".match").innerHTML = `${t("similarity {n}", { n: Number(score).toFixed(2) })}<span class="meter"><i style="width:${Math.max(0, Math.min(1, score)) * 100}%"></i></span>`;
    }
  });
}

async function showDraft(points) {
  const byNumber = new Map(livePassages.map((p) => [p.n, p]));
  await morph(() => {
    $("#draft").innerHTML = points.map((item, i) => pointHTML(item, i, byNumber, { prefix: "draft", enter: true })).join("");
  });
}

class RunError extends Error {
  constructor(status, detail) {
    super(detail);
    this.status = status;
  }
}

// Server-Sent Events over a POST request (EventSource can only GET).
async function* digestEvents(topic) {
  const res = await fetch("/api/digest/stream", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ topic }),
  });
  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    throw new RunError(res.status, typeof data.detail === "string" ? data.detail
      : res.status === 422 ? "The topic must be 2 to 100 characters." : `HTTP ${res.status}`);
  }
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) return;
    buffer += value;
    const blocks = buffer.split("\n\n");
    buffer = blocks.pop();
    for (const block of blocks) {
      if (block.startsWith("data:")) yield JSON.parse(block.slice(5));
    }
  }
}

function showFailure(err) {
  if (!(err instanceof RunError)) {
    console.error(err);
    showNotice("Can't reach the gateway", "Check that the project is running (docker compose up).", "retry");
    return;
  }
  const title = err.status === 429 ? "Too many requests"
    : /model provider/i.test(err.message) ? "The model is busy" : "Something went wrong";
  showNotice(title, err.message, "retry");
}

async function getDigest(topic) {
  if (busy) return;
  setBusy(true);
  currentTopic = null;
  $("#top-topic").value = topic;
  $("#hero-topic").value = topic;
  const since = performance.now();
  const events = digestEvents(topic);
  try {
    // A cached digest answers at once: go straight to it instead of flashing the live view.
    const first = events.next();
    const quick = await Promise.race([first, sleep(200)]);
    if (quick?.value?.type !== "result") await morph(() => startRun(topic, since));
    let finished = false;
    for (let next = await first; !next.done; next = await events.next()) {
      const event = next.value;
      if (event.type === "result") {
        finished = true;
        stopRun();
        const waiting = startTranslating(digestTexts(event.data));
        await renderResult(event.data);
        waiting.then((arrived) => { if (arrived) paintNews(event.data); });
      } else if (event.type === "error") {
        throw new RunError(event.status, event.detail);
      } else {
        await onStep(event);
      }
    }
    if (!finished) throw new RunError(502, "The connection closed before the digest was done.");
  } catch (err) {
    showFailure(err);
  }
  stopRun();
  setBusy(false);
  refreshHealth();
}

/* ---------- Ask (RAG question answering) ---------- */

// /api/ask numbers its sources on its own, so match them by link to the numbers beside the points.
function answerHTML(data) {
  const shown = new Map(); // number used by /api/ask -> source with the number to display
  const byLink = new Map();
  (data.citations || []).forEach((c) => {
    const key = c.link || c.title;
    if (!digestNumbers.has(key)) digestNumbers.set(key, ++highestNumber);
    if (!byLink.has(key)) byLink.set(key, { ...c, shown: digestNumbers.get(key) });
    shown.set(c.n, byLink.get(key));
  });
  const text = esc(news(data.answer)).replace(/(?:\[\d+\]\s*)*\[\d+\]/g, (group) => {
    const sources = new Set(group.match(/\d+/g).map((n) => shown.get(Number(n))).filter(Boolean));
    return [...sources].map((c) => externalLink(c.link, c.shown, "cite")).join(" ");
  });
  const list = [...byLink.values()].map((c) => `
    <li><span class="cite">${esc(c.shown)}</span><span>${externalLink(c.link, news(c.title))} · ${esc(c.source || t("Unknown source"))}</span></li>`).join("");
  return `<p class="answer">${text}</p>
    ${list ? `<ol class="answer-sources">${list}</ol>` : ""}
    <p class="quiet">${esc(formatLatency(data.latency_ms, data.cached))}</p>`;
}

let translating = false; // the digest on screen is waiting for its Hindi text
let turns = []; // questions about the digest on screen, newest first

const answerTexts = (data) => [data.answer, ...(data.citations || []).map((c) => c.title)].filter(Boolean);

function renderThread(changed = null) {
  $("#thread").innerHTML = turns.map((turn) => `<li class="turn ${turn === changed ? "enter" : ""}">
    <p class="question">${esc(turn.shown)}</p>
    <div class="reply">${turn.answer ? answerHTML(turn.answer)
    : turn.error ? `<p class="error-text">${esc(t(turn.error))}</p>`
      : `<p class="quiet">${t("Searching the indexed articles")}</p>`}</div>
  </li>`).join("");
}

async function ask(question, shown = question) {
  const topic = currentTopic;
  const turn = { shown, answer: null, error: "" };
  turns.unshift(turn);
  renderThread(turn);
  $("#question").value = "";
  $("#ask-submit").disabled = true;
  try {
    const res = await fetch("/api/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question, topic }),
    });
    const data = await res.json().catch(() => ({}));
    if (res.ok) {
      if (language === "hi") await loadTranslations(answerTexts(data));
      turn.answer = data;
    } else {
      turn.error = typeof data.detail === "string" ? data.detail : `HTTP ${res.status}`;
    }
  } catch {
    turn.error = "Can't reach the gateway.";
  }
  $("#ask-submit").disabled = false;
  // If another digest was opened meanwhile, this turn is already gone from the page.
  if (turns.includes(turn)) renderThread(turn);
}

/* ---------- Wiring ---------- */

["hero", "top"].forEach((name) => {
  $(`#${name}-form`).addEventListener("submit", (event) => {
    event.preventDefault();
    const topic = $(`#${name}-topic`).value.trim();
    if (topic.length >= 2) getDigest(topic);
  });
});

$("#topics").addEventListener("click", (event) => {
  const button = event.target.closest("button");
  if (button) getDigest(button.dataset.topic);
});

$("#ask-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const question = $("#question").value.trim();
  if (question.length >= 3 && !$("#ask-submit").disabled) ask(question);
});

$("#ask-ideas").addEventListener("click", (event) => {
  const button = event.target.closest("button");
  if (button && !$("#ask-submit").disabled) ask(button.dataset.question, button.textContent);
});

$("#recent-list").addEventListener("click", (event) => {
  const button = event.target.closest("button");
  if (button) getDigest(button.dataset.topic);
});

$("#filters").addEventListener("click", (event) => {
  const button = event.target.closest("button");
  if (!button) return;
  const mood = button.dataset.filter;
  morph(() => {
    document.querySelectorAll("#filters button").forEach((b) => b.setAttribute("aria-pressed", String(b === button)));
    document.querySelectorAll("#points .point").forEach((p) => {
      p.classList.remove("enter");
      p.hidden = Boolean(mood) && p.dataset.mood !== mood;
    });
  });
});

document.addEventListener("click", (event) => {
  const toggle = event.target.closest("[data-passage]");
  if (toggle) {
    const passage = document.getElementById(toggle.dataset.passage);
    passage.hidden = !passage.hidden;
    toggle.setAttribute("aria-expanded", String(!passage.hidden));
    toggle.textContent = t(passage.hidden ? "Show passage" : "Hide passage");
  }
  if (event.target.closest("#retry")) getDigest($("#top-topic").value);
  if (event.target.closest("#retranslate")) showNewsInLanguage();
  if (event.target.closest("#status-button")) toggleStatus($("#status-list").hidden);
  else if (!event.target.closest("#status-list")) toggleStatus(false);
});

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") toggleStatus(false);
});

$("#system-button").addEventListener("click", openSystem);
$("#system-close").addEventListener("click", () => $("#system").close());
$("#system").addEventListener("click", (event) => {
  if (event.target === $("#system")) $("#system").close(); // the backdrop
});
$("#system").addEventListener("close", placeMap);

// When the pop-up opens, one signal runs through the system so the map reads as a flow.
async function introduceMap() {
  const showing = () => mapShowsSystem && $("#system").open;
  await sleep(300);
  for (const group of [[["gateway", "agent"]], EDGES.filter(([from, to]) => from === "agent" && to !== "model")]) {
    if (!showing()) return;
    group.forEach(([from, to]) => setWire(from, to, "once"));
    await sleep(900);
    if (showing()) group.forEach(([from, to]) => setWire(from, to, ""));
  }
}

/* ---------- Language and theme ---------- */

function remember(key, value) {
  try {
    localStorage.setItem(key, value);
  } catch {
    // storage is off: the choice lasts until the page is closed
  }
}

function paintLanguageButton() {
  const button = $("#language-button");
  button.textContent = language === "hi" ? "English" : "हिन्दी"; // the language it switches to
  button.lang = language === "hi" ? "en" : "hi";
}

let translationRun = 0;

// Resolves to true when new Hindi text (or the news that there is none) should be painted.
async function startTranslating(texts) {
  const run = ++translationRun;
  translating = language === "hi" && texts.some(needsHindi);
  if (!translating) return false;
  await loadTranslations(texts);
  if (run !== translationRun) return false; // a newer digest or another switch took over
  translating = false;
  return true;
}

async function paintNews(data) {
  paintTopics();
  renderRecent();
  if (data && data === lastResult && currentView === "result") await renderResult(data, true);
}

// The page switches at once; news text follows when its translation arrives.
async function switchLanguage() {
  if (busy) return;
  language = language === "hi" ? "en" : "hi";
  remember("language", language);
  translatePage();
  paintLanguageButton();
  refreshHealth();
  if (currentView === "notice") showNotice(...lastNotice);
  await showNewsInLanguage();
}

async function showNewsInLanguage() {
  const data = currentView === "result" ? lastResult : null;
  const waiting = startTranslating([
    ...(data ? digestTexts(data) : []),
    ...turns.flatMap((turn) => (turn.answer ? answerTexts(turn.answer) : [])),
    ...shownTopics.map((item) => item.topic),
    ...loadRecent().map((r) => r.topic),
  ]);
  await paintNews(data);
  if (await waiting) await paintNews(data);
}

function setTheme(theme) {
  document.documentElement.dataset.theme = theme;
  $("#theme-button").setAttribute("aria-pressed", String(theme === "dark"));
}

$("#language-button").addEventListener("click", switchLanguage);
$("#theme-button").addEventListener("click", () => {
  const theme = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  remember("theme", theme);
  morph(() => setTheme(theme));
});

setTheme(document.documentElement.dataset.theme);
paintLanguageButton();
translatePage();
renderTopics();
renderRecent();
refreshHealth();
setInterval(refreshHealth, 15000);
