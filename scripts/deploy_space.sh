#!/usr/bin/env bash
# Deploy the app to the Hugging Face Space (Docker SDK).
#
# Stages exactly what the Docker image needs — code, lockfile, prebuilt data
# artifacts (gitignored on GitHub) and the sample-answer cache — plus an HF README
# carrying the Space config header, then uploads it as one commit. HF rebuilds the
# image on every upload. Secrets are NOT uploaded: set them in the Space settings.
#
# Usage:  scripts/deploy_space.sh ["commit message"]
# Needs:  `uvx hf auth login` done once; data layer built (data/processed/*).
set -euo pipefail

SPACE="${SPACE:-shivananda15/eu-ai-act-graphrag}"
MESSAGE="${1:-Deploy $(git rev-parse --short HEAD)}"
ROOT="$(git rev-parse --show-toplevel)"
cd "$ROOT"

REGULATIONS="${REGULATIONS:-ai_act}"
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT

cp Dockerfile .dockerignore pyproject.toml uv.lock "$STAGE/"
cp -r src "$STAGE/src"
find "$STAGE/src" -name "__pycache__" -type d -prune -exec rm -rf {} +
mkdir -p "$STAGE/scripts"
cp scripts/package_data.py "$STAGE/scripts/"
cp -r regulations "$STAGE/"
python3 scripts/package_data.py "$STAGE" --regulation "$REGULATIONS"
sed -i "s/^ARG REGULATIONS=ai_act$/ARG REGULATIONS=$REGULATIONS/" "$STAGE/Dockerfile"

cat > "$STAGE/README.md" <<'EOF'
---
title: EU Regulations GraphRAG
emoji: ⚖️
colorFrom: blue
colorTo: indigo
sdk: docker
app_port: 7860
pinned: false
short_description: GraphRAG compliance assistant for EU regulations
---

# EU Regulations — GraphRAG Assistant

Ask compliance questions about EU regulations and get answers with article-level
citations. An agent routes each question to vector search, knowledge-graph traversal
(Neo4j), or both, and the UI shows the full trace of every step.

Source code, evaluation and write-up: https://github.com/shivananda-golle/eu-reg-graphrag

A portfolio project, not legal advice.
EOF

echo "uploading $(du -sh "$STAGE" | cut -f1) to spaces/$SPACE ..."
# --delete removes files from earlier deploys that no longer exist locally.
uvx hf upload "$SPACE" "$STAGE" . --repo-type space \
  --commit-message "$MESSAGE" \
  --delete "src/**" --delete "data/**"
echo "done: https://huggingface.co/spaces/$SPACE  (build logs: Settings -> Logs)"
