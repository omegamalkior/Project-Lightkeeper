"""Standalone field journal example using the shared offline save library."""
from html import escape

SECTION = "field-journal-v1"


def observe(profile, role, event_id, species):
    """Record one trusted observation. A retry must reuse the same event ID."""
    if not isinstance(species, str) or not species.strip():
        raise ValueError("A species name is required")
    name = species.strip().casefold()

    def record(draft):
        journal = draft.system(SECTION)
        journal["observations"] = journal.get("observations", 0) + 1
        journal.setdefault("species", {})[name] = True
        unlocked = journal.setdefault("unlocked", {})
        if journal["observations"] >= 3:
            unlocked["achievement"] = True
        if len(journal["species"]) >= 2:
            unlocked["collection"] = True
        if unlocked.get("achievement") and unlocked.get("collection"):
            unlocked["triumph"] = True
        return True

    return profile.apply_once(role, SECTION, event_id, record)


def render(profile, role):
    """Build a self-contained, read-only HTML view of the saved journal."""
    journal = profile.read(role).system(SECTION)
    unlocked = journal.get("unlocked", {})
    species = journal.get("species", {})
    rows = [
        ("achievement", "Patient observer", journal.get("observations", 0), 3),
        ("collection", "Two species", len(species), 2),
        ("triumph", "Field researcher",
         sum(bool(unlocked.get(key)) for key in ("achievement", "collection")), 2),
    ]
    cards = []
    for key, title, count, goal in rows:
        state = "Unlocked" if unlocked.get(key) else "Locked"
        cards.append(
            f'<article><small>{key.title()}</small><h2>{title}</h2>'
            f'<progress aria-label="{title}" max="{goal}" value="{min(count, goal)}"></progress>'
            f'<p>{state} · {min(count, goal)} / {goal}</p></article>')
    names = ", ".join(escape(name) for name in sorted(species)) or "No observations yet"
    return """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Field journal</title><style>
body{background:#f4f3eb;color:#163f38;font:17px/1.5 system-ui;margin:6% auto;
max-width:960px;padding:1rem}main{display:grid;gap:1rem;
grid-template-columns:repeat(auto-fit,minmax(min(240px,100%),1fr))}
article{background:white;border:1px solid #c3d7cb;border-radius:14px;padding:1.5rem}
small{letter-spacing:.1em;text-transform:uppercase}h2{font-size:1.25rem}
progress{accent-color:#176a53;width:100%}p{overflow-wrap:anywhere}
</style><body><small>Offline example</small><h1>Field journal</h1><main>""" + (
        "".join(cards) + f"</main><h2>Species recorded</h2><p>{names}</p></body></html>")
