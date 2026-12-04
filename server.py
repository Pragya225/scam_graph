"""Local web server for the graph explorer (no extra libraries).

    python cli.py serve            # then open http://127.0.0.1:8000

API
    GET /api/campaigns             Part B: suspected campaigns (summary)
    GET /api/pivot?seed=<seed>     Part A: graph (nodes + edges) for one seed
    GET /api/case?id=C1            Part C: case file as JSON
    GET /api/case.pdf?id=C1        Part C: case file as PDF (download)
    GET /api/case.json?id=C1       Part C: case file as JSON (download)
    GET /api/eval                  Part B score (outputs/eval.json)
    GET /api/business/samples      Part D: example inputs
    POST /api/business/check       Part D: {"query": "...", "choose": "BZ05"}
                                   returns the Business Verification report
Everything else is served from web/.
Only reads the world files; never calls the internet.
"""
import json
import mimetypes
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from core.business import BusinessChecker, load_samples
from core.cluster import cluster
from core.graph import Graph
from core.models import read_records
from core.normalize import defang
from core.pivot import explain, pivot
from core.profile import profile_all
from report.casefile import build_case, write_pdf

ROOT = Path(__file__).parent
WEB_DIR = ROOT / "web"
EVAL_JSON = ROOT / "outputs" / "eval.json"
MAX_NODES = 250
MAX_BODY_BYTES = 16 * 1024      # a pasted message is short


def _ind(indicator) -> dict:
    return {"key": indicator.key, "type": indicator.type,
            "label": defang(indicator)}


class App:
    """Holds the graph and clustering; reloads when records change."""

    def __init__(self, world_dir: str):
        self.path = Path(world_dir) / "records.jsonl"
        if not self.path.exists():
            raise SystemExit(f"{self.path} not found. Run: python cli.py world")
        self.records = read_records(self.path)
        self.graph = Graph.build(self.records)
        self.clustering = cluster(self.graph)
        self.profiles = {p.id: p for p in profile_all(
            self.graph, self.clustering, self.records)}
        self._cases = {}
        self.world_dir = world_dir
        # Part D reads the graph and clusters, never changes them.
        has_business = (Path(world_dir) / "businesses.json").exists()
        self.business = (BusinessChecker.load(world_dir, self.graph,
                                              self.clustering)
                         if has_business else None)

    def business_checker(self) -> BusinessChecker:
        if self.business is None:
            raise KeyError("no business data. Run: python cli.py world")
        return self.business

    def business_check(self, text: str, choose=None) -> dict:
        return self.business_checker().check(text, choose)

    def business_samples(self) -> dict:
        self.business_checker()
        return {"samples": load_samples(self.world_dir)}

    def case(self, campaign_id: str) -> dict:
        if campaign_id not in self.profiles:
            raise KeyError(f"unknown campaign {campaign_id!r}")
        if campaign_id not in self._cases:
            self._cases[campaign_id] = build_case(self.profiles[campaign_id])
        return self._cases[campaign_id]

    def case_pdf(self, campaign_id: str) -> bytes:
        case = self.case(campaign_id)
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "case.pdf"
            write_pdf(case, target)
            return target.read_bytes()

    def eval_report(self) -> dict:
        if not EVAL_JSON.exists():
            raise KeyError("no evaluation yet. Run: python cli.py eval")
        return json.loads(EVAL_JSON.read_text(encoding="utf-8"))

    def campaigns(self) -> dict:
        out = []
        for c in self.clustering.campaigns:
            p = self.profiles[c.id]
            out.append({
                "id": c.id, "domains": len(c.domains),
                "indicators": len(c.indicators),
                "first_seen": c.first_seen.isoformat(),
                "last_seen": c.last_seen.isoformat(),
                "example_seed": c.domains[0].value,
                "lure": p.lure, "confidence": p.confidence,
                "confidence_level": ("higher" if p.confidence.startswith(
                    "Higher") else "medium"),
                "corroborated_joins": len(p.joins),
                "to_verify": len(p.warnings) + len(p.verify),
                "counts": p.counts})
        unassigned = [d for d in self.graph.domains()
                      if d not in self.clustering.assignment]
        return {"campaigns": out, "unassigned_domains": len(unassigned)}

    def pivot(self, seed_text: str, limit: int = MAX_NODES) -> dict:
        result = pivot(self.graph, seed_text, self.clustering)
        nodes, edges = {}, {}

        def add_node(indicator, group, **extra):
            node = nodes.setdefault(indicator.key, {
                **_ind(indicator), "group": group})
            if node["group"] == "weak" and group == "linked":
                node["group"] = group
            node.update({k: v for k, v in extra.items() if v is not None})

        def add_edge(a, b, relation, confidence, records, weak=False):
            key = tuple(sorted((a.key, b.key)))
            edges.setdefault(key, {
                "source": a.key, "target": b.key, "relation": relation,
                "confidence": confidence, "weak": weak,
                "record_ids": list(records)[:8]})

        add_node(result.seed, "seed", strength=1.0,
                 explanation="Starting point (the seed you entered).")

        for c in result.linked[:limit]:
            add_node(c.indicator, "linked", strength=c.strength,
                     weak_hop=c.weak, first_seen=c.first_seen,
                     last_seen=c.last_seen, explanation=explain(c),
                     alternatives=[
                         {"via": defang(a["via"]), "relation": a["relation"],
                          "strength": a["strength"]}
                         for a in c.alternatives])
            for hop in c.path:
                for ind in (hop.source, hop.target):
                    if ind.key not in nodes:
                        add_node(ind, "linked")
                add_edge(hop.source, hop.target, hop.relation,
                         hop.confidence, hop.record_ids,
                         hop.confidence < 0.60)

        for item in result.observed[:limit]:
            value = item["indicator"]
            add_node(value, "observed", strength=item["confidence"],
                     explanation=(f"Seen on {len(item['domains'])} linked "
                                  f"site(s) as {item['relation']}. Not "
                                  "followed on its own (weak evidence)."))
            for domain in item["domains"][:5]:
                if domain.key in nodes:
                    add_edge(domain, value, item["relation"],
                             item["confidence"], item["record_ids"], True)

        for lead in result.weak_leads[:limit]:
            other = lead["indicator"]
            add_node(other, "weak", strength=lead["strength"],
                     explanation=(f"Weak lead only: shares {defang(lead['via'])}"
                                  f" ({lead['relation']}), gap "
                                  f"{lead['gap_days']} days. Not counted as "
                                  "linked."))
            if lead["via"].key in nodes:
                add_edge(lead["via"], other, lead["relation"],
                         lead["strength"], lead["record_ids"], True)

        for item in result.not_used:
            add_node(item["indicator"], "blocked",
                     explanation=f"Not used for linking: {item['reason']}.")

        return {
            "seed": _ind(result.seed), "campaign": result.campaign,
            "counts": {"linked": len(result.linked),
                       "weak_leads": len(result.weak_leads),
                       "not_used": len(result.not_used),
                       "same_campaign_beyond_range": len(result.same_campaign),
                       "shown_nodes": len(nodes)},
            "truncated": len(result.linked) > limit,
            "nodes": list(nodes.values()), "edges": list(edges.values()),
            "note": ("Strength = configured rule confidence, not a "
                     "probability of common ownership.")}


def make_handler(app: App):
    class Handler(BaseHTTPRequestHandler):
        def _send(self, code, body: bytes, ctype="application/json",
                  filename=None):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            if filename:
                self.send_header("Content-Disposition",
                                 f'attachment; filename="{filename}"')
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code, data):
            self._send(code, json.dumps(data, default=str).encode("utf-8"))

        def do_GET(self):
            url = urlparse(self.path)
            query = parse_qs(url.query)
            try:
                if url.path == "/api/campaigns":
                    return self._json(200, app.campaigns())
                if url.path in ("/api/case", "/api/case.pdf",
                                "/api/case.json"):
                    cid = (query.get("id") or [""])[0].strip()
                    if url.path == "/api/case.pdf":
                        return self._send(200, app.case_pdf(cid),
                                          "application/pdf",
                                          f"case_{cid}.pdf")
                    if url.path == "/api/case.json":
                        body = json.dumps(app.case(cid), indent=1).encode()
                        return self._send(200, body, "application/json",
                                          f"case_{cid}.json")
                    return self._json(200, app.case(cid))
                if url.path == "/api/eval":
                    return self._json(200, app.eval_report())
                if url.path == "/api/business/samples":
                    return self._json(200, app.business_samples())
                if url.path == "/api/pivot":
                    seed = (query.get("seed") or [""])[0].strip()
                    if not seed:
                        return self._json(400, {"error": "missing seed"})
                    return self._json(200, app.pivot(seed))
            except (KeyError, ValueError) as e:
                return self._json(404, {"error": str(e).strip("'\"")})
            except Exception as e:                  # keep the server alive
                return self._json(500, {"error": f"internal error: {e}"})
            return self._static(url.path)

        def do_POST(self):
            url = urlparse(self.path)
            if url.path != "/api/business/check":
                return self._json(404, {"error": "not found"})
            try:
                length = int(self.headers.get("Content-Length") or 0)
                if length <= 0:
                    return self._json(400, {"error": "empty request body"})
                if length > MAX_BODY_BYTES:
                    self.close_connection = True
                    return self._json(413, {"error": "input too large"})
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                text = body.get("query") if isinstance(body, dict) else None
                choose = body.get("choose")
                if not isinstance(text, str) or not (
                        choose is None or isinstance(choose, str)):
                    return self._json(400, {
                        "error": 'send JSON like {"query": "..."}'})
                return self._json(200, app.business_check(text, choose))
            except KeyError as e:
                return self._json(404, {"error": str(e).strip("'\"")})
            except ValueError as e:     # bad JSON, empty input, bad choice
                return self._json(400, {"error": str(e)})
            except Exception as e:                  # keep the server alive
                return self._json(500, {"error": f"internal error: {e}"})

        def _static(self, path):
            name = "explorer.html" if path in ("/", "") else path.lstrip("/")
            target = (WEB_DIR / name).resolve()
            if WEB_DIR.resolve() not in target.parents or not target.is_file():
                return self._json(404, {"error": "not found"})
            ctype = mimetypes.guess_type(target.name)[0] or "text/plain"
            self._send(200, target.read_bytes(), ctype)

        def log_message(self, fmt, *args):          # quiet console
            pass
    return Handler


def serve(world_dir="world_data", host="127.0.0.1", port=8000):
    app = App(world_dir)
    server = ThreadingHTTPServer((host, port), make_handler(app))
    print(f"ScamGraph explorer: http://{host}:{port}  (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")


if __name__ == "__main__":
    serve()