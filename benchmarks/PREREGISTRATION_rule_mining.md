# Pre-registration: do rules mined from a graph predict its missing edges?

Written before any test-split run. The miner's settings were not tuned: they are the
defaults in `src/tahi/graph/rule_miner.py` (20,000 samples, bodies of at most two steps).
The code was checked for speed and obvious faults on 300 validation triples per graph,
which gave MRR 0.678 (UMLS), 0.534 (Kinships) and 0.732 (Nations) at full training size.
Those numbers are not results.

## Data

UMLS, Kinships and Nations, with the train/valid/test splits shipped in PyKEEN 1.11.1.
All three are small, public, and close to complete: an edge missing from all three
splits is treated as false.

## Conditions

| condition | what it does |
|---|---|
| `frequency` | ranks entities by how often they fill that end of the relation in training |
| `rules` | ranks entities by the mined rules that predict them |

Both see the same training edges: 5, 10, 25, 50 and 100% of the training split, three
seeds each. Valid and test edges are used only to filter and to score.

## Metrics

Filtered MRR and Hits@10 over both directions of every test edge. Tied candidates share
their average rank. Entities a method does not score share the average remaining rank.

`derived precision`: of the edges `RuleSet.derive` returns at its default confidence of
0.8 on full training data, the share found in valid or test.

## Criteria

1. **Rules carry signal** on a graph if `rules` minus `frequency` on MRR has a paired
   95% bootstrap interval above zero at 100% of training, resampling test edges, averaged
   over seeds.
2. **They carry it with little data** if the same holds at 10%.
3. **The confidence can be trusted** on a graph if derived precision is at least 0.8.

Each graph is reported separately. A failure is reported as a failure.

## What this cannot show

There is no language in it, so it says nothing about answering questions. There is no
neural baseline, so it does not show that rules need less data than an embedding model.
