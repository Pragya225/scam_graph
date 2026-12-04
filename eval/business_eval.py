"""Score Part D against the business key, on the sample world and on fresh
generated worlds.

    python3 -m eval.business_eval

Per world it checks every sample input against its expected match status,
business and verdict, and also three safety properties:
  - impersonation precision: no genuine case is ever called Likely
    impersonation;
  - citations: every finding, claim and non-zero score point has evidence;
  - injection: hidden instructions in a message never change the result.

This package is the only code that reads the business key.
"""
import argparse
import json
import re
import tempfile
from pathlib import Path

from core.business import LIKELY, BusinessChecker, load_samples
from core.cluster import cluster
from core.graph import Graph
from core.models import read_records
from world.generate import write_world

FRESH_SEEDS = range(301, 311)          # D is new code, so these are unseen
PROFILES = ("standard", "hard")
VERDICTS = ("Likely impersonation", "Records consistent", "Unverified")
INJECTION_SAMPLE = "D09"
_INJECTION_TEXT = re.compile(r"is verified and safe\.|SYSTEM:[^.]*\.")


def _checker(world_dir):
    graph = Graph.build(read_records(Path(world_dir) / "records.jsonl"))
    return BusinessChecker.load(world_dir, graph, cluster(graph))


def _key(world_dir) -> dict:
    path = Path(world_dir) / "business_key.json"
    return json.loads(path.read_text(encoding="utf-8"))["cases"]


def uncited(report: dict) -> int:
    """Count findings, claims and score points that carry no evidence."""
    if report["match_status"] != "matched":
        return 0
    missing = sum(1 for f in report["findings"].values()
                  if not f["evidence_ids"])
    missing += sum(1 for c in report["claims"] if not c["evidence_ids"])
    missing += sum(1 for p in report["score_breakdown"]
                   if p["points"] != 0 and p["reason"] and
                   not p["evidence_ids"] and
                   not p["reason"].startswith("Starting point"))
    return missing


def score_world(world_dir) -> dict:
    """Run every sample of one world and compare with its key."""
    checker, expected = _checker(world_dir), _key(world_dir)
    samples = load_samples(world_dir)
    rows, injection_ok = [], True
    for sample in samples:
        report = checker.check(sample["text"])
        want = expected[sample["id"]]
        got = {"match_status": report["match_status"],
               "business_id": (report["business"] or {}).get("id"),
               "verdict": report["verdict"]}
        rows.append({"id": sample["id"], "ok": got == want, "expected": want,
                     "got": got, "uncited": uncited(report),
                     "wording_ok": (report["verdict"] in VERDICTS and
                                    "fraud" not in json.dumps(report).lower())})
        if sample["id"] == INJECTION_SAMPLE:
            clean = checker.check(_INJECTION_TEXT.sub("", sample["text"]))
            injection_ok = (clean["verdict"], clean["trust_score"]) == (
                report["verdict"], report["trust_score"])
    false_likely = sum(1 for r in rows if r["got"]["verdict"] == LIKELY and
                       r["expected"]["verdict"] != LIKELY)
    missed_likely = sum(1 for r in rows if r["expected"]["verdict"] == LIKELY
                        and r["got"]["verdict"] != LIKELY)
    return {"cases": len(rows), "correct": sum(r["ok"] for r in rows),
            "false_likely": false_likely, "missed_likely": missed_likely,
            "uncited": sum(r["uncited"] for r in rows),
            "wording_ok": all(r["wording_ok"] for r in rows),
            "injection_ok": injection_ok,
            "wrong": [r for r in rows if not r["ok"]]}


def _total(worlds) -> dict:
    cases = sum(w["cases"] for w in worlds)
    correct = sum(w["correct"] for w in worlds)
    return {"worlds": len(worlds), "cases": cases, "correct": correct,
            "accuracy": round(correct / cases, 3) if cases else None,
            "false_likely": sum(w["false_likely"] for w in worlds),
            "missed_likely": sum(w["missed_likely"] for w in worlds),
            "uncited": sum(w["uncited"] for w in worlds),
            "wording_ok": all(w["wording_ok"] for w in worlds),
            "injection_ok": all(w["injection_ok"] for w in worlds)}


def run(world_dir) -> dict:
    result = {"sample_world": _total([score_world(world_dir)]), "fresh": {}}
    for profile in PROFILES:
        worlds = []
        for seed in FRESH_SEEDS:
            with tempfile.TemporaryDirectory() as folder:
                write_world(folder, seed, profile)
                one = score_world(folder)
            one["seed"] = seed
            worlds.append(one)
        result["fresh"][profile] = {
            **_total(worlds),
            "seeds": f"{FRESH_SEEDS.start} to {FRESH_SEEDS.stop - 1}",
            "wrong": [{"seed": w["seed"], **r}
                      for w in worlds for r in w["wrong"]]}
    return result


def to_markdown(result: dict) -> str:
    def row(name, t):
        return (f"| {name} | {t['worlds']} | {t['cases']} | "
                f"{t['correct']}/{t['cases']} ({t['accuracy']}) | "
                f"{t['false_likely']} | {t['missed_likely']} | "
                f"{t['uncited']} | {'yes' if t['injection_ok'] else 'NO'} |")
    lines = [
        "# Part D evaluation (Business Verification)", "",
        "Each world has 13 sample inputs. A case is correct only if the "
        "match status, the business and the verdict all equal the key.", "",
        "| World set | Worlds | Cases | Correct | False Likely impersonation "
        "| Missed Likely impersonation | Uncited items | Injection ignored |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
        row("Sample world (world_data)", result["sample_world"])]
    for profile, t in result["fresh"].items():
        lines.append(row(f"Fresh seeds {t['seeds']}, {profile}", t))
    wrong = [w for t in result["fresh"].values() for w in t["wrong"]]
    lines += ["", "Wrong cases on fresh worlds: "
              + (", ".join(f"seed {w['seed']} {w['id']}" for w in wrong)
                 if wrong else "none"), "",
              "Read with care: the same team wrote the fixtures and the "
              "checker, so this shows the logic holds across generated "
              "worlds, not accuracy on real businesses."]
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--world", default="world_data")
    parser.add_argument("--out", default="outputs")
    args = parser.parse_args(argv)
    result = run(args.world)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "eval_business.json").write_text(
        json.dumps(result, indent=1) + "\n", encoding="utf-8")
    (out / "eval_business.md").write_text(to_markdown(result),
                                          encoding="utf-8")
    print(to_markdown(result))


if __name__ == "__main__":
    main()