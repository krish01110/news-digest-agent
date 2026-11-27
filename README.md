# News Digest & Sentiment Agent


Give it a topic and it fetches live headlines, writes a 5-bullet digest, and tags each bullet
**positive / neutral / negative** with a supporting phrase. A small language model (Llama-3.2-3B
via Ollama) runs locally, so there's no API key and no cost. An **agent** (LangGraph ReAct loop)
decides which microservice to call at each step.

| Team member | Role |
|---|---|
| Krish | agent-service, summarizer-service, Docker Compose · leads DoD 2 and DoD 3 |
| Ronit | news-service, sentiment-service, gateway and Postman · leads DoD 1 and DoD 4 |

The work is split **equally**: each member leads 8 of the DoD marks and shares DoD 5 (4 marks) equally.

---

## Architecture

```mermaid
flowchart LR
    B[Browser] --> F[frontend :8105<br/>web page · nginx]
    F -->|/api/*| G
    C[Postman] -->|POST /api/digest| G[gateway :8100<br/>routing · cache · health]
    G --> A[agent-service :8101<br/>LangGraph ReAct agent]
    A -->|tool: fetch_news| N[news-service :8102<br/>RSS fetch + clean]
    A -->|tool: summarize_headlines| S[summarizer-service :8103<br/>5-bullet digest]
    A -->|tool: tag_sentiment| T[sentiment-service :8104<br/>label + phrase]
    N --> R[(Google News RSS)]
    A -.-> O[(Ollama · llama3.2:3b)]
    S -.-> O
    T -.-> O
```

| Service | Port | Responsibility | Key endpoint |
|---|---|---|---|
| `frontend` | 8105 | Web page for the demo (nginx); forwards `/api/*` to the gateway | `GET /` |
| `gateway` | 8100 | Single entry point, response caching, aggregated health | `POST /api/digest`, `GET /api/health` |
| `agent-service` | 8101 | ReAct agent that plans and calls the other services as tools | `POST /digest` |
| `news-service` | 8102 | Fetches live headlines from public RSS, cleans and de-duplicates them | `GET /news?topic=` |
| `summarizer-service` | 8103 | SLM turns headlines into a 5-bullet digest (grounded, no invented facts) | `POST /summarize` |
| `sentiment-service` | 8104 | SLM tags each bullet's sentiment with a supporting phrase | `POST /sentiment` |

Every service is independent: its own code, dependencies, `Dockerfile` and health endpoint.
They communicate only over REST.

### How the agent works

The agent gets three tools, each a thin HTTP client for one microservice. Its system prompt tells
it the order (fetch → summarize → tag), but the model itself picks and calls each tool. The tools
share per-request state, so the small model only decides *which* tool to call next and never has to
copy long text between calls. If the model skips a step, a **deterministic fallback** completes it.
The response's `steps` and `mode` fields show which steps the agent chose and which the fallback
ran, so the reasoning is visible in the demo.

---

## Setup

**Prerequisites:** Docker Desktop, [Ollama](https://ollama.com/download), and Python 3.11+ (only needed for local runs).

```powershell
ollama pull llama3.2:3b
```

### Option A: Docker Compose (recommended for the demo)

```powershell
copy .env.example .env
docker compose up --build
```

Then open **http://localhost:8105** for the web page, or http://localhost:8100/docs for the API.
The web page needs Docker Compose (nginx serves it and forwards `/api/*` to the gateway).

### Option B: run locally without Docker

```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements-dev.txt
.\scripts\run_local.ps1
```

On macOS/Linux, use the shell script instead (Ctrl+C stops every service):

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
./scripts/run_local.sh
```

No Ollama on your machine? Point the services at a teammate's Ollama on the same network
(they run `OLLAMA_HOST=0.0.0.0 ollama serve`):

```bash
OLLAMA_BASE_URL=http://<teammate-ip>:11434 ./scripts/run_local.sh
```

### Quick test

```powershell
python scripts/smoke_test.py "electric vehicles"
```

### Automated tests

Unit tests cover news cleaning and de-duplication, the RSS backup feed, sentiment parsing,
gateway caching and error handling. They use a fake SLM, so they need neither Ollama nor
internet access:

```bash
.venv/bin/python -m pytest tests/unit -q
```

The Postman collection has test scripts on every request. Folder **1. No SLM needed** checks
health, validation and news-service; folder **2. Needs Ollama** checks the full digest (5 bullets,
a valid label and phrase on each, all three agent steps, cache hit and the failure case). Run it in
Postman with *Run collection*, or from the command line:

```bash
npx newman run postman/news-digest.postman_collection.json
```

---

## API

`POST http://localhost:8100/api/digest`

```json
{ "topic": "electric vehicles" }
```

Response (shortened):

```json
{
  "topic": "electric vehicles",
  "message": "ok",
  "mode": "agent",
  "overall_sentiment": "positive",
  "digest": [
    { "bullet": "...", "sentiment": "positive", "phrase": "..." }
  ],
  "headlines": [ { "title": "...", "source": "...", "link": "..." } ],
  "steps": [
    { "tool": "fetch_news", "called_by": "agent", "detail": "topic='electric vehicles', 10 headlines" },
    { "tool": "summarize_headlines", "called_by": "agent", "detail": "5 bullets" },
    { "tool": "tag_sentiment", "called_by": "agent", "detail": "overall=positive" }
  ],
  "latency_ms": 8421,
  "cached": false
}
```

**Graceful fallback:** a topic with no news (e.g. `"qwxzplk"`) returns `digest: []` and
`message: "I couldn't find any recent news on that topic..."` instead of made-up content.

**Errors:** every failure returns a JSON `detail` instead of crashing.

| Situation | Status | `detail` |
|---|---|---|
| `topic` missing or shorter than 2 characters | `422` | FastAPI validation error |
| Ollama stopped | `503` | `SLM unavailable: [Errno 61] Connection refused (from /summarize)` |
| agent-service down | `503` | `agent-service is unreachable` |
| Every RSS feed down (news-service) | `502` | `RSS feed unavailable: ...` |

`GET http://localhost:8100/api/health` reports each service and Ollama as `up`, `down` or
`error <code>`, with `status: "ok"` only when all of them are up:

```json
{ "status": "degraded", "gateway": "up",
  "services": { "agent-service": "up", "news-service": "up", "summarizer-service": "up",
                "sentiment-service": "up", "ollama": "down" } }
```

The Postman collection is in [`postman/news-digest.postman_collection.json`](postman/news-digest.postman_collection.json).

### news-service sample output (DoD 1)

`GET http://localhost:8102/news?topic=electric vehicles&limit=5`, live on 26 Nov 2026 (links
omitted here; full response in [`docs/samples/dod1-news-electric-vehicles.json`](docs/samples/dod1-news-electric-vehicles.json)):

| # | title | source | published |
|---|---|---|---|
| 1 | Suzuki Ignis Returns As Small Electric Car - 26 kWh, 90 hp, 3.6m, 1080 Kg | RushLane | Wed, 25 Nov 2026 10:43 GMT |
| 2 | EVs reach record 31% share of global passenger vehicle sales | Team-BHP | Thu, 26 Nov 2026 06:14 GMT |
| 3 | Ultraviolette breaks ground on ₹779 crore Hosur factory, targets 2.5 lakh units annually | ET Auto | Thu, 26 Nov 2026 10:48 GMT |
| 4 | How EV charging infrastructure in India can scale sustainably | EY | Thu, 26 Nov 2026 11:16 GMT |
| 5 | Robots could be doing household chores in just 1-2 years, Chinese EV firm says | CNBC | Thu, 26 Nov 2026 07:30 GMT |

How the feed is cleaned:

- **HTML and entities stripped**, whitespace collapsed (`<b>EVs</b> &amp; batteries` → `EVs & batteries`).
- **Source suffix removed:** Google News titles arrive as `Headline - Source`; the source moves to its own field.
- **Exact duplicates dropped** (case-insensitive).
- **Near-duplicates dropped:** the same story from two outlets is kept once. Titles are compared on
  their content words (topic words and stopwords ignored); 60% overlap counts as the same story. In a run on
  26 Nov, Business Standard's *"Ultraviolette breaks ground on ₹779 crore electric vehicle plant in
  Hosur"* was dropped as a repeat of ET Auto's *"Ultraviolette breaks ground on ₹779 crore Hosur
  factory, targets 2.5 lakh units annually"*.
- **Backup feed:** if Google News fails or rate-limits (HTTP 429), Bing News RSS is used. Results are
  cached for 2 minutes.

---

## Real sample outputs (DoD 3 and DoD 5)

Three live queries through `POST /api/digest` on 26 Nov 2026 (Llama-3.2-3B on an RTX 4060 laptop).
All 10 test topics and their results are in [`tests/test-topics.md`](tests/test-topics.md).

#### Electric vehicles · mode `agent` · overall **positive** · 36.4 s

| # | Bullet | Sentiment | Supporting phrase |
|---|---|---|---|
| 1 | Electric vehicles have reached a record 31% share of global passenger vehicle sales, according to a recent report. | positive | "record 31% share" |
| 2 | Chinese EV firm predicts that robots could be doing household chores in just 1-2 years. | neutral | "1-2 years" |
| 3 | Suzuki is set to launch its Ignis EV in Europe by summer 2027. | neutral | "set to launch" |
| 4 | Royal Enfield has signed a ₹1,000 crore MoU with the Tamil Nadu government to expand its EV business. | positive | "expand its EV business" |
| 5 | India is witnessing a surge in electric vehicle adoption, with several companies, including Hindustan Zinc and IIT Madras, working on EV prototypes. | positive | "surge in electric vehicle adoption" |

Agent steps: `fetch_news` (agent) → `summarize_headlines` (agent) → `tag_sentiment` (agent). [Full response](docs/samples/digest-01-electric-vehicles.json)

#### Climate change · mode `agent` · overall **negative** · 31.4 s

| # | Bullet | Sentiment | Supporting phrase |
|---|---|---|---|
| 1 | COP31 reveals that climate risks outpace global action, according to the UN Chief. | negative | "climate risks outpace global action" |
| 2 | Climate change is causing deforestation and habitat loss for certain species, including a colorful bird. | negative | "habitat loss" |
| 3 | The peregrine falcon's habitat could expand by 74% due to climate change. | neutral | "expand by 74%" |
| 4 | Global warming is accelerating faster than ever recorded, scientists confirm. | negative | "accelerating faster than ever recorded" |
| 5 | Climate change is a growing health emergency, according to the Lancet Countdown. | negative | "growing health emergency" |

Agent steps: `fetch_news` (agent) → `summarize_headlines` (agent) → `tag_sentiment` (agent). [Full response](docs/samples/digest-04-climate-change.json)

#### Stock market · mode `agent+fallback` · overall **positive** · 21.4 s

| # | Bullet | Sentiment | Supporting phrase |
|---|---|---|---|
| 1 | The Indian stock market closed 400 points higher, with tech shares leading the rally. | positive | "400 points higher" |
| 2 | The US stock market saw a mixed day, with the Dow rising and the Nasdaq falling due to an AI selloff. | neutral | "mixed day" |
| 3 | The Dow made a stunning rebound, wiping out a 1,100-point loss from the previous day. | positive | "stunning rebound" |
| 4 | The NSE surpassed Deutsche Boerse and the London Stock Exchange to become the third-largest stock exchange by market cap. | positive | "The NSE surpassed Deutsche Boerse" |
| 5 | The NSE shares hit a record high, with the market valuation reaching Rs 5.88 lakh crore. | positive | "record high" |

Agent steps: `fetch_news` (agent) → `summarize_headlines` (fallback) → `tag_sentiment` (fallback). [Full response](docs/samples/digest-03-stock-market.json)

Here the agent stopped after fetching the news, and the **deterministic fallback** completed the
remaining two steps. The user still gets a full digest, and `mode` and `steps` show exactly what happened.

#### Failure case: no news for the topic

`POST /api/digest` with `{"topic": "qwxzplk"}` returns `200` with no invented content:

```json
{
  "topic": "qwxzplk",
  "message": "I couldn't find any recent news on that topic. Try a broader or different keyword.",
  "digest": [],
  "steps": [ { "tool": "fetch_news", "called_by": "agent", "detail": "topic='qwxzplk', 0 headlines" } ],
  "cached": false
}
```

### Postman run (DoD 4)

The full collection passes: **12 requests, 48 assertions, 0 failures** (newman, 26 Nov 2026).
Full report: [`docs/samples/postman-newman-run.txt`](docs/samples/postman-newman-run.txt).

---

## Definition of Done tracker

| DoD | Marks | Requirement | Where | Status |
|---|---|---|---|---|
| 1 | 3 | RSS data loaded, cleaned, de-duplicated (show sample output) | `news-service` · [sample output](#news-service-sample-output-dod-1) | ✅ |
| 2 | 3 | SLM loads locally and answers a test prompt | Ollama + `summarizer-service` · [screenshot](docs/screenshots/dod2-ollama-test-prompt.png) | ✅ |
| 3 | 5 | Agent fetches live headlines via the tool, writes a 5-bullet digest, tags sentiment with a phrase per bullet | `agent-service` · [10/10 test topics pass](tests/test-topics.md) | ✅ |
| 4 | 5 | REST API microservice tested in Postman | `gateway` + collection · [48/48 assertions pass](docs/samples/postman-newman-run.txt) | ✅ |
| 5 | 4 | README + 5-min demo: setup, 3 real queries, 1 failure case | this file · [real outputs](#real-sample-outputs-dod-3-and-dod-5) | ✅ |

---

## Work split and Git workflow

| | Krish | Ronit |
|---|---|---|
| **Services owned** | `agent-service` (agent loop, fallback, step trace) and `summarizer-service` (digest prompt) | `news-service` (RSS fetch, cleaning, backup feed) and `sentiment-service` (label and phrase prompt) |
| **Platform** | Docker Compose, health checks, `.env` config | `gateway` (routing, cache, aggregated health) and Postman collection |
| **DoD lead** | DoD 2 (3 marks) and DoD 3 (5 marks) = 8 | DoD 1 (3 marks) and DoD 4 (5 marks) = 8 |
| **DoD 5 (4 marks, shared)** | Setup section, architecture diagram, failure case | API section, Postman screenshots, sample outputs |
| **Test topics** ([sheet](tests/test-topics.md)) | Topics 1–5 | Topics 6–10 |
| **Demo** | Parts 1 and 3 (architecture, live agent queries) | Parts 2 and 4 (startup and health, failure case) |

Each member must be able to explain **their own services in the viva**, and know at a high level how
the other member's services work.

- `main` always works; never push broken code to it.
- Work on a branch per task, e.g. `feature/news-service` or `feature/agent`.
- Open a pull request and have the other person review it before merging.

---

## Demo script (5 minutes)

1. **Architecture (1 min, Krish):** walk through the diagram and the services.
2. **Startup (30 s, Ronit):** run `docker compose up`, then open http://localhost:8105. The System
   dots in the top-right corner show every service and Ollama are up.
3. **Live queries on the web page (2.5 min, Krish):** click *electric vehicles* or *climate change*.
   Point out the highlighted phrases, the sentiment bar and "How the agent worked" (each tool chosen
   by the agent). Click the same topic again to show "0 ms (from cache)".
4. **Failure case and tests (1 min, Ronit):** type a nonsense topic to show the graceful message, then
   show the Postman collection run (48/48 assertions passed).
