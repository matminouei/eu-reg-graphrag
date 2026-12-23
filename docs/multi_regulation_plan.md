# Multi-regulation GraphRAG implementation plan

**Status** — All six implementation phases completed locally on 23 December 2026. Baseline commit `cf0325f`. The [README](../README.md) contains the commands to run. No remote deployment or migration was performed.

**Verification** — Both snapshots produced 1,339 distinct provision nodes, 1,075 AI Act chunks and 615 CRA chunks. The current rules resolve 458 internal AI Act edges, 280 internal CRA edges and six distinct CRA-to-AI Act edges. These are extraction measurements. References expressed indirectly or with unfamiliar syntax can remain unresolved.

- The disposable Neo4j test covered both import orders and repeated loads. Graph and hybrid retrieval returned both expected provisions for the two cross-law cases.
- Streamlit tests exercised scope switching and clarification. The local verification used real search and simulated generation. Groq generation, hosted tracing, cache seeding and the full judge benchmark still require live credentials.
- The AI Act-only and combined Docker builds passed offline vector search and Streamlit liveness checks. The original database and Qdrant directory remain separate.

> **Migration warning** — Use a dedicated database for schema version 2. Legacy article IDs collide across regulations. The loader rejects legacy nodes and refreshes managed nodes and links in the new schema.

## Evidence from the initial inspection

The existing `parse_document()`, `build_chunks()`, and `build_edges()` functions ran in memory on both local files. No database was required. The parser supplied AI Act metadata for both inputs, so the CRA identity below comes from the source file.

| Measurement | AI Act | CRA |
|---|---:|---:|
| CELEX | 32024R1689 | 32024R2847 |
| Articles | 113 | 71 |
| Parsed paragraphs | 519 | 305 |
| Recitals | 180 | 130 |
| Annexes | 13 | 8 |
| Empty paragraphs | 0 | 0 |
| Chunks under current rules | 1,022 | 584 |
| Distinct reference source–target pairs | 416 | 269 |

The [AI Act corpus tests](../tests/test_corpus.py) pin the existing AI Act baseline. CRA figures are observations, pending review against the HTML. Chunk and edge counts should change as extraction improves. Record the reason for each baseline change.

### Source snapshots

The files live under `data/raw/` and are excluded from Git. Compare `sha256sum data/raw/*.html` with these hashes before reproducing the measurements. Review differences if EUR-Lex supplies a different export.

| Source | Local filename | SHA-256 |
|---|---|---|
| [AI Act](https://eur-lex.europa.eu/legal-content/EN/TXT/HTML/?uri=CELEX:32024R1689) | `ai_act_32024R1689.html` | `92fa56a2104c37c0fb4677b1dd566df5440d7908c6d374652023809c8c04cd2e` |
| [CRA](https://eur-lex.europa.eu/legal-content/EN/TXT/HTML/?uri=CELEX:32024R2847) | `OJ_L_202402847_EN_TXT.html` | `34a829e2b62eb0ca49dffea15efdca5a888e75670d743ce031fb113bcae93908` |

### Original issues that motivated the tests

- **Identity collisions.** The two inputs share 71 article IDs, 180 paragraph IDs, 130 recital IDs, 8 annex IDs, and 418 chunk IDs. Within a single document, an unnumbered paragraph can also reuse its parent article's HTML ID. The current graph search uses unlabelled ID lookups.
- **Missing context.** CRA Annex III restarts numbering under Class II. Annex VIII restarts numbering in four parts. The current chunks produce two citations labelled “Annex III, 1.” and four labelled “Annex VIII, 1.”. Section headings survive in full annex text but disappear from item chunks.
- **Truncation.** The longest observed CRA chunk contains 5,652 characters. The generator currently takes 2,000 characters per passage. Embedding and generation have separate limits.
- **Incomplete links.** The extractor skips explicit references to other regulations and misses lists such as “Articles 13 and 14”. CRA Article 12 provides a concrete cross-document test case.

## Shared engine and per-regulation data

| Area | Shared implementation | Per-regulation inputs |
|---|---|---|
| Ingestion | EUR-Lex selectors, normalization, paragraphs, ordered blocks, hierarchy and validation | Source file, CELEX, title, language, URL, verified counts, exceptional layout fixtures |
| Graph | Typed identifiers, schema, loaders, reference parsing and resolution | Regulation numbers, aliases, exceptional wording and expected links |
| Retrieval | Embedding model, chunking, Qdrant, Cypher, traversal and ranking | Document metadata, heading paths, any tested exceptions to chunk rules |
| Answering | Scope enforcement, strategy selection, evidence formatting, grounding prompt | Display names, terminology, examples and sample questions |
| Operations | Health checks, tracing, rate limiting, evaluation runner and deployment | Artifact manifests, cached answers, reference questions and expected citations |

Start with one English snapshot per CELEX. Before supporting multiple editions or languages of the same law, introduce a separate version identity and define which edition a query should use. Test older or consolidated HTML against the parser before adding a layout adapter.

### File layout

```text
regulations/<slug>/config.toml        metadata, aliases, source path, validation
regulations/<slug>/samples.json       demo questions
regulations/<slug>/gold.json          new single-law cases (CRA)
data/eval/gold.json                   original AI Act benchmark
data/eval/cross_regulation.json       questions requiring more than one law
data/processed/<slug>/document.json   normalized corpus
data/processed/<slug>/chunks.jsonl    searchable passages with provenance
data/processed/<slug>/embeddings.npy  vectors in chunk order
data/processed/<slug>/manifest.json   input hashes, model, dimensions, counts, versions
data/cache/<scope>/sample_answers.json saved answers and traces
```

Use `ai_act` and `cra` as human-readable slugs. Keep the original raw file paths configurable. The registry uses Python’s built-in TOML reader. Keep model settings in [config.py](../src/config.py) and credentials in environment variables.

### Identity contract

The shared [identifier module](../src/identifiers.py) generates IDs for every writer and reader. Store the original HTML anchor as `local_id` and the regulation as `celex` on each provision. Keep `Document.celex` as the document key.

| Entity | Example ID |
|---|---|
| AI Act Article 6 | `32024R1689:article:art_6` |
| CRA Article 6 | `32024R2847:article:art_6` |
| CRA Article 12(1) | `32024R2847:paragraph:012.001` |
| CRA Article 21, unnumbered body | `32024R2847:paragraph:art_21` |
| CRA Annex III | `32024R2847:annex:anx_III` |
| CRA Annex III, Class II, item 1 chunk | `32024R2847:annex:anx_III:block_21:row_0` |

Each chunk carries a unique `chunk_id`, a graph `node_id`, CELEX, source URL, provision path, citation and text. Multiple chunks may share a graph node. Keep section and item context available during hybrid retrieval even when a graph lookup returns the parent annex.

## Implementation phases

### 1. Register regulations and share parsing

- [x] Add `src/regulations.py` to validate configuration, resolve paths and reject duplicate slugs or CELEX values. Check the source identity against the configured document when the HTML exposes it.
- [x] Extract the shared logic from [parse_ai_act.py](../src/ingestion/parse_ai_act.py) into `src/ingestion/eurlex_parser.py`. Preserve the existing entry point as an AI Act wrapper. Parameterize all three ingestion inspection scripts.
- [x] Preserve ordered heading, prose and table blocks for later chunking. Report unsupported layouts with the source anchor. Include a fixture for the data table in CRA Article 68.
- [x] Add small tracked HTML fixtures so CI can exercise both formats without downloading the full sources.

**Exit check** — Parse both files consecutively into independent directories. Verify titles, CELEX values, URLs, article and recital sequences, representative text and the baseline counts. Confirm a CRA run leaves AI Act outputs unchanged.

**Verified against both local snapshots** — [Parser tests](../tests/test_eurlex_parser.py) cover document isolation, identity mismatches, ordered blocks and the CRA data table. The new AI Act output restores quoted amendments in Articles 102–107 and 109. The original chunker and extractor still reproduce the baseline counts. The new rules increase passage and reference counts. Existing vectors cannot detect this text change by row count alone.

### 2. Isolate graph identities

- [x] Apply the identity contract in [schema.py](../src/graph/schema.py), [load_structure.py](../src/graph/load_structure.py), [load_references.py](../src/graph/load_references.py) and [build_graph.py](../src/graph/build_graph.py). Scope internal references to their source document.
- [x] Update explicit provision lookup, full-text selection and citation formatting in [graph_search.py](../src/retrieval/graph_search.py). Use stored metadata for display. Keep the existing `CONTAINS` and `REFERENCES` model.
- [x] Test in an isolated Neo4j database. Load in both orders, then repeat each load. Check ownership and counts per CELEX.

**Exit check** — Two distinct Article 6 nodes exist, each owned by the correct document. An unnumbered paragraph resolves independently of its article. Repeated loads neither duplicate relationships nor change the other law's text.

### 3. Preserve hierarchy and isolate vector updates

- [x] Extend annex parsing and [chunk.py](../src/retrieval/chunk.py) to carry section paths, introductions and nested list labels. Split oversized passages at logical boundaries within embedding and generation budgets.
- [x] Make [embed_corpus.py](../src/retrieval/embed_corpus.py) resume only when the ordered chunk content, model and preprocessing settings match the manifest. Reuse the embedding model across both laws.
- [x] Replace collection-wide deletion and positional point IDs in [index.py](../src/retrieval/index.py) with a shared `eu_regulations` collection and deterministic UUIDs derived from chunk IDs. Validate the new points before removing stale points for the updated CELEX.
- [x] Apply CELEX filters in [search.py](../src/retrieval/search.py) and preserve matched item text through [hybrid.py](../src/retrieval/hybrid.py).

**Exit check** — CRA Annex I parts, Annex III classes and Annex VIII parts have distinguishable citations. A same-length edit invalidates old embeddings. Updating CRA leaves AI Act points unchanged. Every vector resolves to exactly one intended graph node.

### 4. Resolve references across laws

- [x] Separate mention extraction from target resolution. Preserve raw wording, source ID, target provision, target regulation when explicit, and resolution status. Handle lists and ranges.
- [x] Resolve external targets after loading the documents. Preserve unresolved mentions for later retries. Never silently resolve an unknown external law to a local article.
- [x] Mark resolved edges with `scope` set to `internal` or `external`. Keep distinct mentions available when several citations share an edge.

**Exit check** — Verify CRA Article 12 paragraphs 1–4 link respectively to AI Act Articles 15, 43, 6 and 57. Verify CRA Article 52(14) links to AI Act Article 6. Preserve the AI Act Article 6 paragraph link to its own Annex III. Loading CRA first must produce the same final links after resolution.

### 5. Carry scope through the agent and UI

- [x] Add a regulation selector to [Streamlit](../src/app/streamlit_app.py). Resolve the selected laws before [strategy routing](../src/agent/router.py). Preserve scope through follow-ups, manual strategy selection, fallback and tracing.
- [x] For an explicit single-law selection, restrict vector hits, graph seeds and traversal to that law. Allow external expansion only within an explicitly permitted set. Ask for clarification when “Article 6” is ambiguous.
- [x] Replace AI Act-only instructions in [agent.py](../src/agent/agent.py) and [rag.py](../src/retrieval/rag.py). Prefix citations with the regulation name. Reserve evidence space for each law in comparisons.

**Exit check** — Run the same Article 6 query under each selection and inspect the actual prompt context. Test a comparison, a follow-up, and a Neo4j outage. No path may silently widen the selected scope.

### 6. Evaluate, package and release

- [x] Update [evaluation](../src/eval/run_eval.py) to compare structured provision keys including CELEX. Generalize the judge and report scores by law and strategy. Keep the original AI Act benchmark separately.
- [x] Include selected regulations, corpus versions, model and strategy in [cache](../src/app/cache.py) eligibility. Make [health checks](../src/app/health.py) validate each enabled corpus against its manifest.
- [x] Update [Dockerfile](../Dockerfile) and [Space deployment](../scripts/deploy_space.sh) to package selected artifacts. Test AI Act-only and combined startup in clean environments. Update README commands once implemented.

**Exit check** — A citation to the wrong law receives no recall credit. A cached answer cannot cross scopes. Both deployment configurations pass their health checks and a live query. Review regressions against the original [evaluation](evaluation.md).

## Migration and rollback

1. Preserve the current application revision, AI Act artifacts, cache and database backup. Verify the backup can be restored before replacing any existing store.
2. Build the new graph in a separate database and use a separate Qdrant storage directory. Keep the old deployment serving its original stores. If an isolated database is unavailable, use a disposable local Neo4j instance for validation.
3. Run the phase checks, compare representative AI Act answers and inspect cross-law evidence. Check for stale nodes when a provision disappears because `MERGE` alone does not remove obsolete records.
4. Switch the app, graph, vector store, manifests and cache together. If validation fails, restore the previous application and store configuration as a unit.
5. Retain the previous stores until the new deployment is accepted. Any cleanup is a separate operation.

## Adding the next regulation

Register its metadata and examples, inspect the HTML, and add fixtures for unfamiliar structures. Run extraction and review counts, missing text, citation paths and unresolved references. Build its graph and vectors in isolation, rerun reference resolution, and test that existing laws still return the same evidence. Introduce a document-specific parser override only for a demonstrated layout difference.
