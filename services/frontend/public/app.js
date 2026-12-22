// News Digest frontend: talks only to the gateway (/api/*, proxied by nginx).

const $ = (sel) => document.querySelector(sel);

const SERVICE_NAMES = [
  ["gateway", "gateway"],
  ["agent-service", "agent"],
  ["news-service", "news"],
  ["summarizer-service", "summarizer"],
  ["sentiment-service", "sentiment"],
  ["rag-service", "rag"],
  ["gemini", "Gemini"],
  ["openai", "OpenAI"],
  ["ollama", "Ollama"],
  ["redis", "cache"],
];
const TOOLS = {
  fetch_news: ["Read the headlines", "news-service"],
  retrieve_context: ["Retrieve passages", "rag-service"],
  summarize_headlines: ["Write five points", "summarizer-service"],
  tag_sentiment: ["Mark the mood", "sentiment-service"],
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

function highlight(text, phrase, cls) {
  const at = phrase ? text.toLowerCase().indexOf(phrase.toLowerCase()) : -1;
  if (at < 0) return esc(text);
  return esc(text.slice(0, at))
    + `<span class="phrase ${cls}">${esc(text.slice(at, at + phrase.length))}</span>`
    + esc(text.slice(at + phrase.length));
}

function formatLatency(ms, cached) {
  if (cached) return `from cache in ${ms ?? 0} ms`;
  if (ms == null) return "";
  return ms >= 1000 ? `${(ms / 1000).toFixed(1)} s` : `${ms} ms`;
}

function externalLink(url, text, cls = "") {
  return `<a class="${cls}" href="${esc(safeUrl(url))}" target="_blank" rel="noopener noreferrer">${esc(text)}</a>`;
}

/* ---------- Service status ---------- */

async function refreshHealth() {
  let statuses = {};
  try {
    const res = await fetch("/api/health");
    const data = await res.json();
    statuses = { gateway: data.gateway, ...data.services };
  } catch {
    statuses = { gateway: "down" };
  }
  const known = SERVICE_NAMES.filter(([key]) => key in statuses);
  const down = known.filter(([key]) => statuses[key] !== "up").length;
  $("#status-dot").className = `dot ${down ? "down" : "up"}`;
  $("#status-text").textContent = statuses.gateway !== "up" ? "Gateway unreachable"
    : down ? `${down} of ${known.length} services down`
      : `All ${known.length} services up`;
  $("#status-list").innerHTML = known.map(([key, name]) => {
    const up = statuses[key] === "up";
    return `<li><span class="dot ${up ? "up" : "down"}"></span><span>${esc(name)}</span><span>${esc(statuses[key] || "unknown")}</span></li>`;
  }).join("");
}

function toggleStatus(open) {
  $("#status-list").hidden = !open;
  $("#status-button").setAttribute("aria-expanded", String(open));
}

/* ---------- Views ---------- */

function show(view) {
  ["start", "working", "notice", "result"].forEach((id) => { $(`#${id}`).hidden = id !== view; });
  $("#top-form").hidden = view === "start";
}

/* ---------- Digest ---------- */

let timer = null;
let busy = false;
let currentTopic = null;
let digestNumbers = new Map(); // article link -> the number shown beside the points
let highestNumber = 0;

function setBusy(value) {
  busy = value;
  document.querySelectorAll("#top-form button, #hero-form button").forEach((b) => { b.disabled = value; });
}

function showNotice(title, text, action) {
  const box = $("#notice");
  box.innerHTML = `<h2>${esc(title)}</h2><p>${esc(text)}</p>${action === "retry"
    ? '<button type="button" class="button" id="retry">Try again</button>'
    : '<a href="/">Choose another topic</a>'}`;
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
    passage.content_type === "full_text" ? "Full article" : "Feed snippet",
    passage.score != null ? `similarity ${Number(passage.score).toFixed(2)}` : "",
  ].filter(Boolean).join(" · ") : "";
  return `<aside class="source" aria-label="Source ${esc(source.n)}">
    <div class="source-head"><span class="cite">${esc(source.n)}</span><b>${esc(source.source || "Unknown source")}</b></div>
    ${externalLink(source.link, source.title || "Open the article", "source-title")}
    ${meta ? `<span class="source-meta">${esc(meta)}</span>` : ""}
    ${passage ? `<button type="button" class="text-button" data-passage="${esc(id)}" aria-expanded="false" aria-controls="${esc(id)}">Show passage</button>
    <p class="passage" id="${esc(id)}" hidden>${esc(passageBody(passage))}</p>` : ""}
  </aside>`;
}

function renderResult(data) {
  const digest = data.digest || [];
  if (!digest.length) {
    showNotice("No digest for this topic", data.message || "No recent news found.", "home");
    return;
  }
  const passages = data.passages || [];
  const headlines = data.headlines || [];
  const byNumber = new Map(passages.map((p) => [p.n, p]));
  const cited = new Set();
  digestNumbers = new Map();
  highestNumber = passages.reduce((max, p) => Math.max(max, p.n), 0);
  const remember = (link, n) => { if (link && !digestNumbers.has(link)) digestNumbers.set(link, n); };
  digest.forEach((item) => (item.citations || []).forEach((c) => { cited.add(c.n); remember(c.link, c.n); }));
  passages.forEach((p) => remember(p.link, p.n));

  currentTopic = data.topic;
  $("#result-topic").textContent = capitalise(data.topic);
  $("#result-meta").textContent = [
    new Date().toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" }),
    data.overall_sentiment ? `Overall ${label(data.overall_sentiment)}` : "",
    `${headlines.length} headlines read`,
    formatLatency(data.latency_ms, data.cached),
  ].filter(Boolean).join(" · ");

  const counts = { positive: 0, neutral: 0, negative: 0 };
  digest.forEach((item) => { counts[label(item.sentiment)] += 1; });
  $("#mood-line").setAttribute("aria-label",
    `Mood of the points: ${counts.positive} positive, ${counts.neutral} neutral, ${counts.negative} negative`);
  $("#mood-line").innerHTML = digest.map((item, i) => {
    const l = label(item.sentiment);
    return `<a class="${l}" href="#p${i + 1}">${i + 1} ${capitalise(l)}</a>`;
  }).join("");

  $("#ungrounded").hidden = passages.length > 0;
  $("#points").innerHTML = digest.map((item, i) => {
    const l = label(item.sentiment);
    const sources = (item.citations || []).map((c) => sourceBlock(c, byNumber.get(c.n), `passage-${i}-${c.n}`)).join("");
    const none = passages.length ? "No source cited" : "No source retrieved";
    return `<article class="point" id="p${i + 1}">
      <div class="claim"><span class="num">${i + 1}</span><div>
        <p>${highlight(item.bullet, item.phrase, l)}</p>
        <span class="mood-name"><span class="dot ${l}"></span>${capitalise(l)}</span>
      </div></div>
      ${sources || `<aside class="source"><span class="source-meta">${none}</span></aside>`}
    </article>`;
  }).join("");

  const others = passages.filter((p) => !cited.has(p.n));
  $("#also").hidden = !others.length;
  $("#also").innerHTML = others.length
    ? `<h2>Also retrieved, not cited by any point</h2>${others.map((p) => sourceBlock(p, p, `passage-also-${p.n}`)).join("")}`
    : "";

  $("#steps").innerHTML = (data.steps || []).map((s, i) => {
    const [name, service] = TOOLS[s.tool] || [s.tool, ""];
    const by = s.called_by === "fallback" ? "run by the fallback" : "chosen by the agent";
    return `<li><span class="num">${i + 1}</span><div>
      <b>${esc(name)}</b>
      <span class="detail">${esc(s.detail)}</span>
      <span class="by">${esc([service, by].filter(Boolean).join(" · "))}</span>
    </div></li>`;
  }).join("");

  $("#headline-title").textContent = `The ${headlines.length} headlines it read`;
  $("#headlines").innerHTML = headlines.map((h) => `
    <li>${externalLink(h.link, h.title)}<span>${esc(h.source || "")}</span></li>`).join("");

  $("#question").value = "";
  $("#ask-result").innerHTML = "";
  show("result");
}

async function getDigest(topic) {
  if (busy) return;
  setBusy(true);
  currentTopic = null;
  $("#top-topic").value = topic;
  $("#hero-topic").value = topic;
  $("#working-topic").textContent = capitalise(topic);
  $("#elapsed").textContent = "0";
  const started = Date.now();
  timer = setInterval(() => { $("#elapsed").textContent = Math.round((Date.now() - started) / 1000); }, 1000);
  show("working");
  window.scrollTo(0, 0);
  try {
    const res = await fetch("/api/digest", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ topic }),
    });
    const data = await res.json().catch(() => ({}));
    if (res.ok) {
      renderResult(data);
    } else {
      const detail = typeof data.detail === "string" ? data.detail
        : res.status === 422 ? "The topic must be 2 to 100 characters." : `HTTP ${res.status}`;
      const title = res.status === 429 ? "Too many requests"
        : /model provider/i.test(detail) ? "The model is busy" : "Something went wrong";
      showNotice(title, detail, "retry");
    }
  } catch {
    showNotice("Can't reach the gateway", "Check that the project is running (docker compose up).", "retry");
  }
  clearInterval(timer);
  setBusy(false);
  refreshHealth();
}

/* ---------- Ask (RAG question answering) ---------- */

// /api/ask numbers its sources on its own, so match them by link to the numbers beside the points.
function renderAnswer(data) {
  let next = highestNumber;
  const shown = new Map(); // ask number -> source with the number to display
  const byLink = new Map();
  (data.citations || []).forEach((c) => {
    const key = c.link || c.title;
    if (!byLink.has(key)) byLink.set(key, { ...c, shown: digestNumbers.get(c.link) ?? ++next });
    shown.set(c.n, byLink.get(key));
  });

  const text = esc(data.answer).replace(/(?:\[\d+\]\s*)*\[\d+\]/g, (group) => {
    const sources = new Set(group.match(/\d+/g).map((n) => shown.get(Number(n))).filter(Boolean));
    return [...sources].map((c) => externalLink(c.link, c.shown, "cite")).join(" ");
  });
  const list = [...byLink.values()].map((c) => `
    <li><span class="cite">${esc(c.shown)}</span><span>${externalLink(c.link, c.title)} · ${esc(c.source || "unknown source")}</span></li>`).join("");
  $("#ask-result").innerHTML = `<p class="answer">${text}</p>
    ${list ? `<ol class="answer-sources">${list}</ol>` : ""}
    <p class="quiet">${esc(formatLatency(data.latency_ms, data.cached))}</p>`;
}

async function ask(question) {
  const topic = currentTopic;
  $("#ask-submit").disabled = true;
  $("#ask-result").innerHTML = '<p class="quiet">Searching the indexed articles</p>';
  let answer = null;
  let problem = "Can't reach the gateway.";
  try {
    const res = await fetch("/api/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question, topic }),
    });
    const data = await res.json().catch(() => ({}));
    if (res.ok) answer = data;
    else problem = typeof data.detail === "string" ? data.detail : `HTTP ${res.status}`;
  } catch {
    // keep the "can't reach" message
  }
  $("#ask-submit").disabled = false;
  if (topic !== currentTopic) return; // another digest was requested meanwhile
  if (answer) renderAnswer(answer);
  else $("#ask-result").innerHTML = `<p class="error-text">${esc(problem)}</p>`;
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
  if (button) getDigest(button.textContent);
});

$("#ask-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const question = $("#question").value.trim();
  if (question.length >= 3 && !$("#ask-submit").disabled) ask(question);
});

document.addEventListener("click", (event) => {
  const toggle = event.target.closest("[data-passage]");
  if (toggle) {
    const passage = document.getElementById(toggle.dataset.passage);
    passage.hidden = !passage.hidden;
    toggle.setAttribute("aria-expanded", String(!passage.hidden));
    toggle.textContent = passage.hidden ? "Show passage" : "Hide passage";
  }
  if (event.target.closest("#retry")) getDigest($("#top-topic").value);
  if (event.target.closest("#status-button")) toggleStatus($("#status-list").hidden);
  else if (!event.target.closest("#status-list")) toggleStatus(false);
});

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") toggleStatus(false);
});

refreshHealth();
setInterval(refreshHealth, 15000);
