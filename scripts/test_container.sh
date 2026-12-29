#!/usr/bin/env bash
# Build and verify both configurations without loading .env or calling external APIs.
set -euo pipefail
for scope in ai_act all; do
  tag="eu-reg-graphrag:test-$scope"
  if [[ "$scope" == all ]]; then
    docker build -t "$tag" .
  else
    docker build --build-arg "REGULATIONS=$scope" -t "$tag" .
  fi
  [[ $(docker image inspect --format '{{range .Config.Env}}{{println .}}{{end}}' "$tag" | grep '^REGULATIONS=') == "REGULATIONS=$scope" ]]
  docker run --rm --network none "$tag" sh -ec '
    python -m src.app.health
    python -m src.retrieval.search "What does Article 6 cover?"
    python -c "from src.regulations import enabled; from pathlib import Path; assert {p.parent.name for p in Path(\"data/processed\").glob(\"*/manifest.json\")} == set(enabled())"
    python -c "
from src.agent.agent import graph_node, hybrid_node
from src.regulations import enabled
scope = enabled()
query = \"CRA Article 12(1)\" if \"cra\" in scope else \"Article 6\"
for node in (graph_node, hybrid_node):
    result = node(dict(query=query, scope=scope))
    assert not result[\"trace\"][\"retrieve\"].get(\"fallback\")
    assert any(p.get(\"via_reference\") for p in result[\"passages\"])
    if len(scope) > 1:
        assert any(p.get(\"external\") and p[\"provision_id\"].endswith(\":art_15\") for p in result[\"passages\"])
    print(node.__name__, query, \"passed\")
"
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
