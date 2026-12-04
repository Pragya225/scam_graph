"""The evidence pack (Part C): one PDF and one JSON per suspected campaign.

    python3 -m report.casefile                      # every campaign
    python3 -m report.casefile --seed <indicator>   # the one holding it

Every sentence is filled from profile fields; nothing is free-written.
Page text is never copied into the pack.
"""
import argparse
import json
from datetime import date
from pathlib import Path
from statistics import median
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (Paragraph, SimpleDocTemplate, Spacer, Table,
                                TableStyle)

import rulebook
from core.cluster import cluster
from core.graph import Graph
from core.models import read_records
from core.normalize import defang, parse_seed
from core.profile import profile_campaign

TYPE_NAMES = {
    "domain": "website", "upi": "UPI ID", "phone": "phone number",
    "channel": "messaging channel", "sender_id": "SMS sender ID",
    "tracking_id": "tracking ID", "cert": "certificate", "kit": "page kit",
    "ip": "IP address", "nameserver": "nameserver",
}

# Most actionable first; also the order of the indicator table.
TYPE_ORDER = ("upi", "phone", "channel", "sender_id", "domain", "ip",
              "nameserver", "tracking_id", "kit", "cert")

# (who, what they are asked to do, indicator types)
ACTORS = (
    ("Banks and UPI providers",
     "Review these payee IDs and consider holding them pending checks.",
     ("upi",)),
    ("Domain registrars and hosting providers",
     "Review these sites and servers for suspension; preserve logs.",
     ("domain", "ip", "nameserver")),
    ("Telecom operators and messaging platforms",
     "Review these numbers, sender IDs and channels.",
     ("phone", "sender_id", "channel")),
    ("Cyber police",
     "Register the complaint with this whole pack and send preservation "
     "requests to the parties above.", ()),
)

LIMITATIONS = (
    "This pack lists suspected infrastructure. It does not prove common "
    "ownership or wrongdoing, and it identifies no person.",
    "Confidence values are configured rule strengths, not measured "
    "probabilities.",
    "All data here belongs to a fictional, generated world.",
    "A reused phone number or payment ID can join unrelated sites. Long gaps "
    "are flagged, but short ones cannot be detected.",
    "A campaign that changes its identifiers after a long pause may appear "
    "as two campaigns.",
)


def _plural(count, noun, plural=None):
    return f"{count} {noun if count == 1 else plural or noun + 's'}"


def _value(indicator):
    return defang(indicator)


def _of_types(profile, *types):
    found = [i for i in profile.items if i.indicator.type in types]
    return sorted(found, key=lambda i: (i.last_seen, i.indicator),
                  reverse=True)


def _records(items):
    return sorted({r for i in items for r in i.record_ids})


def _cite(record_ids, limit=4):
    more = len(record_ids) - limit
    text = ", ".join(record_ids[:limit])
    return f"{text} +{more} more" if more > 0 else text


def summary(profile):
    """Plain sentences, each with the records behind it."""
    domains = _of_types(profile, "domain")
    upis = _of_types(profile, "upi")
    contacts = _of_types(profile, "phone", "channel")
    starts = [date.fromisoformat(b.start) for b in profile.bursts]
    senders = _of_types(profile, "sender_id")
    sentences = [
        (f"This looks like a suspected {profile.lure} operation.",
         profile.lure_record_ids)]
    if senders:
        sentences.append((
            "Text messages carrying links to these websites were seen, so "
            "people are likely drawn in by SMS.", _records(senders)))
    sentences += [
        (f"We found {_plural(len(domains), 'website')} that appear to be run "
         f"together, active from {profile.first_seen} to "
         f"{profile.last_seen}.", _records(domains)),
        (f"They collect money or contact through "
         f"{_plural(len(upis), 'UPI ID')} and "
         f"{_plural(len(contacts), 'phone number or channel', 'phone numbers or channels')}.",
         _records(upis + contacts)),
    ]
    if len(starts) > 1:
        gaps = [(b - a).days for a, b in zip(starts, starts[1:])]
        sentences.append((
            f"New websites appeared in {len(starts)} batches, about every "
            f"{median(gaps):.0f} days, while some identifiers were carried "
            "over.", _records(domains)))
    if profile.joins:
        weaker = [d for d in domains if "its group is joined" in d.basis]
        clues = sorted({s["relation"] for j in profile.joins
                        for s in j["signals"]})
        score = min(j["score"] for j in profile.joins)
        sentences.append((
            f"Treat {_plural(len(weaker), 'website')} with extra care: they "
            "use different identifiers from the rest and are included only "
            f"because they share {', '.join(clues)} (score {score:.2f}, "
            f"where {rulebook.MERGE_THRESHOLD:.2f} is needed).",
            sorted({r for j in profile.joins for r in j["record_ids"]})))
    else:
        sentences.append((
            "Every website is tied in through a shared payment, tracking, "
            "phone or channel value.", _records(domains)))
    return [{"text": t, "record_ids": r} for t, r in sentences]


def priority_actions(profile):
    """The three things to do first."""
    upis = _of_types(profile, "upi")
    domains = _of_types(profile, "domain")
    contacts = _of_types(profile, "phone", "channel", "sender_id")
    plan = (
        (upis, "Ask the UPI provider to review", ("UPI ID", None)),
        (domains, "Ask registrars and hosts to review", ("website", None)),
        (contacts, "Ask telecom operators and platforms to review",
         ("number, sender ID or channel",
          "numbers, sender IDs and channels")),
    )
    actions = [{
        "text": f"{ask} {_plural(len(items), *noun)}, newest first, starting "
                f"with {_value(items[0].indicator)}.",
        "record_ids": items[0].record_ids,
    } for items, ask, noun in plan if items]
    if len(actions) < 3:
        actions.append({
            "text": "File this pack with the cyber police so they can send "
                    "preservation requests.",
            "record_ids": _records(domains)})
    return actions


def _item_json(item):
    return {
        "type": item.indicator.type, "value": _value(item.indicator),
        "confidence": item.confidence,
        "basis": item.basis.replace(
            item.indicator.value, _value(item.indicator)),
        "first_seen": item.first_seen, "last_seen": item.last_seen,
        "record_ids": item.record_ids}


def build_case(profile):
    """Everything in the pack, as plain data with defanged values."""
    return {
        "campaign": profile.id,
        "suspected_lure": profile.lure,
        "active": {"from": profile.first_seen, "to": profile.last_seen},
        "confidence": profile.confidence,
        "summary": summary(profile),
        "priority_actions": priority_actions(profile),
        "counts": profile.counts,
        "indicators": [_item_json(i) for i in sorted(
            profile.items, key=lambda i: (TYPE_ORDER.index(i.indicator.type),
                                          i.indicator))],
        "timeline": [{
            "batch": n, "from": b.start, "to": b.end,
            "websites": [_value(d) for d in b.domains],
            "new_identifiers": [_value(v) for v in b.new_values],
            "carried_over": [_value(v) for v in b.carried_values],
            "record_ids": _records(
                [i for i in profile.items if i.indicator in b.domains]),
        } for n, b in enumerate(profile.bursts, 1)],
        "corroborated_links": [{
            **{k: j[k] for k in ("score", "gap_days", "step", "record_ids")},
            "signals": [{**s, "value": _value(s["value"])}
                        for s in j["signals"]],
        } for j in profile.joins],
        "actions_by_actor": [{
            "actor": actor, "request": request,
            "values": [_value(i.indicator) for t in types
                       for i in _of_types(profile, t)],
        } for actor, request, types in ACTORS],
        "verify_before_acting": [{
            "text": w["text"], "gap_days": w["gap_days"],
            "record_ids": w["record_ids"]} for w in profile.warnings],
        "set_aside": [_item_json(i) for i in profile.verify],
        "not_included": profile.excluded,
        "limitations": list(LIMITATIONS),
    }


def write_pdf(case, path):
    styles = getSampleStyleSheet()
    body, small = styles["BodyText"], styles["BodyText"].clone("small")
    small.fontSize, small.leading, small.wordWrap = 7, 8.5, "CJK"

    def text(value, style=body):
        return Paragraph(escape(str(value)), style)

    def cited(entry, bullet=""):
        return Paragraph(
            f"{bullet}{escape(entry['text'])} <font size=7 color='#666666'>"
            f"[{_cite(entry['record_ids'])}]</font>", body)

    def table(header, rows, widths):
        data = [[text(c, small) for c in row] for row in [header] + rows]
        out = Table(data, colWidths=[w * mm for w in widths], repeatRows=1)
        out.setStyle(TableStyle([
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#bbbbbb")),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8e8e8")),
            ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        return out

    story = []

    def heading(title):
        story.extend([Spacer(1, 3 * mm), Paragraph(title, styles["Heading2"])])

    story.append(Paragraph(
        f"Case file {case['campaign']}: suspected "
        f"{escape(case['suspected_lure'])}", styles["Title"]))
    heading("What this is")
    story.extend(cited(s) for s in case["summary"])
    story.append(Paragraph(
        f"<b>Confidence.</b> {escape(case['confidence'])}", body))
    heading("Do these three things first")
    story.extend(cited(a, f"<b>{n}.</b> ")
                 for n, a in enumerate(case["priority_actions"], 1))
    if case["verify_before_acting"]:
        heading("Verify before acting")
        story.extend(cited(w) for w in case["verify_before_acting"])

    heading("Timeline")
    story.append(table(
        ["Batch", "Active", "Websites", "Carried over from earlier",
         "Evidence"],
        [[t["batch"], f"{t['from']} to {t['to']}", len(t["websites"]),
          ", ".join(t["carried_over"]) or "no identifier", _cite(t["record_ids"])]
         for t in case["timeline"]], [12, 34, 18, 66, 44]))

    if case["corroborated_links"]:
        heading("Links that rest on combined weaker clues")
        story.append(table(
            ["Clues", "Score", "Gap (days)", "Evidence"],
            [[", ".join(f"{s['relation']} {s['value']}"
                        for s in j["signals"]),
              f"{j['score']:.2f}", j["gap_days"], _cite(j["record_ids"])]
             for j in case["corroborated_links"]], [88, 15, 18, 53]))

    heading("Who should act on what")
    for entry in case["actions_by_actor"]:
        story.append(Paragraph(f"<b>{entry['actor']}.</b> "
                               f"{entry['request']}", body))
        if entry["values"]:
            story.append(text(", ".join(entry["values"]), small))

    if case["not_included"]:
        heading("Looked at, but not included")
        story.append(table(
            ["Item", "Why not"],
            [[e["what"], e["why"]] for e in case["not_included"]], [70, 104]))

    heading("Limitations")
    story.extend(text("- " + line) for line in case["limitations"])

    heading("All indicators and their evidence")
    story.append(table(
        ["Type", "Value", "Conf.", "Why", "First / last seen", "Records"],
        [[TYPE_NAMES[i["type"]], i["value"], f"{i['confidence']:.2f}",
          i["basis"], f"{i['first_seen']} / {i['last_seen']}",
          _cite(i["record_ids"], 3)] for i in case["indicators"]],
        [19, 43, 10, 52, 22, 28]))

    SimpleDocTemplate(
        str(path), pagesize=A4, invariant=1, leftMargin=18 * mm,
        rightMargin=18 * mm, topMargin=15 * mm, bottomMargin=15 * mm,
        title=f"Case file {case['campaign']}").build(story)


def write_cases(world_dir, out_dir, seed_text=None):
    records = read_records(Path(world_dir) / "records.jsonl")
    graph = Graph.build(records)
    clustering = cluster(graph)
    campaigns = clustering.campaigns
    if seed_text:
        found = clustering.campaign_of(parse_seed(seed_text))
        if not found:
            raise KeyError(f"{seed_text} is not in any suspected campaign")
        campaigns = [found]

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    written = []
    for campaign in campaigns:
        case = build_case(
            profile_campaign(graph, clustering, campaign, records))
        stem = out / f"case_{campaign.id}"
        stem.with_suffix(".json").write_text(
            json.dumps(case, indent=1) + "\n", encoding="utf-8")
        write_pdf(case, stem.with_suffix(".pdf"))
        written.append(stem.with_suffix(".pdf"))
    return written


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--world", default="world_data")
    parser.add_argument("--out", default="outputs/cases")
    parser.add_argument("--seed", help="a domain, UPI ID, phone, etc.")
    args = parser.parse_args(argv)
    for path in write_cases(args.world, args.out, args.seed):
        print(path)


if __name__ == "__main__":
    main()