"""Benign infrastructure that looks connected to the scams but is not.

Five kinds live here or are built from here; the sixth, two gangs sharing
one phishing kit, is planted by the campaign specs in templates.py.
"""
import random
from dataclasses import dataclass
from datetime import date, timedelta
from typing import List, Tuple

from world.fake import DOC_ASNS, Draft, Pool

SHARED_HOSTING_SITES = 120
GATEWAY_SHOPS = 30
WILDCARD_SITES = 7          # below the cert hub limit on purpose
LOOKALIKE_SITES = 18
RECYCLED_IP_SITES = 3
RECYCLED_GAP_DAYS = 160     # beyond the hosting max gap

BENIGN_STEMS = ("bakery", "tutor", "garden", "clinic", "studio", "library",
                "cycles", "florist", "pottery", "stationers")
LOOKALIKE_STEMS = ("echallan-help", "kyc-guide", "parcel-tracking-info",
                   "task-rewards-club", "securekyc-awareness", "roadfine-faq")


@dataclass(frozen=True)
class Target:
    """A campaign domain or server that a decoy brushes against."""
    domain: str
    ip: str
    asn: str
    first_seen: date
    last_seen: date
    label: str              # campaign key


def _window(rng: random.Random) -> Tuple[date, date]:
    first = date(2026, 8, 1) + timedelta(days=rng.randrange(90))
    return first, first + timedelta(days=rng.randrange(10, 60))


def _site(rng, pool, stem, decoy, text, **fields) -> Draft:
    first, last = _window(rng)
    base = {"domain": pool.domain(stem), "cert_fp": pool.cert()}
    base.update(fields)
    return Draft("page", base, first, last, page_text=text, decoy=decoy)


def shared_hosting(rng, pool: Pool, target: Target) -> List[Draft]:
    ns = pool.nameserver()
    return [
        _site(rng, pool, rng.choice(BENIGN_STEMS), "shared_hosting",
              "Welcome to our local business page.",
              ip=target.ip, asn=target.asn, nameserver=ns)
        for _ in range(SHARED_HOSTING_SITES)
    ]


def shared_gateway(rng, pool: Pool, target: Target) -> List[Draft]:
    """A payment aggregator handle used by many shops and one scam page."""
    gateway = pool.upi()
    drafts = [
        _site(rng, pool, rng.choice(BENIGN_STEMS), "shared_payment_handle",
              "Order online and pay through our payment partner.",
              payee_upi=gateway, ip=pool.ip(), asn=rng.choice(DOC_ASNS))
        for _ in range(GATEWAY_SHOPS)
    ]
    drafts.append(Draft(
        "page", {"domain": target.domain, "payee_upi": gateway},
        target.first_seen, target.last_seen,
        decoy="shared_payment_handle", domain_label=target.label))
    return drafts


def wildcard_cert(rng, pool: Pool, target: Target) -> List[Draft]:
    """A hosting provider's wildcard certificate across unrelated sites."""
    cert = pool.cert()
    drafts = [
        _site(rng, pool, rng.choice(BENIGN_STEMS), "wildcard_cert",
              "Hosted site.", cert_fp=cert, ip=pool.ip(),
              asn=rng.choice(DOC_ASNS))
        for _ in range(WILDCARD_SITES)
    ]
    drafts.append(Draft(
        "page", {"domain": target.domain, "cert_fp": cert},
        target.first_seen, target.last_seen,
        decoy="wildcard_cert", domain_label=target.label))
    for d in drafts:
        d.cert_wildcard = True
    return drafts


def lookalike_names(rng, pool: Pool) -> List[Draft]:
    """Scam-sounding names with nothing in common with any campaign."""
    return [
        _site(rng, pool, rng.choice(LOOKALIKE_STEMS), "lookalike_name",
              "Awareness page: how to spot fake payment requests.",
              ip=pool.ip(), asn=rng.choice(DOC_ASNS),
              analytics_id=pool.tracking_id())
        for _ in range(LOOKALIKE_SITES)
    ]


def recycled_ip(rng, pool: Pool, target: Target) -> List[Draft]:
    """Sites that held a scam server's IP months before the scam did."""
    drafts = []
    for _ in range(RECYCLED_IP_SITES):
        last = target.first_seen - timedelta(
            days=RECYCLED_GAP_DAYS + rng.randrange(30))
        drafts.append(Draft(
            "page",
            {"domain": pool.domain(rng.choice(BENIGN_STEMS)),
             "ip": target.ip, "asn": target.asn, "cert_fp": pool.cert()},
            last - timedelta(days=20), last,
            page_text="Seasonal shop page.", decoy="recycled_ip"))
    return drafts


EARLIER_TENANT = "earlier_gang"     # answer-key label of the older operation
EARLIER_TENANT_DOMAINS = 5
EARLIER_GAP_RANGE = (60, 150)       # days before the later campaign starts
RECYCLED_PHONE_GAP = 150


def earlier_tenant(rng, pool: Pool, kit: str, ip: str, sender: str,
                   later_start: date) -> List[Draft]:
    """A different gang that had the same kit, server and sender ID months
    before. Only the time gap tells the two apart."""
    last = later_start - timedelta(days=rng.randint(*EARLIER_GAP_RANGE))
    first = last - timedelta(days=12)
    tracking, upi = pool.tracking_id(), pool.upi()
    drafts = []
    for i in range(EARLIER_TENANT_DOMAINS):
        domain = pool.domain("rewardclaim")
        drafts.append(Draft(
            "page",
            {"domain": domain, "ip": ip if i < 3 else pool.ip(),
             "cert_fp": pool.cert(), "kit_hash": kit,
             "analytics_id": tracking, "payee_upi": upi},
            first, last, page_text="Claim your reward points today.",
            decoy="earlier_tenant", domain_label=EARLIER_TENANT))
        if i < 3:
            drafts.append(Draft(
                "sms", {"sender_id": sender, "domain": domain}, first, last,
                page_text="Reward points expiring.",
                decoy="earlier_tenant", domain_label=EARLIER_TENANT))
    return drafts


def recycled_phone(rng, pool: Pool, phone: str,
                   later_start: date) -> List[Draft]:
    """A shop that held a number before a gang got it. Identity links stop
    at a long silence (rulebook.IDENTITY_LINK_MAX_GAP_DAYS), so the shop is
    left out of the campaign and flagged for a human to verify."""
    last = later_start - timedelta(
        days=RECYCLED_PHONE_GAP + rng.randrange(30))
    return [Draft(
        "page",
        {"domain": pool.domain(rng.choice(BENIGN_STEMS)), "phone": phone,
         "cert_fp": pool.cert(), "ip": pool.ip()},
        last - timedelta(days=20), last,
        page_text="Call us to book an appointment.", decoy="recycled_phone")]