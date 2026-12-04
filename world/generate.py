"""Build a fictional world from a seed: records.jsonl and answer_key.json.

    python3 -m world.generate --seed 1 --out world_data

The key is written here and read only by eval/. Part D's business files
(businesses.json, business_samples.json, business_key.json) are written
beside it by world/businesses.py; they never touch records.jsonl.
"""
import argparse
import json
import random
from datetime import timedelta
from pathlib import Path
from typing import Optional

import rulebook
from core.models import Record, write_records
from core.normalize import normalize
from world import decoys
from world.businesses import write_business_files
from world.fake import DOC_ASNS, Draft, Pool
from world.templates import (BRIDGE_DOMAINS, CAMPAIGNS, DOMAINS_PER_IP,
                             INJECTED_TEXTS, PHONES_PER_WAVE, UPIS_PER_WAVE)

MIN_CAMPAIGN_INDICATORS = 300
SMS_PER_WAVE = 4            # keeps a reused sender ID under its hub limit
HARD_GAP_RANGE = (1, 10)    # days; some seeds are meant to be too hard

# Chance that a field goes unobserved.
DROP_RATES = {
    "standard": {"phone": 0.2, "cert_fp": 0.1, "nameserver": 0.2,
                 "kit_hash": 0.05},
    "hard": {"phone": 0.4, "cert_fp": 0.3, "nameserver": 0.4,
             "kit_hash": 0.25, "payee_upi": 0.2, "analytics_id": 0.15},
}

_FACTORIES = {
    "analytics_id": lambda pool, spec: pool.tracking_id(),
    "channel": lambda pool, spec: pool.channel(spec.key),
    "payee_upi": lambda pool, spec: pool.upi(),
    "phone": lambda pool, spec: pool.phone(),
}


def _is_hard_rotation(wave) -> bool:
    return not wave.carry and "ip" in wave.reuse


def build_campaign(rng, pool, spec, kit, drops, hard_gap):
    """Return (drafts, sites); sites are used to aim the decoys."""
    asn = rng.choice(DOC_ASNS)
    drafts, sites, prev = [], [], None
    prev_end = spec.start

    for wave in spec.waves:
        start = spec.start + timedelta(days=wave.start_day)
        if _is_hard_rotation(wave):
            gap = hard_gap or rng.randint(*HARD_GAP_RANGE)
            start = prev_end + timedelta(days=gap)
        end = start + timedelta(days=wave.days)

        shared = {f: _FACTORIES[f](pool, spec) for f in spec.shared}
        upis = [pool.upi() for _ in range(UPIS_PER_WAVE)]
        phones = [pool.phone() for _ in range(PHONES_PER_WAVE)]
        sender = (prev["sender_id"] if "sender_id" in wave.reuse
                  else pool.sender_id())
        ips, nameservers = [], []
        for group in range((wave.domains - 1) // DOMAINS_PER_IP + 1):
            reused = group == 0 and "ip" in wave.reuse
            ips.append(prev["ip"] if reused else pool.ip())
            nameservers.append(pool.nameserver())

        for i in range(wave.domains):
            fields = {
                "domain": pool.domain(rng.choice(spec.stems)),
                "ip": ips[i // DOMAINS_PER_IP],
                "asn": asn,
                "nameserver": nameservers[i // DOMAINS_PER_IP],
                "cert_fp": pool.cert(),
                "kit_hash": kit,
                "payee_upi": upis[i % UPIS_PER_WAVE],
                "phone": phones[i % PHONES_PER_WAVE],
                **shared,
            }
            if i < BRIDGE_DOMAINS:
                for f in wave.carry:
                    fields[f] = prev[f]
            fields = {f: v for f, v in fields.items()
                      if i < BRIDGE_DOMAINS and f in wave.carry
                      or rng.random() >= drops.get(f, 0)}

            # The first domain spans the whole wave so the gaps are exact.
            first = start if i == 0 else start + timedelta(rng.randint(0, 2))
            last = end if i == 0 else end - timedelta(rng.randint(0, 2))
            text = rng.choice(spec.page_texts)
            if rng.random() < 0.08:
                text += " " + rng.choice(INJECTED_TEXTS)
            drafts.append(Draft("page", fields, first, last, page_text=text,
                                domain_label=spec.key))
            sites.append(decoys.Target(
                fields["domain"], fields["ip"], asn, first, last, spec.key))

            if i < SMS_PER_WAVE:
                url = "hxxp://" + fields["domain"].replace(".", "[.]")
                drafts.append(Draft(
                    "sms", {"sender_id": sender, "domain": fields["domain"]},
                    first, last,
                    page_text=rng.choice(spec.sms_texts).format(url=url),
                    domain_label=spec.key))
            if "channel" in shared and i % 2 == 0:
                drafts.append(Draft(
                    "channel",
                    {"channel": fields.get("channel", shared["channel"]),
                     "domain": fields["domain"]},
                    first, last, page_text="Join for today's tasks.",
                    domain_label=spec.key))

        prev = {**shared, "payee_upi": upis[0], "phone": phones[0],
                "sender_id": sender, "ip": ips[-1]}
        prev_end = end
    return drafts, sites


def build_decoys(rng, pool, sites_by_campaign, campaign_drafts):
    hosting = sites_by_campaign["kyc"][0]
    gateway = sites_by_campaign["courier"][0]
    wildcard = sites_by_campaign["taskjob"][0]
    recycled = sites_by_campaign["courier"][DOMAINS_PER_IP]

    def first(campaign, field):
        return next(d for d in campaign_drafts
                    if d.domain_label == campaign and field in d.fields)

    starts = {c.key: c.start for c in CAMPAIGNS}
    echallan = first("echallan", "ip")
    tenant = decoys.earlier_tenant(
        rng, pool, first("echallan", "kit_hash").fields["kit_hash"],
        echallan.fields["ip"], first("echallan", "sender_id").fields["sender_id"],
        starts["echallan"])
    reassigned = decoys.recycled_phone(
        rng, pool, first("kyc", "phone").fields["phone"], starts["kyc"])
    return (tenant + reassigned + decoys.shared_hosting(rng, pool, hosting)
            + decoys.shared_gateway(rng, pool, gateway)
            + decoys.wildcard_cert(rng, pool, wildcard)
            + decoys.lookalike_names(rng, pool)
            + decoys.recycled_ip(rng, pool, recycled))


def build_key(drafts):
    """Label each indicator; one seen under two owners is "shared"."""
    owners, decoy_domains = {}, {}
    domain_labels = {d.fields["domain"]: d.domain_label
                     for d in drafts if "domain" in d.fields}
    types = {f: r.indicator_type for f, r in rulebook.RULES.items()}
    types["domain"] = "domain"

    for d in drafts:
        label = domain_labels[d.fields["domain"]]
        for f, value in d.fields.items():
            key = normalize(types[f], value).key
            owners.setdefault(key, set()).add(label)
        if d.decoy and label in ("benign", decoys.EARLIER_TENANT):
            decoy_domains.setdefault(d.decoy, set()).add(
                "domain:" + d.fields["domain"])

    labels = {k: v.copy().pop() if len(v) == 1 else "shared"
              for k, v in owners.items()}
    decoy_lists = {k: sorted(v) for k, v in decoy_domains.items()}
    decoy_lists["shared_kit"] = sorted(
        k for k, v in owners.items() if k.startswith("kit:") and len(v) > 1)
    return labels, decoy_lists


def generate(seed: int, profile: str = "standard",
             hard_gap: Optional[int] = None):
    """Return (records, answer_key) without touching the disk."""
    rng = random.Random(seed)
    pool = Pool(rng)
    drops = DROP_RATES[profile]
    kits, drafts, sites = {}, [], {}

    for spec in CAMPAIGNS:
        if spec.kit not in kits:
            kits[spec.kit] = pool.kit()
        built, sites[spec.key] = build_campaign(
            rng, pool, spec, kits[spec.kit], drops, hard_gap)
        drafts += built
    drafts += build_decoys(rng, pool, sites, drafts)

    labels, decoy_lists = build_key(drafts)
    rng.shuffle(drafts)        # record order must not hint at the answer
    records = [
        Record(f"R{n:05d}", d.kind, d.first_seen, d.last_seen, d.fields,
               d.page_text, d.cert_wildcard)
        for n, d in enumerate(drafts, start=1)
    ]
    key = {"seed": seed, "profile": profile, "labels": labels,
           "decoys": decoy_lists}
    return records, key


def campaign_indicator_count(key) -> int:
    campaigns = {c.key for c in CAMPAIGNS}
    return sum(1 for k, v in key["labels"].items()
               if v in campaigns and not k.startswith("asn:"))


def campaign_domains(records, key) -> dict:
    """First-seen domain of the KYC and courier campaigns. Two Part D
    samples quote them, so the check runs against this world's real data."""
    wanted, found = ("kyc", "courier"), {}
    for r in sorted(records, key=lambda r: (r.first_seen, r.record_id)):
        domain = r.fields.get("domain")
        if not domain:
            continue
        label = key["labels"].get(normalize("domain", domain).key)
        if label in wanted and label not in found:
            found[label] = domain
    return found


def write_world(out_dir, seed: int, profile: str = "standard") -> dict:
    records, key = generate(seed, profile)
    count = campaign_indicator_count(key)
    if count < MIN_CAMPAIGN_INDICATORS:
        raise RuntimeError(f"only {count} campaign indicators")
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    write_records(out / "records.jsonl", records)
    (out / "answer_key.json").write_text(
        json.dumps(key, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    businesses = write_business_files(out, campaign_domains(records, key))
    return {"records": len(records), "indicators": len(key["labels"]),
            "campaign_indicators": count, **businesses}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--profile", choices=DROP_RATES, default="standard")
    parser.add_argument("--out", default="world_data")
    args = parser.parse_args(argv)
    print(write_world(args.out, args.seed, args.profile))


if __name__ == "__main__":
    main()