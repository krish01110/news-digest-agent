# News Digest & Sentiment Agent


Give it a topic and it fetches live headlines, writes a 5-bullet digest, and tags each bullet
**positive / neutral / negative** with a supporting phrase. It runs on Google Gemini's
free tier by default (`gemini-3.5-flash-lite` for text, `gemini-embedding-001` for embeddings) and can
switch to OpenAI, or run fully locally on Ollama, with no code changes. An **agent** (LangGraph ReAct
loop) decides which microservice to call at each step.

The digest is built with **RAG (retrieval-augmented generation)**: articles are chunked, embedded and
stored in a **Qdrant vector database**, the most relevant passages are retrieved, and every bullet
carries a **citation** back to its source article. You can also **ask follow-up questions** about the
indexed news. The LLM is swappable (Gemini, OpenAI, any OpenAI-compatible server such as vLLM, local Ollama, or Anthropic),
and the stateless services scale horizontally behind a shared **Redis** cache.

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
    G --> K[(Redis<br/>shared cache + rate limit)]
    G -->|POST /api/ask| RG
    A -->|tool: fetch_news| N[news-service :8102<br/>RSS fetch + clean]
    A -->|tool: retrieve_context| RG[rag-service :8106<br/>chunk · embed · retrieve · answer]
    A -->|tool: summarize_headlines| S[summarizer-service :8103<br/>cited 5-bullet digest]
    A -->|tool: tag_sentiment| T[sentiment-service :8104<br/>label + phrase]
    RG --> N
    RG --> Q[(Qdrant<br/>vector database)]
    N --> R[(Google News / Bing RSS)]
    A -.-> O[(LLM · Gemini by default<br/>or OpenAI / Ollama / Anthropic)]
    S -.-> O
    T -.-> O
    RG -.-> O
```

| Service | Port | Responsibility | Key endpoint |
|---|---|---|---|
| `frontend` | 8105 | Web page for the demo (nginx); forwards `/api/*` to the gateway | `GET /` |
| `gateway` | 8100 | Single entry point, Redis caching, per-IP rate limiting, aggregated health | `POST /api/digest`, `POST /api/digest/stream`, `POST /api/ask`, `GET /api/trending`, `POST /api/translate`, `GET /api/health` |
| `agent-service` | 8101 | ReAct agent that plans and calls the other services as tools | `POST /digest`, `/digest/stream` |
| `news-service` | 8102 | Fetches live headlines from public RSS, cleans and de-duplicates them; finds trending topics | `GET /news?topic=`, `/trending` |
| `rag-service` | 8106 | Indexes articles in Qdrant (extract, chunk, embed), retrieves passages, answers questions with citations | `POST /ingest`, `/search`, `/ask` |
| `summarizer-service` | 8103 | SLM turns the retrieved passages into a 5-bullet digest with citations (no invented facts), and translates finished text into Hindi | `POST /summarize`, `/translate` |
| `sentiment-service` | 8104 | SLM tags each bullet's sentiment with a supporting phrase | `POST /sentiment` |
| `qdrant` | 6333 | Vector database (stores article chunks and their embeddings on a Docker volume) | |
| `redis` | – | Shared response cache and rate-limit counters, so gateway replicas agree | |

Every service is independent: its own code, dependencies, `Dockerfile` and health endpoint.
They communicate only over REST.

### How the agent works

The agent gets four tools, each a thin HTTP client for one microservice. Its system prompt tells
it the order (fetch → retrieve → summarize → tag), but the model itself picks and calls each tool. The tools
share per-request state, so the small model only decides *which* tool to call next and never has to
copy long text between calls. If the model skips a step, a **deterministic fallback** completes it.
The response's `steps` and `mode` fields show which steps the agent chose and which the fallback
ran, so the reasoning is visible in the demo.

### The RAG pipeline

```
RSS headlines ──► resolve link ──► download article ──► extract main text ──► chunk ──► embed ──► Qdrant
                                                                                                   │
topic query ──► embed query ──► similarity search (filtered by topic, max 2 chunks per article) ◄──┘
                                          │
                                          ▼
              summarizer: "use ONLY these numbered passages, cite [n]"  ──► bullets + citations
              /ask:       "answer ONLY from these passages, cite [n]"   ──► answer + citations
```

- **Ingestion** (`rag-service`): Google News links are decoded to the publisher URL, and the article is
  downloaded and reduced to its main text (trafilatura). Private and loopback addresses are blocked,
  including after redirects. Many publishers block bots, so every chunk is labelled `full_text` or
  `snippet` (headline plus the feed's description) and the UI shows which one it was.
- **Chunking:** sentence-aligned chunks of up to 700 characters with 120 characters of overlap.
- **Embeddings:** Google `gemini-embedding-001` by default; the provider is configurable. Each vector
  size gets its own Qdrant collection, so switching between the default models never mixes their vectors.
- **Idempotent:** a chunk's id is a hash of topic, link and position, so re-ingesting a topic stores
  nothing twice, and a topic that was already indexed is not downloaded again.
- **Retrieval:** cosine similarity in Qdrant, filtered to the topic, at most two chunks per article so
  the context covers several sources.
- **Citations:** the model is asked to mark each bullet with `[n]`. Markers are validated against the
  retrieved passages. When the model omits them or invents a number, the bullet is attributed to the
  passage that shares the most words with it, and a bullet that matches nothing gets no citation.
- **Graceful degradation:** if `rag-service` or Qdrant is down, the agent logs it and writes the digest
  from headlines only (`grounded: false`), so the product still works.
- **Question answering:** `POST /api/ask` retrieves passages and answers with `[n]` citations. If the
  passages don't contain the answer, the model is told to say so rather than guess.

---

## Setup

**Prerequisites:** Docker Desktop, a free [Gemini API key](https://aistudio.google.com/api-keys) (no billing
needed), and Python 3.11+ (only needed for local runs).

```powershell
copy .env.example .env
```

Open `.env` and set `GEMINI_API_KEY`. The file is ignored by git; never commit the key. Article text and
questions are sent to Google, which may use free-tier content to improve its products. The free tier limits
requests per minute and per day ([your limits](https://aistudio.google.com/rate-limit)).

**No key, or want it offline?** Use [Ollama](https://ollama.com/download): run `ollama pull llama3.2:3b` and
`ollama pull nomic-embed-text`, then set `LLM_PROVIDER=ollama` and `EMBEDDING_PROVIDER=ollama` in `.env`.

### Option A: Docker Compose (recommended for the demo)

```powershell
docker compose up --build
```

Then open **http://localhost:8105** for the web page, or http://localhost:8100/docs for the API.
The page follows each run live: `POST /api/digest/stream` sends every agent step as Server-Sent Events
(`step_started`, `step_finished` with partial results, then `result` or `error`).
The suggested topics come from `GET /api/trending`: the phrases several outlets share in today's top
Google News stories, found without a model call and refreshed every 10 minutes.
The page has a dark mode and a Hindi version. Digests are always written, cited and mood-checked in English;
`POST /api/translate` then translates the finished text in one model call, rejects any translation that loses
a `[n]` citation, and caches each text for a day.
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

Both scripts read `.env`. Without a Qdrant server, `rag-service` keeps its index in memory, so it is
rebuilt after a restart.

### Quick test

```powershell
python scripts/smoke_test.py "electric vehicles"
```

### Automated tests

Unit tests cover news cleaning and de-duplication, the RSS backup feed, sentiment parsing,
gateway caching, rate limiting and error handling, the RAG pipeline (chunking, idempotent ingestion,
retrieval, citations, question answering, the URL safety guard), citation attribution in the
summarizer, the swappable-LLM factory, and the agent's tool order, its fallback and its RAG outage
handling. They use a fake LLM, an in-memory Qdrant and hashed embeddings (and a local stand-in for the
Gemini and OpenAI APIs), so they need no API key, Ollama or internet access:

```bash
.venv/bin/python -m pytest tests/unit -q
```

The Postman collection has test scripts on every request. Folder **1. No SLM needed** checks
health, validation and news-service; folder **2. Needs the model** checks the full digest (5 bullets,
a valid label and phrase on each, all four agent steps, cache hit and the failure case). Run it in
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
  "grounded": true,
  "digest": [
    { "bullet": "...", "sentiment": "positive", "phrase": "...",
      "citations": [ { "n": 2, "title": "...", "source": "...", "link": "..." } ] }
  ],
  "passages": [ { "n": 1, "title": "...", "source": "...", "link": "...",
                  "content_type": "full_text", "score": 0.71, "text": "..." } ],
  "headlines": [ { "title": "...", "source": "...", "link": "..." } ],
  "steps": [
    { "tool": "fetch_news", "called_by": "agent", "detail": "topic='electric vehicles', 10 headlines" },
    { "tool": "retrieve_context", "called_by": "agent", "detail": "6 passages (4 from full article text), 31 new chunks indexed" },
    { "tool": "summarize_headlines", "called_by": "agent", "detail": "5 bullets, 5 cited to retrieved passages" },
    { "tool": "tag_sentiment", "called_by": "agent", "detail": "overall=positive" }
  ],
  "latency_ms": 8421,
  "cached": false
}
```

`POST http://localhost:8100/api/ask` answers a question from the indexed news (the topic is indexed on
the first question, or when a digest was built for it):

```json
{ "question": "What is holding back EV adoption?", "topic": "electric vehicles" }
```

```json
{
  "answer": "Resale value, battery replacement costs and charging infrastructure [1][3].",
  "citations": [ { "n": 1, "title": "...", "source": "...", "link": "..." } ],
  "passages": [ { "n": 1, "text": "...", "score": 0.74, "content_type": "full_text" } ],
  "latency_ms": 4210, "cached": false
}
```

**Graceful fallback:** a topic with no news (e.g. `"qwxzplk"`) returns `digest: []` and
`message: "I couldn't find any recent news on that topic..."` instead of made-up content.

**Errors:** every failure returns a JSON `detail` instead of crashing.

| Situation | Status | `detail` |
|---|---|---|
| `topic` missing or shorter than 2 characters | `422` | FastAPI validation error |
| No API key configured | `503` | `GEMINI_API_KEY is not set. Add it to .env, then run: docker compose up -d` |
| Model provider down, key rejected or quota used up | `503` | `SLM unavailable: ...` with the provider's reason (API keys are removed from it) |
| agent-service down | `503` | `agent-service is unreachable` |
| Every RSS feed down (news-service) | `502` | `RSS feed unavailable: ...` |
| More than `RATE_LIMIT_PER_MINUTE` requests from one IP | `429` | `Rate limit exceeded ...` (with `Retry-After`) |
| Qdrant or embedding model down during `/api/ask` | `503` | `SLM or vector store unavailable: ...` (digests still work, from headlines only) |

`GET http://localhost:8100/api/health` reports each service, Redis and the model provider (`gemini`, `openai` or `ollama`)
as `up`, `down` or `error <code>` (for Gemini and OpenAI also `no API key` or `invalid API key`), with `status: "ok"` only when all of them are up:

```json
{ "status": "degraded", "gateway": "up", "llm_provider": "gemini", "cache": "redis",
  "services": { "agent-service": "up", "news-service": "up", "summarizer-service": "up",
                "sentiment-service": "up", "rag-service": "up", "gemini": "invalid API key", "redis": "up" } }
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

The original collection passed **12 requests, 48 assertions, 0 failures** (newman, 26 Nov 2026), before RAG was added.
Full report: [`docs/samples/postman-newman-run.txt`](docs/samples/postman-newman-run.txt).

The collection has since been extended to 15 requests for the RAG flow (four agent tools, grounded and
cited digests, retrieved passages as evidence, `rag-service` search, `POST /api/ask`, and validation
of a too-short question). Every new assertion was checked against the live stack, but the full
collection has **not been re-run end to end in Postman or newman since the change**, so its pass count
should be refreshed before it is quoted.

---

## Scaling and configuration

**Swap the LLM** without touching code. Everything that calls a model goes through one factory
(`llm.py`), selected by environment variables in `.env`:

| `LLM_PROVIDER` | Talks to | Extra settings |
|---|---|---|
| `gemini` (default) | Google Gemini, free tier available | `GEMINI_API_KEY` |
| `openai` | OpenAI, or any compatible server: **vLLM**, Groq, Together, LM Studio | `OPENAI_API_KEY`; `OPENAI_BASE_URL` for other servers |
| `ollama` | Ollama on the host (local GPU), free and offline | `OLLAMA_BASE_URL` |
| `anthropic` | Claude via the Anthropic API | `ANTHROPIC_API_KEY`, `LLM_EXTRAS=langchain-anthropic` (then rebuild) |

`MODEL_NAME` is optional; left empty, each provider uses its default model. The embedding model is selected
the same way (`EMBEDDING_PROVIDER`: `gemini`, `openai`, `ollama` or `hash`; `EMBEDDING_MODEL`).

Gemini is called through Google's own client, not its OpenAI-compatible endpoint: Gemini 3 and later reject
an agent's tool calls unless each step's "thought signature" is sent back, and that client handles it.
Hosted models label the sentiment of all five bullets in one call, to stay within free-tier request limits;
the local 3B model still labels them one at a time.

With OpenAI's own API the chat model runs with `reasoning_effort: none`: OpenAI's current models accept
tool calls on Chat Completions, and `temperature`, only in that mode.

**Scale out** the stateless services. `docker-compose.scale.yml` removes their fixed host ports so
replicas can coexist; Docker DNS spreads requests across them (nginx re-resolves the gateway address),
and Redis keeps the digest cache and rate-limit counters consistent across gateway replicas:

```powershell
docker compose -f docker-compose.yml -f docker-compose.scale.yml up -d --build `
  --scale gateway=2 --scale agent-service=3 --scale summarizer-service=2 --scale sentiment-service=2
```

Use the web page (http://localhost:8105) in this mode; the gateway is no longer published on 8100.

What makes this safe to scale:

- No service keeps request state in memory: digests, answers and rate limits live in Redis, and indexed
  articles live in Qdrant (a Docker volume that survives restarts).
- Ingestion is idempotent, so two replicas indexing the same topic cannot create duplicates.
- Redis or Qdrant being down degrades the feature (per-process cache, headlines-only digests) instead of
  failing requests.
- The LLM is the real bottleneck (20–50 s per new digest on one local 3B model). More replicas help only
  when the model server behind them serves parallel requests, as hosted models and vLLM do.

### Measured results with Gemini (22 Dec 2026, free tier)

| What | Result |
|---|---|
| One digest, `electric vehicles`, nothing indexed yet | `agent` mode, 5/5 bullets cited, 34 s; a follow-up `/api/ask` answered with citations in 4 s |
| 4 different new topics at once (one copy of each service) | all `200`, all 20 bullets cited, 79 s wall time; 3 ran fully in `agent` mode, 1 had its last step done by the fallback |
| Unit tests | 120 pass (no API key, Ollama, internet or Docker needed) |

**Free-tier limits are the constraint.** `gemini-3.5-flash-lite` allowed 15 requests a minute, and one new
digest makes about 6, so roughly two new digests a minute; embeddings have their own cap. When a limit is
hit, the services wait as long as Google asks (up to 60 s) and retry, so a busy minute means slower
digests. Past that, the digest falls back to headlines only (not cached) or returns a short "try again"
error. Cached digests cost nothing.

### Measured results with local Ollama (21 Dec 2026, Llama-3.2-3B on an RTX 4060 laptop)

| What | Result |
|---|---|
| RAG digests, 5 topics, uncached | 5/5 ran fully in `agent` mode, 5/5 grounded, every bullet cited; 27–47 s each |
| Ingestion, `electric vehicles` | 10 headlines → 7 full articles + 3 snippets → 38 chunks in 8.9 s; a second ingest stored 0 new chunks |
| 4 concurrent digests over 2 gateways, 3 agents, 2 summarizers, 2 sentiment services | all `200`, all grounded and cited, spread across the replicas; 157 s wall time, about the same as running them one after another, because one local Ollama serves one request at a time |
| Real embeddings (`nomic-embed-text`) | retrieved passages score about 0.69–0.71 similarity (the built-in hash stand-in gave about 0.1); `electric vehicles` ran in `agent` mode, 5/5 bullets cited, 56 s cold; "Which bank reported a cybersecurity incident?" is answered with the bank named and cited |
| Rate limit | 70 requests in a minute → the first 60 succeed, the rest get `429` with `Retry-After` |
| No embedding model pulled | digest still completes from headlines (`grounded: false`) and the step says why |

The concurrency row is the honest limit of a single laptop GPU: the architecture scales out, but
throughput only grows when the model server does too (a hosted model or a vLLM endpoint via `LLM_PROVIDER=openai`).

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
2. **Startup (30 s, Ronit):** run `docker compose up`, then open http://localhost:8105. The status line
   in the top-right corner says all services are up; click it to see each one and the model provider.
3. **Live queries on the web page (2.5 min, Krish):** click a trending topic.
   Watch the service map light up as the agent calls each tool, then point out the highlighted phrases,
   the source beside each point and the timings behind the Live system button. Ask for the same topic again to show "from cache".
4. **Failure case and tests (1 min, Ronit):** type a nonsense topic to show the graceful message, then
   show the Postman collection run (48/48 assertions passed).
