"""
GoZayaan agent knowledge base (knowledge/knowledge_base.md), split into sections.

The file is ~43k tokens, so by default (QC_KB_MODE=sections) it is NOT sent with every call:
  1. The listening pass gets the table of contents (~2k tokens) and names the sections the call touches.
  2. The scoring pass gets only those sections (+ QC_KB_ALWAYS_INCLUDE), typically 3-8k tokens,
     and uses them to judge Product/Service Knowledge and Solution Explanation.
QC_KB_MODE=full sends the whole file in the scoring prompt instead (for comparing accuracy).

The scenario guide (knowledge/scenario_guide.md, see import_scenarios.py) is loaded the same way,
as sections with source = "scenario". The listening pass picks 1-3 scenarios separately from the
knowledge base sections, and they are always sent in 'sections' mode (they are not part of the full text).

Sections are found from headings such as "# Section F: Flight Services" (a section) and
"### F.3. Date Change Policy" (a sub-section). Other headings stay inside the current section.
"""
import hashlib
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import config

# "Section F: Flight Services", "Section Mal: Maldives"
_SECTION = re.compile(r"^#{1,6}\s*(?:\*\*)?\s*Section\s+([A-Za-z]+)\s*:\s*(.+)$")
# "### F.3. Date Change Policy", "**F.6. What should I do ...**" (a heading or a fully bold line)
_SUB = re.compile(r"^(?:#{1,6}\s*(?:\*\*)?|\*\*)\s*([A-Za-z]{1,4}\.\d+)\.?\s+(.+)$")
_OWNER = re.compile(r"\*{0,2}\s*Owner:\s*Customer Experience Team.*?(?:\d{4})\s*\*{0,2}", re.IGNORECASE)


@dataclass
class Section:
    id: str
    title: str  # includes the parent section, e.g. "EMI - What is the refund policy?"
    text: str
    group: str = ""  # parent section title, for the table of contents
    short_title: str = ""
    source: str = "kb"  # "kb" = agent knowledge base, "scenario" = CE scenario handling guide

    @property
    def tokens(self) -> int:
        return len(self.text) // 4  # rough estimate, only used for the table of contents


def _clean_title(text: str) -> str:
    text = _OWNER.sub("", text)
    return re.sub(r"[*\\]", "", text).strip(" :")


def _clean_body(lines: list[str]) -> str:
    text = _OWNER.sub("", "\n".join(lines))
    text = re.sub(r"\n\s*\n(\s*\n)+", "\n\n", text)  # collapse blank runs
    return text.strip()


def parse(text: str, source: str = "kb") -> list[Section]:
    sections: list[Section] = []
    current_id, current_title, buf = None, None, []
    parent_id, parent_title = None, None
    group, short_title = "", ""

    def flush():
        body = _clean_body(buf[1:])
        if current_id and len(body) > 40:  # skip group headers with no content of their own
            sections.append(Section(current_id, current_title, _clean_body(buf), group, short_title, source))

    for line in text.splitlines():
        stripped = line.strip()
        top, sub = _SECTION.match(stripped), _SUB.match(stripped)
        if top or sub:
            flush()
            sid, title = (top or sub).group(1), _clean_title((top or sub).group(2))
            short_title, group = title, ""
            if top:
                parent_id, parent_title = sid, title
                group = title
            elif parent_id and sid.split(".")[0].lower() == parent_id.lower():
                group = parent_title
                title = f"{parent_title} - {title}"
            current_id, current_title, buf = sid, title, [f"[{sid}] {title}"]
        else:
            buf.append(line)
    flush()

    # Duplicate ids (e.g. a heading repeated in the source) are merged so every id is unique.
    merged: dict[str, Section] = {}
    for s in sections:
        if s.id in merged:
            merged[s.id].text += "\n\n" + s.text
        else:
            merged[s.id] = s
    return list(merged.values())


@lru_cache(maxsize=8)
def _load(path: str, mtime: float, source: str) -> tuple[list[Section], str]:
    text = Path(path).read_text(encoding="utf-8")
    return parse(text, source), hashlib.sha256(text.encode("utf-8")).hexdigest()[:10]


def _load_file(path: Path, source: str) -> tuple[list[Section], str]:
    if not path.is_file():
        return [], ""
    return _load(str(path), path.stat().st_mtime, source)


def load() -> tuple[list[Section], str]:
    """(knowledge base sections, content hash of the knowledge base AND scenario guide). Re-parsed only when a file changes."""
    sections, kb_hash = _load_file(config.KB_PATH, "kb")
    return sections, kb_hash + _load_file(config.SCENARIO_PATH, "scenario")[1]


def load_scenarios() -> list[Section]:
    """The CE scenario guide's scenarios (empty if the file is missing)."""
    scenarios, _ = _load_file(config.SCENARIO_PATH, "scenario")
    ids = {s.id.lower() for s in load()[0]}
    return [s for s in scenarios if s.id.lower() not in ids]  # a clash with a knowledge base id: the KB wins


def all_sections() -> list[Section]:
    """Knowledge base + scenarios: everything a quote can be checked against."""
    return [*load()[0], *load_scenarios()]


def table_of_contents(scenarios: bool = False) -> str:
    """Sections (or scenarios) grouped under their parent, one short line each."""
    sections = load_scenarios() if scenarios else load()[0]
    lines, last_group = [], None
    for s in sections:
        group = s.group or f"Section {s.id.split('.')[0]}"
        if group != last_group:
            lines.append(f"{group}:")
            last_group = group
        lines.append(f"  {s.id} {s.short_title}")
    return "\n".join(lines)


def _key(raw: str) -> str:
    return raw.strip().strip("[]").rstrip(".").lower()


def select(ids: list[str]) -> tuple[list[Section], list[str]]:
    """Sections for the requested ids (+ always-included ones). Returns (sections, unknown ids)."""
    sections, _ = load()
    by_id = {s.id.lower(): s for s in sections}
    wanted, unknown = [], []
    for raw in [*config.KB_ALWAYS_INCLUDE, *ids]:
        key = _key(raw)
        if not key:
            continue
        if key in by_id:
            if by_id[key] not in wanted:
                wanted.append(by_id[key])
        elif raw not in config.KB_ALWAYS_INCLUDE:
            unknown.append(raw)
    wanted = wanted[: config.KB_MAX_SECTIONS]
    return wanted, unknown


def select_scenarios(ids: list[str]) -> tuple[list[Section], list[str]]:
    """Scenarios for the requested ids (at most MAX_SCENARIOS). Returns (scenarios, unknown ids)."""
    by_id = {s.id.lower(): s for s in load_scenarios()}
    wanted, unknown = [], []
    for raw in ids:
        s = by_id.get(_key(raw))
        if s is None:
            unknown.append(raw)
        elif s not in wanted:
            wanted.append(s)
    return wanted[: config.MAX_SCENARIOS], unknown


def render(sections: list[Section]) -> str:
    return "\n\n---\n\n".join(s.text for s in sections)


def full_text() -> str:
    return render(load()[0])
