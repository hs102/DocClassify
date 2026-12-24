"""Customer-defined document types."""
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class DocType:
    key: str
    name: str
    accept: tuple[str, ...]
    reject: tuple[str, ...]


KEY_PATTERN = re.compile(r"[a-z0-9_]{1,64}")
RESERVED_KEYS = {"other", "unreadable"}  # choices the model is always offered


def _text(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def validate(key: str, value: dict) -> DocType:
    """Build a DocType from raw data, or raise ValueError saying what is wrong."""
    if not KEY_PATTERN.fullmatch(key):
        raise ValueError(f"{key!r}: a type key is 1-64 characters of a-z, 0-9 and _")
    if key in RESERVED_KEYS:
        raise ValueError(f"{key}: this type key is reserved")
    if not isinstance(value, dict) or not _text(value.get("name")):
        raise ValueError(f"{key}: a name is required")
    if not value.get("accept"):
        raise ValueError(f"{key}: at least one accept rule is required")
    for field in ("accept", "reject"):
        rules = value.get(field, [])
        if not isinstance(rules, (list, tuple)) or not all(_text(rule) for rule in rules):
            raise ValueError(f"{key}: {field} must be a list of non-empty rules")
    return DocType(key, value["name"], tuple(value["accept"]), tuple(value.get("reject", ())))


def load(path: Path) -> dict[str, DocType]:
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    return {key: validate(key, value) for key, value in raw.items()}
