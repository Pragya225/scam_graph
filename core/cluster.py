"""Group domains into suspected campaigns (Part B).

1. Domains sharing a linking identity value are one cluster.
2. Clusters merge only on evidence from at least two signal families,
   discounted for the time gap between their activity.
3. Small leftovers join a campaign on similar evidence, else stay unassigned.
"""
from dataclasses import dataclass
from datetime import date
from typing import Dict, List, Optional, Set, Tuple

import rulebook
from core.graph import RULE_BY_TYPE, Graph
from core.models import Indicator, gap_days


@dataclass
class Signal:
    """The best shared value of one family between two clusters."""
    indicator: Indicator
    strength: float
    factor: float
    domains_a: List[Indicator]
    domains_b: List[Indicator]
    record_ids: List[str]


@dataclass
class Link:
    """Evidence between two clusters, whether or not it caused a merge."""
    step: str                      # "merge", "attach" or "rejected"
    domains_a: List[Indicator]
    domains_b: List[Indicator]
    gap_days: int
    score: float
    signals: Dict[str, Signal]     # family -> signal


@dataclass
class Campaign:
    id: str
    domains: List[Indicator]
    indicators: List[Indicator]    # everything assigned, domains included
    first_seen: date
    last_seen: date


@dataclass
class Clustering:
    campaigns: List[Campaign]
    assignment: Dict[Indicator, str]   # absent = unassigned
    merges: List[Link]                 # every non-identity join, in order
    rejected: List[Link]               # near misses, for the case file

    def campaign_of(self, indicator: Indicator) -> Optional[Campaign]:
        cid = self.assignment.get(indicator)
        return next((c for c in self.campaigns if c.id == cid), None)


class _UnionFind:
    def __init__(self, items):
        self.parent = {i: i for i in items}

    def find(self, item):
        while self.parent[item] != item:
            self.parent[item] = self.parent[self.parent[item]]
            item = self.parent[item]
        return item

    def union(self, a, b):
        a, b = sorted((self.find(a), self.find(b)))
        self.parent[b] = a

    def groups(self) -> Dict[Indicator, Set[Indicator]]:
        out = {}
        for item in self.parent:
            out.setdefault(self.find(item), set()).add(item)
        return out


def _window(graph: Graph, domains) -> Tuple[date, date]:
    windows = [graph.windows[d] for d in domains]
    return min(w[0] for w in windows), max(w[1] for w in windows)

def _time_groups(graph: Graph, domains, max_gap: int) -> List[List[Indicator]]:
    """Split the holders of one identity value wherever activity pauses for
    more than max_gap days (a long silence = probably a recycled value)."""
    ordered = sorted(domains, key=lambda d: (graph.windows[d], d))
    groups = [[ordered[0]]]
    reach = graph.windows[ordered[0]][1]
    for domain in ordered[1:]:
        first, last = graph.windows[domain]
        if (first - reach).days > max_gap:
            groups.append([domain])
            reach = last
        else:
            groups[-1].append(domain)
            reach = max(reach, last)
    return groups

def _candidates(graph: Graph, uf: _UnionFind) -> List[Link]:
    """Score every pair of clusters that shares a non-identity value."""
    groups = uf.groups()
    windows = {root: _window(graph, ds) for root, ds in groups.items()}
    pairs = {}
    for value in graph.indicators():
        if value.type == "domain" or not graph.links(value):
            continue
        rule = RULE_BY_TYPE[value.type]
        if rule.family == rulebook.SEED_FAMILY:
            continue
        holders = {}
        for domain, edge in graph.neighbours(value):
            holders.setdefault(uf.find(domain), []).append((domain, edge))

        roots = sorted(holders)
        for i, a in enumerate(roots):
            for b in roots[i + 1:]:
                gap = gap_days(*windows[a], *windows[b])
                factor = rulebook.temporal_factor(rule, gap)
                if factor == 0:
                    continue
                signal = Signal(
                    value, rule.prior * factor, factor,
                    [d for d, _ in holders[a]], [d for d, _ in holders[b]],
                    sorted({r for _, e in holders[a] + holders[b]
                            for r in e.record_ids}))
                link = pairs.setdefault((a, b), Link(
                    "rejected", sorted(groups[a]), sorted(groups[b]),
                    gap, 0.0, {}))
                best = link.signals.get(rule.family)
                if best is None or signal.strength > best.strength:
                    link.signals[rule.family] = signal

    for link in pairs.values():
        link.score = rulebook.noisy_or(
            s.strength for s in link.signals.values())
    return sorted(pairs.values(),
                  key=lambda c: (-c.score, c.domains_a[0], c.domains_b[0]))


def _corroborated(link: Link, threshold: float) -> bool:
    families = set(link.signals)
    return (len(families) >= rulebook.MIN_MERGE_FAMILIES
            and families != {rulebook.NEVER_SUFFICIENT_ALONE}
            and link.score >= threshold)


def _is_campaign(domains) -> bool:
    return len(domains) >= rulebook.MIN_CAMPAIGN_DOMAINS


def cluster(graph: Graph) -> Clustering:
    uf = _UnionFind(graph.domains())

    for value in graph.indicators():                       # step 1
        if value.type == "domain" or not graph.links(value):
            continue
        if RULE_BY_TYPE[value.type].family != rulebook.SEED_FAMILY:
            continue
        holders = [d for d, _ in graph.neighbours(value)]
        for group in _time_groups(graph, holders,
                                  rulebook.IDENTITY_LINK_MAX_GAP_DAYS):
            for other in group[1:]:
                uf.union(group[0], other)

    merges = []
    while True:                                            # step 2
        link = next((c for c in _candidates(graph, uf)
                     if _corroborated(c, rulebook.MERGE_THRESHOLD)), None)
        if link is None:
            break
        link.step = "merge"
        merges.append(link)
        uf.union(link.domains_a[0], link.domains_b[0])

    attached = set()                                       # step 3
    for link in _candidates(graph, uf):
        small, big = sorted((link.domains_a, link.domains_b), key=len)
        if (_is_campaign(small) or not _is_campaign(big)
                or attached.intersection(small)
                or not _corroborated(link, rulebook.ATTACH_THRESHOLD)):
            continue
        link.step = "attach"
        merges.append(link)
        attached.update(small)
        uf.union(small[0], big[0])

    return _result(graph, uf, merges)


def _result(graph, uf, merges) -> Clustering:
    groups = sorted(
        (sorted(ds) for ds in uf.groups().values() if _is_campaign(ds)),
        key=lambda ds: (_window(graph, ds)[0], ds[0]))
    assignment = {d: f"C{n}" for n, ds in enumerate(groups, 1) for d in ds}

    # A value belongs to a campaign only if it links and has one claimant.
    for value in graph.indicators():
        if value.type == "domain" or not graph.links(value):
            continue
        owners = {assignment[d] for d, _ in graph.neighbours(value)
                  if d in assignment}
        if len(owners) == 1:
            assignment[value] = owners.pop()

    campaigns = []
    for n, domains in enumerate(groups, 1):
        cid = f"C{n}"
        first, last = _window(graph, domains)
        campaigns.append(Campaign(
            cid, domains,
            sorted(i for i, c in assignment.items() if c == cid),
            first, last))

    rejected = [c for c in _candidates(graph, uf)
                if _is_campaign(c.domains_a) or _is_campaign(c.domains_b)]
    return Clustering(campaigns, assignment, merges, rejected)