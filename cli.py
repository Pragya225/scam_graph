"""ScamGraph command line: one entry point for every part.

    python cli.py all                 # world + eval + case files + Part D (clean start)
    python cli.py world [--seed N]    # build the fictional world
    python cli.py pivot <seed>        # Part A: connections with reasons
    python cli.py campaigns           # Part B: suspected campaigns
    python cli.py eval                # Part B: B-cubed F1 against the key
    python cli.py case [<seed>]       # Part C: case file (PDF + JSON)
    python cli.py business "<name or message>" [--choose BZ05] [--json]
                                      # Part D: Business Verification report
    python cli.py business --sample D05   # one of the example inputs
    python cli.py business-eval       # Part D: score against the business key
    python cli.py serve [--port N]    # graph explorer in the browser
"""
import argparse
import json
import sys
from pathlib import Path

from core.cluster import cluster
from core.graph import Graph
from core.models import read_records
from core.normalize import defang
from core.pivot import explain, pivot

DEFAULT_WORLD = "world_data"


def _load(world):
    path = Path(world) / "records.jsonl"
    if not path.exists():
        sys.exit(f"{path} not found. Run: python cli.py world")
    graph = Graph.build(read_records(path))
    return graph, cluster(graph)


def cmd_world(args):
    from world.generate import write_world
    print(write_world(args.world, args.seed, args.profile))


def cmd_pivot(args):
    graph, clustering = _load(args.world)
    try:
        result = pivot(graph, args.seed, clustering)
    except (KeyError, ValueError) as e:
        sys.exit(f"error: {e}")
    if args.json:
        print(json.dumps(result.to_dict(), indent=1, default=str))
        return

    print(f"Seed: {defang(result.seed)} ({result.seed.type})")
    print(f"Campaign: {result.campaign or 'unassigned'}")
    print(f"\nLINKED ({len(result.linked)}), strongest first")
    for c in result.linked[:args.top]:
        flag = "  [weak hop]" if c.weak else ""
        print(f"\n- {defang(c.indicator)} ({c.indicator.type}) "
              f"strength {c.strength:.2f}{flag}")
        print("    " + explain(c).replace("\n", "\n    "))
    if len(result.linked) > args.top:
        print(f"\n... {len(result.linked) - args.top} more (use --top N or --json)")

    print(f"\nWEAK LEADS ({len(result.weak_leads)}), share only a weak value")
    for w in result.weak_leads[:args.top]:
        print(f"- {defang(w['indicator'])} via {defang(w['via'])} "
              f"({w['relation']}) strength {w['strength']}, gap {w['gap_days']}d")

    print(f"\nNOT USED ({len(result.not_used)})")
    for n in result.not_used[:args.top]:
        print(f"- {defang(n['indicator'])}: {n['reason']}")
    if result.same_campaign:
        print(f"\n{len(result.same_campaign)} more domains are in the same "
              "campaign but beyond path range.")


def cmd_campaigns(args):
    _, clustering = _load(args.world)
    print(f"{'ID':<5}{'Domains':>8}{'Indicators':>12}  Active")
    for c in clustering.campaigns:
        print(f"{c.id:<5}{len(c.domains):>8}{len(c.indicators):>12}  "
              f"{c.first_seen} to {c.last_seen}")
    left = [d for d in _load(args.world)[0].domains()
            if d not in clustering.assignment]
    print(f"\nUnassigned domains: {len(left)}")


def cmd_eval(args):
    from eval.run import main
    main(["--world", args.world, "--out", args.out])


def cmd_case(args):
    from report.casefile import write_cases
    for path in write_cases(args.world, args.out, args.seed):
        print(path)


SOURCE_ORDER = ("name", "registry", "gst", "regulator", "channels")


def _print_business(r: dict) -> None:
    bar = "-" * 60
    print(f"Business Verification (local synthetic snapshot, nothing live)\n{bar}")
    print(f"Input ({r['input']['kind']}): {r['input']['text']}")
    b = r["business"]
    if r["match_status"] == "ambiguous":
        print("\nMATCH: ambiguous, choose one with --choose <id>")
    elif b:
        print(f"\nMATCH: {b['name']} ({b['id']}, {b['kind']}, {b['city']}), "
              f"by {r['resolved_by']}")
    else:
        print("\nMATCH: no business in the local records matches exactly")
    for c in r["candidates"]:
        print(f"  - {c['id']}  {c['name']}, {c['city']}  "
              f"[{', '.join(c['evidence_ids'])}]")
    print(f"\nVERDICT: {r['verdict']}")
    if r["trust_score"] is not None:
        print(f"TRUST SCORE: {r['trust_score']}/100 "
              "(50 = insufficient information)")
    for why in r["verdict_reasons"]:
        print(f"  - {why}")
    if r["findings"]:
        print(f"\nFINDINGS\n{bar}")
        for name in SOURCE_ORDER:
            f = r["findings"].get(name)
            if not f:
                continue
            detail = f.get("reason") or ", ".join(
                f"{k}={v}" for k, v in (f.get("value") or {}).items())
            print(f"{name:<10} {f['status']:<12} "
                  f"[{', '.join(f['evidence_ids'])}] {detail}")
    if r["claims"]:
        print(f"\nCLAIMS CHECKED\n{bar}")
        for c in r["claims"]:
            print(f"- {c['claim']}: {c['outcome']}. {c['explanation']} "
                  f"[{', '.join(c['evidence_ids'])}]")
    if r["contacts"]:
        print(f"\nCONTACTS IN THE INPUT\n{bar}")
        for c in r["contacts"]:
            print(f"- {c['type']} {c['value']}: {c['classification']}. "
                  f"{c['note']}")
    if r["footprint"]:
        print(f"\nFOOTPRINT IN THE SCAM GRAPH (read-only)\n{bar}")
        for f in r["footprint"]:
            print(f"- {f['role']}: {f['indicator']}: {f['status']}. "
                  f"{f['note']} [{', '.join(f['evidence_ids'])}]")
    if r["score_breakdown"] and r["trust_score"] is not None:
        print(f"\nSCORE BREAKDOWN\n{bar}")
        for p in r["score_breakdown"]:
            print(f"{p['points']:>+4}  {p['reason']} "
                  f"[{', '.join(p['evidence_ids'])}]")
    for n in r["notices"]:
        print(f"\nNOTE: {n}")
    print(f"\nLIMITATIONS\n{bar}")
    for line in r["limitations"]:
        print(f"- {line}")


def cmd_business(args):
    from core.business import BusinessChecker, load_samples
    graph, clustering = _load(args.world)
    try:
        checker = BusinessChecker.load(args.world, graph, clustering)
    except FileNotFoundError as e:
        sys.exit(f"error: {e}")
    text = args.text
    if args.sample:
        found = {s["id"]: s["text"] for s in load_samples(args.world)}
        if args.sample not in found:
            sys.exit(f"error: unknown sample {args.sample!r}; "
                     f"choose from {', '.join(sorted(found))}")
        text = found[args.sample]
    if not text:
        sys.exit("error: give a name or message, or --sample <id>")
    try:
        report = checker.check(text, args.choose)
    except ValueError as e:
        sys.exit(f"error: {e}")
    if args.json:
        print(json.dumps(report, indent=1))
    else:
        _print_business(report)


def cmd_business_eval(args):
    from eval.business_eval import main
    main(["--world", args.world, "--out", args.out])


def write_business_reports(world, out_dir) -> list:
    """One JSON report per example input, so the results can be read
    without running anything."""
    from core.business import BusinessChecker, load_samples
    graph, clustering = _load(world)
    checker = BusinessChecker.load(world, graph, clustering)
    folder = Path(out_dir)
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    for sample in load_samples(world):
        path = folder / f"report_{sample['id']}.json"
        report = {"sample": sample, **checker.check(sample["text"])}
        path.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
        paths.append(path)
    return paths


def cmd_serve(args):
    from server import serve
    serve(args.world, port=args.port)


def cmd_all(args):
    cmd_world(args)
    cmd_campaigns(args)
    print()
    cmd_eval(argparse.Namespace(world=args.world, out="outputs"))
    cmd_case(argparse.Namespace(world=args.world, out="outputs/cases",
                                seed=None))
    print()
    cmd_business_eval(argparse.Namespace(world=args.world, out="outputs"))
    for path in write_business_reports(args.world, "outputs/business"):
        print(path)


def build_parser():
    p = argparse.ArgumentParser(prog="cli.py", description="ScamGraph")
    p.add_argument("--world", default=DEFAULT_WORLD, help="world folder")
    sub = p.add_subparsers(dest="cmd", required=True)

    for name, fn, help_ in (("world", cmd_world, "generate the world"),
                            ("all", cmd_all, "world + eval + case files")):
        s = sub.add_parser(name, help=help_)
        s.add_argument("--seed", type=int, default=1)
        s.add_argument("--profile", choices=("standard", "hard"),
                       default="standard")
        s.set_defaults(func=fn)

    s = sub.add_parser("pivot", help="Part A: pivot from one seed")
    s.add_argument("seed", help="domain, UPI ID, phone, IP or type:value")
    s.add_argument("--top", type=int, default=15)
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_pivot)

    s = sub.add_parser("campaigns", help="Part B: list campaigns")
    s.set_defaults(func=cmd_campaigns)

    s = sub.add_parser("eval", help="Part B: score against answer key")
    s.add_argument("--out", default="outputs")
    s.set_defaults(func=cmd_eval)

    s = sub.add_parser("case", help="Part C: case file PDF + JSON")
    s.add_argument("seed", nargs="?", help="only the campaign of this seed")
    s.add_argument("--out", default="outputs/cases")
    s.set_defaults(func=cmd_case)

    s = sub.add_parser("business", help="Part D: Business Verification report")
    s.add_argument("text", nargs="?", help="business name or pasted message")
    s.add_argument("--sample", help="use an example input, e.g. D05")
    s.add_argument("--choose", help="business id, to settle an ambiguous name")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_business)

    s = sub.add_parser("business-eval", help="Part D: score against the key")
    s.add_argument("--out", default="outputs")
    s.set_defaults(func=cmd_business_eval)

    s = sub.add_parser("serve", help="graph explorer (browser)")
    s.add_argument("--port", type=int, default=8000)
    s.set_defaults(func=cmd_serve)
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()