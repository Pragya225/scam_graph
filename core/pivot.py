"""One seed in, connected indicators out, each with its reason (Part A).

Only domains, identity values and corroborated cluster links are followed.
A shared kit, IP, nameserver or sender ID is never followed on its own
(unless it is the seed): sites that only share one are listed as weak leads.

Path strength is the product of configured edge confidences. It ranks
paths; it is not a probability of common ownership.
"""
import heapq
import math
from dataclasses import asdict, dataclass, field
from typing import Dict, List, Optional

import rulebook
from core.cluster import Clustering, cluster
from core.graph import RULE_BY_TYPE, Graph
from core.models import Indicator, gap_days
from core.normalize import defang, parse_seed


@dataclass
class Hop:
    source: Indicator
    target: Indicator
    relation: str
    confidence: float
    record_ids: List[str]


@dataclass
class Connection:
    indicator: Indicator
    strength: float
    path: List[Hop]
    first_seen: str
    last_seen: str
    weak: bool                          # some hop is weak evidence
    alternatives: List[dict] = field(default_factory=list)


@dataclass
class PivotResult:
    seed: Indicator
    campaign: Optional[str]
    linked: List[Connection]            # domains and identity values
    observed: List[dict]                # kit, IP, etc. on linked domains
    weak_leads: List[dict]              # share only a weak value
    same_campaign: List[Indicator]      # clustered, but beyond path range
    not_used: List[dict]                # hubs and context values

    def to_dict(self) -> dict:
        return asdict(self)


def _bridges(graph: Graph, clustering: Clustering) -> Dict[Indicator, list]:
    """Extra domain-to-domain edges from corroborated merges."""
    bridges = {}
    for link in clustering.merges:
        families = " + ".join(
            RULE_BY_TYPE[s.indicator.type].label
            for s in link.signals.values())
        records = sorted({r for s in link.signals.values()
                          for r in s.record_ids})
        sides = []
        for attr in ("domains_a", "domains_b"):
            seen = [d for s in link.signals.values() for d in getattr(s, attr)]
            narrow = sorted({d for d in seen if seen.count(d)
                             >= rulebook.MIN_MERGE_FAMILIES})
            sides.append(narrow or sorted(set(seen)))
        for a in sides[0]:
            for b in sides[1]:
                for x, y in ((a, b), (b, a)):
                    bridges.setdefault(x, []).append(
                        (y, f"corroborated cluster link ({families})",
                         link.score, records))
    return bridges


def _followable(graph, node, seed) -> bool:
    if node == seed or node.type == "domain":
        return True
    return RULE_BY_TYPE[node.type].family == rulebook.SEED_FAMILY


def _steps(graph, bridges, node):
    """(neighbour, relation, confidence, record_ids) for every usable edge."""
    for other, edge in graph.neighbours(node):
        value = edge.other
        if graph.links(value):
            yield other, edge.rule.label, edge.rule.prior, edge.evidence()
    yield from bridges.get(node, [])


def _best_paths(graph, bridges, seed):
    """Dijkstra on -log(confidence), so the shortest path is the strongest."""
    max_cost = -math.log(rulebook.MIN_PATH_STRENGTH) + 1e-9
    cost, paths = {seed: 0.0}, {seed: []}
    queue = [(0.0, seed)]
    while queue:
        so_far, node = heapq.heappop(queue)
        if (so_far > cost[node] or len(paths[node]) >= rulebook.MAX_HOPS
                or not _followable(graph, node, seed)):
            continue
        for other, relation, confidence, records in _steps(graph, bridges, node):
            total = so_far - math.log(confidence)
            if total <= max_cost and total < cost.get(other, math.inf):
                cost[other] = total
                paths[other] = paths[node] + [
                    Hop(node, other, relation, confidence, records)]
                heapq.heappush(queue, (total, other))
    return cost, paths


def _alternatives(graph, bridges, seed, node, cost, paths) -> List[dict]:
    """Other routes in, reported as support and never added together."""
    best_previous = paths[node][-1].source
    found = []
    for other, relation, confidence, records in _steps(graph, bridges, node):
        if (other == best_previous or other not in paths
                or not _followable(graph, other, seed)
                or any(h.target == node for h in paths[other])):
            continue
        strength = math.exp(-cost[other]) * confidence
        if strength >= rulebook.MIN_PATH_STRENGTH:
            found.append({"via": other, "relation": relation,
                          "strength": round(strength, 3),
                          "record_ids": records})
    found.sort(key=lambda a: (-a["strength"], a["via"]))
    return found[:rulebook.MAX_ALTERNATIVE_PATHS]


def _seen(graph, node):
    if node.type == "domain":
        first, last = graph.windows[node]
    else:
        edges = [e for _, e in graph.neighbours(node)]
        first = min(e.first_seen for e in edges)
        last = max(e.last_seen for e in edges)
    return first.isoformat(), last.isoformat()


def pivot(graph: Graph, seed_text: str,
          clustering: Optional[Clustering] = None) -> PivotResult:
    seed = parse_seed(seed_text)
    if seed not in graph:
        raise KeyError(f"{defang(seed)} is not in the data")
    clustering = clustering or cluster(graph)
    campaign = clustering.assignment.get(seed)

    reason = graph.blocked_reason(seed)
    if reason:
        return PivotResult(seed, campaign, [], [], [], [], [{
            "indicator": seed, "reason": reason}])

    bridges = _bridges(graph, clustering)
    cost, paths = _best_paths(graph, bridges, seed)

    linked = []
    for node, path in paths.items():
        if node == seed or not _followable(graph, node, seed):
            continue
        first, last = _seen(graph, node)
        linked.append(Connection(
            node, round(math.exp(-cost[node]), 3), path, first, last,
            any(h.confidence < rulebook.WEAK_EDGE_BELOW for h in path),
            _alternatives(graph, bridges, seed, node, cost, paths)))
    linked.sort(key=lambda c: (-c.strength, c.indicator))

    domains = sorted({n for n in paths if n.type == "domain"})
    observed, not_used = {}, {}
    for domain in domains:
        for value, edge in graph.neighbours(domain):
            if value == seed:
                continue
            blocked = graph.blocked_reason(value)
            if blocked:
                not_used[value] = {"indicator": value, "reason": blocked}
            elif edge.rule.family != rulebook.SEED_FAMILY:
                item = observed.setdefault(value, {
                    "indicator": value, "relation": edge.rule.label,
                    "confidence": edge.rule.prior, "domains": [],
                    "record_ids": set()})
                item["domains"].append(domain)
                item["record_ids"].update(edge.record_ids)

    leads = {}
    for value, item in sorted(observed.items()):
        rule = RULE_BY_TYPE[value.type]
        for other, edge in graph.neighbours(value):
            if other in paths:
                continue
            gap = min(gap_days(*graph.windows[d], *graph.windows[other])
                      for d in item["domains"])
            strength = rule.prior * rulebook.temporal_factor(rule, gap)
            if strength == 0:
                continue
            if other not in leads or strength > leads[other]["strength"]:
                leads[other] = {
                    "indicator": other, "via": value, "relation": rule.label,
                    "strength": round(strength, 3), "gap_days": gap,
                    "record_ids": edge.evidence()}
        item["record_ids"] = sorted(item["record_ids"])

    beyond = []
    found = clustering.campaign_of(seed)
    if found:
        beyond = [d for d in found.domains if d not in paths]
        for domain in beyond:
            leads.pop(domain, None)

    return PivotResult(
        seed, campaign, linked, [observed[v] for v in sorted(observed)],
        sorted(leads.values(),
               key=lambda x: (-x["strength"], x["indicator"])),
        beyond, [not_used[v] for v in sorted(not_used)])


def explain(connection: Connection) -> str:
    """The path in words, one hop per line, with its evidence."""
    return "\n".join(
        f"{n}. {defang(h.source)} -> {defang(h.target)}: {h.relation}, "
        f"confidence {h.confidence:.2f} (records {', '.join(h.record_ids[:5])}"
        f"{', ...' if len(h.record_ids) > 5 else ''})"
        for n, h in enumerate(connection.path, 1))