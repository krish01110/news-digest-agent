# Test topics (DoD 3 and DoD 5 evidence)

Run each topic through `POST /api/digest`. Record the result and paste the real outputs for
3 of them into the README before the demo.

**Split equally:** Krish runs topics 1–5, Ronit runs topics 6–10, and each fills in their own rows.

| # | Topic | Headlines fetched | 5 bullets? | Sentiment + phrase on every bullet? | Mode | Notes |
|---|---|---|---|---|---|---|
| 1 | electric vehicles | 10 | ✅ 5 | ✅ all 5 (phrases quoted from the bullet) | `agent` | Overall **positive** (3 pos, 2 neu), 36.4 s. Bullet 2 (robots doing chores) is only loosely on-topic but comes from a real EV-firm headline. [output](../docs/samples/digest-01-electric-vehicles.json) |
| 2 | ISRO | 10 | ✅ 5 | ✅ all 5 | `agent` | Overall **positive** (3 pos, 2 neu). First run took 45.4 s (cold model load); this recorded run was a gateway cache hit (`cached: true`, 0 ms). [output](../docs/samples/digest-02-isro.json) |
| 3 | stock market | 10 | ✅ 5 | ✅ all 5 | `agent+fallback` | Overall **positive** (4 pos, 1 neu), 21.4 s. Agent called `fetch_news`, then stopped; the **fallback ran summarize + sentiment**. This shows the safety net working. [output](../docs/samples/digest-03-stock-market.json) |
| 4 | climate change | 10 | ✅ 5 | ✅ all 5 | `agent` | Overall **negative** (4 neg, 1 neu), 31.4 s. Labels match the headlines well. [output](../docs/samples/digest-04-climate-change.json) |
| 5 | artificial intelligence | 10 | ✅ 5 | ✅ all 5 | `agent` | Overall **neutral** (1 neg, 3 neu, 1 pos), 35.8 s. "Sounding the alarm on AI safety" was labelled neutral, which is arguably negative (a borderline label). [output](../docs/samples/digest-05-artificial-intelligence.json) |
| 6 | cricket world cup | 10 | ✅ 5 | ✅ all 5 | `agent` | Overall **positive** (1 pos, 4 neu), 37.8 s. Bullet 1 is about the 2015 World Cup: the feed returned an old match report, so the news is stale rather than invented. [output](../docs/samples/digest-06-cricket-world-cup.json) |
| 7 | monsoon | 10 | ✅ 5 | ✅ all 5 | `agent` | Overall **negative** (4 neg, 1 neu), 36.4 s. Labels fit well (rain deficit, crop losses, cyclone). [output](../docs/samples/digest-07-monsoon.json) |
| 8 | startups India | 10 | ✅ 5 | ✅ all 5 | `agent` | Overall **positive** (3 pos, 1 neg, 1 neu), 40.4 s. Mixed news correctly gets mixed labels. [output](../docs/samples/digest-08-startups-india.json) |
| 9 | cybersecurity | 10 | ✅ 5 | ✅ all 5 | `agent` | Overall **negative** (3 neg, 2 neu), 23.9 s. Labels fit well (exploits, breaches). [output](../docs/samples/digest-09-cybersecurity.json) |
| 10 | space exploration | 10 | ✅ 5 | ✅ all 5 | `agent` | Overall **positive** (3 pos, 2 neu), 36.9 s. Bullet 1 says the details are "not specified in the provided headline": the model admitted the headline was vague instead of inventing details. [output](../docs/samples/digest-10-space-exploration.json) |

**Summary (topics 1–10, run 26 Nov):** 10/10 produced a 5-bullet digest with a sentiment label and
a phrase quoted from the bullet on every bullet. 9/10 ran fully through the agent; 1/10 (stock
market) needed the fallback for 2 steps. Uncached time: 21–45 s (the first run after a restart is the slowest).

## Failure case

| Topic | Expected | Actual |
|---|---|---|
| `qwxzplk` | `digest: []` and the "couldn't find any recent news" message | ✅ `200`, `digest: []`, that message, `mode: fallback`, not cached (26 Nov) |
| Ollama stopped | `503` with "SLM unavailable" (no crash) | ✅ `503`, `SLM unavailable: [Errno 61] Connection refused (from /summarize)`; `/api/health` shows `ollama: down` (26 Nov) |
