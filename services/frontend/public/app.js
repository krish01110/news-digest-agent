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
const TOOL_SERVICE = {
  fetch_news: "news-service",
  retrieve_context: "rag-service",
  summarize_headlines: "summarizer-service",
  tag_sentiment: "sentiment-service",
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

function highlight(text, phrase, cls) {
  const at = phrase ? text.toLowerCase().indexOf(phrase.toLowerCase()) : -1;
  if (at < 0) return esc(text);
  return esc(text.slice(0, at))
    + `<mark class="${cls}">${esc(text.slice(at, at + phrase.length))}</mark>`
    + esc(text.slice(at + phrase.length));
}

function formatLatency(ms, cached) {
  if (cached) return `${ms ?? 0} ms (from cache)`;
  if (ms == null) return "–";
  return ms >= 1000 ? `${(ms / 1000).toFixed(1)} s` : `${ms} ms`;
}

/* ---------- Health strip ---------- */

async function refreshHealth() {
  const list = $("#health-list");
  let statuses = {};
  try {
    const res = await fetch("/api/health");
    const data = await res.json();
    statuses = { gateway: data.gateway, ...data.services };
  } catch {
    statuses = { gateway: "down" };
  }
  list.innerHTML = SERVICE_NAMES.filter(([key]) => key in statuses).map(([key, name]) => {
    const state = statuses[key] === "up" ? "up" : statuses[key] ? "down" : "";
    const title = statuses[key] ? `${name}: ${statuses[key]}` : `${name}: unknown`;
    return `<li title="${esc(title)}"><span class="dot ${state}"></span>${esc(name)}</li>`;
  }).join("");
}

/* ---------- Digest ---------- */

let timer = null;
let currentTopic = null;

function setWorking(topic) {
  $("#working-topic").textContent = topic;
  $("#working").hidden = false;
  $("#notice").hidden = true;
  $("#result").hidden = true;
  $("#submit").disabled = true;
  const started = Date.now();
  $("#elapsed").textContent = "0 s";
  timer = setInterval(() => {
    $("#elapsed").textContent = `${Math.round((Date.now() - started) / 1000)} s`;
  }, 1000);
}

function stopWorking() {
  clearInterval(timer);
  $("#working").hidden = true;
  $("#submit").disabled = false;
}

function showNotice(title, text, isError) {
  const box = $("#notice");
  box.className = `panel notice${isError ? " error" : ""}`;
  box.innerHTML = `<strong>${esc(title)}</strong><span>${esc(text)}</span>`;
  box.hidden = false;
}

function renderResult(data) {
  const digest = data.digest || [];
  if (!digest.length) {
    showNotice("No digest for this topic", data.message || "No recent news found.", false);
    return;
  }

  $("#result-topic").textContent = data.topic;

  const overall = label(data.overall_sentiment);
  const mode = data.mode === "agent" ? "agent" : data.mode === "agent+fallback" ? "agent + fallback" : esc(data.mode);
  $("#result-meta").innerHTML = `
    <div><dt>Overall</dt><dd><span class="tag ${overall}">${overall}</span></dd></div>
    <div><dt>Built from</dt><dd>${(data.headlines || []).length} headlines</dd></div>
    <div><dt>Time</dt><dd>${esc(formatLatency(data.latency_ms, data.cached))}</dd></div>
    <div><dt>Mode</dt><dd>${mode}</dd></div>`;

  const counts = { positive: 0, neutral: 0, negative: 0 };
  digest.forEach((item) => { counts[label(item.sentiment)] += 1; });
  $("#balance").innerHTML = `
    <div class="bar" role="img" aria-label="${counts.positive} positive, ${counts.neutral} neutral, ${counts.negative} negative">
      ${LABELS.map((l) => `<span class="${l}" style="flex:${counts[l]}"></span>`).join("")}
    </div>
    <div class="legend">${LABELS.map((l) => `<span>${counts[l]} ${l}</span>`).join("")}</div>`;

  $("#digest").innerHTML = digest.map((item) => {
    const l = label(item.sentiment);
    const cites = (item.citations || []).map((c) =>
      `<a class="cite" href="${esc(safeUrl(c.link))}" target="_blank" rel="noopener noreferrer"
          title="${esc((c.source ? c.source + ": " : "") + (c.title || ""))}">${esc(c.n)}</a>`).join("");
    return `<li>
      <span class="text">${highlight(item.bullet, item.phrase, l)}${cites ? ` <span class="cites">${cites}</span>` : ""}</span>
      <span class="tag ${l}">${l}</span>
    </li>`;
  }).join("");

  $("#steps").innerHTML = (data.steps || []).map((s) => {
    const by = s.called_by === "fallback" ? "fallback" : "agent";
    return `<li><code>${esc(s.tool)}</code> → ${esc(TOOL_SERVICE[s.tool] || "")}
      <span class="by ${by}">${by === "agent" ? "chosen by agent" : "fallback"}</span>
      <div class="muted">${esc(s.detail)}</div></li>`;
  }).join("");

  const passages = data.passages || [];
  $("#passage-count").textContent = passages.length ? `(${passages.length} passages)` : "";
  $("#passages").innerHTML = passages.length ? passages.map((p) => `
    <li>
      <div class="passage-head">
        <span class="cite-num">${esc(p.n)}</span>
        <a href="${esc(safeUrl(p.link))}" target="_blank" rel="noopener noreferrer">${esc(p.title)}</a>
        <span class="muted"> · ${esc(p.source || "unknown source")}</span>
        <span class="ctype ${p.content_type === "full_text" ? "full" : ""}">${p.content_type === "full_text" ? "full article" : "snippet"}</span>
        ${p.score != null ? `<span class="muted score">similarity ${esc(p.score)}</span>` : ""}
      </div>
      <p class="passage-text">${esc(p.text)}</p>
    </li>`).join("")
    : `<li class="muted">Retrieval was unavailable for this run (see \u201cHow the agent worked\u201d), so this digest was written from headlines only.</li>`;
  currentTopic = data.topic;
  $("#ask-result").innerHTML = "";

  const headlines = data.headlines || [];
  $("#headline-count").textContent = `(${headlines.length})`;
  $("#headlines").innerHTML = headlines.map((h) => `
    <li><a href="${esc(safeUrl(h.link))}" target="_blank" rel="noopener noreferrer">${esc(h.title)}</a>
      ${h.source ? `<span class="muted"> · ${esc(h.source)}</span>` : ""}</li>`).join("");

  $("#result").hidden = false;
}

async function getDigest(topic) {
  setWorking(topic);
  try {
    const res = await fetch("/api/digest", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ topic }),
    });
    const data = await res.json().catch(() => ({}));
    stopWorking();
    if (!res.ok) {
      const detail = typeof data.detail === "string" ? data.detail
        : res.status === 422 ? "The topic must be 2 to 100 characters." : `HTTP ${res.status}`;
      showNotice("Something went wrong", detail, true);
    } else {
      renderResult(data);
    }
  } catch (err) {
    stopWorking();
    showNotice("Can't reach the gateway", "Check that the project is running (docker compose up).", true);
  }
  refreshHealth();
}

/* ---------- Ask (RAG question answering) ---------- */

function renderAnswer(data) {
  const byNumber = new Map((data.citations || []).map((c) => [c.n, c]));
  const text = esc(data.answer).replace(/\[(\d+)\]/g, (match, n) => {
    const c = byNumber.get(Number(n));
    return c ? `<a class="cite" href="${esc(safeUrl(c.link))}" target="_blank" rel="noopener noreferrer"
      title="${esc((c.source ? c.source + ": " : "") + (c.title || ""))}">${esc(n)}</a>` : "";
  });
  const sources = (data.citations || []).map((c) => `
    <li><span class="cite-num">${esc(c.n)}</span>
      <a href="${esc(safeUrl(c.link))}" target="_blank" rel="noopener noreferrer">${esc(c.title)}</a>
      <span class="muted"> · ${esc(c.source || "unknown source")}</span></li>`).join("");
  $("#ask-result").innerHTML = `<p class="answer">${text}</p>
    ${sources ? `<ol class="answer-sources">${sources}</ol>` : ""}
    <p class="muted small">${esc(formatLatency(data.latency_ms, data.cached))}</p>`;
}

$("#ask-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const question = $("#question").value.trim();
  if (question.length < 3 || $("#ask-submit").disabled) return;
  $("#ask-submit").disabled = true;
  $("#ask-result").innerHTML = `<p class="muted">Searching the indexed articles…</p>`;
  try {
    const res = await fetch("/api/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question, topic: currentTopic }),
    });
    const data = await res.json().catch(() => ({}));
    if (res.ok) renderAnswer(data);
    else $("#ask-result").innerHTML = `<p class="error-text">${esc(typeof data.detail === "string" ? data.detail : `HTTP ${res.status}`)}</p>`;
  } catch {
    $("#ask-result").innerHTML = `<p class="error-text">Can't reach the gateway.</p>`;
  }
  $("#ask-submit").disabled = false;
});

/* ---------- Wiring ---------- */

$("#search-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const topic = $("#topic").value.trim();
  if (topic.length >= 2 && !$("#submit").disabled) getDigest(topic);
});

$("#suggestions").addEventListener("click", (event) => {
  const chip = event.target.closest(".chip");
  if (!chip || $("#submit").disabled) return;
  $("#topic").value = chip.textContent;
  getDigest(chip.textContent);
});

refreshHealth();
setInterval(refreshHealth, 15000);
