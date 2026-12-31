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

---

# Results: run 2026-12-31

Artifact: `benchmarks/results/rule_mining.json`, from commit `8b68fc3`. MRR on test edges,
mean of three seeds, with the paired 95% interval on the difference.

| graph | training edges | frequency | rules | difference |
|---|---:|---:|---:|---:|
| UMLS | 261 (5%) | 0.310 | 0.142 | −0.168 [−0.183, −0.153] |
| UMLS | 522 (10%) | 0.421 | 0.336 | −0.084 [−0.102, −0.067] |
| UMLS | 1,304 (25%) | 0.543 | 0.605 | +0.062 [+0.045, +0.080] |
| UMLS | 2,608 (50%) | 0.606 | 0.764 | +0.159 [+0.142, +0.176] |
| UMLS | 5,216 (100%) | 0.661 | 0.877 | +0.215 [+0.197, +0.234] |
| Kinships | 427 (5%) | 0.068 | 0.047 | −0.021 [−0.025, −0.017] |
| Kinships | 854 (10%) | 0.076 | 0.108 | +0.031 [+0.025, +0.037] |
| Kinships | 2,136 (25%) | 0.091 | 0.311 | +0.220 [+0.208, +0.232] |
| Kinships | 4,272 (50%) | 0.100 | 0.477 | +0.377 [+0.364, +0.390] |
| Kinships | 8,544 (100%) | 0.110 | 0.641 | +0.532 [+0.515, +0.549] |
| Nations | 80 (5%) | 0.385 | 0.285 | −0.100 [−0.117, −0.083] |
| Nations | 159 (10%) | 0.415 | 0.363 | −0.052 [−0.073, −0.030] |
| Nations | 398 (25%) | 0.481 | 0.558 | +0.077 [+0.058, +0.097] |
| Nations | 796 (50%) | 0.521 | 0.654 | +0.133 [+0.108, +0.158] |
| Nations | 1,592 (100%) | 0.550 | 0.777 | +0.227 [+0.190, +0.264] |

## Verdict against the criteria as written

1. **Rules carry signal: met on all three graphs.**
2. **They carry it with little data: failed on two of three.** At 10% of training the rules
   beat frequency on Kinships and lose to it on UMLS and Nations. At 5% they lose on all
   three. Mining rules needs enough edges for a pattern to repeat.
3. **The confidence can be trusted: met on UMLS, barely tested elsewhere.** UMLS derived
   65, 117 and 74 edges across the seeds, and 65, 111 and 74 were in the held-out data.
   Nations derived 6 per seed, all correct, which is too few to conclude from. Kinships
   derived none at 0.8, so the criterion is untested there and is not counted as met.

## Two cautions on the learned ontology

- Some axioms are coincidences. On Nations the miner reports that `exportbooks` is an
  inverse of `relngo`, on 11 of 12 cases. A person has to review the draft.
- A relation that really is symmetric can fall short of the 0.9 cut-off when the graph is
  missing edges. The one UMLS axiom reported in seed 0 is a functional relation.
