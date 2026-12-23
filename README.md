# EU AI Act GraphRAG

Ask a question about the [EU AI Act on EUR-Lex](https://eur-lex.europa.eu/legal-content/EN/TXT/HTML/?uri=CELEX:32024R1689) and inspect the passages behind the answer. The Streamlit app shows how the agent chose a search method, which provisions it found, and exactly what text it sent to the language model.

For example, ask **“What makes an AI system high-risk?”** Semantic search can find paragraphs about high-risk systems. A paragraph in Article 6 also points to Annex III. The graph records that link, so retrieval can bring the annex into the answer even when its wording differs from the question.

This project covers one English-language snapshot of the Act. Check citations against the official text before relying on an answer. This is a learning project and does not provide legal advice.

[Setup](#run-locally) · [Docker](#run-with-docker) · [Build scripts](#how-the-data-is-built) · [Query flow](#how-a-question-becomes-an-answer) · [Evaluation](#evaluation) · [Troubleshooting](#troubleshooting)

See the [multi-regulation implementation plan](docs/multi_regulation_plan.md) for the proposed CRA integration, migration steps, and acceptance tests.

## System overview

The **build phase** turns the same document into two searchable representations. The **query phase** uses one or both to collect evidence before generating an answer.

```text
EUR-Lex HTML
    │ parse_ai_act.py
    ▼
ai_act.json
    ├── build_graph.py ────────────────────────────► Neo4j
    │                                                structure and cross-references
    └── chunk.py ──► ai_act_chunks.jsonl
                        │ embed_corpus.py
                        ▼
                     embeddings.npy
                        │ index.py reads both JSONL and vectors
                        ▼
                     local Qdrant

Question ──► agent ──┬── vector ──► Qdrant
                     ├── graph ───► Neo4j
                     └── hybrid ──► Qdrant + Neo4j
                                         │
                              passages with citations
                                         ▼
                              Groq ──► answer + trace
```

The connection between the stores is **`node_id`**. A chunk has a unique `chunk_id` for search and a `node_id` for looking up its source in Neo4j. Several chunks can point to the same paragraph or annex. This lets a small passage match a question and lead the agent back to the wider provision.

## Run locally

Run all commands from the repository root. The project uses Python 3.12, `uv`, and CPU embeddings. Qdrant runs inside the Python process. You only need a separate database for Neo4j.

### 1. Install dependencies and configure services

```bash
uv sync
```

Create or edit `.env` in the project root. Keep existing credentials if you already have them. Use one unquoted `KEY=value` per line so the same file works with Docker.

```dotenv
GROQ_API_KEY=replace_with_your_key
NEO4J_URI=neo4j+s://your-instance.databases.neo4j.io
NEO4J_USERNAME=neo4j
NEO4J_PASSWORD=replace_with_your_password
```

| What you want to do | What you need |
|---|---|
| Parse, embed, and search locally | The HTML file and network access for the first embedding model download. No LLM key is needed. |
| Generate live answers | A Groq key. Vector-only generation works without Neo4j. |
| Use graph or hybrid retrieval | A populated Neo4j database. Initial setup creates constraints, writes nodes and relationships, and creates a full-text index. |
| Export traces | Optionally set `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, and `LANGFUSE_BASE_URL` for your project. Leave the public key unset to disable export. |

[config.py](src/config.py) reads three optional model overrides. The repository defaults are `GEN_MODEL=openai/gpt-oss-120b` for answers, `ROUTER_MODEL=openai/gpt-oss-20b` for routing and follow-ups, and `JUDGE_MODEL=qwen/qwen3.8-27b` for evaluation. Its `reasoning_kw()` selects parameters for each model family. Check model availability on your account if a call fails.

Live requests send the question and selected excerpts to Groq. Follow-ups may also send recent conversation history. Enabling Langfuse exports queries, answers, citations, and performance data. Keep secrets out of Git and avoid sensitive information in demo questions.

### 2. Download and parse the Act

The raw HTML and generated files are excluded from Git. On a fresh checkout, download the **English HTML** for CELEX `32024R1689`. Skip the download if you already have the correct file.

```bash
mkdir -p data/raw data/processed
curl -fL 'https://eur-lex.europa.eu/legal-content/EN/TXT/HTML/?uri=CELEX:32024R1689' \
  -o data/raw/ai_act_32024R1689.html
uv run python -m src.ingestion.parse_ai_act
uv run pytest -q tests/test_corpus.py
```

Check the parser summary before continuing. The reference corpus has **113 articles, 519 paragraphs, 180 recitals, and 13 annexes**. The tests also derive chunks and references in memory, so you can catch a bad download before spending time on embeddings.

### 3. Build the two indexes

Both branches start from `data/processed/ai_act.json`. You can build them independently.

**Vector search** works locally. Run these commands in order.

```bash
uv run python -m src.retrieval.chunk
uv run python -m src.retrieval.embed_corpus
uv run python -m src.retrieval.index
uv run python -m src.retrieval.search "What is a provider?"
```

Embedding is the slowest step. If interrupted, rerun `embed_corpus` with the same input until it prints `DONE`. The search command should print ranked passages and citations without calling Groq.

**Graph search** uses the database named by your connection settings. Skip the build if it already contains this corpus. For a vector-only setup, skip this entire block.

```bash
uv run python -m src.check_neo4j
uv run python -m src.graph.build_graph
uv run python -m src.retrieval.graph_search "What does Article 6 refer to?"
```

The last command ensures the `nodeText` full-text index exists and prints the starting nodes and retrieved context. Run it before using the standalone hybrid command on a new database. The agent also ensures this index exists when it connects.

### 4. Check the system and start the app

```bash
uv run python -m src.app.health
uv run python -m src.agent.agent "What makes an AI system high-risk?"
uv run streamlit run src/app/streamlit_app.py
```

Open the URL printed by Streamlit, usually [localhost:8501](http://localhost:8501). Choose **Auto** or force a retrieval method. Expand the trace to inspect the evidence. To test live generation, type a question outside the five cached examples.

Stop Streamlit with Ctrl+C before running another local process that opens the same Qdrant directory. Embedded Qdrant locks its storage folder.

## Run with Docker

Build the processed files on the host first. The [Dockerfile](Dockerfile) copies them into the image. It does not download the Act, parse it, embed the corpus, or populate Neo4j. You can skip the host-side Qdrant indexing step if you only run the app in Docker.

```bash
ls -lh data/processed/ai_act.json data/processed/ai_act_chunks.jsonl \
  data/processed/embeddings.npy data/cache/sample_answers.json

docker build -t eu-reg-graphrag .
docker run --rm -p 127.0.0.1:7860:7860 --env-file .env eu-reg-graphrag
```

Open [localhost:7860](http://localhost:7860). The command binds the published port to the local machine. The container listens on `0.0.0.0:7860` internally.

- **Build** — The image installs locked dependencies, copies `src/`, the three processed files and `data/cache/`, and downloads the embedding model as a non-root user. [.dockerignore](.dockerignore) excludes `.env`, raw HTML, and the host Qdrant store.
- **Startup** — `src.app.health` creates the missing Qdrant collection from the packaged data and prints dependency checks. The shell then launches Streamlit even if the check exits unsuccessfully. Inspect the logs for failures.
- **Liveness** — Docker probes `/_stcore/health`. This indicates that Streamlit responds. Check the sidebar separately for Neo4j, Groq, tracing, and index status.
- **Restart** — With `--rm`, the container's local index disappears on exit. A new container recreates it. Rebuild the image when code, processed data, or sample answers change.

## How the data is built

Each linked filename opens its implementation. The inspection scripts print diagnostics and can be skipped during a normal build. To run a Python module, convert the path to dots and drop `.py`. For example, `src/graph/inspect_refs.py` runs as `uv run python -m src.graph.inspect_refs`.

### Ingestion

| Script | What it reads and does |
|---|---|
| [inspect_structure.py](src/ingestion/inspect_structure.py) | Scans raw HTML tags, classes, and IDs. Start here if a new download produces unexpected counts. |
| [inspect_paragraphs.py](src/ingestion/inspect_paragraphs.py) | Examines Article 6 markup to show how numbered paragraphs and lettered points are nested. |
| [inspect_refs.py](src/ingestion/inspect_refs.py) | Examines HTML links and their targets to distinguish linked material from references written in prose. |
| [parse_ai_act.py](src/ingestion/parse_ai_act.py) | Uses BeautifulSoup and lxml to normalize whitespace, read table-based points, and handle unnumbered paragraphs. Writes the document identity, source URL, articles, recitals, and annexes to `ai_act.json`. |

See [EUR-Lex markup notes](docs/ai_act_html_structure.md) for examples of the source structure.

### Neo4j graph

[build_graph.py](src/graph/build_graph.py) reads the parsed JSON, verifies connectivity, and runs the following three stages in order. Each stage can also run independently for debugging.

1. [schema.py](src/graph/schema.py) creates uniqueness constraints on `Document.celex` and the IDs of articles, paragraphs, recitals, and annexes.
2. [load_structure.py](src/graph/load_structure.py) merges nodes and creates `CONTAINS` relationships. The document contains articles, recitals, and annexes. Each article contains its paragraphs.
3. [load_references.py](src/graph/load_references.py) scans paragraph and annex text for article numbers, ranges, and annex names. It checks targets against the corpus, skips recognized references to other laws, and merges directed `REFERENCES` relationships. The reference corpus yields 416 distinct source–target pairs.

The graph version of [inspect_refs.py](src/graph/inspect_refs.py) counts reference patterns in **parsed JSON**. Use it when adjusting extraction rules. The [graph model](docs/graph_model.md) explains the identifiers and relationships.

To verify the Article 6 example in Neo4j, run this read-only Cypher query.

```cypher
MATCH (:Article {id: 'art_6'})-[:CONTAINS]->(p:Paragraph)
      -[:REFERENCES]->(a:Annex {id: 'anx_III'})
RETURN p.id, a.id, a.title
```

The reference starts at a **paragraph**. A search that finds only the article title may miss that edge because traversal happens before article nodes are expanded into paragraph text.

### Vector index

| Script | Transformation and output |
|---|---|
| [chunk.py](src/retrieval/chunk.py) | Writes one JSON object per line to `ai_act_chunks.jsonl`. Uses paragraphs, recitals, and annex items, with a whole-annex fallback. Paragraphs longer than 1,500 characters with points split into individual points with a title and short introduction. Expected total is 1,022 chunks. |
| [embed.py](src/retrieval/embed.py) | Loads FastEmbed's `BAAI/bge-small-en-v1.5` under `~/.cache/fastembed`. Provides passage and query embedding functions. Run directly for a similarity sanity check. |
| [embed_corpus.py](src/retrieval/embed_corpus.py) | Embeds JSONL text in batches of 32 and saves `embeddings.npy` after each batch. Each row is a 384-dimensional vector for the corresponding line in the JSONL file. |
| [index.py](src/retrieval/index.py) | Pairs vectors with chunk metadata and **replaces** the local `ai_act` collection in `data/qdrant/` using cosine distance. If the checkpoint is missing or has the wrong row count, it embeds in memory. Docker still needs the saved checkpoint. |

**When changing the corpus**, archive the old embeddings before rerunning the chunk and embedding stages. Resume logic checks row counts only. Reordering or editing chunks can silently pair text with the wrong vectors. Rebuild Qdrant explicitly, update Neo4j, and refresh the sample cache. Neo4j uses `MERGE`, so rerunning the loader leaves obsolete nodes and relationships in place. Use a fresh database for a clean comparison.

## How a question becomes an answer

### 1. Check the cache and prepare the question

[streamlit_app.py](src/app/streamlit_app.py) loads the embedding model, builds a missing collection, runs health checks, and keeps chat history in the session. Each new question follows this sequence.

1. [cache.py](src/app/cache.py) normalizes case, whitespace, and trailing punctuation. A matching sample in [sample_answers.json](data/cache/sample_answers.json) must use the current generator and match any manually selected strategy. A hit returns the saved answer and original trace immediately.
2. [guard.py](src/app/guard.py) checks live requests against rolling limits shared within the process. Defaults are 3 per minute and 60 per day globally, plus 5 per 10 minutes and 20 per day per IP. Override these with `RATE_GLOBAL_PER_MIN`, `RATE_GLOBAL_PER_DAY`, `RATE_IP_PER_10MIN`, and `RATE_IP_PER_DAY`.
3. [agent.py](src/agent/agent.py) uses `condense_query()` to turn a follow-up such as “What about deployers?” into a standalone question using up to six previous messages. With no history or a failed rewrite, it keeps the original question.

The CLI calls the agent directly, bypassing the UI cache, rate limiter, and chat history.

### 2. Route and retrieve

[router.py](src/agent/router.py) asks the routing model to choose a strategy. A manual selection skips the routing call. If the reply contains no recognized strategy or the routing call fails, the agent selects hybrid.

| Strategy | Starting points | Evidence returned |
|---|---|---|
| [Vector](src/retrieval/search.py) | Embed the question and rank Qdrant chunks by cosine similarity. | Top five chunks with scores and citations. Useful for a definition expressed in different words. |
| [Graph](src/retrieval/graph_search.py) | Extract named articles and annexes, then add three Neo4j full-text matches from titles and text. | Follow outgoing `REFERENCES` once and resolve articles into paragraphs. Return up to ten text units. |
| [Hybrid](src/retrieval/hybrid.py) | Combine explicit references, five vector matches mapped through `node_id`, and three full-text matches. Remove duplicate IDs in that order. | Apply the same graph traversal and return up to twelve text units. |

Graph expansion considers starting nodes first, takes at most four units per source, and removes duplicates. These limits can exclude relevant passages on broad questions. If Neo4j raises an error, the agent records a fallback, runs vector search, and waits 60 seconds before retrying graph retrieval. Standalone graph commands surface database errors directly.

To inspect retrieval without spending generation tokens, run the same question through all three scripts.

```bash
question="What does Article 6 say about high-risk systems?"
uv run python -m src.retrieval.search "$question"
uv run python -m src.retrieval.graph_search "$question"
uv run python -m src.retrieval.hybrid "$question"
```

Look for Article 6 paragraphs and Annex III in each result. If evidence is missing here, inspect the starting nodes and graph edges before changing the generation prompt.

### 3. Generate and inspect the answer

- [rag.py](src/retrieval/rag.py) labels each passage with its citation and includes up to 2,000 characters per passage. It asks Groq to cite claims inline and say “Not found in the provided context.” when the evidence is insufficient. Run it directly for the vector baseline.
- [agent.py](src/agent/agent.py) connects routing, one retrieval branch, and generation in LangGraph. `ask_traced()` returns the answer, passages, strategy, and trace. The UI displays retrieval snippets, the actual prompt context, token counts, and timings.
- [compare.py](src/retrieval/compare.py) generates separate vector and graph answers for one question and prints the citations for each answer. It makes two generation calls.
- [observability.py](src/agent/observability.py) optionally exports the route, retrieval, and generation steps to Langfuse. Logging failures do not interrupt the answer.

```bash
uv run python -m src.retrieval.rag "What is a provider?"
uv run python -m src.retrieval.compare "What makes an AI system high-risk?"
uv run python -m src.agent.router
```

The router command runs its built-in examples. To compare all three strategies over a fixed question set, use the evaluation pipeline below.

## Evaluation

[gold.json](data/eval/gold.json) contains 13 questions across obligations, cross-references, comparisons, penalties and deadlines, and definitions. Each has a reference answer and expected provisions. Stop local Streamlit first and confirm both stores are available. The first two commands use Groq quota.

```bash
uv run python -m src.eval.run_eval
uv run python -m src.eval.judge
uv run python -m src.eval.report
```

1. [run_eval.py](src/eval/run_eval.py) forces each strategy for each question, yielding 39 runs. It computes **context recall** from retrieved citations. Finding one of two expected provisions scores 0.5, regardless of the final wording. It saves each result to `data/eval/results.json`, skips completed pairs on restart, and stops on graph fallback. Add `--strategies vector` for a smaller run.
2. [judge.py](src/eval/judge.py) asks a separate model to score **faithfulness** against retrieved evidence and **correctness** against the reference answer. It limits judge context to 4,000 characters and writes scores back to the results file.
3. [report.py](src/eval/report.py) prints Markdown tables with model names, overall means, and category breakdowns. Archive old results before changing the corpus, retrieval logic, or models so resumed runs stay comparable.

### Historical results

The [evaluation write-up](docs/evaluation.md) reports an initial benchmark and a second recall measurement after splitting long lists into smaller chunks. The generator and judge used in the original benchmark differ from the current defaults. The last two columns below belong to the initial run.

| Strategy | Initial recall | Recall after splitting | Initial faithfulness | Initial correctness |
|---|---:|---:|---:|---:|
| Vector | 0.12 | 0.38 | 0.78 | 0.63 |
| Graph | 0.51 | 0.51 | 0.72 | 0.65 |
| Hybrid | **0.67** | **0.82** | **0.88** | **0.83** |

## Maintenance and deployment

| Script | When to use it |
|---|---|
| [health.py](src/app/health.py) | Run `uv run python -m src.app.health` before serving. It creates a missing index, expects 1,022 points and 113 articles, checks the Groq generator listing and Langfuse authentication. Only the vector check is required for a successful health report. |
| [check_neo4j.py](src/check_neo4j.py) | Verify credentials, connectivity, and a Cypher read before loading data. |
| [smoke_test.py](src/smoke_test.py) | Send independent test prompts to Mistral and Groq. The Mistral check uses `MISTRAL_API_KEY`. The app uses Groq for live generation. |
| [check_langfuse.py](src/check_langfuse.py) | Authenticate with Langfuse, make a real Groq call, and flush a generation trace. This and the smoke test hard-code an older Groq model, so check the model ID if these fail while the app works. |
| [seed_cache.py](src/app/seed_cache.py) | Run `uv run python -m src.app.seed_cache` to replace the five sample answers and traces after a corpus or model change. It spends live quota and refuses to save graph fallback runs. Restart Streamlit to reload the cache. |
| [keepalive.py](src/graph/keepalive.py) | Writes a timestamp to a Neo4j `Heartbeat` node and reports the article count. The [scheduled workflow](.github/workflows/keepalive.yml) runs daily at 06:17 UTC using three Neo4j repository secrets. |
| [main.py](main.py) | Prints a starter greeting. Use the Streamlit or agent command above to run GraphRAG. |

### Hugging Face Spaces

[scripts/deploy_space.sh](scripts/deploy_space.sh) checks the three processed files and sample cache, stages code and Docker inputs with a generated Space README, then uploads a commit that triggers a Docker rebuild. Configure runtime secrets in the Space settings. The script excludes `.env`.

**Check the destination before publishing.** The script has a default Space and synchronizes the remote `src/` and `data/` trees, deleting files absent from the staged copy. Explicitly set `SPACE` to a Space you control.

```bash
uvx hf auth login
SPACE=your-account/your-space bash scripts/deploy_space.sh "Deploy EU AI Act assistant"
```

## Tests

```bash
uv run pytest -v
```

The [test workflow](.github/workflows/tests.yml) runs the suite on GitHub. Corpus-dependent tests skip when `ai_act.json` is absent. Run again after parsing for full coverage of the reference corpus.

| Test file | Behavior covered |
|---|---|
| [test_corpus.py](tests/test_corpus.py) | Table parsing, document counts, chunk uniqueness, node mappings, and the Article 6 reference to Annex III. |
| [test_references.py](tests/test_references.py) | Internal reference extraction and filtering of references to other laws. |
| [test_retrieval_helpers.py](tests/test_retrieval_helpers.py) | Retrieval helper behavior, including query handling and citation formatting. |
| [test_agent_fallback.py](tests/test_agent_fallback.py) | Agent behavior when a dependency fails. |
| [test_cache.py](tests/test_cache.py) | Normalization and cache eligibility for different models and strategies. |
| [test_guard.py](tests/test_guard.py) | Request limits and client identification. |
| [test_eval_and_config.py](tests/test_eval_and_config.py) | Evaluation helpers and model configuration. |

## Troubleshooting

| Symptom | Check or action |
|---|---|
| Parser fails or counts differ | Open the downloaded file and confirm it contains the English Act. If the download returned a challenge page, save the HTML from EUR-Lex manually at the same path. Run the ingestion inspection scripts. |
| Docker fails at `COPY` | Check all three processed files and the cache directory. Run the build from the repository root. |
| Qdrant reports a storage lock | Stop the other process using `data/qdrant/`, then retry. |
| Graph mode returns vector results | Inspect the fallback message, verify Neo4j connectivity and permissions, and check that the database contains articles and the `nodeText` index. Inside Docker, `localhost` points to the container. |
| Sample answers work but new questions fail | Check the Groq key, quota, generator availability, and app logs. Cached samples bypass live calls. |
| Retrieval looks stale after rebuilding | Check that chunks and vectors came from the same run. Rebuild the local collection, restart the app, and regenerate cached answers when needed. |

For a longer project walkthrough, see the [project write-up](docs/blog.md).
