"""ScamGraph command line: one entry point for every part.

    python cli.py all                 # world + eval + case files (clean start)
    python cli.py world [--seed N]    # build the fictional world
    python cli.py pivot <seed>        # Part A: connections with reasons
    python cli.py campaigns           # Part B: suspected campaigns
    python cli.py eval                # Part B: B-cubed F1 against the key
    python cli.py case [<seed>]       # Part C: case file (PDF + JSON)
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

    s = sub.add_parser("serve", help="graph explorer (browser)")
    s.add_argument("--port", type=int, default=8000)
    s.set_defaults(func=cmd_serve)
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()