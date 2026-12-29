# EU Regulations GraphRAG

Ask a question about the AI Act, the CRA, or both and inspect the passages behind the answer. The Streamlit app shows how the agent chose a search method, which provisions it found, and exactly what text it sent to the language model.

For example, ask **“What makes an AI system high-risk?”** Semantic search can find paragraphs about high-risk systems. A paragraph in Article 6 also points to Annex III. The graph records that link, so retrieval can bring the annex into the answer even when its wording differs from the question.

The chat app covers English snapshots of the AI Act and Cyber Resilience Act (CRA). Check citations against the official text before relying on an answer. This is a learning project and does not provide legal advice.

[Quick start](#quick-start) · [Fresh setup](#run-locally) · [Docker](#run-with-docker) · [Build scripts](#how-the-data-is-built) · [Query flow](#how-a-question-becomes-an-answer) · [Evaluation](#evaluation) · [Troubleshooting](#troubleshooting)

See the [multi-regulation implementation plan](docs/multi_regulation_plan.md) for the CRA integration, migration steps, and acceptance tests.

## Quick start

### Build both indexes and launch the app

Install `uv` and configure [the project’s .env file](#1-install-dependencies-and-configure-services). Set `NEO4J_URI`, `NEO4J_USERNAME` and `NEO4J_PASSWORD` for a **dedicated Neo4j database**. Use an empty instance for the first import. Add `GROQ_API_KEY` for live chat. Stop any previous local Streamlit process before running the script.

```bash
./scripts/run.sh
```

[run.sh](scripts/run.sh) defaults to both regulations, even if `REGULATIONS` is set in `.env`. Use `./scripts/run.sh ai_act` or `./scripts/run.sh cra` to build and serve one law. The script reuses existing HTML and tries to download missing files from EUR-Lex. If the site returns a verification page, [save the HTML manually](#2-parse-and-index-the-selected-documents) and rerun the command.

Each run syncs dependencies, checks Neo4j, parses the sources, resumes matching embeddings, refreshes Qdrant, and updates the [Neo4j graph](#3-build-the-graph-in-a-dedicated-neo4j-database) including cross-references. It starts Streamlit only when both stores pass their health checks. Open [localhost:8501](http://localhost:8501) and press Ctrl+C in the terminal to stop.

### Start without rebuilding the graph

Run commands from the repository root with Python 3.12 and `uv`. Choose the path that matches your checkout.

| Starting point | Where to start |
|---|---|
| Both regulations are already processed | Use the commands below. |
| Fresh clone or only the old `data/processed/ai_act.json` exists | Follow [Run locally](#run-locally) to generate the new files. |
| Processed files exist and you want graph traversal | [Set up Neo4j](#3-build-the-graph-in-a-dedicated-neo4j-database). |
| You want the containerized app | [Run with Docker](#run-with-docker) after preparing the processed files. |

For a prepared checkout, put your `GROQ_API_KEY` in the project’s `.env` for live chat. Run these commands to enable both laws for this session.

```bash
uv sync
export REGULATIONS=all
uv run python -m src.app.health
uv run streamlit run src/app/streamlit_app.py
```

Open [localhost:8501](http://localhost:8501). In the sidebar, choose **CRA** and **Vector (semantic)**. Ask “What are the obligations of manufacturers?” Expand the trace and check that every citation begins with **CRA**. To compare laws, switch to **All regulations**. Changing the selection clears the conversation.

The health command builds or refreshes the local vector index from the processed files. For the reference snapshots, expect **1,075 AI Act chunks and 615 CRA chunks**. A `DEGR` message describes an unavailable optional service. A missing Groq key prevents live answers, and a missing graph causes the agent to fall back to vector search.

**Try retrieval without an API key.** Stop local Streamlit with Ctrl+C first because embedded Qdrant locks its storage directory. With the index ready, this command prints ranked passages and citations without generating an answer.

```bash
uv run python -m src.retrieval.search --regulation cra "What are the obligations of manufacturers?"
```

## Run locally

Embeddings run on the CPU. Qdrant runs inside Python. You can skip the Neo4j step for vector-only use.

### 1. Install dependencies and configure services

```bash
uv sync
```

Create or edit `.env` in the project root. Keep existing credentials if you already have them. Use one unquoted `KEY=value` per line so the same file works with Docker.

```dotenv
REGULATIONS=all
GROQ_API_KEY=replace_with_your_key
```

For graph and hybrid retrieval, add the following settings to the same file. Leave them out for vector-only use.

```dotenv
NEO4J_URI=neo4j+s://your-instance.databases.neo4j.io
NEO4J_USERNAME=neo4j
NEO4J_PASSWORD=replace_with_your_password
```

Choose one value for `REGULATIONS`. If you omit it, the app defaults to `ai_act`. A shell export takes precedence over `.env`, so use `unset REGULATIONS` to return to the file setting. Restart Streamlit after changing the setting.

| Value | Sidebar choices |
|---|---|
| `ai_act` | AI Act |
| `cra` | CRA |
| `all` | AI Act, CRA, All regulations |

| What you want to do | What you need |
|---|---|
| Parse, embed, and search locally | The HTML file and network access for the first embedding model download. No LLM key is needed. |
| Generate live answers | A Groq key. Vector-only generation works without Neo4j. |
| Use graph or hybrid retrieval | A populated Neo4j database. Initial setup creates constraints, writes nodes and relationships, and creates a full-text index. |
| Export traces | Optionally set `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, and `LANGFUSE_BASE_URL` for your project. Leave the public key unset to disable export. |

[config.py](src/config.py) reads three optional model overrides. The repository defaults are `GEN_MODEL=openai/gpt-oss-120b` for answers, `ROUTER_MODEL=openai/gpt-oss-20b` for routing and follow-ups, and `JUDGE_MODEL=qwen/qwen3.8-27b` for evaluation. Its `reasoning_kw()` selects parameters for each model family. Check model availability on your account if a call fails.

Live requests send the question and selected excerpts to Groq. Follow-ups may also send recent conversation history. Enabling Langfuse exports queries, answers, citations, and performance data. Keep secrets out of Git and avoid sensitive information in demo questions.

### 2. Parse and index the selected documents

If each selected folder under `data/processed/` already contains `document.json`, `chunks.jsonl`, `chunks.meta.json`, `embeddings.npy` and `manifest.json`, skip to step 3 for graph setup or step 4 for vector-only testing. Stop any running local Streamlit process before using another command that opens Qdrant.

The raw HTML and generated files are excluded from Git. Save the English [AI Act](https://eur-lex.europa.eu/legal-content/EN/TXT/HTML/?uri=CELEX:32024R1689) and [Cyber Resilience Act](https://eur-lex.europa.eu/legal-content/EN/TXT/HTML/?uri=CELEX:32024R2847) exports at the paths below. Check that the download is the regulation HTML rather than an access challenge.

| Slug | Source under `data/raw/` | CELEX | Articles | Paragraphs | Recitals | Annexes | Chunks |
|---|---|---|---:|---:|---:|---:|---:|
| `ai_act` | `ai_act_32024R1689.html` | 32024R1689 | 113 | 519 | 180 | 13 | 1,075 |
| `cra` | `OJ_L_202402847_EN_TXT.html` | 32024R2847 | 71 | 305 | 130 | 8 | 615 |

The following commands build both laws. **The parser accepts one slug per run.** For a single law, change the export to `export REGULATIONS=cra` or `export REGULATIONS=ai_act` and run only its parser command. The chunk, embedding and index commands use that selection automatically.

```bash
export REGULATIONS=all
uv run python -m src.ingestion.eurlex_parser --regulation ai_act
uv run python -m src.ingestion.eurlex_parser --regulation cra
uv run python -m src.retrieval.chunk
uv run python -m src.retrieval.embed_corpus
uv run python -m src.retrieval.index
uv run python -m src.retrieval.search "What requirements apply to manufacturers?"
```

The parser writes `data/processed/<slug>/document.json`. Chunking loads the embedding tokenizer, so the first run may download a model. Rerun the embedding command to resume an interrupted batch. The CLI search above needs no Groq key or Neo4j connection. For Docker-only use, you can stop after `embed_corpus`. The container builds its own index.

To refresh just the CRA after replacing its source HTML, use the commands below. Each `--regulation` flag applies to one command. The AI Act vectors remain available.

```bash
uv run python -m src.ingestion.eurlex_parser --regulation cra
uv run python -m src.retrieval.chunk --regulation cra
uv run python -m src.retrieval.embed_corpus --regulation cra
uv run python -m src.retrieval.index --regulation cra
```

If you use Neo4j, refresh the corresponding graph with `uv run python -m src.graph.build_graph --regulation cra` after confirming the database settings in step 3. Rebuild any Docker image that packages those files.

### 3. Build the graph in a dedicated Neo4j database

**Keep the previous graph intact.** Use an empty database or a separate Neo4j instance for the new schema. Set `NEO4J_URI`, `NEO4J_USERNAME` and `NEO4J_PASSWORD` to that instance. The loader rejects legacy AI Act nodes. It updates managed data for selected regulations, removes obsolete provision nodes and resolves references across all loaded documents. See the [migration and rollback plan](docs/multi_regulation_plan.md#migration-and-rollback).

```bash
uv run python -m src.check_neo4j
uv run python -m src.graph.build_graph --regulation all
uv run python -m src.retrieval.graph_search --regulation all "How does CRA Article 12(1) refer to the AI Act?"
```

For a single-law import, replace `all` with the selected slug and skip the cross-law question. The connection check verifies access. The graph search verifies that the load succeeded. Look for CRA Article 12(1) and AI Act Article 15 in the combined results. The graph builder creates constraints and the full-text index and retries pending references at the end of each build. To retry separately, run `uv run python -m src.graph.resolve_references`.

### 4. Check the system and start the app

Keep the selection from step 2. In a new terminal, set it again or use the value in `.env`.

```bash
uv run python -m src.app.health
uv run streamlit run src/app/streamlit_app.py
```

Open [localhost:8501](http://localhost:8501). Select **Vector** to try the application without a graph. Live generation requires Groq. Optional services appear as degraded when unconfigured. Once both laws are in Neo4j, try these checks.

| Selection | Question | What to inspect |
|---|---|---|
| AI Act | What does Article 6 cover? | The trace contains only AI Act passages. |
| CRA | What does Article 6 cover? | The chat resets and evidence comes only from the CRA. |
| All regulations | What does Article 6 cover? | The app asks which regulation you mean. |
| All regulations, Graph or Hybrid | Which AI Act provision on sandboxes does CRA Article 12(4) refer to? | Look for CRA Article 12(4) and AI Act Article 57 in the evidence. |

The sidebar selection limits allowed documents. Naming one law can narrow the scope. A comparison can use both when both are selected. Stop Streamlit with Ctrl+C before using the CLI example below.

```bash
uv run python -m src.agent.agent --regulation all "How does CRA Article 12 refer to the AI Act?"
```

## Run with Docker

Docker uses the existing files in `data/processed/` for all registered regulations by default. If any are missing, complete [the data preparation step](#2-parse-and-index-the-selected-documents) through `embed_corpus` on the host first. The image stages the selected documents, chunks, manifests, embeddings and optional caches through [package_data.py](scripts/package_data.py). It builds the embedded Qdrant store on startup. Docker builds an in-memory knowledge graph from the same documents. Graph and hybrid search work without Neo4j. SQLite FTS5 ranks keyword matches, so results can differ from Neo4j Lucene. To use a populated external Neo4j database, set `GRAPH_BACKEND=neo4j` and the Neo4j connection variables in `.env`. Live answer generation still requires Groq.

```bash
docker build -t eu-reg-graphrag .
docker run --rm -p 127.0.0.1:7860:7860 --env-file .env eu-reg-graphrag
```

Open [localhost:7860](http://localhost:7860). A `REGULATIONS` setting in `.env` overrides the image default and controls which packaged laws appear in the sidebar. For example, to serve only the CRA from the combined image, stop the first container with Ctrl+C and run

```bash
docker run --rm -p 127.0.0.1:7860:7860 --env-file .env -e REGULATIONS=cra eu-reg-graphrag
```

For a smaller single-law image, add `--build-arg REGULATIONS=ai_act` or `--build-arg REGULATIONS=cra` to the build command. Runtime selection must be a subset of the packaged artifacts. A host Neo4j address of `localhost` points inside the container.

The [Dockerfile](Dockerfile) installs locked dependencies, caches the embedding model and runs as an unprivileged user. [.dockerignore](.dockerignore) excludes secrets, raw HTML and local indexes. A failed required vector check stops startup. Docker liveness checks Streamlit's `/_stcore/health`. Run `bash scripts/test_container.sh` to build and smoke-test AI Act-only and combined images without application credentials.

## System overview

The **build phase** turns the same document into two searchable representations. The **query phase** uses one or both to collect evidence before generating an answer.

```text
EUR-Lex HTML
    │ eurlex_parser.py
    ▼
document.json
    ├── build_graph.py ────────────────────────────► Neo4j
    │                                                structure and cross-references
    └── chunk.py ──► chunks.jsonl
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

## How the data is built

Each linked filename opens its implementation. The inspection scripts print diagnostics and can be skipped during a normal build. To run a Python module, convert the path to dots and drop `.py`. For example, `src/graph/inspect_refs.py` runs as `uv run python -m src.graph.inspect_refs`.

### Ingestion

| Script | What it reads and does |
|---|---|
| [inspect_structure.py](src/ingestion/inspect_structure.py) | Scans raw HTML tags, classes, and IDs. Start here if a new download produces unexpected counts. |
| [inspect_paragraphs.py](src/ingestion/inspect_paragraphs.py) | Examines the selected article’s markup to show how numbered paragraphs and lettered points are nested. |
| [inspect_refs.py](src/ingestion/inspect_refs.py) | Examines HTML links and their targets to distinguish linked material from references written in prose. |
| [parse_ai_act.py](src/ingestion/parse_ai_act.py) | Uses BeautifulSoup and lxml to normalize whitespace, read table-based points, and handle unnumbered paragraphs. Compatibility entry point that also writes the legacy `ai_act.json`. |

See [EUR-Lex markup notes](docs/ai_act_html_structure.md) for examples of the source structure.

The [registry](src/regulations.py) validates [AI Act](regulations/ai_act/config.toml) and [CRA](regulations/cra/config.toml) settings with Python’s built-in TOML reader. [eurlex_parser.py](src/ingestion/eurlex_parser.py) retains ordered prose, quotations, headings and tables. [inspection.py](src/ingestion/inspection.py) supplies the inspection arguments.

```bash
uv run python -m src.ingestion.inspect_structure --regulation cra --article 12
uv run python -m src.ingestion.inspect_paragraphs --regulation cra --article 68
uv run python -m src.ingestion.inspect_refs --regulation cra
uv run python -m src.graph.inspect_refs --regulation cra
```

### Neo4j graph

[build_graph.py](src/graph/build_graph.py) checks for legacy data, ensures constraints and the full-text index, then loads documents and references in one transaction.

1. [schema.py](src/graph/schema.py) constrains document CELEX and provision IDs. [identifiers.py](src/identifiers.py) combines CELEX, type and HTML anchor. An unnumbered paragraph and its article have separate IDs even when they share an anchor.
2. [load_structure.py](src/graph/load_structure.py) stores each article, paragraph, recital and annex as a `Provision` with its more specific label. The document contains articles, recitals and annexes. Articles contain paragraphs. Both corpora together have 1,339 provisions.
3. [load_references.py](src/graph/load_references.py) scans paragraph and annex text for references, lists and ranges. It resolves explicit EU regulation numbers and retains unknown targets in the document’s `unresolved` JSON property. The [resolver](src/graph/resolve_references.py) retries them when new documents arrive. Pronouns such as “that Regulation” can remain unresolved. See the [graph schema](docs/graph_model.md) for visualization queries. The [reference probe](src/graph/inspect_refs.py) prints examples from parsed text.

Visualize the cross-regulation links in Neo4j’s Graph view with this query.

```cypher
MATCH path = (:Article {id:'32024R2847:article:art_12'})
             -[:CONTAINS]->(:Paragraph)
             -[:REFERENCES {scope:'external'}]->(:Article {celex:'32024R1689'})
RETURN path
```

### Vector index

| Script | Responsibility |
|---|---|
| [chunk.py](src/retrieval/chunk.py) | Writes `chunks.jsonl` and `chunks.meta.json`. Keeps section titles, parent IDs and citations. Splits passages at token and character limits. |
| [embed.py](src/retrieval/embed.py) | Loads FastEmbed's `BAAI/bge-small-en-v1.5` and exposes query and passage encoding. |
| [embed_corpus.py](src/retrieval/embed_corpus.py) | Saves 384-dimensional vectors in `embeddings.npy` and checkpoints each batch with `manifest.json`. |
| [artifacts.py](src/retrieval/artifacts.py) | Checks document and ordered chunk hashes, preprocessing version, model, vector checksum, shape and numeric validity. |
| [index.py](src/retrieval/index.py) | Uses deterministic UUIDs in `eu_regulations` under `data/qdrant_multi/`. Verifies updates before removing stale points for that CELEX. |

After a change, rerun the affected build commands for that slug, then restart Streamlit. The previous `data/qdrant/` store and legacy embedding checkpoint are independent.

## How a question becomes an answer

### 1. Check the cache and prepare the question

[streamlit_app.py](src/app/streamlit_app.py) loads the embedding model, builds a missing collection, runs health checks, and keeps chat history in the session. Each new question follows this sequence.

1. [cache.py](src/app/cache.py) normalizes case, whitespace, and trailing punctuation. First-turn samples in `data/cache/<scope>/sample_answers.json` must match scope, artifact versions, models and any forced strategy. A hit returns the saved answer and original trace immediately.
2. [guard.py](src/app/guard.py) checks live requests against rolling limits shared within the process. Defaults are 3 per minute and 60 per day globally, plus 5 per 10 minutes and 20 per day per IP. Override these with `RATE_GLOBAL_PER_MIN`, `RATE_GLOBAL_PER_DAY`, `RATE_IP_PER_10MIN`, and `RATE_IP_PER_DAY`.
3. [agent.py](src/agent/agent.py) uses `condense_query()` to turn a follow-up such as “What about deployers?” into a standalone question using up to six previous messages. With no history or a failed rewrite, it keeps the original question.

The CLI calls the agent directly, bypassing the UI cache, rate limiter, and chat history.

### 2. Route and retrieve

[scope.py](src/agent/scope.py) resolves the regulation selection first. [router.py](src/agent/router.py) asks the routing model to choose a strategy. A manual selection skips the routing call. If the reply contains no recognized strategy or the routing call fails, the agent selects hybrid.

| Strategy | Starting points | Evidence returned |
|---|---|---|
| [Vector](src/retrieval/search.py) | Embed the question and rank Qdrant chunks by cosine similarity. | Top five chunks with scores and citations. Useful for a definition expressed in different words. |
| [Graph](src/retrieval/graph_search.py) | Extract named articles and annexes, then add three full-text matches (SQLite FTS5 in Docker, Lucene in Neo4j) from titles and text. | Follow outgoing `REFERENCES` once and resolve articles into paragraphs. Return up to ten text units. |
| [Hybrid](src/retrieval/hybrid.py) | Combine explicit references, five vector matches mapped through `node_id`, and three full-text matches. Remove duplicate IDs in that order. | Apply the same graph traversal and return up to twelve text units. |

Graph expansion considers starting nodes first, takes at most four units per source, and removes duplicates. These limits can exclude relevant passages on broad questions. If Neo4j raises an error, the agent records a fallback, runs vector search, and waits 60 seconds before retrying graph retrieval. Standalone graph commands surface database errors directly.

To inspect retrieval without spending generation tokens, run the same question through all three scripts.

```bash
question="What does Article 6 say about high-risk systems?"
uv run python -m src.retrieval.search --regulation ai_act "$question"
uv run python -m src.retrieval.graph_search --regulation ai_act "$question"
uv run python -m src.retrieval.hybrid --regulation ai_act "$question"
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

[gold.json](data/eval/gold.json) contains 13 questions across obligations, cross-references, comparisons, penalties and deadlines, and definitions. Each has a reference answer and expected provisions. Stop local Streamlit first and confirm both stores are available. The first two commands use Groq quota. With `REGULATIONS=all`, the [CRA cases](regulations/cra/gold.json) and [cross-law cases](data/eval/cross_regulation.json) bring the total to 18 questions.

```bash
uv run python -m src.eval.run_eval --regulation all
uv run python -m src.eval.judge
uv run python -m src.eval.report
```

1. [run_eval.py](src/eval/run_eval.py) forces each strategy for each question, yielding 39 AI Act runs or 54 combined runs. It computes **context recall** from CELEX-qualified provision IDs. Finding one of two expected provisions scores 0.5, regardless of the final wording. It saves each result to `data/eval/results_multi.json`, skips completed pairs on restart, and stops on graph fallback. Add `--strategies vector` for a smaller run.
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
| [health.py](src/app/health.py) | Run `uv run python -m src.app.health` before serving. It creates a missing index, checks per-law manifests, graph versions and article counts, checks the Groq generator listing and Langfuse authentication. Only the vector check is required for a successful health report. |
| [check_neo4j.py](src/check_neo4j.py) | Verify credentials, connectivity, and a Cypher read before loading data. |
| [smoke_test.py](src/smoke_test.py) | Send independent test prompts to Mistral and Groq. The Mistral check uses `MISTRAL_API_KEY`. The app uses Groq for live generation. |
| [check_langfuse.py](src/check_langfuse.py) | Authenticate with Langfuse, make a real Groq call, and flush a generation trace. This and the smoke test hard-code an older Groq model, so check the model ID if these fail while the app works. |
| [seed_cache.py](src/app/seed_cache.py) | Run `uv run python -m src.app.seed_cache` to refresh enabled sample answers and traces after a corpus or model change. It spends live quota and refuses to save graph fallback runs. Restart Streamlit to reload the cache. |
| [keepalive.py](src/graph/keepalive.py) | Writes a timestamp to a Neo4j `Heartbeat` node and reports the article count. The [scheduled workflow](.github/workflows/keepalive.yml) runs daily at 06:17 UTC using three Neo4j repository secrets. |
| [main.py](main.py) | Prints a starter greeting. Use the Streamlit or agent command above to run GraphRAG. |

### Hugging Face Spaces

[scripts/deploy_space.sh](scripts/deploy_space.sh) packages the selected data, optional caches, code, Docker inputs and a generated Space README. It then uploads a commit that triggers a Docker rebuild. Configure runtime secrets in the Space settings. The script excludes `.env`.

**Check the destination before publishing.** The script has a default Space and synchronizes the remote `src/` and `data/` trees, deleting files absent from the staged copy. Explicitly set `SPACE` to a Space you control.

```bash
uvx hf auth login
REGULATIONS=all SPACE=your-account/your-space bash scripts/deploy_space.sh "Deploy EU regulations assistant"
```

## Tests

```bash
uv run pytest -v
```

The [parser](tests/test_eurlex_parser.py), [scope and storage](tests/test_multi_regulation.py), and [Streamlit tests](tests/test_app_scopes.py) cover the shared pipeline. The [Neo4j integration tests](tests/test_graph_integration.py) require both local artifact sets and a dedicated, empty, unauthenticated loopback test instance. Set `TEST_NEO4J_PORT` only for that disposable instance. The test removes its fixture nodes between import orders.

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
| Only AI Act appears | Set `REGULATIONS=all` and restart the app. For Docker, check the build argument as well as the runtime value. |
| Missing `manifest.json` or `chunks.meta.json` | Complete [data preparation](#2-parse-and-index-the-selected-documents) for each enabled law. The older flat files do not satisfy the new loader. |
| Legacy graph detected | Point the Neo4j settings at a separate empty instance and run step 3. Preserve the existing graph. |
| Parser fails or counts differ | Open the downloaded file and confirm it contains the English Act. If the download returned a challenge page, save the HTML from EUR-Lex manually at the same path. Run the ingestion inspection scripts. |
| Docker fails at `COPY` | Check the selected regulation folders and manifests. Run the build from the repository root. |
| Qdrant reports a storage lock | Stop the other process using `data/qdrant_multi/`, then retry. |
| Graph mode returns vector results | Check the container logs for graph errors. For the Neo4j backend, verify connectivity and permissions, and check that the database contains articles and the `nodeText` index. Inside Docker, `localhost` points to the container. |
| Sample answers work but new questions fail | Check the Groq key, quota, generator availability, and app logs. Cached samples bypass live calls. |
| Retrieval looks stale after rebuilding | Check that chunks and vectors came from the same run. Rebuild the local collection, restart the app, and regenerate cached answers when needed. |

For a longer project walkthrough, see the [project write-up](docs/blog.md).
