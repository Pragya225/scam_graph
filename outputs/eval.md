# Evaluation

Synthetic data: we wrote both the generator and the tool, so these numbers show robustness inside our world, not real-world accuracy.

## Sample world (seed 1)

| Scope | Precision | Recall | B-cubed F1 | Items |
|---|---|---|---|---|
| campaign indicators | 0.992 | 1.000 | 0.996 | 359 |
| all indicators | 0.992 | 1.000 | 0.996 | 785 |

## Held-out, standard profile (10 unseen seeds)

Precision, recall and F1 are over campaign indicators.

| Variant | Precision | Recall | Mean F1 | Min F1 | All-indicator F1 |
|---|---|---|---|---|---|
| full tool | 0.992 | 0.955 | 0.972 | 0.936 | 0.986 |
| naive baseline | 0.431 | 1.000 | 0.603 | 0.597 | 0.362 |
| no hub gating | 0.850 | 0.955 | 0.898 | 0.867 | 0.878 |
| no corroboration rule | 0.796 | 1.000 | 0.886 | 0.884 | 0.946 |
| no time decay | 0.924 | 1.000 | 0.961 | 0.960 | 0.980 |
| identity links only | 0.992 | 0.888 | 0.937 | 0.936 | 0.970 |

Clusters mixing two owners: 10. Owners found in mixed clusters: benign, kyc. Worlds where a campaign was split: 4/10.

| Result type | Path strength | Same campaign | Links |
|---|---|---|---|
| linked | 0.75-1.00 | 1.000 | 1308 |
| linked | 0.60-0.75 | 0.995 | 855 |
| linked | 0.45-0.60 | 0.982 | 1035 |
| linked | 0.30-0.45 | 0.985 | 587 |
| weak lead | 0.45-0.60 | 0.119 | 1544 |
| weak lead | 0.30-0.45 | 1.000 | 240 |
| weak lead | 0.00-0.30 | 0.000 | 1352 |

## Held-out, hard profile (10 unseen seeds)

Precision, recall and F1 are over campaign indicators.

| Variant | Precision | Recall | Mean F1 | Min F1 | All-indicator F1 |
|---|---|---|---|---|---|
| full tool | 0.991 | 0.944 | 0.965 | 0.880 | 0.983 |
| naive baseline | 0.422 | 1.000 | 0.593 | 0.586 | 0.347 |
| no hub gating | 0.845 | 0.944 | 0.890 | 0.821 | 0.874 |
| no corroboration rule | 0.798 | 1.000 | 0.888 | 0.883 | 0.948 |
| no time decay | 0.919 | 0.991 | 0.953 | 0.915 | 0.978 |
| identity links only | 0.991 | 0.843 | 0.911 | 0.875 | 0.961 |

Clusters mixing two owners: 10. Owners found in mixed clusters: benign, kyc. Worlds where a campaign was split: 4/10.

| Result type | Path strength | Same campaign | Links |
|---|---|---|---|
| linked | 0.75-1.00 | 1.000 | 1043 |
| linked | 0.60-0.75 | 0.997 | 922 |
| linked | 0.45-0.60 | 0.985 | 1023 |
| linked | 0.30-0.45 | 0.987 | 696 |
| weak lead | 0.45-0.60 | 0.141 | 1252 |
| weak lead | 0.30-0.45 | 0.892 | 296 |
| weak lead | 0.00-0.30 | 0.006 | 1248 |
