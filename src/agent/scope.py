"""Resolve a question within the selected laws before any LLM or retrieval call."""

import re
from src.regulations import enabled, load_registry


class Clarification(ValueError):
    pass


def resolve_scope(query, selected=None):
    selected = tuple(enabled() if selected is None else selected)
    registry = load_registry()
    if not selected or not set(selected) <= registry.keys():
        raise Clarification("Select a registered regulation.")
    named = set()
    for key, reg in registry.items():
        terms = [*reg.aliases, reg.celex, f"{reg.celex[1:5]}/{int(reg.celex[6:])}"]
        if any(re.search(rf"\b{re.escape(term)}\b", query, re.I) for term in terms):
            named.add(key)
    if named - set(selected):
        raise Clarification("Your question names a regulation outside the selection. Change the scope first.")
    if len(selected) > 1 and not named and re.search(r"\b(article\s+\d+|annex\s+[ivxlcdm]+)\b", query, re.I):
        if not re.search(r"\b(both|compare|each)\b", query, re.I):
            raise Clarification("Which regulation do you mean? Name it or select one in the sidebar.")
    if named and not re.search(r"\b(both|compare|each|other (laws?|regulations?))\b", query, re.I):
        return tuple(k for k in selected if k in named)
    return selected
