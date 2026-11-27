// News Digest frontend: talks only to the gateway (/api/*, proxied by nginx).

const $ = (sel) => document.querySelector(sel);

const SERVICE_NAMES = [
  ["gateway", "gateway"],
  ["agent-service", "agent"],
  ["news-service", "news"],
  ["summarizer-service", "summarizer"],
  ["sentiment-service", "sentiment"],
  ["ollama", "Ollama"],
];
const TOOL_SERVICE = {
  fetch_news: "news-service",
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
  list.innerHTML = SERVICE_NAMES.map(([key, name]) => {
    const state = statuses[key] === "up" ? "up" : statuses[key] ? "down" : "";
    const title = statuses[key] ? `${name}: ${statuses[key]}` : `${name}: unknown`;
    return `<li title="${esc(title)}"><span class="dot ${state}"></span>${esc(name)}</li>`;
  }).join("");
}

/* ---------- Digest ---------- */

let timer = null;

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
    return `<li>
      <span class="text">${highlight(item.bullet, item.phrase, l)}</span>
      <span class="tag ${l}">${l}</span>
    </li>`;
  }).join("");

  $("#steps").innerHTML = (data.steps || []).map((s) => {
    const by = s.called_by === "fallback" ? "fallback" : "agent";
    return `<li><code>${esc(s.tool)}</code> → ${esc(TOOL_SERVICE[s.tool] || "")}
      <span class="by ${by}">${by === "agent" ? "chosen by agent" : "fallback"}</span>
      <div class="muted">${esc(s.detail)}</div></li>`;
  }).join("");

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
