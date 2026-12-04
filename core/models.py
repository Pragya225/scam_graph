"""Data shapes shared by the world generator and the engine."""
import json
from dataclasses import dataclass, field
from datetime import date
from typing import Dict, Iterable, List

RECORD_KINDS = ("page", "sms", "channel", "app")


@dataclass(frozen=True, order=True)
class Indicator:
    type: str    # domain, upi, phone, ip, ...
    value: str

    @property
    def key(self) -> str:
        return f"{self.type}:{self.value}"


@dataclass
class Record:
    """One observation. `fields` holds only what was actually seen."""
    record_id: str
    kind: str
    first_seen: date
    last_seen: date
    fields: Dict[str, str] = field(default_factory=dict)
    page_text: str = ""          # untrusted data, never interpreted
    cert_wildcard: bool = False

    def __post_init__(self):
        if self.kind not in RECORD_KINDS:
            raise ValueError(f"{self.record_id}: unknown kind {self.kind!r}")
        if self.last_seen < self.first_seen:
            raise ValueError(f"{self.record_id}: last_seen before first_seen")

    def to_dict(self) -> dict:
        return {
            "record_id": self.record_id,
            "kind": self.kind,
            "first_seen": self.first_seen.isoformat(),
            "last_seen": self.last_seen.isoformat(),
            "fields": self.fields,
            "page_text": self.page_text,
            "cert_wildcard": self.cert_wildcard,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "Record":
        return cls(
            record_id=d["record_id"],
            kind=d["kind"],
            first_seen=date.fromisoformat(d["first_seen"]),
            last_seen=date.fromisoformat(d["last_seen"]),
            fields=dict(d.get("fields", {})),
            page_text=d.get("page_text", ""),
            cert_wildcard=d.get("cert_wildcard", False),
        )


def gap_days(a_first: date, a_last: date, b_first: date, b_last: date) -> int:
    """Days between two activity windows; 0 if they overlap."""
    return max(0, (b_first - a_last).days, (a_first - b_last).days)


def write_records(path, records: Iterable[Record]) -> None:
    with open(path, "w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r.to_dict(), sort_keys=True) + "\n")


def read_records(path) -> List[Record]:
    with open(path, encoding="utf-8") as f:
        return [Record.from_dict(json.loads(line)) for line in f if line.strip()]