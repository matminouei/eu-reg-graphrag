"""Small synthetic fixtures run in CI. Full local snapshots exercise both builds."""

import json
from dataclasses import replace
from pathlib import Path

import pytest

from src.ingestion.eurlex_parser import ingest, parse_document, validate
from src.ingestion.parse_ai_act import parse_document as parse_ai_act
from src.regulations import ROOT, load_registry

REGISTRY = load_registry()


def fixture(slug):
    return (Path(__file__).parent / "fixtures" / f"{slug}.html").read_text(encoding="utf-8")


def test_ai_act_compatibility_and_order():
    doc = parse_ai_act(fixture("ai_act"))
    assert doc == parse_document(fixture("ai_act"), REGISTRY["ai_act"])
    assert doc["recitals"][0]["text"] == "Recital example."
    first, amendment = doc["articles"]
    assert first["paragraphs"][0]["text"] == "Introduction\n(a) First point\nContinuation"
    assert amendment["paragraphs"][0]["text"].endswith("‘Quoted text.’")


def test_cra_table_and_repeated_annex_labels():
    doc = parse_document(fixture("cra"), REGISTRY["cra"])
    assert doc["celex"] == "32024R2847"
    assert doc["source_url"].endswith("32024R2847")
    assert "Cyber Resilience Act" in doc["title"]
    para = doc["articles"][0]["paragraphs"][0]
    assert para["points"] == []
    assert para["blocks"][1]["rows"] == [["16", "18", "Vehicle", "", "x"]]
    blocks = doc["annexes"][0]["blocks"]
    assert [b["kind"] for b in blocks] == ["heading", "table", "heading", "table"]
    assert [b["text"] for b in blocks[::2]] == ["Class I", "Class II"]


def test_bad_input_does_not_replace_previous_document(tmp_path):
    source, output = tmp_path / "input.html", tmp_path / "out.json"
    output.write_text("previous")
    reg = replace(REGISTRY["cra"], source=source, output=output)
    for html, error in [(fixture("ai_act"), "does not match"), ("<p>Challenge</p>", "expected")]:
        source.write_text(html)
        with pytest.raises(ValueError, match=error):
            ingest(reg)
        assert output.read_text() == "previous"


def test_unknown_layout_identifies_anchor():
    html = fixture("cra").replace('class="oj-normal"', 'class="unknown"')
    with pytest.raises(ValueError, match="art_68"):
        parse_document(html, REGISTRY["cra"])


@pytest.mark.parametrize("field,old,new", [
    ("slug", "cra", "ai_act"), ("celex", "32024R2847", "32024R1689"),
])
def test_registry_rejects_duplicate_identity(tmp_path, field, old, new):
    for slug in REGISTRY:
        path = Path("regulations") / slug / "config.toml"
        (tmp_path / path.parent).mkdir(parents=True)
        config = (ROOT / path).read_text()
        (tmp_path / path).write_text(config.replace(f'{field} = "{old}"', f'{field} = "{new}"'))
    with pytest.raises(ValueError, match="duplicate"):
        load_registry(tmp_path)


@pytest.mark.skipif(not all(r.source.exists() for r in REGISTRY.values()), reason="local HTML required")
def test_full_builds_are_isolated(tmp_path):
    outputs = {}
    for slug in ("ai_act", "cra"):
        reg = REGISTRY[slug]
        target = tmp_path / reg.output.relative_to(ROOT)
        ingest(reg, target)
        doc = json.loads(target.read_text())
        assert doc["celex"] == reg.celex
        assert validate(doc, reg) == reg.expected
        outputs[target] = target.read_bytes()
    assert len(outputs) == 2
    assert all(path.read_bytes() == data for path, data in outputs.items())
