"""Score the tool: sample world, held-out seeds, baseline, ablations and
a check of path strength against observed precision.

    python3 -m eval.run

This package is the only code that reads the answer key.
"""
import argparse
import json
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

import rulebook
from core import graph as graph_module
from core.cluster import cluster
from core.graph import Graph
from core.models import read_records
from core.pivot import pivot
from eval.bcubed import bcubed
from world.generate import generate

HELD_OUT_SEEDS = range(201, 211)     # first used after the last world change
BANDS = ((0.75, 1.01), (0.60, 0.75), (0.45, 0.60), (0.30, 0.45), (0.0, 0.30))
SEEDS_PER_CAMPAIGN = 4


def predict(records):
    graph = Graph.build(records)
    result = cluster(graph)
    return graph, result, {i.key: c for i, c in result.assignment.items()}


def baseline(records):
    """Naive: connected components over every edge except the ASN."""
    graph = Graph.build(records)
    predicted = {}
    for number, start in enumerate(graph.indicators()):
        if start.key in predicted or start.type == "asn":
            continue
        stack = [start]
        predicted[start.key] = f"B{number}"
        while stack:
            for other, _ in graph.neighbours(stack.pop()):
                if other.key not in predicted and other.type != "asn":
                    predicted[other.key] = f"B{number}"
                    stack.append(other)
    return predicted


@contextmanager
def patched(rule_change=None, **settings):
    """Temporarily change the rulebook for an ablation."""
    tables = (rulebook.RULES, graph_module.RULE_BY_TYPE)
    saved_tables = [dict(t) for t in tables]
    saved = {name: getattr(rulebook, name) for name in settings}
    try:
        if rule_change:
            for table in tables:
                for key, rule in list(table.items()):
                    table[key] = replace(rule, **rule_change)
        for name, value in settings.items():
            setattr(rulebook, name, value)
        yield
    finally:
        for table, old in zip(tables, saved_tables):
            table.update(old)
        for name, value in saved.items():
            setattr(rulebook, name, value)


def without_hub_gating(records):
    original = Graph.blocked_reason
    Graph.blocked_reason = lambda self, ind: (
        "context only" if ind.type == "asn" else None)
    try:
        return predict(records)[2]
    finally:
        Graph.blocked_reason = original


def without_corroboration(records):
    with patched(MIN_MERGE_FAMILIES=1, MERGE_THRESHOLD=0.30,
                 NEVER_SUFFICIENT_ALONE=None):
        return predict(records)[2]


def without_time_decay(records):
    with patched({"tau_days": None, "max_gap_days": None}):
        return predict(records)[2]


def identity_only(records):
    with patched(MERGE_THRESHOLD=2.0, ATTACH_THRESHOLD=2.0):
        return predict(records)[2]


VARIANTS = {
    "full tool": lambda records: predict(records)[2],
    "naive baseline": baseline,
    "no hub gating": without_hub_gating,
    "no corroboration rule": without_corroboration,
    "no time decay": without_time_decay,
    "identity links only": identity_only,
}


def score(records, labels, predicted):
    return {"campaign": bcubed(labels, predicted, campaigns_only=True),
            "all": bcubed(labels, predicted)}


def cluster_facts(records, labels):
    """Did any cluster mix owners; was any campaign split?"""
    _, result, _ = predict(records)
    mixed, kinds, count = 0, set(), {}
    for campaign in result.campaigns:
        owners = {labels[d.key] for d in campaign.domains}
        if len(owners) > 1:
            mixed += 1
            kinds.update(owners)
        for owner in owners - {"benign"}:
            count[owner] = count.get(owner, 0) + 1
    return {"mixed_clusters": mixed, "mixed_owners": sorted(kinds),
            "split_campaigns": sorted(k for k, n in count.items() if n > 1)}


def calibration(worlds):
    """How often a link in each strength band joins the same campaign."""
    tally = {kind: [[0, 0] for _ in BANDS]
             for kind in ("linked", "weak lead")}
    for records, labels in worlds:
        graph, result, _ = predict(records)
        for campaign in result.campaigns:
            step = max(1, len(campaign.domains) // SEEDS_PER_CAMPAIGN)
            for seed in campaign.domains[::step][:SEEDS_PER_CAMPAIGN]:
                found = pivot(graph, seed.value, result)
                pairs = [("linked", c.indicator, c.strength)
                         for c in found.linked]
                pairs += [("weak lead", x["indicator"], x["strength"])
                          for x in found.weak_leads]
                for kind, other, strength in pairs:
                    if other.type != "domain" or labels[seed.key] == "benign":
                        continue
                    band = next(i for i, (low, high) in enumerate(BANDS)
                                if low <= strength < high)
                    tally[kind][band][0] += (
                        labels[other.key] == labels[seed.key])
                    tally[kind][band][1] += 1
    return [{"kind": kind, "band": f"{low:.2f}-{min(high, 1):.2f}",
             "correct": c, "links": n, "precision": c / n}
            for kind, rows in tally.items()
            for (low, high), (c, n) in zip(BANDS, rows) if n]


def held_out(profile):
    worlds = []
    for seed in HELD_OUT_SEEDS:
        records, key = generate(seed, profile)
        worlds.append((records, key["labels"]))

    variants = {}
    for name, run in VARIANTS.items():
        scores = [score(r, lab, run(r)) for r, lab in worlds]
        f1 = [s["campaign"]["f1"] for s in scores]
        variants[name] = {
            "precision": sum(s["campaign"]["precision"] for s in scores)
            / len(scores),
            "recall": sum(s["campaign"]["recall"] for s in scores)
            / len(scores),
            "mean_f1": sum(f1) / len(f1), "min_f1": min(f1),
            "all_f1": sum(s["all"]["f1"] for s in scores) / len(scores)}

    facts = [cluster_facts(r, lab) for r, lab in worlds]
    return {
        "worlds": len(worlds), "variants": variants,
        "mixed_clusters": sum(f["mixed_clusters"] for f in facts),
        "mixed_owners": sorted({o for f in facts for o in f["mixed_owners"]}),
        "worlds_with_a_split": sum(bool(f["split_campaigns"]) for f in facts),
        "calibration": calibration(worlds)}


def to_markdown(report):
    sample = report["sample"]
    lines = [
        "# Evaluation", "",
        "Synthetic data: we wrote both the generator and the tool, so these "
        "numbers show robustness inside our world, not real-world accuracy.",
        "", f"## Sample world (seed {sample['seed']})", "",
        "| Scope | Precision | Recall | B-cubed F1 | Items |",
        "|---|---|---|---|---|"]
    for name in ("campaign", "all"):
        s = sample["scores"][name]
        lines.append(f"| {name} indicators | {s['precision']:.3f} | "
                     f"{s['recall']:.3f} | {s['f1']:.3f} | {s['items']} |")

    for profile, data in report["held_out"].items():
        lines += [
            "", f"## Held-out, {profile} profile ({data['worlds']} unseen "
            "seeds)", "",
            "Precision, recall and F1 are over campaign indicators.", "",
            "| Variant | Precision | Recall | Mean F1 | Min F1 | "
            "All-indicator F1 |", "|---|---|---|---|---|---|"]
        for name, v in data["variants"].items():
            lines.append(
                f"| {name} | {v['precision']:.3f} | {v['recall']:.3f} | "
                f"{v['mean_f1']:.3f} | {v['min_f1']:.3f} | "
                f"{v['all_f1']:.3f} |")
        lines += [
            "", f"Clusters mixing two owners: {data['mixed_clusters']}. "
            f"Owners found in mixed clusters: "
            f"{', '.join(data['mixed_owners']) or 'none'}. "
            f"Worlds where a campaign was split: "
            f"{data['worlds_with_a_split']}/{data['worlds']}.", "",
            "| Result type | Path strength | Same campaign | Links |",
            "|---|---|---|---|"]
        for row in data["calibration"]:
            lines.append(f"| {row['kind']} | {row['band']} | "
                         f"{row['precision']:.3f} | {row['links']} |")
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--world", default="world_data")
    parser.add_argument("--out", default="outputs")
    args = parser.parse_args(argv)

    records = read_records(Path(args.world) / "records.jsonl")
    key = json.loads(
        (Path(args.world) / "answer_key.json").read_text(encoding="utf-8"))
    report = {
        "sample": {"seed": key["seed"], "scores": score(
            records, key["labels"], predict(records)[2])},
        "held_out": {p: held_out(p) for p in ("standard", "hard")}}

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "eval.json").write_text(
        json.dumps(report, indent=1) + "\n", encoding="utf-8")
    text = to_markdown(report)
    (out / "eval.md").write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()