"""
Shared logic for the Discord Sphagn-ordle: stage names, species parsing (a port of the browser version),
and the rules of a round. Pure Python - no Discord or Pillow needed here, so it is easy to test.
"""
import json
import re
from pathlib import Path

# Same stages, same order as the "Quiz - Wordle" tab in index.html.
STAGES = [
    ("Plant Live",          re.compile(r"^plant[\s_-]*li(?:ve|fe)(?![a-z])", re.I)),
    ("Branch",              re.compile(r"^branch(?![a-z])(?![\s_-]*(?:leaf|cortex))", re.I)),
    ("Branch Leaf",         re.compile(r"^branch[\s_-]*leaf(?![a-z])(?![\s_-]*section)", re.I)),
    ("Branch Cortex",       re.compile(r"^branch[\s_-]*cortex(?![a-z])", re.I)),
    ("Branch Leaf Section", re.compile(r"^branch[\s_-]*leaf[\s_-]*section(?![a-z])", re.I)),
    ("Stem Leaf",           re.compile(r"^stem[\s_-]*leaf(?![a-z])", re.I)),
    ("Stem Cortex",         re.compile(r"^stem[\s_-]*cortex(?![a-z])", re.I)),
]
STAGE_LABELS = [s[0] for s in STAGES]
MAX_GUESSES = len(STAGES)
NO_SECTION = {"Unassigned", "Unplaced", ""}

SPECIES_FOLDER_RE = re.compile(r"^\s*(?:S|Sphagnum)\.?[\s_]+(?:(?:cf|aff)\.?[\s_]+)?([A-Za-z][A-Za-z-]+)")
UNCERTAIN_RE = re.compile(r"most likely|probabl|possibl|\?|\bcf\b|\baff\b", re.I)


# ------------------------------------------------------------------ taxonomy (read from index.html, the single source of truth)
class Taxonomy:
    def __init__(self, species_rows):
        # rows: [section, epithet, authority, synonyms, in_NA_flora]
        self.section_of = {}
        self.known = set()
        self.syn = {}
        for sec, ep, _auth, syn, _na in species_rows:
            self.section_of["Sphagnum " + ep] = sec
            self.known.add(ep)
            for t in (syn or "").split(";"):
                t = t.strip()
                if re.fullmatch(r"[a-z][a-z-]+", t):
                    self.syn[t] = ep

    @classmethod
    def from_index_html(cls, path):
        s = Path(path).read_text(encoding="utf-8")
        i = s.index("const TAXON_SPECIES=") + len("const TAXON_SPECIES=")
        j = s.index(";\n", i)
        return cls(json.loads(s[i:j]))

    def section(self, species):
        return self.section_of.get(species, "Unassigned")

    def section_hint(self, species):
        sec = self.section(species)
        return "" if sec in NO_SECTION else sec


def parse_species(path, tax):
    """'Sphagnum_Images/Self_Taken/S capillifolium CGCC1/Branch 1.jpg' -> ('Sphagnum capillifolium', uncertain)."""
    dirs = [d for d in path.replace("\\", "/").split("/") if d][:-1]
    first = None
    for i, d in enumerate(dirs):
        m = SPECIES_FOLDER_RE.match(d)
        if not m:
            continue
        ep = m.group(1).lower()
        if ep == "images" and i == 0:
            continue
        if ep in tax.syn and ep not in tax.known:
            ep = tax.syn[ep]
        hit = ("Sphagnum " + ep, bool(UNCERTAIN_RE.search(d)))
        if ep in tax.known:
            return hit
        if first is None:
            first = hit
    return first


def normalize_guess(text, tax, extra_species=()):
    """'S. capillifolium' / 'sphagnum capillifolium' / 'capillifolium' -> 'Sphagnum capillifolium' or ''."""
    t = re.sub(r"[._]", " ", str(text or "").lower()).strip()
    t = re.sub(r"^(sphagnum|s)\s+", "", t).strip()
    if not re.fullmatch(r"[a-z][a-z-]+", t):
        return ""
    if t not in tax.known and t in tax.syn:
        t = tax.syn[t]
    sp = "Sphagnum " + t
    return sp if (t in tax.known or sp in set(extra_species)) else ""


# ------------------------------------------------------------------ one round
def short(sp):
    return sp.replace("Sphagnum ", "S. ")


def new_state(game_id):
    return {"game": game_id, "guesses": [], "over": False, "won": False}


def images_shown(state, game):
    n = len(game["images"])
    if state["over"]:
        return n
    return min(n, 1 + len(state["guesses"]))


def apply_guess(state, game, species, tax, user=None):
    """
    Applies one (already normalised) guess. Returns a dict:
      kind: 'right' | 'close' | 'wrong' | 'duplicate'
      section: the guessed species' section ('' if none),  over/won flags, new_image (index or None)
    Wrong guesses reveal the next image; MAX_GUESSES wrong guesses end the round.
    """
    if state["over"]:
        return {"kind": "over"}
    if any(g["species"] == species for g in state["guesses"]):
        return {"kind": "duplicate"}
    sec, want = tax.section_hint(species), tax.section_hint(game["species"])
    if species == game["species"]:
        kind = "right"
    elif sec and want and sec == want:
        kind = "close"
    else:
        kind = "wrong"
    before = images_shown(state, game)
    state["guesses"].append({"species": species, "kind": kind, "section": sec, "user": user})
    if kind == "right":
        state["over"], state["won"] = True, True
    elif len(state["guesses"]) >= MAX_GUESSES:
        state["over"] = True
    after = images_shown(state, game)
    return {"kind": kind, "section": sec, "over": state["over"], "won": state["won"],
            "new_image": after - 1 if (after > before and not state["over"]) else None}
