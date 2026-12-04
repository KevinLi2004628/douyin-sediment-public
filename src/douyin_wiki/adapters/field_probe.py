"""Record which JSON field names Douyin responses carry, without any of their values.

Used during an inventory to find where duration and image counts really come from.
Keys that look like IDs, or are not plain identifiers, are replaced by placeholders.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any

_PLAIN_KEY = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,39}\Z")
# Field names are short lowercase words; IDs are long digit runs or base64-like tokens.
_ID_LIKE = re.compile(r"\d{5,}|[A-Za-z0-9_-]{24,}|[A-Z].*[A-Z].*\d|\d.*[A-Z]")
_MAX_DEPTH = 8
MAX_BODY_BYTES = 2_000_000
_MAX_PATHS = 800
_MAX_ENDPOINTS = 50


def _name(key: object) -> str:
    text = str(key)
    if text.isdigit() or _ID_LIKE.search(text):
        return "<id>"
    return text if _PLAIN_KEY.fullmatch(text) else "<key>"


def endpoint_name(path: str) -> str:
    """The URL path with ID-like segments replaced; query strings never reach here."""
    return "/".join(
        "<id>" if segment and (segment.isdigit() or _ID_LIKE.search(segment)) else segment
        for segment in path.split("/")
    )


def key_paths(value: Any, prefix: str = "", depth: int = 0) -> set[str]:
    """Dotted key paths in ``value``; lists collapse to ``[]`` and values are dropped."""
    paths: set[str] = set()
    if depth >= _MAX_DEPTH:
        return paths
    if isinstance(value, dict):
        for key, child in value.items():
            path = f"{prefix}.{_name(key)}" if prefix else _name(key)
            paths.add(path)
            paths |= key_paths(child, path, depth + 1)
    elif isinstance(value, list):
        for child in value:
            paths |= key_paths(child, f"{prefix}[]", depth + 1)
    return paths


class FieldProbe:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._fields: dict[str, set[str]] = {}

    @staticmethod
    def accepts_size(size: int) -> bool:
        return size <= MAX_BODY_BYTES

    def add(self, endpoint: str, body: Any) -> None:
        endpoint = endpoint_name(endpoint)
        if endpoint not in self._fields and len(self._fields) >= _MAX_ENDPOINTS:
            return
        fields = self._fields.setdefault(endpoint, set())
        for path in key_paths(body):
            if len(fields) >= _MAX_PATHS:
                break
            fields.add(path)

    def flush(self) -> None:
        if not self._fields:
            return
        saved: dict[str, list[str]] = {}
        try:
            saved = json.loads(self.path.read_text())["endpoints"]
        except (OSError, ValueError, KeyError, TypeError):
            saved = {}
        output: dict[str, list[str]] = {}
        for endpoint in [*saved, *(e for e in self._fields if e not in saved)]:
            if len(output) >= _MAX_ENDPOINTS:
                break
            fields = set(saved.get(endpoint, [])) | self._fields.get(endpoint, set())
            output[endpoint] = sorted(fields)[:_MAX_PATHS]
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        descriptor, staged = tempfile.mkstemp(dir=self.path.parent, prefix=".fields-")
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                json.dump({"endpoints": output}, handle, ensure_ascii=False, indent=2)
            os.chmod(staged, 0o600)
            os.replace(staged, self.path)
        finally:
            Path(staged).unlink(missing_ok=True)
