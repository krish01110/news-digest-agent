# Viva preparation

Split equally: each of you answers questions on **your own services** and on the **shared**
topics. Read the other person's section too, at least once.

---

## Shared: both must know

**Q: Why microservices instead of one app?**
Each step (fetching news, summarizing, tagging sentiment, agent orchestration, routing) is its own
service with its own code, dependencies, Dockerfile and `/health` endpoint. They talk only over
REST. So each one can be built, tested, scaled and replaced on its own. For example, we could swap
the sentiment model without touching news-service. In practice, the two of us also built different
services in parallel.

**Q: How do the services find each other?**
Docker Compose puts them on one network and gives each a DNS name (`news-service`,
`agent-service`, …). The URLs come from environment variables (`NEWS_SERVICE_URL`, etc.), so the
same code works in Docker and locally.

**Q: Why an SLM (Llama-3.2-3B) and not GPT-4?**
No API key, no cost per request, data stays on the laptop, and 3B parameters is enough for a narrow
task like summarizing 10 headlines. It runs on our RTX 4060 in about 20–35 s per full digest.

**Q: What is RAG here?**
We retrieve live context (headlines from RSS) at query time and give it to the model, which must
answer only from it ("Using ONLY the headlines below…"). That's retrieval-augmented generation
without a vector store, because the data is fresh each time rather than a fixed document set.

**Q: What is an agent, and where is it?**
An LLM in a loop that decides which tool to call next, sees the result, and repeats (the ReAct
pattern). Ours is in `agent-service`. It has 3 tools, `fetch_news`, `summarize_headlines` and
`tag_sentiment`, each an HTTP call to another microservice.

**Q: What does `docker compose up` actually do?**
It builds 5 images (one per Dockerfile), starts 5 containers, and waits for health checks in
dependency order: news, summarizer and sentiment first, then agent, then gateway.

**Q: Results from testing?**
10/10 topics gave a 5-bullet digest with a label and a phrase quoted from every bullet. 9/10 ran
fully through the agent; 1/10 used the fallback. Postman: 48/48 assertions. Unit tests: 27/27.

**Q: Biggest limitation?**
A 3B model sometimes skips a tool (hence the fallback), gives borderline labels ("sounding the alarm"
labelled neutral), and RSS can return stale stories. It's also about 20–35 s per uncached request.

---

## Krish: agent-service, summarizer-service, Docker Compose

**Q: Walk me through one request inside the agent.**
`run_digest(topic)` creates a per-request `state` dict and 3 tool functions. `create_agent`
(LangChain, built on LangGraph) gets the Ollama model, the 3 tools and a system prompt telling it
the order. The model emits tool calls; each tool calls a service over HTTP and stores the result in
`state`. When the model is done, we build the response from `state`.

**Q: Why do the tools share state instead of passing text?**
A 3B model is bad at copying 10 headlines accurately into the next tool's arguments. With shared
state, the model only decides *which* tool to call, and the data moves in Python. That makes the
agent much more reliable.

**Q: What if the model skips a step?**
After the agent loop, a **deterministic fallback** checks `state`: if there are no headlines it
fetches, if there are no bullets it summarizes, and if there's no sentiment it tags. Each step
records `called_by: agent` or `fallback`, and `mode` summarizes it. In our tests this happened once
(stock market).

**Q: What stops the agent looping forever?**
`recursion_limit: 12` on the graph. Any exception (limit hit, model error) is caught and the fallback
takes over.

**Q: How does the summarizer avoid making things up?**
The prompt says "Using ONLY the headlines… Do not invent facts", temperature is 0, and each headline
is passed with its source for context (this fixed "UK" being guessed for a European story). If the
model returns fewer than 5 bullets, we top up with real headlines rather than inventing.

**Q: How do you parse the bullets?**
We keep lines that start with a bullet marker (`-`, `*`, `•`, `1.`), which drops preambles like
"Here you go:", strip the marker, and take the first 5.

**Q: Why does Ollama run on the host, not in Docker?**
On the host it uses the GPU directly with no extra setup. Containers reach it through
`host.docker.internal:11434`.

**Q: What are the health checks?**
Each container runs a small Python request to its own `/health` every 10 s. `depends_on: condition:
service_healthy` makes the agent wait for its 3 tools, and the gateway wait for the agent.

---

## Ronit: news-service, sentiment-service, gateway, Postman

**Q: Where does the news come from?**
Google News RSS search (free, no key), with Bing News RSS as a backup. If Google errors, rate-limits
(HTTP 429) or returns nothing, we try Bing. Results are cached for 2 minutes per topic.

**Q: How is the data cleaned? (DoD 1)**
HTML tags and entities are stripped and whitespace collapsed. The " - Source" suffix moves into its own
field. Exact duplicates are dropped, and **near-duplicates** are dropped too: if 60% of a headline's
content words (ignoring stopwords and topic words) overlap a kept headline, it's the same story.

**Q: How does sentiment work?**
One SLM call per bullet in JSON mode, asking for `{"sentiment", "phrase"}`. We tolerate code fences or
extra text around the JSON. An unknown label becomes `neutral`. The phrase **must appear in the
bullet**; if the model paraphrased it, we use the bullet's opening words instead. The overall label
is the majority of positive versus negative.

**Q: What does the gateway do?**
It's the single public entry point: it forwards `POST /api/digest` to the agent, caches successful
digests for 5 minutes (`cached: true`, about 0 ms), passes errors through as JSON, and
`/api/health` checks all 4 services plus Ollama in parallel.

**Q: Why not cache empty results?**
"No news" might be temporary, so caching it would hide news that appears a minute later.

**Q: What do the Postman tests check? (DoD 4)**
12 requests, 48 assertions: health, input validation (422s), news-service output, the full digest
(5 bullets, a valid label and phrase each, all 3 agent steps), a cache hit, the failure case, and
sentiment-service directly.

**Q: What do the unit tests cover?**
27 pytest tests with a fake SLM and no network: news cleaning and de-duplication, the backup feed,
sentiment JSON parsing and phrase grounding, and gateway caching and errors.
