import importlib.util
import json
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from tahi.coprocessor import (
    Atom,
    Coprocessor,
    NotStratified,
    ParseError,
    Parser,
    Proof,
    Rule,
    Theory,
    close,
    encode_slots,
    from_representation,
    relevant_rules,
    solve,
    verify,
)
from tahi.coprocessor.parse import parse_formal, same
from tahi.coprocessor.synthetic import Generator

X = "?x"


def a(pred, *args, neg=False):
    return Atom(pred, tuple(args), neg)


def r(head, *body, name=""):
    return Rule(head, tuple(body), name)


# -- executor -------------------------------------------------------------------------

def test_open_world_true_false_unknown():
    t = Theory.of(
        [a("wumpus", "max")],
        [r(a("tumpus", X), a("wumpus", X)), r(a("red", X, neg=True), a("tumpus", X))],
        world="open",
    )
    assert solve(t, a("tumpus", "max")).value == "True"
    assert solve(t, a("red", "max")).value == "False"
    assert solve(t, a("shy", "max")).value == "Unknown"


def test_closed_world_negation_as_failure():
    t = Theory.of([a("big", "bob")], [r(a("red", X), a("big", X), a("kind", X, neg=True))],
                  world="closed")
    ans = solve(t, a("red", "bob"))
    assert ans.value == "True"
    assert [leaf.kind for leaf in ans.proof.leaves()] == ["premise", "absent"]
    assert solve(t, a("kind", "bob")).value == "False"
    assert verify(ans.proof, t).ok


def test_variable_only_under_not_ranges_over_constants():
    t = Theory.of([a("big", "bob"), a("cold", "ann")], [r(a("red", X), a("big", X, neg=True))],
                  world="closed")
    c = close(t)
    assert a("red", "ann") in c.facts and a("red", "bob") not in c.facts


def test_locally_stratified_theory_is_grounded_instead_of_refused():
    # eats(x, cat) <- not eats(x, dog) cycles through 'eats' but no ground atom
    # depends on its own negation.
    t = Theory.of([a("animal", "bob")],
                  [r(a("eats", X, "cat"), a("animal", X), a("eats", X, "dog", neg=True))],
                  world="closed")
    assert solve(t, a("eats", "bob", "cat")).value == "True"


def test_real_negation_cycle_is_refused():
    t = Theory.of([a("thing", "bob")],
                  [r(a("p", X), a("thing", X), a("p", X, neg=True))], world="closed")
    with pytest.raises(NotStratified):
        close(t)


def test_proof_has_least_height():
    # Two ways to reach d: a -> b -> c -> d (3 steps) and a -> d (1 step).
    t = Theory.of([a("a", "k")], [
        r(a("b", X), a("a", X)), r(a("c", X), a("b", X)), r(a("d", X), a("c", X)),
        r(a("d", X), a("a", X)),
    ])
    assert solve(t, a("d", "k")).proof.depth == 1


def test_relevant_rules_skip_unrelated_predicates():
    t = Theory.of([], [r(a("b", X), a("a", X)), r(a("z", X), a("y", X))])
    assert [x.head.pred for x in relevant_rules(t, a("b", "k"))] == ["b"]


def test_closed_world_refuses_negative_facts():
    with pytest.raises(ValueError):
        Theory.of([a("red", "bob", neg=True)], [], world="closed")


# -- verifier -------------------------------------------------------------------------

def _chain():
    t = Theory.of([a("wumpus", "max"), a("dog", "rex")],
                  [r(a("tumpus", X), a("wumpus", X), name="r1"),
                   r(a("red", X), a("tumpus", X), name="r2"),
                   r(a("blue", X), a("dog", X), name="r3")])
    return t, solve(t, a("red", "max")).proof


def test_verify_accepts_executor_proof():
    t, p = _chain()
    v = verify(p, t)
    assert v.ok and v.steps == 2


def test_verify_rejects_tampered_proofs():
    t, p = _chain()
    leaf = next(p.leaves())
    inner = p.children[0]
    bad_premise = replace(p, children=(replace(inner, children=(Proof(a("wumpus", "rex"),
                                                                       "premise"),)),))
    assert not verify(bad_premise, t).ok
    assert not verify(replace(p, rule=t.rules[2]), t).ok
    assert not verify(replace(p, conclusion=a("red", "max", neg=True)), t).ok
    assert not verify(Proof(leaf.conclusion.negate(), "premise"), t).ok
    assert not verify(Proof(a("red", "max", neg=True), "absent"), t).ok  # open world


def test_verify_rejects_false_absence_claim():
    t = Theory.of([a("big", "bob")], [r(a("red", X), a("big", X))], world="closed")
    assert not verify(Proof(a("red", "bob", neg=True), "absent"), t).ok
    assert verify(Proof(a("red", "ann", neg=True), "absent"), t).ok


# -- parsers --------------------------------------------------------------------------

@pytest.mark.parametrize("text,expected", [
    ("The cow is not big.", a("big", "cow", neg=True)),
    ("Bob is big.", a("big", "bob")),
    ("The lion does not visit the squirrel.", a("visits", "lion", "squirrel", neg=True)),
    ("The bald eagle eats the dog.", a("eats", "bald eagle", "dog")),
    ("The lion needs the lion.", a("needs", "lion", "lion")),
    ("Wren is a shumpus.", a("shumpus", "wren")),
    ("Wren is not large.", a("large", "wren", neg=True)),
])
def test_parse_facts(text, expected):
    assert Parser().sentence(text) == expected


@pytest.mark.parametrize("text,expected", [
    ("If someone is big and red then they are kind.",
     r(a("kind", X), a("big", X), a("red", X))),
    ("If something likes the cat and it is not round then the cat chases it.",
     r(a("chases", "cat", X), a("likes", X, "cat"), a("round", X, neg=True))),
    ("If someone does not like the cat then they visit the dog.",
     r(a("visits", X, "dog"), a("likes", X, "cat", neg=True))),
    ("All red, round things are kind.", r(a("kind", X), a("red", X), a("round", X))),
    ("Big people are not young.", r(a("young", X, neg=True), a("big", X))),
    ("Every wumpus is a tumpus.", r(a("tumpus", X), a("wumpus", X))),
    ("Each sterpus is not sour.", r(a("sour", X, neg=True), a("sterpus", X))),
])
def test_parse_rules(text, expected):
    assert same(Parser().sentence(text), expected)


def test_plural_noun_and_adjective_are_told_apart():
    p = Parser()
    pt = p.theory("Impuses are nervous. Shumpuses are impuses. Wren is a shumpus.")
    assert pt.complete
    assert solve(pt.theory, p.query("Prove: Wren is nervous.")).value == "True"


def test_unparseable_sentence_is_reported_not_guessed():
    pt = Parser().theory("Bob is big. Charlie is green, but often kind, even when he is blue.")
    assert len(pt.failures) == 1 and len(pt.theory.facts) == 1
    with pytest.raises(ParseError):
        Parser().sentence("Fred rather resembles the rainbow, as he is green.")


def test_proofwriter_representation():
    rep = '((("something" "sees" "squirrel" "+") ("squirrel" "eats" "cow" "~")) -> ("cow" "is" "round" "+"))'
    assert same(from_representation(rep),
                r(a("round", "cow"), a("sees", X, "squirrel"), a("eats", "squirrel", "cow", neg=True)))
    assert from_representation('("bald eagle" "is" "big" "-")') == a("big", "bald eagle", neg=True)


def test_formal_syntax_round_trip():
    pt = parse_formal("red(bob)\nnot likes(bald eagle, cat)\nbig(?x) and red(?x) -> kind(?x)\nnoise")
    assert a("likes", "bald eagle", "cat", neg=True) in pt.theory.facts
    assert len(pt.theory.rules) == 1 and len(pt.failures) == 1


# -- generator ------------------------------------------------------------------------

def test_twins_differ_in_one_premise_and_flip():
    g = Generator(3)
    for base, twin in g.pairs(20, depths=(1, 3, 5)):
        assert len(set(base.sentences) ^ set(twin.sentences)) == 2
        assert {base.label, twin.label} == {"True", "False"}
        for item in (base, twin):
            p = Parser()
            pt = p.theory(item.sentences, extra=[item.query])
            assert pt.complete, pt.failures
            assert solve(pt.theory, p.query(item.query)).value == item.label


# -- coprocessor ----------------------------------------------------------------------

def test_coprocessor_operations_and_state():
    p = Parser()
    pt = p.theory("Max is a wumpus. Every wumpus is a tumpus. Tumpuses are not red. "
                  "Every dog is red.", extra=["Max is red."])
    cop = Coprocessor()
    s = cop.open("req-1")
    picked = cop.retrieve(s, pt.theory, p.query("Max is red."))
    assert all(not isinstance(x, Rule) or x.head.pred in ("red", "tumpus") for x in picked)
    ans = cop.search(s, p.query("Max is red."))
    assert ans.value == "False" and cop.verify(s, ans.proof).ok
    assert cop.commit(s, ans) and a("red", "max") in s.committed
    assert cop.open("req-1") is s  # persists for the request

    forged = replace(ans, proof=Proof(a("red", "max", neg=True), "premise"))
    assert not cop.commit(s, forged)

    cop.edit(s, remove=[a("wumpus", "max")], add=[a("dog", "max")])
    assert not s.committed and not s.derived
    assert cop.search(s, p.query("Max is red.")).value == "True"
    assert [op.name for op in s.trace][:3] == ["retrieve", "search", "verify"]


def test_encode_text_and_slots():
    p = Parser()
    pt = p.theory("Max is a wumpus. Every wumpus is a tumpus.", extra=["Max is a tumpus."])
    cop = Coprocessor()
    s = cop.open("r")
    s.nouns = p.nouns
    cop.load(s, pt.theory, {v: k for k, v in pt.by_sentence.items()})
    ans = cop.search(s, p.query("Max is a tumpus."))
    text = cop.encode(s, ans)
    assert text.startswith("Answer: True.")
    assert "Max is a tumpus. (by: Every wumpus is a tumpus.)" in text
    slots = encode_slots(ans, dim=16)
    assert len(slots) == 3 and all(len(v) == 16 for v in slots)


# -- experiment script helpers ---------------------------------------------------------

def _script():
    path = Path(__file__).resolve().parent.parent / "scripts" / "run_reasoning_arms.py"
    spec = importlib.util.spec_from_file_location("run_reasoning_arms", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["run_reasoning_arms"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_answer_reading_and_llm_parse_scoring():
    m = _script()
    assert m.read_answer("Step 1 ... so it is true.\nAnswer: False") == "False"
    assert m.read_answer("**Answer:** unknown") == "Unknown"
    q = m.Question("q", "open", ["Max is a wumpus.", "Every wumpus is red."], "Max is red.",
                   "True", 1)
    pred, info = m.score_llm_parse("wumpus(max)\nwumpus(?x) -> red(?x)\nQUERY: red(max)", q)
    assert pred == "True" and info["failures"] == 0
    assert m.score_llm_parse("wumpus(max)", q)[0] == ""


def test_cot_step_check():
    m = _script()
    q = m.Question("q", "open", ["Max is a wumpus.", "Every wumpus is a tumpus.",
                                 "Every tumpus is red."], "Max is red.", "True", 2)
    tahi = m.run_tahi(q)
    assert tahi.answer == "True" and tahi.verified
    assert m.cot_steps_valid("Max is a tumpus. Max is red. Answer: True", q, tahi) is True
    assert m.cot_steps_valid("Max is red. Answer: True", q, tahi) is False  # skipped a step
    assert m.cot_steps_valid("I think so. Answer: True", q, tahi) is None


def test_irregular_and_phrasal_verbs_match_proofwriter():
    p = Parser()
    pt = p.theory("The circuit has the switch. If the current runs through the circuit and the "
                  "circuit has the bell then the bell is ringing. If the circuit does not have "
                  "the switch then the circuit is dead.", world="closed")
    assert pt.complete, pt.failures
    reps = [
        '("circuit" "has" "switch" "+")',
        '((("current" "runs through" "circuit" "+") ("circuit" "has" "bell" "+")) -> ("bell" "is" "ringing" "+"))',
        '((("circuit" "has" "switch" "~")) -> ("circuit" "is" "dead" "+"))',
    ]
    for sentence, rep in zip(pt.sentences, reps, strict=True):
        assert same(pt.by_sentence[sentence], from_representation(rep))


def _pw_line(tid, theory, triples, rules, questions):
    return json.dumps({
        "id": tid, "theory": theory,
        "triples": {f"triple{i + 1}": {"text": t, "representation": r}
                    for i, (t, r) in enumerate(triples)},
        "rules": {f"rule{i + 1}": {"text": t, "representation": r}
                  for i, (t, r) in enumerate(rules)},
        "questions": {f"Q{i + 1}": {"question": q, "answer": a, "QDep": d, "representation": r}
                      for i, (q, a, d, r) in enumerate(questions)},
    })


def test_stage1_runs_resumes_and_skips_unparseable_natlang(tmp_path, monkeypatch):
    m = _script()
    fact = ("Bob is big.", '("Bob" "is" "big" "+")')
    rule = ("If someone is big then they are red.",
            '((("someone" "is" "big" "+")) -> ("someone" "is" "red" "+"))')
    q = ("Bob is red.", True, 1, '("Bob" "is" "red" "+")')
    root = tmp_path / "pw"
    for world, split, theory in [("OWA", "depth-5", "Bob is big. If someone is big then they are red."),
                                 ("CWA", "depth-5", "Bob is big. If someone is big then they are red."),
                                 ("OWA", "NatLang", "Bob is quite big. Big folks tend to be red.")]:
        d = root / world / split
        d.mkdir(parents=True)
        (d / "meta-test.jsonl").write_text(_pw_line(f"{world}-{split}-1", theory, [fact], [rule], [q]) + "\n")

    class Fake:
        model = "fake-model"
        fallback_calls = 0

        def __init__(self, **kw):
            self.total_prompt_tokens = self.total_completion_tokens = 0

        def complete(self, prompt):
            self.total_prompt_tokens += 10
            self.total_completion_tokens += 5
            text = ("big(bob)\nbig(?x) -> red(?x)\nQUERY: red(bob)" if "Translate" in prompt
                    else "Answer: True")
            return type("R", (), {"text": text})()

    import tahi.llm_client
    monkeypatch.setattr(tahi.llm_client, "LLMClient", Fake)
    monkeypatch.setattr(m, "RESULTS", tmp_path / "results")
    args = m.argparse.Namespace(proofwriter=str(root), per_depth=5, twins_per_depth=1, seed=0,
                                arms="direct,derived_text,llm_parse,cot", no_natlang=False,
                                model="fake-model", force=False)
    m.stage1(args)
    m.stage1(args)  # resumes: nothing rerun, no duplicates
    out = tmp_path / "results" / "reasoning_arms" / "fake-model"
    rows = {arm: [json.loads(x) for x in (out / f"{arm}.jsonl").read_text().splitlines()]
            for arm in ("direct", "derived_text", "llm_parse", "cot")}
    assert any(r["source"] == "proofwriter/OWA/NatLang" for r in rows["llm_parse"])
    assert not any(r["source"] == "proofwriter/OWA/NatLang" for r in rows["derived_text"])
    assert len({r["id"] for r in rows["direct"]}) == len(rows["direct"])
    nat = [r for r in rows["llm_parse"] if r["source"] == "proofwriter/OWA/NatLang"]
    assert nat[0]["pred"] == "True" and nat[0]["correct"]
    assert nat[0]["translation"]["exact"] and nat[0]["query_matched"]
    assert not any("translation" in r for r in rows["llm_parse"] if r["source"] == "twins")
    m.summarize(args)
    summary = json.loads((tmp_path / "results" / "reasoning_arms_fake-model.json").read_text())
    assert "arm4b_vs_arm2_natlang_owa_all_depths" in summary["tests"]
    tr = summary["arms"]["llm_parse"]["translation"]
    assert tr["proofwriter/OWA/NatLang"]["theory_exact"] == 1


def test_translation_match_ignores_variable_names_and_body_order():
    from tahi.coprocessor.parse import parse_formal, translation_match
    gold = [from_representation('("Bob" "is" "big" "+")'),
            from_representation('((("someone" "is" "big" "+") ("someone" "likes" "cat" "+"))'
                                ' -> ("someone" "is" "red" "+"))')]
    right = parse_formal("big(bob)\nlikes(?y, cat) and big(?y) -> red(?y)").by_sentence.values()
    assert translation_match(right, gold)["exact"]
    wrong = parse_formal("big(bob)\nbig(?y) -> red(?y)\nred(bob)").by_sentence.values()
    t = translation_match(wrong, gold)
    assert not t["exact"] and t["matched"] == 1 and t["recall"] == 0.5 and t["written"] == 3
