#!/usr/bin/env python3
"""
Score mined rules on held-out edges. Criteria: benchmarks/PREREGISTRATION_rule_mining.md

Expects <data>/<graph>/{train,valid,test}.txt, tab-separated head, relation, tail.
PyKEEN ships all three graphs inside its wheel:

    pip download --no-deps pykeen==1.11.1
    unzip pykeen-*.whl 'pykeen/datasets/*/t*.txt' 'pykeen/datasets/*/valid.txt'
    python scripts/eval_rule_mining.py --data pykeen/datasets
"""
from __future__ import annotations

import argparse
import random
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from tahi.eval.manifest import RunManifest, sha256_of_obj, write_artifact  # noqa: E402
from tahi.graph.ontology import learn_ontology  # noqa: E402
from tahi.graph.rule_miner import RuleMiner, TripleIndex  # noqa: E402
from tahi.world_state import WorldModel  # noqa: E402

GRAPHS = ("umls", "kinships", "nations")
FRACTIONS = (0.05, 0.10, 0.25, 0.50, 1.0)


def read(path: Path) -> list[tuple[str, str, str]]:
    return [tuple(line.split("\t")) for line in path.read_text(encoding="utf-8").splitlines()]


def rank_of(answer: str, scores: dict, others_true: set[str], entities: set[str]) -> float:
    """Filtered rank with ties averaged. Unscored entities tie for last."""
    pool = entities - others_true
    mine = scores.get(answer)
    if mine is None:
        scored = sum(e in scores for e in pool)
        return scored + (len(pool) - scored + 1) / 2
    better = sum(e in scores and scores[e] > mine for e in pool)
    tied = sum(e in scores and scores[e] == mine for e in pool)
    return better + (tied + 1) / 2


def cell(job: tuple) -> dict:
    """One graph, one training fraction, one seed. Returns per-edge reciprocal ranks."""
    data, graph, fraction, seed = job
    splits = {s: read(Path(data) / graph / f"{s}.txt") for s in ("train", "valid", "test")}
    train = splits["train"]
    if fraction < 1:
        train = random.Random(seed).sample(train, round(fraction * len(train)))
    every = [t for split in splits.values() for t in split]
    entities = {e for h, _r, t in every for e in (h, t)}
    true = defaultdict(set)
    for h, r, t in every:
        true[(h, r, False)].add(t)
        true[(t, r, True)].add(h)
    counts = defaultdict(Counter)
    for h, r, t in train:
        counts[(r, False)][t] += 1
        counts[(r, True)][h] += 1

    index = TripleIndex(train)
    began = time.perf_counter()
    rules = RuleMiner(seed=seed).mine(train)
    mined_s = time.perf_counter() - began

    ranks = {"frequency": [], "rules": []}
    for h, r, t in splits["test"]:
        pair = {"frequency": [], "rules": []}
        for node, answer, incoming in ((h, t, False), (t, h, True)):
            others = true[(node, r, incoming)] - {answer}
            mined = dict(rules.rank(index, node, r, incoming=incoming))
            pair["frequency"].append(rank_of(answer, counts[(r, incoming)], others, entities))
            pair["rules"].append(rank_of(answer, mined, others, entities))
        for name, values in pair.items():
            ranks[name].append(values)
    out = {"graph": graph, "fraction": fraction, "seed": seed, "n_train": len(train),
           "n_rules": len(rules), "mining_s": round(mined_s, 2), "ranks": ranks}
    if fraction == 1:
        derived = rules.derive(index, sorted(entities))
        held_out = set(splits["valid"]) | set(splits["test"])
        hits = sum((e.source, e.relation, e.target) in held_out for e in derived)
        out["derived"] = {"n": len(derived), "confirmed": hits}
        world = WorldModel(domain=graph)
        for e in entities:
            world.upsert_node(e)
        for h, r, t in train:
            world.add_edge(h, r, t)
        out["axioms"] = [
            {"kind": a.kind, "relation": a.relation, "others": a.others,
             "support": a.support, "trials": a.trials}
            for a in learn_ontology(world, rules).axioms
        ]
        out["top_rules"] = [str(r) for r in rules.rules[:20]]
    return out


def summarise(cells: list[dict]) -> list[dict]:
    rows = []
    for key in sorted({(c["graph"], c["fraction"]) for c in cells}):
        group = [c for c in cells if (c["graph"], c["fraction"]) == key]
        row = {"graph": key[0], "fraction": key[1], "n_train": group[0]["n_train"],
               "n_test_edges": len(group[0]["ranks"]["rules"]), "seeds": len(group)}
        per_edge = {}
        for name in ("frequency", "rules"):
            ranks = np.array([c["ranks"][name] for c in group])  # seed, edge, direction
            per_edge[name] = (1 / ranks).mean(axis=(0, 2))
            row[name] = {"mrr": float((1 / ranks).mean()), "hits_at_10": float((ranks <= 10).mean()),
                         "mrr_by_seed": [float(x) for x in (1 / ranks).mean(axis=(1, 2))]}
        delta = per_edge["rules"] - per_edge["frequency"]
        rng = np.random.default_rng(0)
        boot = rng.choice(delta, (10_000, len(delta))).mean(axis=1)
        row["mrr_delta"] = float(delta.mean())
        row["mrr_delta_ci95"] = [float(x) for x in np.percentile(boot, [2.5, 97.5])]
        if "derived" in group[0]:
            row["derived"] = [c["derived"] for c in group]
        rows.append(row)
    return rows


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", default="benchmarks/results/rule_mining.json")
    ap.add_argument("--seeds", type=int, default=3)
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()

    began = time.perf_counter()
    jobs = [(args.data, g, f, s) for g in GRAPHS for f in FRACTIONS for s in range(args.seeds)]
    with ProcessPoolExecutor(args.workers) as pool:
        cells = list(pool.map(cell, jobs))
    rows = summarise(cells)
    for row in rows:
        low, high = row["mrr_delta_ci95"]
        print(f"{row['graph']:9s} {row['fraction']:>5.0%} n={row['n_train']:<5d} "
              f"frequency {row['frequency']['mrr']:.3f}  rules {row['rules']['mrr']:.3f}  "
              f"delta {row['mrr_delta']:+.3f} [{low:+.3f}, {high:+.3f}]  "
              f"H@10 {row['rules']['hits_at_10']:.3f}  {row.get('derived', '')}")
    data = {g: [read(Path(args.data) / g / f"{s}.txt") for s in ("train", "valid", "test")]
            for g in GRAPHS}
    write_artifact(args.out, RunManifest(
        benchmark="Rule mining on held-out edges", dataset="PyKEEN 1.11.1: " + ", ".join(GRAPHS),
        dataset_sha256=sha256_of_obj(data), n_items=sum(len(d[2]) for d in data.values()),
        provider="none", model="none (no language model)", encoder="none", strict_mode=True,
        wall_clock_s=time.perf_counter() - began,
        notes="Criteria: benchmarks/PREREGISTRATION_rule_mining.md",
    ), {"summary": rows, "cells": [{k: v for k, v in c.items() if k != "ranks"} for c in cells]})
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
