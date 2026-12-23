"""
Module 6, task 6.2 — run the gold set through each retrieval strategy.

For every (question, strategy) we record the answer, the citations retrieved,
and an interpretable retrieval metric: context_recall = fraction of the
expected articles/annexes that retrieval actually surfaced. This is what
directly shows graph/hybrid beating vector on cross-reference questions.

Resumable: results are saved after each run, so a timeout just resumes. Each row
records the models that produced it, so results from different model generations
can't be silently mixed.

Run (repeat until DONE):  uv run python -m src.eval.run_eval [--strategies vector graph]
"""

import argparse
import json
from src.regulations import scope_regs, cli_scope, scope_arg
from src.identifiers import provision
from src.app.cache import versions
from pathlib import Path

from src.agent.agent import ask_traced
from src.config import GEN_MODEL, ROUTER_MODEL

GOLD_PATH = Path("data/eval/gold.json")
RESULTS_PATH = Path("data/eval/results_multi.json")
STRATEGIES = ["vector", "graph", "hybrid"]

def cases(scope):
    for reg in scope_regs(scope):
        path = GOLD_PATH if reg.slug == "ai_act" else Path("regulations") / reg.slug / "gold.json"
        for q in json.loads(path.read_text()):
            expected = [provision(reg.celex, article=n) for n in q["expected_articles"]]
            expected.extend(provision(reg.celex, annex=n) for n in q["expected_annexes"])
            yield {**q, "scope": [reg.slug], "expected": expected}
    if len(scope) > 1:
        for q in json.loads(Path("data/eval/cross_regulation.json").read_text()):
            if set(q["scope"]) <= set(scope):
                yield q


def context_recall(expected, units):
    got = {u["provision_id"] for u in units}
    return len(set(expected) & got) / len(set(expected)) if expected else None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--strategies", nargs="+", choices=STRATEGIES, default=STRATEGIES)
    scope_arg(ap)
    args = ap.parse_args()
    strategies = args.strategies

    gold = list(cases(cli_scope(args)))
    results = []
    if RESULTS_PATH.exists():
        results = json.loads(RESULTS_PATH.read_text(encoding="utf-8"))
    stale = {r.get("gen_model") for r in results} - {GEN_MODEL}
    if stale:
        raise SystemExit(
            f"{RESULTS_PATH} holds results from other models {stale}; archive it "
            "before evaluating with " + GEN_MODEL
        )
    if any(r["versions"] != versions(r["scope"]) for r in results):
        raise SystemExit("Archive the previous results before changing corpus versions")
    done = {(r["id"], r["strategy"]) for r in results}

    todo = [(q, s) for q in gold for s in strategies if (q["id"], s) not in done]
    print(f"{len(done)} done, {len(todo)} to run")

    for q, strategy in todo:
        res = ask_traced(q["question"], strategy, q["scope"])
        if fb := res["trace"]["retrieve"].get("fallback"):
            # A degraded run would be scored as the wrong strategy — never record it.
            raise SystemExit(f"aborting [{q['id']} {strategy}]: {fb}")
        units = res["trace"]["retrieve"]["units"]
        citations = [u["citation"] for u in units]
        recall = context_recall(q["expected"], units)

        results.append({
            "id": q["id"],
            "category": q["category"],
            "strategy": strategy,
            "gen_model": GEN_MODEL,
            "router_model": ROUTER_MODEL,
            "question": q["question"],
            "reference_answer": q["reference_answer"],
            "answer": res["answer"],
            "retrieved_citations": citations,
            "contexts": [res["trace"]["generate"]["context"]],
            "scope": q["scope"], "versions": versions(q["scope"]),
            "expected": q["expected"], "retrieved_ids": [u["provision_id"] for u in units],
            "context_recall": recall,
            "retrieve_latency": res["trace"]["retrieve"]["latency"],
            "gen_tokens": res["trace"]["generate"]["tokens"]["total"],
        })
        RESULTS_PATH.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
        rc = "n/a" if recall is None else f"{recall:.2f}"
        print(f"  [{q['id']:<5} {strategy:<7}] recall={rc}")

    print(f"DONE — {len(results)} runs -> {RESULTS_PATH}")


if __name__ == "__main__":
    main()
