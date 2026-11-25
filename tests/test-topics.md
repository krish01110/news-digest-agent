# Test topics (DoD 3 and DoD 5 evidence)

Run each topic through `POST /api/digest`. Record the result and paste the real outputs for
3 of them into the README before the demo.

**Split equally:** Krish runs topics 1–5, Ronit runs topics 6–10, and each fills in their own rows.

| # | Topic | Headlines fetched | 5 bullets? | Sentiment + phrase on every bullet? | Mode | Notes |
|---|---|---|---|---|---|---|
| 1 | electric vehicles | | | | | |
| 2 | ISRO | | | | | |
| 3 | stock market | | | | | |
| 4 | climate change | | | | | |
| 5 | artificial intelligence | | | | | |
| 6 | cricket world cup | | | | | |
| 7 | monsoon | | | | | |
| 8 | startups India | | | | | |
| 9 | cybersecurity | | | | | |
| 10 | space exploration | | | | | |

## Failure case

| Topic | Expected | Actual |
|---|---|---|
| `qwxzplk` | `digest: []` and the "couldn't find any recent news" message | |
| Ollama stopped | `503` with "SLM unavailable" (no crash) | |
