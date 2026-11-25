"""Quick end-to-end check through the gateway. Run after the services are up:

    python scripts/smoke_test.py "electric vehicles"
"""
import json
import sys
import urllib.request

GATEWAY = "http://localhost:8000"


def call(method: str, path: str, body: dict | None = None) -> dict:
    data = json.dumps(body).encode() if body else None
    req = urllib.request.Request(
        GATEWAY + path, data=data, method=method, headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=300) as resp:
        return json.loads(resp.read())


if __name__ == "__main__":
    topic = sys.argv[1] if len(sys.argv) > 1 else "artificial intelligence"

    print("Health:", json.dumps(call("GET", "/api/health")["services"], indent=2))

    result = call("POST", "/api/digest", {"topic": topic})
    print(f"\nTopic: {result['topic']}  |  mode: {result['mode']}  |  overall: {result['overall_sentiment']}")
    print(f"latency: {result.get('latency_ms')} ms  |  cached: {result.get('cached')}\n")
    for i, item in enumerate(result["digest"], 1):
        print(f"{i}. [{item['sentiment']}] {item['bullet']}\n   supporting phrase: \"{item['phrase']}\"")
    print("\nAgent steps:")
    for step in result["steps"]:
        print(f"  - {step['tool']} ({step['called_by']}): {step['detail']}")
    if not result["digest"]:
        print("\nFallback message:", result["message"])
