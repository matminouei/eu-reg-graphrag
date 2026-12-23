"""Inspect paragraphs in a registered EUR-Lex export."""

if __package__:
    from .inspection import inspect_source
else:
    from inspection import inspect_source

from src.ingestion.eurlex_parser import norm

soup, args = inspect_source(article=True)

container = soup.find(id=f"art_{args.article}")

# 1. What are the DIRECT children of the article container, and their ids?
print(f"=== direct children of div#art_{args.article} ===")
for child in container.find_all(recursive=False):
    cls = child.get("class")
    cid = child.get("id")
    print(f"  <{child.name}> id={cid!r} class={cls}")

# 2. The paragraph divs: id pattern, the oj-normal text, and any table.
print("\n=== paragraph-level divs ===")
for div in container.find_all("div", id=True):
    if div.get("id", "").startswith(f"{args.article:03d}."):
        normals = div.find_all("p", class_="oj-normal", recursive=False)
        tables = div.find_all("table", recursive=False)
        first_text = norm(normals[0].get_text()) if normals else "(no oj-normal)"
        print(f"  id={div['id']!r}  oj-normal={len(normals)}  tables={len(tables)}")
        print(f"     text: {first_text[:90]!r}")

# 3. Inside the FIRST table we find: how are the (a)/(b) cells laid out?
print("\n=== first points-table cell layout ===")
table = container.find("table")
if table:
    for i, row in enumerate(table.find_all("tr")[:3]):
        cells = row.find_all(["td", "th"])
        rendered = [norm(c.get_text(" "))[:60] for c in cells]
        print(f"  row {i}: {len(cells)} cells -> {rendered}")
else:
    print(f"  (no table in Article {args.article})")
