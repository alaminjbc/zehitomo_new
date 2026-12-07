"""Match a finished scrape by service is outside this module.

Inside one service, a run is the same only when combination id and postal
code both match. A later upload of the same sheet with a new postal code
is a new run and must not overwrite the old one.
"""

from __future__ import annotations


def combination_id_of(key: str, record: dict) -> str:
    explicit = str(record.get("combination_id") or "").strip()
    if explicit:
        return explicit
    text = str(key)
    if "#" in text:
        return text.split("#", 1)[0]
    return text


def postal_of(record: dict) -> str:
    return str(record.get("postal_code") or "").strip()


def same_run(key: str, record: dict, combo_id: str, postal: str) -> bool:
    return (
        combination_id_of(key, record) == combo_id
        and postal_of(record) == (postal or "").strip()
    )


def already_scraped(done: dict, combo_id: str, postal: str) -> bool:
    """True when this service already has this combination id + postal."""
    if not isinstance(done, dict):
        return False
    for key, record in done.items():
        if isinstance(record, dict) and same_run(str(key), record, combo_id, postal):
            return True
    return False


def save_key(done: dict, combo_id: str, postal: str) -> str:
    """Key to write. Reuse the old key for the same postal; never clobber another."""
    postal = (postal or "").strip()
    if isinstance(done, dict):
        for key, record in done.items():
            if isinstance(record, dict) and same_run(str(key), record, combo_id, postal):
                return str(key)
        existing = done.get(combo_id)
        if isinstance(existing, dict) and not same_run(combo_id, existing, combo_id, postal):
            return f"{combo_id}#{postal}"
    return combo_id
