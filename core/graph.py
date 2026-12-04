"""Typed graph: every edge joins a domain to something observed on it.

Page text is never read here, so hidden instructions in it cannot change
the graph.
"""
from dataclasses import dataclass, field
from datetime import date
from typing import Dict, Iterable, List, Optional, Set, Tuple

import rulebook
from core.models import Indicator, Record
from core.normalize import normalize

RULE_BY_TYPE = {r.indicator_type: r for r in rulebook.RULES.values()}


@dataclass
class Edge:
    domain: Indicator
    other: Indicator
    first_seen: date
    last_seen: date
    record_ids: Set[str] = field(default_factory=set)

    @property
    def rule(self) -> rulebook.Rule:
        return RULE_BY_TYPE[self.other.type]

    def evidence(self) -> List[str]:
        return sorted(self.record_ids)


class Graph:
    def __init__(self):
        self.edges: Dict[Tuple[Indicator, Indicator], Edge] = {}
        self.adjacent: Dict[Indicator, Dict[Indicator, Edge]] = {}
        self.windows: Dict[Indicator, Tuple[date, date]] = {}   # per domain
        self.wildcard_certs: Set[Indicator] = set()
        self.skipped: List[Tuple[str, str]] = []   # (record_id, reason)

    @classmethod
    def build(cls, records: Iterable[Record]) -> "Graph":
        graph = cls()
        for record in records:
            graph.add(record)
        return graph

    def add(self, record: Record) -> None:
        """Add one observation; also how new data is ingested."""
        try:
            domain = normalize("domain", record.fields.get("domain", ""))
        except ValueError:
            self.skipped.append((record.record_id, "no usable domain"))
            return

        self.adjacent.setdefault(domain, {})
        first, last = self.windows.get(
            domain, (record.first_seen, record.last_seen))
        self.windows[domain] = (min(first, record.first_seen),
                                max(last, record.last_seen))

        for name, rule in rulebook.RULES.items():
            if name not in record.fields:
                continue
            try:
                other = normalize(rule.indicator_type, record.fields[name])
            except ValueError:
                self.skipped.append((record.record_id, f"bad {name}"))
                continue
            if other.type == "cert" and record.cert_wildcard:
                self.wildcard_certs.add(other)
            self._link(domain, other, record)

    def _link(self, domain, other, record) -> None:
        edge = self.edges.get((domain, other))
        if edge is None:
            edge = Edge(domain, other, record.first_seen, record.last_seen)
            self.edges[(domain, other)] = edge
            self.adjacent[domain][other] = edge
            self.adjacent.setdefault(other, {})[domain] = edge
        edge.first_seen = min(edge.first_seen, record.first_seen)
        edge.last_seen = max(edge.last_seen, record.last_seen)
        edge.record_ids.add(record.record_id)

    def __contains__(self, indicator: Indicator) -> bool:
        return indicator in self.adjacent

    def indicators(self) -> List[Indicator]:
        return sorted(self.adjacent)

    def domains(self) -> List[Indicator]:
        return sorted(self.windows)

    def neighbours(self, indicator: Indicator) -> List[Tuple[Indicator, Edge]]:
        return sorted(self.adjacent.get(indicator, {}).items(),
                      key=lambda item: item[0])

    def site_count(self, indicator: Indicator) -> int:
        if indicator.type == "domain":
            return 1
        return len(self.adjacent.get(indicator, {}))

    def blocked_reason(self, indicator: Indicator) -> Optional[str]:
        """Why this value must not link sites together, or None if it may."""
        if indicator.type == "domain":
            return None
        rule = RULE_BY_TYPE[indicator.type]
        if rule.context_only:
            return "context only"
        if indicator in self.wildcard_certs:
            return "wildcard certificate"
        count = self.site_count(indicator)
        if rule.hub_limit is not None and count > rule.hub_limit:
            return f"shared by {count} sites"
        return None

    def links(self, indicator: Indicator) -> bool:
        return self.blocked_reason(indicator) is None