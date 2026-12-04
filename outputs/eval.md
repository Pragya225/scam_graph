# Evaluation

Synthetic data: we wrote both the generator and the tool, so these numbers show robustness inside our world, not real-world accuracy.

## Sample world (seed 1)

| Scope | Precision | Recall | B-cubed F1 | Items |
|---|---|---|---|---|
| campaign indicators | 1.000 | 1.000 | 1.000 | 359 |
| all indicators | 1.000 | 1.000 | 1.000 | 785 |

## Held-out, standard profile (10 unseen seeds)

Precision, recall and F1 are over campaign indicators.

| Variant | Precision | Recall | Mean F1 | Min F1 | All-indicator F1 |
|---|---|---|---|---|---|
| full tool | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 |
| naive baseline | 0.431 | 1.000 | 0.603 | 0.597 | 0.362 |
| no hub gating | 0.858 | 1.000 | 0.923 | 0.922 | 0.891 |
| no corroboration rule | 0.804 | 1.000 | 0.891 | 0.890 | 0.950 |
| no time decay | 0.932 | 1.000 | 0.965 | 0.964 | 0.984 |
| identity links only | 1.000 | 0.888 | 0.941 | 0.939 | 0.974 |

Clusters mixing two owners: 0. Owners found in mixed clusters: none. Worlds where a campaign was split: 0/10.

| Result type | Path strength | Same campaign | Links |
|---|---|---|---|
| linked | 0.75-1.00 | 1.000 | 1187 |
| linked | 0.60-0.75 | 0.997 | 998 |
| linked | 0.45-0.60 | 0.981 | 1096 |
| linked | 0.30-0.45 | 0.984 | 552 |
| weak lead | 0.45-0.60 | 0.000 | 1360 |
| weak lead | 0.00-0.30 | 0.000 | 1272 |

## Held-out, hard profile (10 unseen seeds)

Precision, recall and F1 are over campaign indicators.

| Variant | Precision | Recall | Mean F1 | Min F1 | All-indicator F1 |
|---|---|---|---|---|---|
| full tool | 1.000 | 0.991 | 0.995 | 0.953 | 0.998 |
| naive baseline | 0.422 | 1.000 | 0.593 | 0.586 | 0.347 |
| no hub gating | 0.854 | 0.991 | 0.917 | 0.885 | 0.887 |
| no corroboration rule | 0.807 | 1.000 | 0.893 | 0.889 | 0.952 |
| no time decay | 0.928 | 0.991 | 0.958 | 0.919 | 0.982 |
| identity links only | 1.000 | 0.843 | 0.915 | 0.878 | 0.964 |

Clusters mixing two owners: 0. Owners found in mixed clusters: none. Worlds where a campaign was split: 1/10.

| Result type | Path strength | Same campaign | Links |
|---|---|---|---|
| linked | 0.75-1.00 | 1.000 | 948 |
| linked | 0.60-0.75 | 0.997 | 998 |
| linked | 0.45-0.60 | 0.989 | 1116 |
| linked | 0.30-0.45 | 0.984 | 673 |
| weak lead | 0.45-0.60 | 0.036 | 1116 |
| weak lead | 0.30-0.45 | 0.429 | 56 |
| weak lead | 0.00-0.30 | 0.000 | 1160 |
