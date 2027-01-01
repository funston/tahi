#!/usr/bin/env python3
"""
Milestone 2: does the interface learn? MetaQA, question and answer pairs only.
Criteria: benchmarks/PREREGISTRATION_interface_learning.md

Three arms, each given the same n training pairs (a question, its named entity, its
answer set) and no labelled reasoning steps:

  head       tahi's loop. A small head on a frozen language model chooses a relation per
             step and when to stop; the loss on the final entity weights flows back
             through the matrix products (tahi.coprocessor.soft). Answers with a hard walk.
  count      no gradient, no language model. For each training question, find by search
             the paths whose exact walk gives its answer set; keep the most common path
             per question wording. A wording not seen in training gets no answer.
  count_nn   the same counts, but an unseen wording borrows the path of the nearest
             training wording (cosine, same frozen vectors the head reads).

    # MetaQA: <dir>/kb/kb.txt and <dir>/{1,2,3}-hop/vanilla/qa_{train,dev,test}.txt
    python scripts/run_interface_learning.py embed --metaqa <dir>
    python scripts/run_interface_learning.py run --metaqa <dir> --split dev

The language model is only read, on CPU, once per distinct question wording.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import torch  # noqa: E402

from tahi.coprocessor.soft import (  # noqa: E402
    GraphMatrices,
    RelationHead,
    answer_loss,
    hard_path,
    soft_answer,
)
from tahi.eval.manifest import RunManifest, sha256_of, write_artifact  # noqa: E402

RESULTS = Path(__file__).resolve().parent.parent / "benchmarks" / "results"
MODEL = "Qwen/Qwen2.5-1.5B-Instruct"
REVISION = "989aa7980e4cf806f80c7fef2b1adb7bc71aa306"
SIZES = (10, 30, 100, 300, 1000, 3000, 10000)
SEEDS = (0, 1, 2)
MAX_STEPS = 3
TRAIN_STEPS, BATCH, LR = 600, 64, 1e-3
# The named entity enters through memory (the start weights), not through the language
# part, so the language model reads the wording with the name replaced by this word.
SLOT = "[entity]"


def load(root: Path, split: str) -> list[dict]:
    out = []
    for hop in (1, 2, 3):
        for line in (root / f"{hop}-hop" / "vanilla" / f"qa_{split}.txt").read_text(
                encoding="utf-8").splitlines():
            text, answers = line.split("\t")
            topic = re.search(r"\[(.*?)\]", text).group(1)
            out.append({"hop": hop, "topic": topic, "answers": set(answers.split("|")),
                        "wording": re.sub(r"\[.*?\]", SLOT, text)})
    return out


def cache_path(root: Path) -> Path:
    return root / "cache" / f"wording_vectors_{MODEL.split('/')[-1]}_{REVISION[:8]}.pt"


def embed(args) -> None:
    from transformers import AutoModel, AutoTokenizer

    root = Path(args.metaqa)
    wordings = sorted({q["wording"] for s in ("train", "dev", "test") for q in load(root, s)})
    tok = AutoTokenizer.from_pretrained(MODEL, revision=REVISION)
    model = AutoModel.from_pretrained(MODEL, revision=REVISION, torch_dtype=torch.float32).eval()
    vecs = []
    with torch.no_grad():
        for i in range(0, len(wordings), 32):
            batch = tok(wordings[i:i + 32], return_tensors="pt", padding=True)
            hidden = model(**batch).last_hidden_state
            mask = batch["attention_mask"].unsqueeze(-1)
            vecs.append(((hidden * mask).sum(1) / mask.sum(1)).float())
    out = cache_path(root)
    out.parent.mkdir(parents=True, exist_ok=True)
    torch.save({"wordings": wordings, "vectors": torch.cat(vecs), "model": MODEL,
                "revision": REVISION, "slot": SLOT}, out)
    print(f"{len(wordings)} wordings -> {out}")


def train_head(graph: GraphMatrices, vec: dict, pairs: list[dict], seed: int) -> RelationHead:
    torch.manual_seed(seed)
    rng = random.Random(seed)
    head = RelationHead(next(iter(vec.values())).shape[0], len(graph.steps), MAX_STEPS)
    opt = torch.optim.Adam(head.parameters(), lr=LR)
    for _ in range(TRAIN_STEPS):
        batch = rng.sample(pairs, min(BATCH, len(pairs)))
        gold = torch.zeros(len(batch), len(graph))
        for i, q in enumerate(batch):
            gold[i, [graph.index[x] for x in q["answers"]]] = 1.0
        a, stop = head(torch.stack([vec[q["wording"]] for q in batch]))
        loss = answer_loss(soft_answer(graph, graph.start([q["topic"] for q in batch]), a, stop),
                           gold)
        opt.zero_grad()
        loss.backward()
        opt.step()
    return head.eval()


def count_paths(graph: GraphMatrices, pairs: list[dict]) -> dict[str, tuple[int, ...]]:
    """The most common exact path per wording. Ties go to the shorter, then lower, path."""
    found = graph.exact_paths([q["topic"] for q in pairs], [q["answers"] for q in pairs],
                              max_steps=MAX_STEPS)
    votes: dict[str, Counter] = defaultdict(Counter)
    for q, paths in zip(pairs, found, strict=True):
        votes[q["wording"]].update(paths)
    return {w: min(c, key=lambda p: (-c[p], len(p), p)) for w, c in votes.items() if c}


def run(args) -> None:
    root = Path(args.metaqa)
    out = RESULTS / f"interface_learning_{args.split}.json"
    if out.exists() and not args.force:
        raise SystemExit(f"{out} exists; pass --force to replace it")
    t0 = time.perf_counter()
    kb = root / "kb" / "kb.txt"
    graph = GraphMatrices(tuple(ln.split("|")) for ln in kb.read_text(encoding="utf-8").splitlines())
    cache = torch.load(cache_path(root))
    if (cache["model"], cache["revision"], cache["slot"]) != (MODEL, REVISION, SLOT):
        raise SystemExit("the wording vectors were made with another model or slot; rerun embed")
    vec = dict(zip(cache["wordings"], cache["vectors"], strict=True))
    known = lambda q: q["topic"] in graph.index and all(x in graph.index for x in q["answers"])  # noqa: E731
    train = [q for q in load(root, "train") if known(q)]
    test = [q for q in load(root, args.split) if known(q)]
    if args.limit:
        test = random.Random(0).sample(test, args.limit)
    walked: dict[tuple, frozenset] = {}

    def score(path_for) -> dict:
        """Exact-set accuracy by number of hops: the hard walk must give the answer set."""
        tally = {h: [0, 0] for h in (1, 2, 3)}
        for q in test:
            path = path_for(q["wording"])
            tally[q["hop"]][1] += 1
            if path is None:
                continue
            key = (q["topic"], path)
            if key not in walked:
                walked[key] = frozenset(graph.walk(q["topic"], path))
            tally[q["hop"]][0] += walked[key] == q["answers"]
        return {f"{h}-hop": {"correct": c, "n": n} for h, (c, n) in tally.items()}

    test_wordings = sorted({q["wording"] for q in test})
    rows = []
    for seed in SEEDS:
        order = random.Random(seed).sample(train, max(SIZES))
        for n in (s for s in SIZES if not args.sizes or s in args.sizes):
            pairs = order[:n]  # nested: each size contains the smaller ones
            seen = len({q["wording"] for q in pairs})
            head = train_head(graph, vec, pairs, seed)
            with torch.no_grad():
                paths = hard_path(*head(torch.stack([vec[w] for w in test_wordings])))
            by_head = dict(zip(test_wordings, paths, strict=True))
            counted = count_paths(graph, pairs)
            keys = sorted(counted)
            nearest = {}
            if keys:
                unit = torch.nn.functional.normalize(torch.stack([vec[w] for w in keys]), dim=1)
                sims = torch.nn.functional.normalize(
                    torch.stack([vec[w] for w in test_wordings]), dim=1) @ unit.T
                nearest = {w: counted[keys[int(j)]]
                           for w, j in zip(test_wordings, sims.argmax(1), strict=True)}
            for arm, fn in (("head", by_head.get), ("count", counted.get),
                            ("count_nn", lambda w, m=nearest, c=counted: c.get(w) or m.get(w))):
                rows.append({"arm": arm, "n": n, "seed": seed, "wordings_in_training": seen,
                             "accuracy": score(fn)})
            print(json.dumps({"n": n, "seed": seed, **{
                r["arm"]: {h: round(v["correct"] / max(1, v["n"]), 3)
                           for h, v in r["accuracy"].items()} for r in rows[-3:]}}), flush=True)
    found = graph.exact_paths([q["topic"] for q in test], [q["answers"] for q in test],
                              max_steps=MAX_STEPS)
    ceiling = Counter()
    for q, paths in zip(test, found, strict=True):
        ceiling[q["hop"]] += bool(paths)
    settings = {"model": MODEL, "revision": REVISION, "slot": SLOT, "max_steps": MAX_STEPS,
                "train_steps": TRAIN_STEPS, "batch": BATCH, "lr": LR, "sizes": SIZES,
                "seeds": SEEDS, "limit": args.limit}
    manifest = RunManifest(
        benchmark="interface_learning", dataset=f"metaqa/vanilla/{args.split}",
        dataset_sha256=hashlib.sha256(
            (sha256_of(kb) + json.dumps(sorted(Counter(q["hop"] for q in test).items()))).encode()
        ).hexdigest(),
        n_items=len(test), seed=0, model=MODEL, strict_mode=True,
        wall_clock_s=time.perf_counter() - t0, notes=json.dumps(settings))
    write_artifact(out, manifest, {
        "rows": rows,
        "some_exact_path_exists": {f"{h}-hop": {"correct": ceiling[h],
                                                "n": sum(q["hop"] == h for q in test)}
                                   for h in (1, 2, 3)},
        "distinct_wordings": {"train": len({q["wording"] for q in train}),
                              args.split: len(test_wordings),
                              f"{args.split}_not_in_train": len(
                                  set(test_wordings) - {q["wording"] for q in train})},
    })
    print(f"wrote {out}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("stage", choices=("embed", "run"))
    ap.add_argument("--metaqa", required=True)
    ap.add_argument("--split", choices=("dev", "test"), default="dev")
    ap.add_argument("--sizes", type=int, nargs="*", help="a subset of the sizes, for a quick look")
    ap.add_argument("--limit", type=int, default=0, help="score on a sample of this many questions")
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    {"embed": embed, "run": run}[args.stage](args)


if __name__ == "__main__":
    main()
