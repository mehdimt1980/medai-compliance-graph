#!/usr/bin/env bash
# Rebuild the whole graph from committed files, without network access to EU sources and
# without any LLM API key: parsed regulation texts (data/processed/), the extraction and
# judging answers produced by Claude Code agents (data/agent/), the synthetic technical file
# and the curated application rules. Replayed answers pass the same validation as live ones.
#
# Needs: a running, empty Neo4j (docker compose up -d) and `uv sync --extra embeddings`.
# The embedding model (intfloat/multilingual-e5-base) is downloaded once into models/.
set -euo pipefail
cd "$(dirname "$0")/.."

MODEL=claude-opus-5-5
run() { echo "+ cgraph $*"; uv run cgraph "$@"; }

run schema
run ingest -r ai_act --offline
run ingest -r mdr --offline
run law versions -r ai_act          # AI Act OJ original + consolidated, linked by NEXT_VERSION
run law versions -r mdr
run law rules                       # curated application dates, verified against stored text
run extract -r ai_act --answers data/agent/answers_ai_act.json --answers-model "$MODEL"
run extract -r mdr --answers data/agent/answers_mdr.json --answers-model "$MODEL"
run product load                    # synthetic technical file + assessments
run product embed
run product link-evidence --answers data/agent/answers_evidence.json --answers-model "$MODEL"
run product find-contradictions --answers data/agent/answers_contradiction.json \
  --answers-model "$MODEL"
# Neo4j's vector index is approximate (HNSW): after a rebuild a few candidate pairs near the
# cut-off can differ from the recorded run and have no recorded answer. Those are reported as
# failed and left unjudged; everything else is stored (clean-clone test: 157 of 160 pairs).
run product overlaps --answers data/agent/answers_overlap.json --answers-model "$MODEL" ||
  echo "NOTE: some overlap candidates had no recorded answer (approximate vector search)."
echo "Graph rebuilt. Next: uv run cgraph product gap-report, or uv run cgraph ui."
