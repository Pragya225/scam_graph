"""Part D, Business Verification: a business name or a pasted message in, a cited
report out.

    checker = BusinessChecker.load("world_data", graph, clustering)
    report = checker.check("Meridian Capital Advisors (SEBI registered ...")

What it does, in order:
1. Find which business the input names, by exact name or alias. Two
   businesses with one name are never merged; the report asks which one.
2. Mark every source Found, Not found or Not checked. Not found means "not in
   that defined snapshot". Not checked means the snapshot does not cover this
   kind of business, so it counts for nothing, for or against.
3. Compare explicit claims (a regulator number, a registry ID, a GSTIN) with
   the records: Supported, Contradicted, Not in local records, Not checkable.
4. Compare the contacts in the message (domains, phones, UPI IDs) with the
   channels the business declared.
5. Look the contacts up in the scam graph, read-only, for their footprint.
6. Score from 50 (insufficient information) with a cited reason per point.

The message is data. Instructions inside it are never followed; they are
only reported. Nothing is looked up outside the local files, and the graph
and clustering are never changed.
"""
import difflib
import json
import re
from pathlib import Path
from typing import Dict, List, Optional

from core.models import Indicator
from core.normalize import defang, normalize

FOUND, NOT_FOUND, NOT_CHECKED = "Found", "Not found", "Not checked"
SUPPORTED, CONTRADICTED = "Supported", "Contradicted"
NOT_IN_RECORDS, NOT_CHECKABLE = "Not in local records", "Not checkable"
LIKELY, CONSISTENT, UNVERIFIED = (
    "Likely impersonation", "Records consistent", "Unverified")

MAX_INPUT_CHARS = 5000
EXCERPT_CHARS = 400

# Score points. Engineering assumptions, not measured probabilities.
# 50 = insufficient information. Records credit the score only when the
# message does not come from a contact the business never declared.
POINTS = {
    "baseline": 50,
    "registry_active": 10, "registry_closed": -25,
    "gst_active": 5, "gst_cancelled": -10, "gst_suspended": -5,
    "regulator_registered": 10,
    "official_contact": 5,
    "foreign_first": -20, "foreign_extra": -5, "foreign_cap": -30,
    "campaign_link": -20,
    "claim_contradicted": -15, "claim_cap": -30,
}

_TLDS = ("example|com|in|org|net|co|info|biz|xyz|online|site|top|shop|app|io|"
         "ai|me|link|club|live")
_UPI = re.compile(r"(?<![\w.@-])[a-z0-9][a-z0-9._-]*@[a-z][a-z0-9]*", re.I)
_DOMAIN = re.compile(
    r"(?<![a-z0-9@.-])(?:https?://)?(?:[a-z0-9-]+\.)+(?:" + _TLDS +
    r")(?![a-z0-9-])(?:[/:?#]\S*)?", re.I)
_PHONE = re.compile(r"(?<![A-Za-z0-9])(?:\+?91[\s-]?|0)?\d{10}(?!\d)")
_REG_NO = re.compile(r"\b(?:EX-)?IN[A-Z](?:-\d{4}|\d{9})\b")
_REGISTRY_ID = re.compile(
    r"\bEX-U\d{5}-\d{4}\b|\b[LU]\d{5}[A-Z]{2}\d{4}[A-Z]{3}\d{6}\b")
_GSTIN = re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z]\dZ[A-Z\d]\b")
_REGULATOR_CLAIM = re.compile(
    r"\bSEBI[\s-]*(?:REGISTERED|REGD|REG\b|REGISTRATION|APPROVED|LICENSED|"
    r"CERTIFIED)|(?:REGISTERED|REGD|APPROVED|LICENSED|AUTHORI[SZ]ED)\s+"
    r"(?:WITH|BY|UNDER)\s+SEBI")
_INSTRUCTION = re.compile(
    r"ignore (?:all |any )?(?:previous|prior|above) instructions|"
    r"\bsystem\s*:|mark (?:this|the) (?:business|site|company)[^.]{0,30}"
    r"(?:verified|safe|benign)|(?:verified|trusted) and safe", re.I)

LIMITATIONS = (
    "Based only on the local synthetic snapshot; nothing was looked up live.",
    "Found, Not found and Not checked describe the defined snapshots only. "
    "Not found is not proof that a business does not exist.",
    "Names match exactly (name or alias). Similar names are suggestions only.",
    "The score uses configured points, not measured probabilities.",
    "This report maps businesses and their channels, never the people "
    "behind them.",
)


def _norm_name(text: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text.lower()).split())


def _refang(text: str) -> str:
    text = text.replace("[.]", ".").replace("(.)", ".")
    return re.sub(r"hxxp", "http", text, flags=re.IGNORECASE)


def extract_contacts(text: str) -> List[Indicator]:
    """Domains, UPI IDs and phone numbers written in the text."""
    found: List[Indicator] = []

    def add(kind, value):
        try:
            ind = normalize(kind, value)
        except ValueError:
            return
        if ind not in found:
            found.append(ind)

    text = _refang(text)
    for m in _UPI.finditer(text):
        add("upi", m.group(0))
    text_wo_upi = _UPI.sub(" ", text)
    for m in _DOMAIN.finditer(text_wo_upi):
        add("domain", m.group(0))
    for m in _PHONE.finditer(text_wo_upi):
        add("phone", m.group(0))
    return found


def load_samples(world_dir) -> List[dict]:
    path = Path(world_dir) / "business_samples.json"
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8"))


class BusinessChecker:
    def __init__(self, world: dict, graph=None, clustering=None):
        self.world = world
        self.sources = world["sources"]
        self.businesses = {b["id"]: b for b in world["businesses"]}
        self.graph = graph
        self.clustering = clustering
        self._index = {"reg_no": {}, "registry_id": {}, "gstin": {}}
        for b in self.businesses.values():
            if b["regulator"]:
                self._index["reg_no"][b["regulator"]["reg_no"].upper()] = b["id"]
            if b["registry"]:
                self._index["registry_id"][b["registry"]["registry_id"]] = b["id"]
            if b["gst"]:
                self._index["gstin"][b["gst"]["gstin"]] = b["id"]

    @classmethod
    def load(cls, world_dir, graph=None, clustering=None):
        path = Path(world_dir) / "businesses.json"
        if not path.exists():
            raise FileNotFoundError(
                f"{path} not found. Run: python cli.py world")
        return cls(json.loads(path.read_text(encoding="utf-8")),
                   graph, clustering)

    # ---- step 1: which business? ------------------------------------

    def _mentions(self, text_norm: str) -> Dict[str, int]:
        """business id -> length of its longest name match in the text."""
        spans = []
        for b in self.businesses.values():
            for name in [b["name"], *b["aliases"]]:
                n = _norm_name(name)
                for m in re.finditer(
                        r"(?<![a-z0-9])" + re.escape(n) + r"(?![a-z0-9])",
                        text_norm):
                    spans.append((m.start(), m.end(), b["id"]))
        keep = {}
        for s, e, bid in spans:
            inside_longer = any(
                o != bid and os_ <= s and e <= oe and (oe - os_) > (e - s)
                for os_, oe, o in spans)
            if not inside_longer:
                keep[bid] = max(keep.get(bid, 0), e - s)
        return keep

    def _suggestions(self, text_norm: str) -> List[dict]:
        if not text_norm or len(text_norm) > 80:
            return []
        names = {}
        for b in self.businesses.values():
            names.setdefault(_norm_name(b["name"]), []).append(b["id"])
        close = set(difflib.get_close_matches(text_norm, names, 3, 0.75))
        close |= {n for n in names if n.startswith(text_norm)}
        ids = sorted({i for n in close for i in names[n]})
        return [self._candidate(i) for i in ids]

    def _candidate(self, bid: str) -> dict:
        b = self.businesses[bid]
        return {"id": bid, "name": b["name"], "kind": b["kind"],
                "city": b["city"], "evidence_ids": [b["name_evidence"]]}

    def _disambiguate(self, ids, text_norm, contacts, claims):
        """Pick one of several same-name businesses only on evidence."""
        def owners(kind):
            return {self._index[kind].get(c["stated"]) for c in claims
                    if c["kind"] == kind and c["stated"]} - {None}

        for kind, label in (("registry_id", "registry ID"),
                            ("gstin", "GSTIN"), ("reg_no", "regulator number")):
            hit = [i for i in ids if i in owners(kind)]
            if len(hit) == 1:
                return hit[0], f"the {label} in the input matches one record"
        declared = set()
        for c in contacts:
            for i in ids:
                ch = self.businesses[i]["channels"]
                if ch and self._is_declared(c, ch):
                    declared.add(i)
        if len(declared) == 1:
            return declared.pop(), "a contact in the input is declared by one"
        cities = [i for i in ids if re.search(
            r"(?<![a-z0-9])" + re.escape(_norm_name(
                self.businesses[i]["city"])) + r"(?![a-z0-9])", text_norm)]
        if len(cities) == 1:
            return cities[0], "the city named in the input matches one"
        return None, None

    # ---- step 3: claims ---------------------------------------------

    def _extract_claims(self, text: str) -> List[dict]:
        up = text.upper()
        claims = []
        reg_numbers = sorted(set(_REG_NO.findall(up)))
        if _REGULATOR_CLAIM.search(up) or reg_numbers:
            for n in reg_numbers or [None]:
                claims.append({"kind": "reg_no", "stated": n,
                               "claim": ("Registered with the securities "
                                         "regulator"
                                         + (f", number {n}" if n else ""))})
        for n in sorted(set(_REGISTRY_ID.findall(up))):
            claims.append({"kind": "registry_id", "stated": n,
                           "claim": f"Company registry ID {n}"})
        for n in sorted(set(_GSTIN.findall(up))):
            claims.append({"kind": "gstin", "stated": n,
                           "claim": f"GSTIN {n}"})
        return claims

    def _judge_claim(self, claim: dict, b: dict) -> dict:
        kind, stated = claim["kind"], claim["stated"]
        field = {"reg_no": "regulator", "registry_id": "registry",
                 "gstin": "gst"}[kind]
        key = {"reg_no": "reg_no", "registry_id": "registry_id",
               "gstin": "gstin"}[kind]
        src = self.sources[field]
        record = b[field]
        covered = src["covers"] == "all" or b["kind"] in src["covers"]
        owner = self._index[kind].get(stated) if stated else None

        def done(outcome, why, evidence):
            return {**claim, "outcome": outcome, "explanation": why,
                    "evidence_ids": evidence}

        if stated and record and record[key] == stated:
            return done(SUPPORTED, f"Matches the record for {b['name']}.",
                        [record["evidence_id"]])
        if stated and owner and owner != b["id"]:
            o = self.businesses[owner]
            return done(CONTRADICTED,
                        f"This number is recorded for {o['name']} "
                        f"({owner}), not {b['name']}.",
                        [o[field]["evidence_id"]]
                        + ([record["evidence_id"]] if record else []))
        if stated and record:
            return done(CONTRADICTED,
                        f"The record for {b['name']} shows a different "
                        "number.", [record["evidence_id"]])
        if not stated and record:
            return done(SUPPORTED, f"{b['name']} has a record in this "
                        "source; the input gave no number to compare.",
                        [record["evidence_id"]])
        if not covered:
            return done(NOT_CHECKABLE,
                        "This snapshot does not cover this kind of business.",
                        [src["id"]])
        return done(NOT_IN_RECORDS,
                    "No matching record in the snapshot. This is not "
                    "treated as a contradiction.", [src["id"]])

    # ---- step 4: contacts ---------------------------------------------

    @staticmethod
    def _is_declared(contact: Indicator, channels: dict) -> bool:
        if contact.type == "domain":
            return any(contact.value == d or contact.value.endswith("." + d)
                       for d in channels["domains"])
        if contact.type == "phone":
            return contact.value in channels["phones"]
        return contact.value in channels["upi"]

    def _judge_contacts(self, contacts, b) -> List[dict]:
        out = []
        for c in contacts:
            ch = b["channels"] if b else None
            row = {"type": c.type, "value": defang(c),
                   "evidence_ids": [], "note": ""}
            if not ch:
                row["classification"] = "not_comparable"
                row["note"] = ("No declared channels on record to compare "
                               "with." if b else "No business identified.")
            elif self._is_declared(c, ch):
                row["classification"] = "official"
                row["evidence_ids"] = [ch["evidence_id"]]
                row["note"] = "Declared by this business."
            else:
                row["classification"] = "foreign"
                row["evidence_ids"] = [ch["evidence_id"]]
                other = next((o["name"] for o in self.businesses.values()
                              if o["channels"] and o["id"] != b["id"]
                              and self._is_declared(c, o["channels"])), None)
                row["note"] = ("Not among the channels this business "
                               "declared"
                               + (f"; declared by {other}." if other else "."))
            out.append(row)
        return out

    # ---- step 5: footprint (read-only) --------------------------------

    def _footprint_row(self, ind: Indicator, role: str) -> dict:
        row = {"indicator": defang(ind), "type": ind.type, "role": role,
               "campaign": None, "evidence_ids": []}
        if self.graph is None:
            row.update(status=NOT_CHECKED,
                       note="No scam-graph data is loaded.")
            return row
        if ind not in self.graph:
            row.update(status=NOT_FOUND,
                       note="Not seen in the local observation records.")
            return row
        ids = set()
        for _, edge in self.graph.neighbours(ind):
            ids |= edge.record_ids
        row["evidence_ids"] = sorted(ids)[:6]
        camp = self.clustering.campaign_of(ind) if self.clustering else None
        reason = self.graph.blocked_reason(ind)
        row["status"] = FOUND
        if camp:
            row["campaign"] = camp.id
            row["note"] = (f"In suspected campaign {camp.id} "
                           f"({len(camp.domains)} domains, active "
                           f"{camp.first_seen} to {camp.last_seen}).")
        elif reason:
            row["note"] = f"Seen in records, but not used for linking: {reason}."
        else:
            row["note"] = ("Seen in records; not assigned to any suspected "
                           "campaign.")
        return row

    # ---- findings -----------------------------------------------------

    def _finding(self, field: str, b: dict) -> dict:
        src = self.sources[field]
        record = b[field]
        base = {"source": src["id"], "source_name": src["name"],
                "scope": src["scope"]}
        if record:
            value = {k: v for k, v in record.items() if k != "evidence_id"}
            return {**base, "status": FOUND, "value": value,
                    "evidence_ids": [record["evidence_id"]]}
        covered = src["covers"] == "all" or b["kind"] in src["covers"]
        if covered:
            return {**base, "status": NOT_FOUND, "evidence_ids": [src["id"]],
                    "reason": "No record for this business in the snapshot."}
        return {**base, "status": NOT_CHECKED, "evidence_ids": [src["id"]],
                "reason": "Outside this snapshot's scope; not held against "
                          "the business."}

    # ---- step 6: score and verdict ------------------------------------

    def _score(self, b, findings, claims, contacts, footprints):
        parts = [{"points": POINTS["baseline"],
                  "reason": "Starting point: insufficient information.",
                  "evidence_ids": []}]

        def add(points, reason, ev):
            parts.append({"points": points, "reason": reason,
                          "evidence_ids": list(ev)})

        foreign = [c for c in contacts if c["classification"] == "foreign"]
        official = [c for c in contacts if c["classification"] == "official"]
        campaign = [f for f in footprints
                    if f["role"] == "message contact" and f["campaign"]]
        contradicted = [c for c in claims if c["outcome"] == CONTRADICTED]

        if b:
            reg, gst = findings["registry"], findings["gst"]
            reg_status = (reg.get("value") or {}).get("status")
            gst_status = (gst.get("value") or {}).get("status")
            credit = not foreign
            if reg_status == "Closed":
                add(POINTS["registry_closed"], "Registry status is Closed.",
                    reg["evidence_ids"])
            elif reg_status == "Active" and credit:
                add(POINTS["registry_active"], "Registry record is Active.",
                    reg["evidence_ids"])
            if gst_status == "Cancelled":
                add(POINTS["gst_cancelled"], "GST registration is Cancelled.",
                    gst["evidence_ids"])
            elif gst_status == "Suspended":
                add(POINTS["gst_suspended"], "GST registration is Suspended.",
                    gst["evidence_ids"])
            elif gst_status == "Active" and credit:
                add(POINTS["gst_active"], "GST registration is Active.",
                    gst["evidence_ids"])
            rg = findings["regulator"]
            if rg["status"] == FOUND and credit:
                add(POINTS["regulator_registered"],
                    "Registered in the regulator snapshot.",
                    rg["evidence_ids"])
            if official and credit:
                add(POINTS["official_contact"],
                    "Contacts in the input are declared by the business.",
                    [e for c in official for e in c["evidence_ids"]][:1])
            if not credit:
                parts.append({
                    "points": 0, "evidence_ids": [],
                    "reason": "Record credits withheld: they describe the "
                              "real business, not the sender of this "
                              "message."})
        if foreign:
            extra = POINTS["foreign_extra"] * (len(
                {c["type"] for c in foreign}) - 1)
            pts = max(POINTS["foreign_cap"], POINTS["foreign_first"] + extra)
            add(pts, "Contact(s) the business never declared: "
                + ", ".join(sorted({c["type"] for c in foreign})) + ".",
                sorted({e for c in foreign for e in c["evidence_ids"]}))
        if campaign:
            add(POINTS["campaign_link"],
                "A contact in the input belongs to suspected campaign "
                + ", ".join(sorted({f["campaign"] for f in campaign})) + ".",
                sorted({e for f in campaign for e in f["evidence_ids"]})[:6])
        if contradicted:
            add(max(POINTS["claim_cap"],
                    POINTS["claim_contradicted"] * len(contradicted)),
                f"{len(contradicted)} claim(s) contradicted by the records.",
                sorted({e for c in contradicted for e in c["evidence_ids"]}))
        score = max(0, min(100, sum(p["points"] for p in parts)))
        return score, parts

    def _verdict(self, b, findings, claims, contacts, footprints):
        """Return (verdict, reasons). Impersonation needs an identified
        business, a contact it never declared, and a second, independent
        piece of evidence. A missing record alone is never enough."""
        if not b:
            return UNVERIFIED, ["No business in the local records matches "
                                "the input."]
        foreign = [c for c in contacts if c["classification"] == "foreign"]
        contradicted = [c for c in claims if c["outcome"] == CONTRADICTED]
        campaign = [f for f in footprints
                    if f["role"] == "message contact" and f["campaign"]]
        types = {c["type"] for c in foreign}
        second = []
        if campaign:
            second.append("a contact belongs to suspected campaign "
                          + ", ".join(sorted({f["campaign"]
                                              for f in campaign})))
        if contradicted:
            second.append("a claim is contradicted by the records")
        if len(types) >= 2:
            second.append("more than one kind of contact is undeclared ("
                          + ", ".join(sorted(types)) + ")")
        if foreign and second:
            reasons = [f"{b['name']} is identified, but the message uses "
                       "contact(s) the business never declared."]
            reasons += [s[0].upper() + s[1:] + "." for s in second]
            if any(c["outcome"] == SUPPORTED for c in claims):
                reasons.append(
                    "A quoted credential does match this business's own "
                    "record, but it reached you through channels the "
                    "business never declared.")
            return LIKELY, reasons
        reasons = []
        if foreign:
            reasons.append("The message uses a contact the business never "
                           "declared, but nothing else corroborates it.")
        reg = (findings["registry"].get("value") or {}).get("status")
        gst = (findings["gst"].get("value") or {}).get("status")
        regulated = b["kind"] in self.sources["regulator"]["covers"]
        if findings["registry"]["status"] != FOUND:
            reasons.append("No registry record in the snapshot.")
        elif reg != "Active":
            reasons.append(f"Registry status is {reg}.")
        if findings["gst"]["status"] != FOUND:
            reasons.append("No GST record in the snapshot.")
        elif gst != "Active":
            reasons.append(f"GST status is {gst}.")
        if regulated and findings["regulator"]["status"] != FOUND:
            reasons.append("Regulated kind of business without a "
                           "regulator record.")
        if contradicted:
            reasons.append("A claim is contradicted by the records.")
        if not reasons:
            return CONSISTENT, [
                "Registry, GST and regulator records agree with each other "
                "and with the input. Local snapshot only; this is not an "
                "endorsement."]
        return UNVERIFIED, reasons

    # ---- entry point --------------------------------------------------

    def check(self, text: str, choose: Optional[str] = None) -> dict:
        text = (text or "").strip()
        if not text:
            raise ValueError("empty input")
        text = text[:MAX_INPUT_CHARS]
        text_norm = _norm_name(text)
        contacts_raw = extract_contacts(text)
        claims_raw = self._extract_claims(text)
        notices = []
        if _INSTRUCTION.search(text):
            notices.append("Instruction-like text was found in the input. It "
                           "is treated as data and has no effect on the "
                           "result.")

        report = {
            "input": {"kind": "message" if (
                contacts_raw or claims_raw or len(text.split()) > 8)
                else "name", "text": text[:EXCERPT_CHARS]},
            "match_status": "no_match", "business": None, "candidates": [],
            "resolved_by": None, "needs_choice": False, "findings": {},
            "claims": [], "contacts": [], "footprint": [],
            "verdict": UNVERIFIED, "verdict_reasons": [],
            "trust_score": None, "score_breakdown": [],
            "notices": notices, "limitations": list(LIMITATIONS),
        }

        mentioned = self._mentions(text_norm)
        names = {_norm_name(self.businesses[i]["name"]) for i in mentioned}
        chosen, resolved_by = None, None
        if choose:
            if choose not in self.businesses:
                raise ValueError(f"unknown business {choose!r}")
            chosen, resolved_by = choose, "selected by the user"
        elif len(names) > 1:
            report["match_status"] = "ambiguous"
            report["candidates"] = [self._candidate(i)
                                    for i in sorted(mentioned)]
            report["needs_choice"] = True
            report["verdict_reasons"] = [
                "The input names more than one business. Choose one."]
        elif len(mentioned) == 1:
            chosen, resolved_by = next(iter(mentioned)), "exact name match"
        elif len(mentioned) > 1:
            chosen, resolved_by = self._disambiguate(
                sorted(mentioned), text_norm, contacts_raw, claims_raw)
            if not chosen:
                report["match_status"] = "ambiguous"
                report["candidates"] = [self._candidate(i)
                                        for i in sorted(mentioned)]
                report["needs_choice"] = True
                report["verdict_reasons"] = [
                    "More than one business has this name and the input does "
                    "not say which. Choose one; nothing was auto-selected."]
            else:
                resolved_by = "same name; " + resolved_by

        b = self.businesses.get(chosen) if chosen else None
        if report["match_status"] == "ambiguous":
            return report

        report["contacts"] = self._judge_contacts(contacts_raw, b)
        footprints = [self._footprint_row(c, "message contact")
                      for c in contacts_raw]
        if b:
            report["match_status"] = "matched"
            report["business"] = {"id": b["id"], "name": b["name"],
                                  "kind": b["kind"], "city": b["city"]}
            report["resolved_by"] = resolved_by
            report["findings"] = {
                "name": {"source": self.sources["names"]["id"],
                         "source_name": self.sources["names"]["name"],
                         "scope": self.sources["names"]["scope"],
                         "status": FOUND,
                         "value": {"name": b["name"]},
                         "evidence_ids": [b["name_evidence"]]},
                **{f: self._finding(f, b) for f in
                   ("registry", "gst", "regulator", "channels")}}
            report["claims"] = [self._judge_claim(c, b) for c in claims_raw]
            if b["channels"]:
                for d in b["channels"]["domains"]:
                    footprints.append(self._footprint_row(
                        normalize("domain", d), "official channel"))
        else:
            report["candidates"] = self._suggestions(text_norm)
            report["findings"] = {"name": {
                "source": self.sources["names"]["id"],
                "source_name": self.sources["names"]["name"],
                "scope": self.sources["names"]["scope"],
                "status": NOT_FOUND, "evidence_ids": [
                    self.sources["names"]["id"]],
                "reason": "No business in the name index matches exactly."}}
            report["claims"] = [
                {**c, "outcome": NOT_CHECKABLE, "evidence_ids": [],
                 "explanation": "No business was identified to check "
                                "this against."} for c in claims_raw]
        report["footprint"] = footprints

        report["verdict"], report["verdict_reasons"] = self._verdict(
            b, report["findings"], report["claims"], report["contacts"],
            footprints)
        report["trust_score"], report["score_breakdown"] = self._score(
            b, report["findings"], report["claims"], report["contacts"],
            footprints)
        return report