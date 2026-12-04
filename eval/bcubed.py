"""B-cubed scoring against the answer key.

Indicators the key marks "shared" (two owners) and ASNs (context only) are
not scored. A benign or unassigned indicator is its own singleton group.
"""
from collections import Counter

UNSCORED_LABELS = ("shared",)


def scored_items(labels):
    return sorted(k for k, v in labels.items()
                  if v not in UNSCORED_LABELS and not k.startswith("asn:"))


def bcubed(labels, predicted, campaigns_only=False):
    """labels: key -> truth label; predicted: key -> cluster id.

    campaigns_only averages over true campaign indicators alone, so the
    many easy benign singletons cannot inflate the score. Benign items
    wrongly put in a campaign cluster still cost precision.
    """
    items = scored_items(labels)
    truth = {k: labels[k] if labels[k] != "benign" else "benign:" + k
             for k in items}
    guess = {k: predicted.get(k, "single:" + k) for k in items}

    truth_size = Counter(truth.values())
    guess_size = Counter(guess.values())
    both = Counter((truth[k], guess[k]) for k in items)

    scope = [k for k in items if not campaigns_only or labels[k] != "benign"]
    precision = sum(both[truth[k], guess[k]] / guess_size[guess[k]]
                    for k in scope) / len(scope)
    recall = sum(both[truth[k], guess[k]] / truth_size[truth[k]]
                 for k in scope) / len(scope)
    return {"precision": precision, "recall": recall,
            "f1": 2 * precision * recall / (precision + recall),
            "items": len(scope)}