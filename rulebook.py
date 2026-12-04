"""Every tunable number in ScamGraph lives here.

The priors are engineering assumptions, not measured probabilities.
Observed precision is reported separately by eval/.
"""
import math
from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class Rule:
    field: str                    # field name in an observation record
    indicator_type: str           # node type it creates in the graph
    label: str                    # used in explanations: "via <label>"
    family: str                   # signals in one family are correlated
    prior: float                  # configured edge confidence, 0..1
    hub_limit: Optional[int]      # shared by more sites than this = hub
    tau_days: Optional[float]     # time-gap decay constant; None = no decay
    max_gap_days: Optional[int] = None  # beyond this gap, evidence counts 0
    context_only: bool = False    # shown to the analyst, never pivoted


RULES = {
    r.field: r
    for r in (
        Rule("payee_upi", "upi", "UPI payee", "identity", 0.90, 12, 180),
        Rule("analytics_id", "tracking_id", "tracking ID", "identity", 0.90, 12, 180),
        Rule("phone", "phone", "collection phone", "identity", 0.85, 12, 180),
        Rule("channel", "channel", "collection channel", "identity", 0.85, 12, 180),
        Rule("cert_fp", "cert", "TLS certificate", "identity", 0.80, 10, 180),
        Rule("kit_hash", "kit", "phishing kit hash", "tooling", 0.55, 40, 45),
        Rule("sender_id", "sender_id", "SMS sender ID", "messaging", 0.45, 15, 45),
        Rule("ip", "ip", "IP address", "hosting", 0.35, 8, 14, 120),
        Rule("nameserver", "nameserver", "nameserver", "hosting", 0.15, 6, 14, 120),
        Rule("asn", "asn", "hosting ASN", "hosting", 0.05, None, 14, 120,
             context_only=True),
    )
}

# Pivot (Part A)
MAX_HOPS = 12                       # path strength does the real pruning
MIN_PATH_STRENGTH = 0.30
WEAK_EDGE_BELOW = 0.60
MAX_ALTERNATIVE_PATHS = 2

# Clustering (Part B)
SEED_FAMILY = "identity"            # builds the initial clusters
MERGE_THRESHOLD = 0.70              # noisy-OR over families
MIN_MERGE_FAMILIES = 2
NEVER_SUFFICIENT_ALONE = "hosting"
ATTACH_THRESHOLD = 0.60
MIN_CAMPAIGN_DOMAINS = 3             # smaller groups stay unassigned

# Case file (Part C). These warn and describe; they never change clusters.
REUSE_GAP_WARNING_DAYS = 90          # identity value reused after this gap
IDENTITY_LINK_MAX_GAP_DAYS = REUSE_GAP_WARNING_DAYS  
NEW_BURST_GAP_DAYS = 3               # later domain starts open a new burst


def temporal_factor(rule: Rule, gap_days: int) -> float:
    """1.0 for overlapping activity, decaying as the gap grows."""
    if gap_days <= 0:
        return 1.0
    if rule.max_gap_days is not None and gap_days > rule.max_gap_days:
        return 0.0
    if rule.tau_days is None:
        return 1.0
    return math.exp(-gap_days / rule.tau_days)


def noisy_or(confidences) -> float:
    """Combine evidence from different families."""
    miss = 1.0
    for c in confidences:
        miss *= 1.0 - c
    return 1.0 - miss