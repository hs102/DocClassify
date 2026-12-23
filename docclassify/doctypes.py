"""Customer-defined document types."""
import tomllib
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class DocType:
    key: str
    name: str
    accept: tuple[str, ...]
    reject: tuple[str, ...]


def load(path: Path) -> dict[str, DocType]:
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    types = {}
    for key, value in raw.items():
        if not value.get("accept"):
            raise ValueError(f"{key}: at least one accept rule is required")
        types[key] = DocType(key, value["name"], tuple(value["accept"]), tuple(value.get("reject", ())))
    return types
