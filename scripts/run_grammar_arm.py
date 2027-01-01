#!/usr/bin/env python3
"""
Does enforcing tahi's logic syntax while the model writes improve its translations?
Criteria: benchmarks/PREREGISTRATION_grammar_arm.md

Three arms on 1,200 questions stage 1 did not use, one per theory, from the train and dev
files of ProofWriter's human-written set (OWA/NatLang). The language model is frozen, so
using the train file trains nothing.

    TAHI_LLM_PROVIDER=vllm TAHI_LLM_MODEL=Qwen/Qwen2.5-14B-Instruct \\
    python scripts/run_grammar_arm.py run --proofwriter <dir> --workers 24
    python scripts/run_grammar_arm.py summarize --model Qwen/Qwen2.5-14B-Instruct

Rows go to benchmarks/results/grammar_arm/<model>/<arm>.jsonl. Interrupted runs resume.
"""
from __future__ import annotations

import argparse
import json
import random
import re
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_reasoning_arms as stage1  # noqa: E402

from tahi.coprocessor import from_representation  # noqa: E402
from tahi.coprocessor.logic import Rule  # noqa: E402
from tahi.coprocessor.parse import FORMAL_GRAMMAR, split_sentences, strip_layout  # noqa: E402
from tahi.eval.manifest import RunManifest, sha256_of_obj, write_artifact  # noqa: E402

RESULTS = stage1.RESULTS
ARMS = ("cot", "llm_parse", "llm_parse_grammar")
DEPTHS = (0, 1, 2, 3)
LABELS = ("True", "False", "Unknown")
MAX_TOKENS = 512


def questions(root: Path, per_cell: int, seed: int) -> list[stage1.Question]:
    """``per_cell`` questions for each of the 12 (depth, label) cells, one per theory, so
    every question is independent of the others. Theories whose text is in the test file
    (where stage 1 sampled) are left out."""
    base = root / "OWA" / "NatLang"

    def read(name: str) -> list[dict]:
        with (base / name).open(encoding="utf-8") as fh:
            return [json.loads(line) for line in fh]

    seen = {x["theory"] for x in read("meta-test.jsonl")}
    theories = []
    for split in ("train", "dev"):
        for x in read(f"meta-{split}.jsonl"):
            if x["theory"] not in seen:
                seen.add(x["theory"])
                theories.append((split, x))
    rng = random.Random(seed)
    rng.shuffle(theories)
    # Rarest cells first: few theories have an Unknown question at depth 3.
    cells = sorted(((d, lab) for d in DEPTHS for lab in LABELS),
                   key=lambda c: (c[1] != "Unknown", -c[0]))
    out, used = [], set()
    for depth, label in cells:
        picked = 0
        for i, (split, x) in enumerate(theories):
            if picked == per_cell:
                break
            if i in used:
                continue
            keys = sorted(k for k, q in x["questions"].items()
                          if int(q["QDep"]) == depth and stage1.LABEL[q["answer"]] == label)
            if not keys:
                continue
            used.add(i)
            picked += 1
            k = rng.choice(keys)
            q = x["questions"][k]
            rules = []
            for name, v in x["rules"].items():
                r = from_representation(v["representation"])
                rules.append(Rule(r.head, r.body, name=name))
            out.append(stage1.Question(
                id=f"OWA/NatLang-{split}/{x['id']}/{k}", world="open",
                sentences=split_sentences(x["theory"]), query=q["question"], label=label,
                depth=depth, gold_rules=rules,
                gold_facts=[from_representation(v["representation"])
                            for v in x["triples"].values()],
                gold_query=from_representation(q["representation"]),
                source=f"proofwriter/OWA/NatLang-{split}"))
        if picked < per_cell:
            raise SystemExit(f"only {picked} theories for depth {depth}, {label}")
    return sorted(out, key=lambda q: q.id)


def grammar_option(client) -> tuple[str, dict]:
    """The request field this server enforces a grammar through. Servers ignore fields they
    do not know, and a run without enforcement would look like a null result, so each
    candidate must force a word the model would not say."""
    word = 'root ::= "zebra crossing"'
    for name, wrap in (("structured_outputs", lambda g: {"structured_outputs": {"grammar": g}}),
                       ("guided_grammar", lambda g: {"guided_grammar": g})):
        try:
            text = client.complete("What is 2 + 2?", extra_body=wrap(word)).text
        except Exception as exc:  # a server may reject the field instead of ignoring it
            print(f"{name}: refused ({exc})", flush=True)
            continue
        if text.strip() == "zebra crossing":
            return name, wrap(FORMAL_GRAMMAR)
        print(f"{name}: not enforced, got {text!r}", flush=True)
    raise SystemExit("this server does not enforce grammars; nothing was run")


def row_for(arm: str, q: stage1.Question, resp, seconds: float, workers: int) -> dict:
    if arm == "cot":
        pred, extra = stage1.read_answer(resp.text), {}
    else:
        strict, _ = stage1.score_llm_parse(resp.text, q)
        pred, extra = stage1.score_llm_parse(strip_layout(resp.text), q)
        extra["pred_strict"] = strict
    usage = getattr(resp, "usage", None) or {}
    return {"id": q.id, "source": q.source, "world": q.world, "depth": q.depth,
            "label": q.label, "pred": pred, "correct": pred == q.label,
            "prompt_tokens": usage.get("prompt_tokens", 0),
            "completion_tokens": usage.get("completion_tokens", 0),
            "seconds": round(seconds, 3), "workers": workers, "output": resp.text, **extra}


def run(args) -> None:
    from tahi.llm_client import LLMClient

    client = LLMClient(strict=True, temperature=0.0, max_tokens=MAX_TOKENS)
    items = questions(Path(args.proofwriter), args.per_cell, args.seed)
    option = None
    if "llm_parse_grammar" in args.arms.split(","):
        name, option = grammar_option(client)
        print(f"grammar enforced through {name!r}", flush=True)
    out_dir = RESULTS / "grammar_arm" / re.sub(r"[^\w.-]", "_", client.model)
    out_dir.mkdir(parents=True, exist_ok=True)
    for arm in args.arms.split(","):
        if arm not in ARMS:
            raise SystemExit(f"unknown arm {arm!r}")
        path = out_dir / f"{arm}.jsonl"
        done = set()
        if path.exists():
            done = {json.loads(ln)["id"] for ln in path.read_text(encoding="utf-8").splitlines()}
        todo = [q for q in items if q.id not in done]
        print(f"{arm}: {len(done)} done, {len(todo)} to run", flush=True)

        def one(q: stage1.Question, arm: str = arm) -> dict:
            # The same prompt with and without the grammar, so only enforcement differs.
            prompt = stage1.prompt_for("cot" if arm == "cot" else "llm_parse", q, None)
            kw = {"extra_body": option} if arm == "llm_parse_grammar" else {}
            t0 = time.perf_counter()
            resp = client.complete(prompt, **kw)
            return row_for(arm, q, resp, time.perf_counter() - t0, args.workers)

        with path.open("a", encoding="utf-8") as fh, ThreadPoolExecutor(args.workers) as pool:
            for row in pool.map(one, todo):
                fh.write(json.dumps(row) + "\n")
                fh.flush()
    if client.fallback_calls:
        raise SystemExit(f"{client.fallback_calls} fallback calls: results are not valid")


def summarize(args) -> dict:
    from tahi.eval.stats import bootstrap_paired_delta

    model_dir = RESULTS / "grammar_arm" / re.sub(r"[^\w.-]", "_", args.model)
    rows = {a: {r["id"]: r for r in map(json.loads,
                                        (model_dir / f"{a}.jsonl").read_text().splitlines())}
            for a in ARMS}
    ids = sorted(rows["cot"])
    if any(sorted(rows[a]) != ids for a in ARMS):
        raise SystemExit("the arms do not cover the same questions; finish the run first")
    groups = {"all": ids, "provable": [i for i in ids if rows["cot"][i]["label"] != "Unknown"]}
    score = {a: {i: float(r["correct"]) for i, r in rows[a].items()} for a in ARMS}
    score["llm_parse_strict"] = {i: float(r["pred_strict"] == r["label"])
                                 for i, r in rows["llm_parse"].items()}
    score["always_unknown"] = {i: float(rows["cot"][i]["label"] == "Unknown") for i in ids}
    accuracy = {g: {a: sum(s[i] for i in sel) / len(sel) for a, s in score.items()}
                for g, sel in groups.items()}
    tests = {}
    for g, sel in groups.items():
        for a in ("llm_parse", "cot", "llm_parse_strict"):
            cmp = bootstrap_paired_delta([score[a][i] for i in sel],
                                         [score["llm_parse_grammar"][i] for i in sel],
                                         arm_a=a, arm_b="llm_parse_grammar")
            tests[f"grammar_vs_{a}|{g}"] = {"n": len(sel), **cmp.__dict__}
    by_depth = defaultdict(dict)
    for a in ARMS:
        for d in DEPTHS:
            sel = [i for i in ids if rows[a][i]["depth"] == d]
            by_depth[a][d] = f"{int(sum(score[a][i] for i in sel))}/{len(sel)}"
    output = {a: {"hit_token_limit": sum(r["completion_tokens"] >= MAX_TOKENS
                                         for r in rows[a].values()),
                  "answered_unknown": sum(r["pred"] == "Unknown" for r in rows[a].values()),
                  "no_answer": sum(r["pred"] == "" for r in rows[a].values())} for a in ARMS}
    for a in ARMS[1:]:
        output[a]["with_unreadable_line"] = sum(r["failures"] > 0 for r in rows[a].values())
    gate = {f"beats_llm_parse_{g}": tests[f"grammar_vs_llm_parse|{g}"]["ci_low"] > 0
            for g in groups}
    gate["pass"] = all(gate.values())
    report = {"gate": gate, "accuracy": accuracy, "tests": tests, "by_depth": dict(by_depth),
              "output": output,
              "translation": {a: stage1.translation_summary(rows[a].values()) for a in ARMS[1:]}}
    manifest = RunManifest(benchmark="grammar_arm", dataset="proofwriter-natlang-train-dev",
                           n_items=len(ids), seed=args.seed, model=args.model, strict_mode=True,
                           dataset_sha256=sha256_of_obj(ids))
    out = RESULTS / f"grammar_arm_{model_dir.name}.json"
    if out.exists() and not args.force:
        raise SystemExit(f"{out} exists; pass --force to replace a summary")
    write_artifact(out, manifest, report)
    print(json.dumps({"gate": gate, "accuracy": accuracy, "output": output}, indent=1))
    return report


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("stage", choices=("run", "summarize"))
    ap.add_argument("--proofwriter", help="proofwriter-dataset-V2020.12.3 directory")
    ap.add_argument("--arms", default=",".join(ARMS))
    ap.add_argument("--model", default="")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--per-cell", type=int, default=100)
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    run(args) if args.stage == "run" else summarize(args)


if __name__ == "__main__":
    main()
