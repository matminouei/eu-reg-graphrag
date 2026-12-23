"""Inspect structure in a registered EUR-Lex export."""

from collections import Counter

if __package__:
    from .inspection import inspect_source
else:
    from inspection import inspect_source

from src.ingestion.eurlex_parser import norm

soup, args = inspect_source(article=True)

# 1. Basic shape of the document.
print("=== document ===")
print("title:", soup.title.get_text(strip=True) if soup.title else "(none)")
print("total elements:", len(soup.find_all(True)))

# 2. The structural vocabulary: which CSS classes appear, and how often.
class_counter = Counter()
for el in soup.find_all(True):
    for cls in el.get("class", []):
        class_counter[cls] += 1
print("\n=== top 15 CSS classes ===")
for cls, n in class_counter.most_common(15):
    print(f"  {n:5d}  {cls}")

# 3. Confirm oj-ti-art marks "Article N" headings.
art_titles = soup.find_all(class_="oj-ti-art")
print(f"\n=== oj-ti-art elements: {len(art_titles)} ===")
for el in art_titles[:5]:
    print("   ", el.name, "|", repr(el.get_text(" ", strip=True)))

# 4. Inspect the selected subdivision.
heading = next((el for el in art_titles if norm(el.get_text()) == f"Article {args.article}"), None)
print(f"\n=== Article {args.article} subdivision ===")
if heading:
    sub = heading.find_parent(class_="eli-subdivision")
    if sub:
        print("subdivision id:", sub.get("id"))
        print(sub.prettify()[:1400])
    else:
        print("(no eli-subdivision parent)")
        print(heading.parent.prettify()[:900])
else:
    print("headings seen:", [norm(el.get_text()) for el in art_titles[:8]])

# 5. Are cross-references hyperlinked? (the reason we chose HTML)
links = soup.find_all("a", href=True)
internal = [a for a in links if a["href"].startswith("#")]
print(f"\n=== hyperlinks: {len(links)} total, {len(internal)} internal (#...) ===")
for a in internal[:8]:
    print("   ", repr(norm(a.get_text())[:45]), "->", a["href"])
