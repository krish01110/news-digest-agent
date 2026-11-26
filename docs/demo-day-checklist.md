# Demo-day checklist

## 30 minutes before

- [ ] Laptop plugged in, Wi-Fi connected (the news feeds are live).
- [ ] **Docker Desktop** open and showing "Engine running".
- [ ] **Ollama** running (llama icon in the system tray).
- [ ] Stop other projects that use Docker ports (for example kaarigo), to free memory:
      `docker compose -p kaarigo stop`.
- [ ] Start the project:

```powershell
cd C:\Users\krish\OneDrive\Desktop\news-digest-agent
```

```powershell
docker compose up -d --build
```

- [ ] Open http://localhost:8100/api/health. Every service and `ollama` must say `"up"`.
- [ ] **Warm up the model** with one throwaway query, so the examiner never sees the slow
      first run (about 45 s cold, about 20–35 s warm):

```powershell
python scripts/smoke_test.py "weather"
```

- [ ] Open Postman with the collection imported, and these tabs in the browser:
  - http://localhost:8100/docs (gateway)
  - The README on GitHub (architecture diagram)

## During the demo (5 minutes)

| Time | Who | What to show |
|---|---|---|
| 0:00–1:00 | Krish | Architecture diagram: 5 services, the agent calls 3 of them as tools, Ollama runs locally |
| 1:00–1:30 | Ronit | `docker compose ps` (5 healthy containers), then `GET /api/health` |
| 1:30–4:00 | Krish | Postman: digest for *electric vehicles* → point at `steps` (agent picked each tool) and the phrases. Run it again → `cached: true`, `latency_ms: 0`. Then *climate change* (negative overall) |
| 4:00–5:00 | Ronit | Failure case `qwxzplk` → empty digest plus the graceful message. Mention the 48/48 Postman assertions and the 27 unit tests |

**Optional extra (if time allows):** run `docker compose logs -f agent-service` in a second window
during a query to show the agent's tool calls live.

## If something goes wrong

| Problem | Fix |
|---|---|
| A query takes over 60 s | It's probably the cold model. Wait, or show a cached topic and the saved outputs in the README |
| `ollama: down` in health | Open Ollama from the Start menu, wait 10 s, then refresh |
| `port is already allocated` | Another project is using the port: `docker ps`, then stop that project |
| No internet | Show the saved real outputs in the README and [`tests/test-topics.md`](../tests/test-topics.md) |
| A digest looks odd | Be honest: "a 3B model running locally; that's why we ground phrases and show the steps" |

## After

```powershell
docker compose down
```
