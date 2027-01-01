#!/usr/bin/env python3
"""
The five-arm reasoning test. Criteria: benchmarks/PREREGISTRATION_reasoning_arms.md

Stage 0 needs no language model and runs anywhere:

    # ProofWriter (AllenAI): unzip so that <dir>/{CWA,OWA}/depth-5/meta-test.jsonl exists
    curl -LO https://aristo-data-public.s3.amazonaws.com/proofwriter/proofwriter-dataset-V2020.12.3.zip
    # PrOntoQA-OOD: generated_ood_data.zip from github.com/asaparov/prontoqa, unzipped
    python scripts/run_reasoning_arms.py stage0 --proofwriter <dir> --prontoqa <dir>

Stage 1 runs arms 1 to 4b against a model (vLLM on the Spark), one JSONL per arm.
Interrupted runs resume where they stopped; finished items are never rerun.

    TAHI_LLM_PROVIDER=vllm TAHI_LLM_MODEL=Qwen/Qwen2.5-1.5B-Instruct \\
    python scripts/run_reasoning_arms.py stage1 --proofwriter <dir> --arms direct,cot,retrieve,derived_text,llm_parse
    python scripts/run_reasoning_arms.py summarize --model Qwen/Qwen2.5-1.5B-Instruct
"""
from __future__ import annotations

import argparse
import json
import random
import re
import sys
import time
from collections import Counter, defaultdict
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from tahi.coprocessor import (  # noqa: E402
    Atom,
    Coprocessor,
    ParseError,
    Parser,
    Proof,
    Rule,
    Theory,
    close,
    from_representation,
    solve,
    verify,
)
from tahi.coprocessor.parse import (  # noqa: E402
    FORMAL_SYNTAX,
    formal_atom,
    parse_formal,
    same,
    split_sentences,
    translation_match,
)
from tahi.coprocessor.synthetic import Generator  # noqa: E402
from tahi.eval.manifest import RunManifest, sha256_of, sha256_of_obj, write_artifact  # noqa: E402

RESULTS = Path(__file__).resolve().parent.parent / "benchmarks" / "results"
TEMPLATED = ("depth-0", "depth-1", "depth-2", "depth-3", "depth-3ext", "depth-5",
             "birds-electricity")
NATLANG = ("NatLang", "depth-3ext-NatLang")
LABEL = {True: "True", False: "False", "Unknown": "Unknown"}
NEEDS_TAHI_PARSE = ("retrieve", "derived_text")
ARMS = ("direct", "cot", "retrieve", "derived_text", "llm_parse", "gcca")


# -- data ----------------------------------------------------------------------------

@dataclass
class Question:
    id: str
    world: str
    sentences: list[str]
    query: str
    label: str
    depth: int
    gold_facts: list = field(default_factory=list)
    gold_rules: list = field(default_factory=list)
    gold_query: Atom | None = None
    twin: str = ""
    source: str = ""
    canonical: list[str] = field(default_factory=list)
    """ProofWriter's templated sentence for each gold fact and rule. In the NatLang
    sets these differ from the theory text, which is a human paraphrase."""


def proofwriter(root: Path, world: str, split_dir: str) -> Iterator[tuple[dict, Path]]:
    path = root / world / split_dir / "meta-test.jsonl"
    if not path.exists():
        return
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            yield json.loads(line), path


def pw_questions(root: Path, world: str, split_dir: str) -> Iterator[Question]:
    w = "open" if world == "OWA" else "closed"
    for x, _path in proofwriter(root, world, split_dir):
        triples = list(x["triples"].items())
        rules = list(x["rules"].items())
        facts = [from_representation(v["representation"]) for _k, v in triples]
        gold_rules = []
        for k, v in rules:
            r = from_representation(v["representation"])
            gold_rules.append(Rule(r.head, r.body, name=k))
        canonical = [v["text"] for _k, v in triples] + [v["text"] for _k, v in rules]
        sentences = split_sentences(x["theory"])
        for qk, q in x["questions"].items():
            yield Question(
                id=f"{world}/{split_dir}/{x['id']}/{qk}", world=w, sentences=sentences,
                canonical=canonical,
                query=q["question"], label=LABEL[q["answer"]], depth=int(q["QDep"]),
                gold_facts=facts, gold_rules=gold_rules,
                gold_query=from_representation(q["representation"]),
                source=f"proofwriter/{world}/{split_dir}",
            )


def twin_questions(n_per_depth: int, seed: int, depths=(1, 2, 3, 4, 5)) -> list[Question]:
    out = []
    for base, twin in Generator(seed).pairs(n_per_depth, depths):
        for it in (base, twin):
            out.append(Question(it.id, "open", it.sentences, it.query, it.label, it.depth,
                                twin=it.twin, source="twins"))
    return out


def sample(questions: list[Question], per_depth: int, seed: int) -> list[Question]:
    by: dict[int, list[Question]] = defaultdict(list)
    for q in questions:
        by[q.depth].append(q)
    rng = random.Random(seed)
    out = []
    for d in sorted(by):
        pool = sorted(by[d], key=lambda q: q.id)
        out += rng.sample(pool, min(per_depth, len(pool)))
    return out


# -- tahi's side of each question ----------------------------------------------------

@dataclass
class TahiRun:
    parsed_ok: bool
    answer: str
    verified: bool
    text: str
    retrieved: list[str]
    theory: Theory | None


def run_tahi(q: Question) -> TahiRun:
    """Parse the text, solve, verify, and write the result as arm 4 would see it."""
    parser = Parser()
    pt = parser.theory(q.sentences, world=q.world, extra=[q.query])
    try:
        goal = parser.query(q.query)
    except ParseError:
        return TahiRun(False, "", False, "", [], None)
    if not pt.complete:
        return TahiRun(False, "", False, "", [], pt.theory)
    cop = Coprocessor()
    state = cop.open(q.id, world=q.world)
    sentences = {v: k for k, v in pt.by_sentence.items()}
    by_rule_name = {r: pt.theory.names.get(r.name, "") for r in pt.theory.rules}
    sentences.update({r: s for r, s in by_rule_name.items() if s})
    state.nouns, state.definite = parser.nouns, parser.definite
    picked = cop.retrieve(state, pt.theory, goal, sentences)
    retrieved = [sentences[p] for p in picked if p in sentences]
    answer = cop.search(state, goal)
    ok = cop.commit(state, answer)
    text = cop.encode(state, answer, "text")
    return TahiRun(True, answer.value, ok, text, retrieved, pt.theory)


# -- stage 0 -------------------------------------------------------------------------

def _mutants(proof: Proof, theory: Theory, rng: random.Random) -> list[tuple[str, Proof]]:
    steps = list(proof.steps())
    if not steps:
        return []
    out = []
    leaf = next(proof.leaves())

    def swap(node: Proof, old: Proof, new: Proof) -> Proof:
        if node is old:
            return new
        if node.kind != "rule":
            return node
        return replace(node, children=tuple(swap(c, old, new) for c in node.children))

    if leaf.kind == "premise":
        out.append(("premise_not_given", swap(proof, leaf, Proof(leaf.conclusion.negate(),
                                                                 "premise"))))
    others = [f for f in theory.facts if f != leaf.conclusion]
    if leaf.kind == "premise" and others:
        out.append(("premise_swapped", swap(proof, leaf, Proof(rng.choice(sorted(others)),
                                                               "premise"))))
    step = rng.choice(steps)
    alternatives = [r for r in theory.rules if not same(r, step.rule)]
    if alternatives:
        out.append(("rule_swapped", swap(proof, step, replace(step, rule=rng.choice(alternatives)))))
    out.append(("conclusion_changed", replace(proof, conclusion=proof.conclusion.negate())))
    return out


def stage0(args) -> dict:
    rng = random.Random(args.seed)
    report: dict = {"executor_on_gold": {}, "parser": {}, "end_to_end_text": {},
                    "mutations": Counter(), "rejected": Counter(), "prontoqa": {},
                    "twins": {}, "context_words": {}}
    proofs_checked = proofs_failed = 0
    hashes = {}
    root = Path(args.proofwriter) if args.proofwriter else None
    for world in ("CWA", "OWA"):
        for split_dir in (*TEMPLATED, *NATLANG):
            if root is None:
                continue
            path = root / world / split_dir / "meta-test.jsonl"
            if not path.exists():
                continue
            hashes[str(path.relative_to(root))] = sha256_of(path)
            key = f"{world}/{split_dir}"
            gold_ok, gold_n = Counter(), Counter()
            text_ok, text_n = Counter(), Counter()
            sent_ok = sent_n = theories_complete = theories = 0
            text_sents = text_sents_parsed = 0
            cache: dict = {}
            for q in pw_questions(root, world, split_dir):
                tid = q.id.rsplit("/", 1)[0]
                if tid not in cache:
                    cache.clear()
                    gold = Theory.of(q.gold_facts, q.gold_rules, world=q.world)
                    golds = [*q.gold_facts, *q.gold_rules]
                    canon = Parser().theory(q.canonical, world=q.world)
                    for s, g in zip(q.canonical, golds, strict=True):
                        sent_n += 1
                        got = canon.by_sentence.get(s)
                        sent_ok += got is not None and same(got, g)
                    parser = Parser()
                    pt = parser.theory(q.sentences, world=q.world)
                    theories += 1
                    theories_complete += pt.complete
                    text_sents += len(pt.sentences)
                    text_sents_parsed += len(pt.sentences) - len(pt.failures)
                    cache[tid] = (gold, close(gold), parser, pt, close(pt.theory))
                gold, gold_closure, parser, pt, text_closure = cache[tid]
                if split_dir not in NATLANG:
                    a = gold_closure.answer(q.gold_query)
                    gold_n[q.depth] += 1
                    gold_ok[q.depth] += a.value == q.label
                    if a.proof is not None and (proofs_checked < args.max_verify):
                        proofs_checked += 1
                        if not verify(a.proof, gold).ok:
                            proofs_failed += 1
                        if a.proof.kind == "rule" and rng.random() < args.mutation_rate:
                            for kind, bad in _mutants(a.proof, gold, rng):
                                report["mutations"][kind] += 1
                                report["rejected"][kind] += not verify(bad, gold).ok
                sent_n += 1
                try:
                    goal = parser.query(q.query)
                    sent_ok += same(goal, q.gold_query)
                except ParseError:
                    goal = None
                text_n[q.depth] += 1
                if goal is not None and pt.complete:
                    text_ok[q.depth] += text_closure.answer(goal).value == q.label
            if gold_n:
                report["executor_on_gold"][key] = {
                    d: {"n": gold_n[d], "correct": gold_ok[d]} for d in sorted(gold_n)}
            report["parser"][key] = {
                "sentences": sent_n, "exact": sent_ok,
                "theory_text_sentences": text_sents, "theory_text_parsed": text_sents_parsed,
                "theories": theories, "theories_fully_parsed": theories_complete}
            report["end_to_end_text"][key] = {
                d: {"n": text_n[d], "correct": text_ok[d]} for d in sorted(text_n)}
            print(f"{key}: gold {sum(gold_ok.values())}/{sum(gold_n.values())}, "
                  f"parse {sent_ok}/{sent_n}, text {sum(text_ok.values())}/{sum(text_n.values())}",
                  flush=True)
    report["proofs_verified"] = {"checked": proofs_checked, "failed": proofs_failed}

    if args.prontoqa:
        for path in sorted(Path(args.prontoqa).glob("*ProofsOnly*.json")):
            hashes[path.name] = sha256_of(path)
            data = json.loads(path.read_text(encoding="utf-8"))
            n = parsed = proved = valid = within = 0
            for ex in data.values():
                x = ex["test_example"]
                n += 1
                parser = Parser()
                pt = parser.theory(x["question"], world="open", extra=[x["query"]])
                try:
                    goal = parser.query(x["query"])
                except ParseError:
                    continue
                if not pt.complete:
                    continue
                parsed += 1
                a = solve(pt.theory, goal)
                if a.value != "True":
                    continue
                proved += 1
                valid += verify(a.proof, pt.theory).ok
                gold_steps = set()
                for s in x["chain_of_thought"]:
                    try:
                        item = parser.sentence(s)
                    except ParseError:
                        continue
                    if isinstance(item, Atom):
                        gold_steps.add(item)
                within += {s.conclusion for s in a.proof.steps()} <= gold_steps
            report["prontoqa"][path.name] = {"n": n, "parsed": parsed, "proved": proved,
                                             "verified": valid, "steps_in_gold_chain": within}
            print(f"prontoqa {path.name}: proved {proved}/{n}", flush=True)

    twins = twin_questions(args.twins_per_depth, args.seed)
    by_id = {q.id: q for q in twins}
    right = {q.id: run_tahi(q).answer == q.label for q in twins}
    per = defaultdict(lambda: {"pairs": 0, "both_right": 0})
    for q in twins:
        if q.id.endswith("-a"):
            per[q.depth]["pairs"] += 1
            per[q.depth]["both_right"] += right[q.id] and right[by_id[q.twin].id]
    report["twins"] = dict(sorted(per.items()))
    print(f"twins: {sum(v['both_right'] for v in per.values())}/"
          f"{sum(v['pairs'] for v in per.values())} pairs right", flush=True)

    if root is not None:
        pool = sample(list(pw_questions(root, "OWA", "depth-5")), 50, args.seed)
        words = defaultdict(list)
        for q in pool:
            t = run_tahi(q)
            words["all_premises"].append(sum(len(s.split()) for s in q.sentences))
            words["retrieved_premises"].append(sum(len(s.split()) for s in t.retrieved))
            words["derived_text"].append(len(t.text.split()))
        report["context_words"] = {k: round(sum(v) / len(v), 1) for k, v in words.items()}
        report["context_words"]["n"] = len(pool)
    report["mutations"] = dict(report["mutations"])
    report["rejected"] = dict(report["rejected"])
    report["data_sha256"] = hashes
    return report


def checks(report: dict) -> dict:
    """The stage-0 pass marks, applied mechanically."""
    def share(cells):
        n = sum(c["n"] for c in cells)
        return (sum(c["correct"] for c in cells) / n) if n else None

    out = {}
    worst = min((share([c]) for v in report["executor_on_gold"].values() for c in v.values()),
                default=None)
    out["executor_on_gold_min_depth_cell"] = {"value": worst, "pass": worst is not None
                                              and worst >= 0.995}
    pv = report["proofs_verified"]
    out["proofs_verify"] = {"value": pv, "pass": pv["checked"] > 0 and pv["failed"] == 0}
    mut, rej = report["mutations"], report["rejected"]
    out["mutations_rejected"] = {"value": {k: f"{rej.get(k, 0)}/{v}" for k, v in mut.items()},
                                 "pass": bool(mut) and all(rej.get(k, 0) == v
                                                           for k, v in mut.items())}
    templ = {k: v["exact"] / v["sentences"] for k, v in report["parser"].items()
             if k.split("/")[1] in TEMPLATED and v["sentences"]}
    out["parser_templated_each_set"] = {"value": templ, "pass": bool(templ) and
                                        min(templ.values()) >= 0.99}
    nat = {k: {"theory_sentences_parsed": v["theory_text_parsed"] / max(1, v["theory_text_sentences"]),
               "theories_fully_parsed": v["theories_fully_parsed"] / max(1, v["theories"])}
           for k, v in report["parser"].items() if k.split("/")[1] in NATLANG}
    out["parser_natlang"] = {"value": nat, "pass": "reported only"}
    pq = report["prontoqa"].values()
    pq_share = sum(v["proved"] for v in pq) / max(1, sum(v["n"] for v in pq)) if pq else None
    out["prontoqa_proved"] = {"value": pq_share, "pass": pq_share is not None and pq_share >= 0.99}
    tw = report["twins"].values()
    tw_share = sum(v["both_right"] for v in tw) / max(1, sum(v["pairs"] for v in tw))
    out["twins_both_right"] = {"value": tw_share, "pass": tw_share >= 0.999}
    return out


# -- stage 1 -------------------------------------------------------------------------

def _premises(lines: list[str]) -> str:
    return "\n".join(f"- {s}" for s in lines)


def _choices(world: str) -> str:
    return "True or False" if world == "closed" else "True, False or Unknown"


def _ask(q: Question) -> str:
    rule = ("Anything that cannot be shown true is false." if q.world == "closed" else
            "Answer Unknown if the premises settle neither the statement nor its negation.")
    return f"Statement: {q.query}\nIs the statement {_choices(q.world)}? {rule}"


def prompt_for(arm: str, q: Question, tahi: TahiRun) -> str:
    tail = "\nEnd with a line 'Answer: <word>'."
    if arm == "direct":
        return (f"Premises:\n{_premises(q.sentences)}\n\n{_ask(q)}\n"
                f"Reply with only the line 'Answer: <word>'.")
    if arm == "cot":
        return (f"Premises:\n{_premises(q.sentences)}\n\n{_ask(q)}\n"
                f"Reason step by step, one short sentence per step.{tail}")
    if arm == "retrieve":
        return (f"Premises:\n{_premises(tahi.retrieved)}\n\n{_ask(q)}\n"
                f"Reply with only the line 'Answer: <word>'.")
    if arm == "derived_text":
        return (f"Premises:\n{_premises(q.sentences)}\n\n"
                f"A reasoning tool checked these premises and returned:\n{tahi.text}\n\n"
                f"{_ask(q)}\nReply with only the line 'Answer: <word>'.")
    if arm == "llm_parse":
        return (f"Translate the premises and the statement into logic.\n{FORMAL_SYNTAX}\n"
                f"After the premises, write the statement on a line starting 'QUERY: '.\n\n"
                f"Premises:\n{_premises(q.sentences)}\nStatement: {q.query}")
    raise ValueError(arm)


_ANSWER = re.compile(r"answer\s*[:\-]?\s*\**\s*(true|false|unknown)", re.I)


def read_answer(text: str) -> str:
    found = _ANSWER.findall(text)
    if found:
        return found[-1].capitalize()
    words = re.findall(r"\b(true|false|unknown)\b", text, re.I)
    return words[-1].capitalize() if words else ""


def score_llm_parse(text: str, q: Question) -> tuple[str, dict]:
    body, query_line = [], None
    for line in text.splitlines():
        if line.strip().upper().startswith("QUERY:"):
            query_line = line.split(":", 1)[1].strip()
        else:
            body.append(line)
    pt = parse_formal("\n".join(body), world=q.world)
    info = {"lines": len(pt.sentences), "failures": len(pt.failures)}
    if q.gold_facts or q.gold_rules:
        # Secondary measure (Amendment 2): the written logic against the gold logic.
        info["translation"] = translation_match(pt.by_sentence.values(),
                                                [*q.gold_facts, *q.gold_rules])
    if query_line is None:
        return "", {**info, "error": "no QUERY line"}
    try:
        goal = formal_atom(query_line)
        if q.gold_query is not None:
            info["query_matched"] = goal == q.gold_query
        return solve(pt.theory, goal).value, info
    except (ParseError, ValueError) as exc:
        return "", {**info, "error": str(exc)}


def cot_steps_valid(text: str, q: Question, tahi: TahiRun) -> bool | None:
    """Every sentence of the chain of thought that parses as a fact is a premise or
    follows by one rule from the premises and earlier sentences. None if no sentence
    in it parses (the chain cannot be checked, which is reported separately)."""
    if tahi.theory is None:
        return None
    parser = Parser()
    parser.theory(q.sentences, world=q.world, extra=[q.query])
    known = set(tahi.theory.facts)
    checked = 0
    for s in split_sentences(text):
        try:
            item = parser.sentence(re.sub(r"^\s*(step\s*\d+[:.]|\d+[.)])\s*", "", s, flags=re.I))
        except (ParseError, ValueError, IndexError):
            continue
        if not isinstance(item, Atom) or not item.ground:
            continue
        checked += 1
        if item not in known:
            one = Theory.of(known, tahi.theory.rules, world=q.world)
            if item not in close(one, max_rounds=1).facts:
                return False
        known.add(item)
    return True if checked else None


def stage1(args) -> None:
    from tahi.llm_client import LLMClient

    client = LLMClient(strict=True, temperature=0.0, max_tokens=512)
    root = Path(args.proofwriter)
    items = []
    for world in ("OWA", "CWA"):
        items += sample(list(pw_questions(root, world, "depth-5")), args.per_depth, args.seed)
    items += twin_questions(args.twins_per_depth, args.seed)
    if not args.no_natlang:
        # Human-written paraphrases. tahi's template parser cannot read them, so arms
        # that need tahi's parse (retrieve, derived_text) skip these items; arm 4b
        # (the model writes the logic) is the one the amendment's gate is about.
        items += sample(list(pw_questions(root, "OWA", "NatLang")), args.per_depth, args.seed)
    out_dir = RESULTS / "reasoning_arms" / re.sub(r"[^\w.-]", "_", client.model)
    out_dir.mkdir(parents=True, exist_ok=True)
    for arm in args.arms.split(","):
        if arm == "gcca":
            raise SystemExit("arm 5 (gcca) needs the trained adapter; see stage 2 in the "
                             "pre-registration. Not run.")
        path = out_dir / f"{arm}.jsonl"
        done = set()
        if path.exists():
            done = {json.loads(ln)["id"] for ln in path.read_text(encoding="utf-8").splitlines()}
        todo = [q for q in items if q.id not in done]
        print(f"{arm}: {len(done)} done, {len(todo)} to run", flush=True)
        skipped = 0
        workers = getattr(args, "workers", 1)

        def one(q: Question, arm: str = arm) -> dict | None:
            tahi = run_tahi(q)
            if arm in NEEDS_TAHI_PARSE and not tahi.parsed_ok:
                return None
            t0 = time.perf_counter()
            resp = client.complete(prompt_for(arm, q, tahi))
            seconds = time.perf_counter() - t0
            if arm == "llm_parse":
                pred, extra = score_llm_parse(resp.text, q)
            else:
                pred, extra = read_answer(resp.text), {}
            if arm == "cot":
                extra["steps_valid"] = cot_steps_valid(resp.text, q, tahi)
            usage = getattr(resp, "usage", None) or {}
            return {
                "id": q.id, "source": q.source, "world": q.world, "depth": q.depth,
                "label": q.label, "pred": pred, "correct": pred == q.label,
                "twin": q.twin, "tahi_answer": tahi.answer, "tahi_parsed": tahi.parsed_ok,
                "prompt_tokens": usage.get("prompt_tokens", 0),
                "completion_tokens": usage.get("completion_tokens", 0),
                "seconds": round(seconds, 3), "workers": workers,
                "output": resp.text, **extra,
            }

        # map() yields in input order, so the file is written in the same order at any
        # worker count. "seconds" is per request and rises with concurrent requests.
        with path.open("a", encoding="utf-8") as fh, ThreadPoolExecutor(workers) as pool:
            for row in pool.map(one, todo):
                if row is None:
                    skipped += 1
                    continue
                fh.write(json.dumps(row) + "\n")
                fh.flush()
        if skipped:
            print(f"{arm}: skipped {skipped} items tahi's parser cannot read", flush=True)
    if client.fallback_calls:
        raise SystemExit(f"{client.fallback_calls} fallback calls: results are not valid")


def translation_summary(rows) -> dict:
    """Arm 4b's secondary measure, per source: how often the written logic matches the
    gold logic, and accuracy split by whether it did. Not part of any pass mark."""
    by = defaultdict(list)
    missing = 0
    for r in rows:
        if "translation" in r:
            by[r["source"]].append(r)
        elif r["source"].startswith("proofwriter/"):
            missing += 1  # written before Amendment 2; its raw output is still in the row
    out = {"proofwriter_rows_without_translation": missing} if missing else {}
    for source, rs in sorted(by.items()):
        exact = [r for r in rs if r["translation"]["exact"]]
        inexact = [r for r in rs if not r["translation"]["exact"]]
        recalls = [r["translation"]["recall"] for r in rs if r["translation"]["recall"] is not None]
        precs = [r["translation"]["precision"] for r in rs
                 if r["translation"]["precision"] is not None]
        out[source] = {
            "n": len(rs),
            "theory_exact": len(exact),
            "mean_statement_recall": sum(recalls) / len(recalls) if recalls else None,
            "mean_statement_precision": sum(precs) / len(precs) if precs else None,
            "query_matched": sum(bool(r.get("query_matched")) for r in rs),
            "correct_when_exact": f"{sum(r['correct'] for r in exact)}/{len(exact)}",
            "correct_when_not_exact": f"{sum(r['correct'] for r in inexact)}/{len(inexact)}",
        }
    return out


def summarize(args) -> None:
    from tahi.eval.stats import bootstrap_paired_delta, mcnemar_p_value

    model_dir = RESULTS / "reasoning_arms" / re.sub(r"[^\w.-]", "_", args.model)
    rows = {}
    for path in sorted(model_dir.glob("*.jsonl")):
        rows[path.stem] = {r["id"]: r for r in map(json.loads, path.read_text().splitlines())}
    table = {}
    for arm, by in rows.items():
        cells = defaultdict(lambda: [0, 0])
        for r in by.values():
            c = cells[f"{r['source']}|{r['depth']}"]
            c[0] += r["correct"]
            c[1] += 1
        twins = [r for r in by.values() if r["source"] == "twins" and r["id"].endswith("-a")]
        both = [r["correct"] and by.get(r["twin"], {}).get("correct", False) for r in twins]
        table[arm] = {
            "accuracy": {k: {"correct": v[0], "n": v[1]} for k, v in sorted(cells.items())},
            "twin_pairs_both_right": f"{sum(both)}/{len(both)}",
            "mean_completion_tokens": sum(r["completion_tokens"] for r in by.values())
            / max(1, len(by)),
            "mean_seconds": sum(r["seconds"] for r in by.values()) / max(1, len(by)),
        }
    if "llm_parse" in rows:
        table["llm_parse"]["translation"] = translation_summary(rows["llm_parse"].values())
    tests = {}

    def paired(a_arm: str, b_arm: str, source: str, min_depth: int) -> dict | None:
        if a_arm not in rows or b_arm not in rows:
            return None
        ids = sorted(i for i, r in rows[a_arm].items() if r["source"] == source
                     and r["depth"] >= min_depth and i in rows[b_arm])
        if not ids:
            return None
        a = [float(rows[a_arm][i]["correct"]) for i in ids]
        b = [float(rows[b_arm][i]["correct"]) for i in ids]
        cmp = bootstrap_paired_delta(a, b, arm_a=a_arm, arm_b=b_arm)
        return {"n": len(ids), "bootstrap": cmp.__dict__, "mcnemar_p": mcnemar_p_value(a, b)}

    for name, args_ in {
        "arm4b_vs_arm2_natlang_owa_all_depths": ("cot", "llm_parse", "proofwriter/OWA/NatLang", 0),
        "arm4b_vs_arm2_natlang_owa_depth3plus": ("cot", "llm_parse", "proofwriter/OWA/NatLang", 3),
        "arm4b_vs_arm2_owa_depth3plus": ("cot", "llm_parse", "proofwriter/OWA/depth-5", 3),
    }.items():
        result = paired(*args_)
        if result:
            tests[name] = result
    if "cot" in rows and "derived_text" in rows:
        ids = sorted(i for i, r in rows["cot"].items() if r["source"] == "proofwriter/OWA/depth-5"
                     and r["depth"] >= 3 and i in rows["derived_text"])
        a = [float(rows["cot"][i]["correct"]) for i in ids]
        b = [float(rows["derived_text"][i]["correct"]) for i in ids]
        if ids:
            cmp = bootstrap_paired_delta(a, b, arm_a="cot", arm_b="derived_text")
            tests["arm4_vs_arm2_owa_depth3plus"] = {"n": len(ids), "bootstrap": cmp.__dict__,
                                                    "mcnemar_p": mcnemar_p_value(a, b)}
    manifest = RunManifest(benchmark="reasoning_arms", dataset="proofwriter+twins",
                           n_items=sum(len(v) for v in rows.values()), seed=args.seed,
                           model=args.model, strict_mode=True,
                           dataset_sha256=sha256_of_obj(sorted(rows.get("direct", {}))))
    out = RESULTS / f"reasoning_arms_{model_dir.name}.json"
    if out.exists() and not args.force:
        raise SystemExit(f"{out} exists; pass --force to replace a summary")
    write_artifact(out, manifest, {"arms": table, "tests": tests})
    print(json.dumps({"arms": table, "tests": tests}, indent=1, default=str)[:4000])


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("stage", choices=("stage0", "stage1", "summarize"))
    ap.add_argument("--proofwriter", help="proofwriter-dataset-V2020.12.3 directory")
    ap.add_argument("--prontoqa", help="unzipped generated_ood_data directory")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--per-depth", type=int, default=200)
    ap.add_argument("--twins-per-depth", type=int, default=200)
    ap.add_argument("--arms", default="direct,cot,retrieve,derived_text,llm_parse")
    ap.add_argument("--model", default="")
    ap.add_argument("--max-verify", type=int, default=200_000)
    ap.add_argument("--mutation-rate", type=float, default=0.05)
    ap.add_argument("--out", default=str(RESULTS / "reasoning_stage0.json"))
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--workers", type=int, default=1,
                    help="stage 1: concurrent requests to the model server")
    ap.add_argument("--no-natlang", action="store_true",
                    help="leave out ProofWriter's human-written NatLang set")
    args = ap.parse_args()
    if args.stage == "stage0":
        out = Path(args.out)
        if out.exists() and not args.force:
            raise SystemExit(f"{out} exists; pass --force to replace it")
        t0 = time.time()
        report = stage0(args)
        report["checks"] = checks(report)
        manifest = RunManifest(benchmark="reasoning_stage0", dataset="proofwriter+prontoqa_ood+twins",
                               dataset_sha256=sha256_of_obj(report["data_sha256"]),
                               n_items=sum(v["sentences"] for v in report["parser"].values()),
                               seed=args.seed, strict_mode=True, wall_clock_s=time.time() - t0,
                               notes="No language model and no encoder are used in stage 0.")
        write_artifact(out, manifest, report)
        print(json.dumps(report["checks"], indent=1, default=str))
    elif args.stage == "stage1":
        stage1(args)
    else:
        summarize(args)


if __name__ == "__main__":
    main()
