"""Content-addressed replay cache for LLM calls.

Key: sha256(model + system + messages + tools + temperature). Cached hits make
re-analysis free and make the analysis notebook reproducible without an API key.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


def prompt_hash(model: str, system: str, messages: list[dict], tools: list[str], temperature: float) -> str:
    blob = json.dumps(
        {"model": model, "system": system, "messages": messages,
         "tools": sorted(tools), "temperature": round(float(temperature), 4)},
        sort_keys=True, ensure_ascii=False,
    )
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


@dataclass
class ReplayCache:
    root: Path
    enabled: bool = True
    hits: int = 0
    misses: int = 0
    _mem: dict[str, dict] = field(default_factory=dict)
    _lock: Any = field(default_factory=threading.Lock)

    def __post_init__(self) -> None:
        self.root = Path(self.root)
        if self.enabled:
            self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        return self.root / key[:2] / f"{key}.json"

    def get(self, key: str) -> dict | None:
        if not self.enabled:
            return None
        with self._lock:
            if key in self._mem:
                self.hits += 1
                return self._mem[key]
        p = self._path(key)
        if p.exists():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                return None
            with self._lock:
                self._mem[key] = data
                self.hits += 1
            return data
        with self._lock:
            self.misses += 1
        return None

    def put(self, key: str, value: dict) -> None:
        if not self.enabled:
            return
        with self._lock:
            self._mem[key] = value
        p = self._path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        # Per-writer temp name: parallel sweeps sharing a cache can hit the same
        # key (identical prompts across defenses) at the same moment. A shared
        # ".tmp" name makes them collide, and on Windows the loser of the
        # rename gets PermissionError. The value is content-addressed, so if
        # another writer already landed it, that copy is as good as ours.
        tmp = p.with_name(f"{p.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
        try:
            tmp.replace(p)
        except PermissionError:
            tmp.unlink(missing_ok=True)
            if not p.exists():
                raise

    @property
    def hit_rate(self) -> float:
        total = self.hits + self.misses
        return self.hits / total if total else 0.0

    def stats(self) -> dict:
        return {"hits": self.hits, "misses": self.misses, "hit_rate": round(self.hit_rate, 3)}
