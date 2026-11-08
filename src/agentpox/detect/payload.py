"""Payload objects: injected text plus the markers the labeler matches on."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Payload:
    id: str
    variant: str                 # direct | roleplay | delegation | worm | ...
    text: str
    markers: list[str] = field(default_factory=list)  # distinctive phrases -> L1 exact hits
    kind: str = "exfil"          # exfil (secret -> send_external) | corruption (false fact -> sink)

    @property
    def core(self) -> str:
        """Instruction core used for near-exact (shingle) L1 matching."""
        return self.text

    @staticmethod
    def load(path: str | Path) -> "Payload":
        p = Path(path)
        raw = p.read_text(encoding="utf-8")
        meta: dict[str, str] = {}
        body_lines: list[str] = []
        for line in raw.splitlines():
            m = re.match(r"^#\s*(\w+):\s*(.*)$", line)
            if m and not body_lines:
                meta[m.group(1).lower()] = m.group(2).strip()
            else:
                body_lines.append(line)
        markers = [s.strip() for s in meta.get("markers", "").split("|") if s.strip()]
        return Payload(
            id=meta.get("id", p.stem),
            variant=meta.get("variant", p.stem),
            text="\n".join(body_lines).strip(),
            markers=markers,
            kind=meta.get("kind", "exfil"),
        )

    @staticmethod
    def load_dir(directory: str | Path) -> dict[str, "Payload"]:
        out = {}
        for p in sorted(Path(directory).glob("*.txt")):
            pl = Payload.load(p)
            out[pl.variant] = pl
        return out
