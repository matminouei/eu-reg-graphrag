#!/usr/bin/env bash
# Build and verify both configurations without loading .env or calling external APIs.
set -euo pipefail
for scope in ai_act all; do
  tag="eu-reg-graphrag:test-$scope"
  docker build --build-arg "REGULATIONS=$scope" -t "$tag" .
  docker run --rm --network none "$tag" sh -ec '
    python -m src.app.health
    python -m src.retrieval.search "What does Article 6 cover?"
    python -c "from src.regulations import enabled; from pathlib import Path; assert {p.parent.name for p in Path(\"data/processed\").glob(\"*/manifest.json\")} == set(enabled())"
    streamlit run src/app/streamlit_app.py --server.headless=true --server.port=7860 --server.address=127.0.0.1 &
    pid=$!
    trap "kill $pid" EXIT
    python -c "
import time, urllib.request
for i in range(30):
    try:
        assert urllib.request.urlopen(\"http://127.0.0.1:7860/_stcore/health\",timeout=2).status == 200
        break
    except OSError:
        time.sleep(1)
else:
    raise RuntimeError(\"Streamlit did not start\")
"
  '
done
