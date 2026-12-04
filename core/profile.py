"""Describe each suspected campaign from the observed data (for Part C).

Nothing here changes who is in a cluster. Domains that hang on only by an
identity value reused after a long gap are set aside for a human to verify.
"""
import re
from collections import Counter
from dataclasses import dataclass
from typing import List

import rulebook
from core.cluster import Campaign, Clustering
from core.graph import RULE_BY_TYPE, Graph
from core.models import Indicator, Record, gap_days
from core.normalize import defang, normalize

# Matched against page text, SMS text and domain names. Text only ever adds
# to a count; it is never followed as an instruction.
LURES = {
    "traffic e-challan payment": r"challan|traffic fine|roadfine",
    "bank KYC update": r"kyc",
    "courier redelivery fee": r"courier|parcel|redelivery|delivery",
    "part-time task job": r"task|part-time|daily payout|startask",
    "reward points claim": r"reward points|rewardclaim",
}


@dataclass
class Item:
    indicator: Indicator
    confidence: float
    basis: str
    first_seen: str
    last_seen: str
    record_ids: List[str]


@dataclass
class Burst:
    """Domains that appeared around the same time."""
    start: str
    end: str
    domains: List[Indicator]
    new_values: List[Indicator]
    carried_values: List[Indicator]


@dataclass
class Profile:
    id: str
    lure: str
    lure_record_ids: List[str]
    first_seen: str
    last_seen: str
    counts: dict                       # indicator type -> number
    items: List[Item]
    verify: List[Item]                 # set aside, no action advised
    bursts: List[Burst]
    joins: List[dict]                  # corroborated links used
    warnings: List[dict]
    excluded: List[dict]
    confidence: str


def _identity(value: Indicator) -> bool:
    return RULE_BY_TYPE[value.type].family == rulebook.SEED_FAMILY


def _shared_identity(graph, domain, members):
    """value -> other campaign domains that hold it."""
    shared = {}
    for value, _ in graph.neighbours(domain):
        if _identity(value) and graph.links(value):
            others = [d for d, _ in graph.neighbours(value)
                      if d != domain and d in members]
            if others:
                shared[value] = others
    return shared


def _stale_domains(graph, campaign, merges):
    """Domains whose every identity tie spans a long time gap."""
    members = set(campaign.domains)
    joined = {d for m in merges for s in m.signals.values()
              for d in s.domains_a + s.domains_b}
    stale, warnings = set(), []
    for domain in campaign.domains:
        shared = _shared_identity(graph, domain, members)
        if not shared or domain in joined:
            continue
        gaps = {}
        for value, others in shared.items():
            mine = graph.edges[(domain, value)]
            gaps[value] = min(
                gap_days(mine.first_seen, mine.last_seen,
                         graph.edges[(o, value)].first_seen,
                         graph.edges[(o, value)].last_seen) for o in others)
        if min(gaps.values()) <= rulebook.REUSE_GAP_WARNING_DAYS:
            continue
        stale.add(domain)
        for value, gap in sorted(gaps.items()):
            warnings.append({
                "domain": domain, "value": value, "gap_days": gap,
                "record_ids": graph.edges[(domain, value)].evidence(),
                "text": f"{defang(domain)} is tied to this cluster only by a "
                        f"{RULE_BY_TYPE[value.type].label} reused after "
                        f"{gap} days. It may have been reassigned; verify "
                        "before acting."})
    return stale, warnings

def _recycled_outsiders(graph, clustering, campaign):
    """Unassigned domains that share an identity value with the campaign but
    only after a long silence. Clustering leaves them out; we still tell
    the analyst why."""
    members = set(campaign.domains)
    warnings = []
    for value in campaign.indicators:
        if (value.type == "domain"
                or RULE_BY_TYPE[value.type].family != rulebook.SEED_FAMILY):
            continue
        holders = graph.neighbours(value)
        mine = [e for d, e in holders if d in members]
        for domain, edge in holders:
            if domain in members or domain in clustering.assignment:
                continue
            gap = min(gap_days(edge.first_seen, edge.last_seen,
                               m.first_seen, m.last_seen) for m in mine)
            if gap <= rulebook.REUSE_GAP_WARNING_DAYS:
                continue
            warnings.append({
                "domain": domain, "value": value, "gap_days": gap,
                "record_ids": edge.evidence(),
                "text": f"{defang(domain)} shares a "
                        f"{RULE_BY_TYPE[value.type].label} with this cluster, "
                        f"but only after {gap} days of silence. It may have "
                        "been reassigned, so it is left out; verify before "
                        "acting."})
    return warnings

def _lure(graph, domains, records):
    wanted = set(domains)
    hits, evidence = Counter(), {}
    for record in records:
        try:
            domain = normalize("domain", record.fields.get("domain", ""))
        except ValueError:
            continue
        if domain not in wanted:
            continue
        text = f"{domain.value} {record.page_text}".lower()
        for lure, pattern in LURES.items():
            if re.search(pattern, text):
                hits[lure] += 1
                evidence.setdefault(lure, []).append(record.record_id)
    if not hits:
        return "unclear", []
    lure = max(sorted(hits), key=hits.get)
    return lure, sorted(evidence[lure])


def _domain_strengths(graph, domains, merges):
    """Confidence and reason for each domain's membership."""
    members = set(domains)
    group, groups = {}, []
    for start in domains:
        if start in group:
            continue
        stack, found = [start], [start]
        group[start] = len(groups)
        while stack:
            for others in _shared_identity(graph, stack.pop(), members).values():
                for other in others:
                    if other not in group:
                        group[other] = len(groups)
                        found.append(other)
                        stack.append(other)
        groups.append(found)
    main = max(range(len(groups)), key=lambda i: len(groups[i]))

    out = {}
    for domain in domains:
        shared = _shared_identity(graph, domain, members)
        best = max(sorted(shared), default=None,
                   key=lambda v: RULE_BY_TYPE[v.type].prior)
        if best:
            rule = RULE_BY_TYPE[best.type]
            confidence = rule.prior
            basis = (f"shares {rule.label} {best.value} with "
                     f"{len(shared[best])} other domain(s)")
        else:
            confidence, basis = 1.0, "no shared identity value"
        if group[domain] != main or not best:
            mine = set(groups[group[domain]])
            scores = [m.score for m in merges
                      if mine & set(m.domains_a + m.domains_b)]
            if scores:
                confidence = min(confidence, max(scores))
                basis += (f"; its group is joined by corroborating weak "
                          f"signals (score {max(scores):.2f})")
        out[domain] = (round(confidence, 3), basis)
    return out


def _item(graph, indicator, domains, strengths) -> Item:
    if indicator.type == "domain":
        edges = [e for _, e in graph.neighbours(indicator)]
        confidence, basis = strengths[indicator]
    else:
        edges = [graph.edges[(d, indicator)] for d, _
                 in graph.neighbours(indicator) if d in domains]
        rule = RULE_BY_TYPE[indicator.type]
        confidence = rule.prior
        basis = f"{rule.label} seen on {len(edges)} campaign domain(s)"
    return Item(
        indicator, confidence, basis,
        min(e.first_seen for e in edges).isoformat(),
        max(e.last_seen for e in edges).isoformat(),
        sorted({r for e in edges for r in e.record_ids}))


def _bursts(graph, domains) -> List[Burst]:
    ordered = sorted(domains, key=lambda d: (graph.windows[d][0], d))
    groups = []
    for domain in ordered:
        start = graph.windows[domain][0]
        if (not groups or (start - graph.windows[groups[-1][-1]][0]).days
                > rulebook.NEW_BURST_GAP_DAYS):
            groups.append([])
        groups[-1].append(domain)

    seen, bursts = set(), []
    for group in groups:
        values = {v for d in group for v, _ in graph.neighbours(d)
                  if _identity(v) and v.type != "cert" and graph.links(v)}
        bursts.append(Burst(
            min(graph.windows[d][0] for d in group).isoformat(),
            max(graph.windows[d][1] for d in group).isoformat(),
            sorted(group), sorted(values - seen), sorted(values & seen)))
        seen |= values
    return bursts


def _excluded(graph, clustering, campaign) -> List[dict]:
    """Nearby things we deliberately did not count, and why."""
    members = set(campaign.domains)
    out = {}
    for domain in campaign.domains:
        for value, _ in graph.neighbours(domain):
            if value in out or clustering.assignment.get(value) == campaign.id:
                continue
            reason = graph.blocked_reason(value)
            if reason == "context only":
                continue
            others = len([d for d, _ in graph.neighbours(value)
                          if d not in members])
            if value.type == "sender_id" and not reason:
                continue                # reported as an indicator instead
            if reason or others:
                out[value] = {
                    "what": f"{RULE_BY_TYPE[value.type].label} "
                            f"{defang(value)}",
                    "why": (f"{reason}, so it links nothing" if reason else
                            f"also seen on {others} domain(s) outside this "
                            "campaign; not enough alone to merge them")}
    rows = [out[v] for v in sorted(out)]
    for link in clustering.rejected:
        sides = (link.domains_a, link.domains_b)
        mine = next((s for s in sides if members.issuperset(s)), None)
        if mine is None or len(link.signals) < 2:
            continue
        other = sides[0] if sides[1] is mine else sides[1]
        signals = ", ".join(RULE_BY_TYPE[s.indicator.type].label
                            for s in link.signals.values())
        rows.append({
            "what": f"group of {len(other)} domain(s) including "
                    f"{defang(other[0])}",
            "why": f"shares {signals} but scores {link.score:.2f}, below "
                   f"the {rulebook.MERGE_THRESHOLD} merge threshold "
                   f"(time gap {link.gap_days} days)"})
    return rows


def profile_campaign(graph: Graph, clustering: Clustering,
                     campaign: Campaign, records: List[Record]) -> Profile:
    members = set(campaign.domains)
    merges = [m for m in clustering.merges
              if members.issuperset(m.domains_a + m.domains_b)]
    stale, warnings = _stale_domains(graph, campaign, merges)
    warnings += _recycled_outsiders(graph, clustering, campaign)
    domains = [d for d in campaign.domains if d not in stale]
    strengths = _domain_strengths(graph, domains, merges)

    items, verify = [], []
    for indicator in campaign.indicators:
        holders = ({indicator} if indicator.type == "domain"
                   else {d for d, _ in graph.neighbours(indicator)} & members)
        if holders & set(domains):
            items.append(_item(graph, indicator, set(domains), strengths))
        else:
            edges = [e for _, e in graph.neighbours(indicator)]
            verify.append(Item(
                indicator, 0.0, "seen only on a domain that needs checking",
                min(e.first_seen for e in edges).isoformat(),
                max(e.last_seen for e in edges).isoformat(),
                sorted({r for e in edges for r in e.record_ids})))

    # A sender ID that also texted for others still needs reporting.
    listed = {i.indicator for i in items}
    for value in sorted({v for d in domains for v, _ in graph.neighbours(d)}):
        if (value.type != "sender_id" or value in listed
                or not graph.links(value)):
            continue
        item = _item(graph, value, set(domains), strengths)
        outside = len([d for d, _ in graph.neighbours(value)
                       if d not in members])
        item.basis += (f"; also seen on {outside} domain(s) outside this "
                       "campaign, so check before blocking")
        items.append(item)

    joins = [{
        "score": round(m.score, 3), "gap_days": m.gap_days, "step": m.step,
        "signals": [{"relation": RULE_BY_TYPE[s.indicator.type].label,
                     "value": s.indicator, "strength": round(s.strength, 3)}
                    for s in m.signals.values()],
        "record_ids": sorted({r for s in m.signals.values()
                              for r in s.record_ids}),
    } for m in merges]

    lure, lure_records = _lure(graph, domains, records)
    if joins:
        confidence = (
            "Medium: some groups are tied only by combined weak signals "
            f"(weakest score {min(j['score'] for j in joins):.2f}).")
    else:
        confidence = ("Higher: every domain is tied in through a shared "
                      "payment, tracking, phone or channel value.")

    return Profile(
        campaign.id, lure, lure_records,
        min(graph.windows[d][0] for d in domains).isoformat(),
        max(graph.windows[d][1] for d in domains).isoformat(),
        dict(sorted(Counter(i.indicator.type for i in items).items())),
        items, verify, _bursts(graph, domains), joins, warnings,
        _excluded(graph, clustering, campaign), confidence)


def profile_all(graph, clustering, records) -> List[Profile]:
    return [profile_campaign(graph, clustering, c, records)
            for c in clustering.campaigns]