"""Parse one registered English EUR-Lex HTML snapshot into an isolated document."""

import argparse
import json
import re
import warnings
from pathlib import Path

from bs4 import BeautifulSoup, XMLParsedAsHTMLWarning

from src.regulations import Regulation, load_registry

PARA_ID_RE = re.compile(r"^\d{3}\.\d{3}$")
RCT_ID_RE = re.compile(r"^rct_(\d+)$")
ANX_ID_RE = re.compile(r"^anx_")


def read_html(html: str) -> BeautifulSoup:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", XMLParsedAsHTMLWarning)
        return BeautifulSoup(html, "lxml")


def norm(s: str) -> str:
    """Collapse the non-breaking spaces (\xa0) EUR-Lex uses, then trim."""
    return s.replace("\xa0", " ").strip()


def cell_label_text(cells) -> tuple[str, str] | None:
    """Split a point/item row into (label, text) by CONTENT, not position.

    Some tables are 2-cell (`['1.', 'text']`, e.g. Annex III) and some have a
    leading empty spacer cell (`['', '1.', 'text']`, e.g. Annex I). Dropping
    empty cells first makes both layouts work: first non-empty = label, rest =
    text. Returns None if there isn't a label + text pair.
    """
    return _label_text([norm(c.get_text(" ")) for c in cells])


def _label_text(values):
    vals = [v for v in values if v]
    if len(vals) < 2:
        return None
    return vals[0], " ".join(vals[1:])


def _blocks(container):
    """Retain source order and table boundaries for subsequent chunking."""
    for child in container.find_all(recursive=False):
        classes = set(child.get("class", []))
        if classes & {"oj-ti-art", "eli-title", "oj-doc-ti"}:
            continue
        text = norm(child.get_text(" "))
        if not text:
            continue
        if child.name == "table":
            rows = [
                [norm(cell.get_text(" ")) for cell in row.find_all(["td", "th"], recursive=False)]
                for row in child.find_all("tr") if row.find_parent("table") is child
            ]
            yield {"kind": "table", "text": text, "rows": rows, "data_table": "oj-table" in classes}
        elif "oj-ti-grseq-1" in classes:
            yield {"kind": "heading", "text": text}
        elif "oj-note" in classes:
            yield {"kind": "note", "text": text}
        elif child.name == "div" and not classes and not child.get("id"):
            yield {"kind": "quotation", "text": text}
        elif classes & {"oj-normal", "oj-enumeration-spacing"}:
            yield {"kind": "prose", "text": text}
        else:
            raise ValueError(f"{container.get('id')}: unsupported {child.name} {classes}")


def _items(blocks):
    for block in blocks:
        if block["kind"] == "table" and not block["data_table"]:
            for row in block["rows"]:
                pair = _label_text(row)
                if pair:
                    yield {"label": pair[0], "text": pair[1]}


def parse_paragraphs(container) -> list[dict]:
    numbered = container.find_all("div", id=PARA_ID_RE, recursive=False)
    if numbered:
        for child in container.find_all(recursive=False):
            if not (PARA_ID_RE.match(child.get("id", "")) or
                    {"oj-ti-art", "eli-title"} & set(child.get("class", []))):
                raise ValueError(f"{container['id']}: unexpected sibling of numbered paragraph")
    paragraphs = []
    for div in numbered or [container]:
        blocks = list(_blocks(div))
        parts, points = [], []
        for block in blocks:
            items = list(_items([block]))
            points.extend(items)
            parts.extend([f"{p['label']} {p['text']}" for p in items] or [block["text"]])
        text = "\n".join(parts)
        number = None
        if numbered:
            number = int(div["id"].split(".")[1])
            text = re.sub(r"^\d+\.\s+", "", text)
        if not text:
            raise ValueError(f"{div['id']}: empty paragraph")
        paragraphs.append({"para_id": div["id"], "number": number, "text": text,
                           "points": points, "blocks": blocks})
    return paragraphs


def parse_articles(soup) -> list[dict]:
    articles = []
    for heading in soup.find_all(class_="oj-ti-art"):
        container = heading.find_parent(class_="eli-subdivision")
        label = norm(heading.get_text())
        match = re.fullmatch(r"Article\s+(\d+)", label)
        if not match or not container or container.get("id") != f"art_{match[1]}":
            raise ValueError(f"Unsupported article heading or anchor: {label}")
        title = container.find(class_="oj-sti-art")
        if not title:
            raise ValueError(f"{container['id']}: missing title")
        articles.append({
            "id": container["id"], "number": int(match[1]), "label": label,
            "title": norm(title.get_text()).rstrip("`").strip(),
            "paragraphs": parse_paragraphs(container),
        })
    return articles


def parse_recitals(soup) -> list[dict]:
    return [
        {"number": int(div["id"][4:]), "type": "recital",
         "text": re.sub(r"^\(\d+\)\s*", "", norm(div.get_text(" ")))}
        for div in soup.find_all("div", class_="eli-subdivision", id=RCT_ID_RE)
    ]


def parse_annexes(soup) -> list[dict]:
    annexes = []
    for div in soup.find_all("div", class_="eli-container", id=ANX_ID_RE):
        titles = div.find_all("p", class_="oj-doc-ti", recursive=False)
        roman = div["id"][4:]
        if len(titles) != 2 or norm(titles[0].get_text()) != f"ANNEX {roman}":
            raise ValueError(f"{div['id']}: unsupported annex headings")
        blocks = list(_blocks(div))
        annexes.append({
            "id": div["id"], "label": f"ANNEX {roman}", "roman": roman,
            "title": norm(titles[1].get_text()), "blocks": blocks,
            "text": "\n".join(b["text"] for b in blocks), "items": list(_items(blocks)),
        })
    return annexes


def parse_document(html: str, regulation: Regulation) -> dict:
    soup = read_html(html)
    # Official Journal export titles encode year, five-digit number and language.
    title = soup.title.get_text(strip=True) if soup.title else ""
    identity = re.match(r"L_(\d{4})(\d{5})([A-Z]{2})\.", title)
    if identity:
        year, number, language = identity.groups()
        if f"3{year}R{int(number):04d}" != regulation.celex or language != regulation.language:
            raise ValueError(f"{title} does not match {regulation.celex} ({regulation.language})")
    return {
        "celex": regulation.celex, "title": regulation.title, "source_url": regulation.source_url,
        "recitals": parse_recitals(soup), "articles": parse_articles(soup),
        "annexes": parse_annexes(soup),
    }


def validate(doc: dict, regulation: Regulation) -> dict:
    counts = {key: len(doc[key]) for key in ("articles", "recitals", "annexes")}
    counts["paragraphs"] = sum(len(a["paragraphs"]) for a in doc["articles"])
    if counts != regulation.expected:
        raise ValueError(f"{regulation.slug}: found {counts}, expected {regulation.expected}")
    for key in ("articles", "recitals"):
        if [item["number"] for item in doc[key]] != list(range(1, counts[key] + 1)):
            raise ValueError(f"{regulation.slug}: unexpected {key} sequence")
    return counts


def ingest(regulation: Regulation, output: Path | None = None) -> None:
    doc = parse_document(regulation.source.read_text(encoding="utf-8"), regulation)
    counts = validate(doc, regulation)
    output = output or regulation.output
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{regulation.celex} {counts} -> {output}")


def main():
    registry = load_registry()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--regulation", required=True, choices=registry)
    args = parser.parse_args()
    ingest(registry[args.regulation])


if __name__ == "__main__":
    main()
