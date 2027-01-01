#!/usr/bin/env python3
"""Post hoc, no model calls: reread stage 1's stored arm 4b outputs after `strip_layout`,
with intervals that resample theories (twin pairs for the twins) instead of questions.
Prints only. Source of the numbers in benchmarks/PREREGISTRATION_grammar_arm.md.

    python scripts/reread_stage1_translations.py --model Qwen/Qwen2.5-14B-Instruct
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_reasoning_arms as stage1  # noqa: E402

from tahi.coprocessor.parse import strip_layout  # noqa: E402


def interval(ids, a, b, n=10_000) -> str:
    groups = defaultdict(list)
    for i in ids:
        groups[i.rsplit("/", 1)[0] if "/" in i else i[:-2]].append(b[i] - a[i])
    sums = np.array([sum(v) for v in groups.values()])
    sizes = np.array([len(v) for v in groups.values()])
    pick = np.random.default_rng(0).integers(0, len(sums), (n, len(sums)))
    low, high = np.quantile(sums[pick].sum(1) / sizes[pick].sum(1), [0.025, 0.975])
    return f"{sums.sum() / sizes.sum():+.1%} [{low:+.1%}, {high:+.1%}] over {len(groups)} groups"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", default="Qwen/Qwen2.5-14B-Instruct")
    folder = stage1.RESULTS / "reasoning_arms" / re.sub(r"[^\w.-]", "_", ap.parse_args().model)

    def load(arm):
        return {r["id"]: r for r in map(json.loads,
                                        (folder / f"{arm}.jsonl").read_text().splitlines())}

    cot_rows, parse_rows = load("cot"), load("llm_parse")
    for source in sorted({r["source"] for r in parse_rows.values()}):
        every = [i for i, r in parse_rows.items() if r["source"] == source]
        for name, ids in (("all", every),
                          ("True or False", [i for i in every
                                             if parse_rows[i]["label"] != "Unknown"])):
            cot = {i: int(cot_rows[i]["correct"]) for i in ids}
            strict = {i: int(parse_rows[i]["correct"]) for i in ids}
            reread = {}
            for i in ids:
                r = parse_rows[i]
                q = stage1.Question(i, r["world"], [], "", r["label"], r["depth"])
                pred, _ = stage1.score_llm_parse(strip_layout(r["output"]), q)
                reread[i] = int(pred == r["label"])
            share = lambda s, ids=ids: f"{sum(s.values()) / len(ids):.1%}"  # noqa: E731
            unknown = sum(parse_rows[i]["label"] == "Unknown" for i in ids) / len(ids)
            print(f"{source}, {name}: n={len(ids)}, always Unknown {unknown:.1%}, "
                  f"cot {share(cot)}, 4b {share(strict)}, 4b reread {share(reread)}")
            print(f"    4b - cot         {interval(ids, cot, strict)}")
            print(f"    4b reread - cot  {interval(ids, cot, reread)}")
            print(f"    4b reread - 4b   {interval(ids, strict, reread)}")


if __name__ == "__main__":
    main()
