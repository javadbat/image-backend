"""Sample REST client: one GET (``/health``) and one POST (``/sample``).

Run after starting the server::

    .venv\\Scripts\\python.exe client\\rest_client.py
"""

import json

import httpx

BASE_URL = "http://localhost:8000"


def main() -> None:
    # GET — health check
    health = httpx.get(f"{BASE_URL}/health", timeout=10)
    print("GET /health ->", health.status_code)
    print(json.dumps(health.json(), indent=2))

    # POST — sample echo
    payload = {"message": "hello from the REST client", "n": 42}
    sample = httpx.post(f"{BASE_URL}/sample", json=payload, timeout=10)
    print("POST /sample ->", sample.status_code)
    print(json.dumps(sample.json(), indent=2))


if __name__ == "__main__":
    main()
