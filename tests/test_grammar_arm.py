import importlib.util
import json
import sys
from pathlib import Path

import pytest

from tahi.coprocessor.parse import FORMAL_GRAMMAR, parse_formal, strip_layout

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
GOOD = "big(bob)\nbig(?x) -> red(?x)\nQUERY: red(bob)"


def _script():
    sys.path.insert(0, str(SCRIPTS))
    spec = importlib.util.spec_from_file_location("run_grammar_arm", SCRIPTS / "run_grammar_arm.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_strip_layout_removes_marks_and_keeps_the_logic():
    text = "Premises:\n- big(bob).\n2. big(?x) -> red(?x)\n\n`QUERY: red(bob)`"
    assert strip_layout(text) == GOOD
    assert strip_layout("bob -> red(bob)") == "bob -> red(bob)"  # wrong logic is not repaired


def test_grammar_accepts_the_syntax_and_what_it_accepts_parses():
    accepts = pytest.importorskip("xgrammar.testing")._is_grammar_accept_string
    good = [GOOD, "not likes(bald eagle, cat)\nbig(?x) and not likes(?x, cat) -> not red(?x)\n"
                  "QUERY: not red(bald eagle)"]
    for text in good:
        assert accepts(FORMAL_GRAMMAR, text)
        body = text.rsplit("\n", 1)[0]
        assert not parse_formal(body).failures
    for bad in ("- " + GOOD, GOOD + "\n", "big(bob)", "big(?x)\nQUERY: red(bob)",
                "every(a, b, c)\nQUERY: red(bob)", "bob -> red(bob)\nQUERY: red(bob)"):
        assert not accepts(FORMAL_GRAMMAR, bad), bad


def _theory(i: int) -> dict:
    """One made-up theory with a question in each of the 12 (depth, label) cells."""
    rep = '("Bob" "is" "{}" "{}")'.format
    return {
        "id": f"T-{i}", "theory": f"Bob number {i} is quite big. Big folks tend to be red.",
        "triples": {"triple1": {"text": "Bob is big.", "representation": rep("big", "+")}},
        "rules": {"rule1": {"text": "", "representation":
                            '((("someone" "is" "big" "+")) -> ("someone" "is" "red" "+"))'}},
        "questions": {f"Q{d}{a}": {
            "question": "Bob is red.", "answer": a, "QDep": d,
            "representation": rep({True: "red", False: "red", "Unknown": "blue"}[a],
                                  "~" if a is False else "+")}
            for d in range(4) for a in (True, False, "Unknown")},
    }


@pytest.fixture
def setup(tmp_path, monkeypatch):
    m = _script()
    d = tmp_path / "pw" / "OWA" / "NatLang"
    d.mkdir(parents=True)
    dump = lambda xs: "".join(json.dumps(x) + "\n" for x in xs)  # noqa: E731
    (d / "meta-test.jsonl").write_text(dump([_theory(0)]))
    (d / "meta-train.jsonl").write_text(dump(_theory(i) for i in range(20)))
    (d / "meta-dev.jsonl").write_text(dump(_theory(i) for i in range(20, 30)))
    monkeypatch.setattr(m, "RESULTS", tmp_path / "results")
    args = m.argparse.Namespace(proofwriter=str(tmp_path / "pw"), per_cell=2, seed=0, workers=2,
                                arms=",".join(m.ARMS), model="fake-model", force=False)
    return m, args, tmp_path


def _fake(field):
    """A model that bullets its logic unless the server enforces a grammar through ``field``."""
    class Fake:
        model = "fake-model"
        fallback_calls = 0

        def __init__(self, **kw):
            pass

        def complete(self, prompt, extra_body=None):
            grammar = None
            if extra_body and field in extra_body:
                grammar = extra_body[field]
                grammar = grammar["grammar"] if isinstance(grammar, dict) else grammar
            if grammar and "zebra" in grammar:
                text = "zebra crossing"
            elif "Translate" in prompt:
                text = GOOD if grammar else "- big(bob)\n- every(big, red)\nQUERY: red(bob)"
            else:
                text = "Answer: Unknown"
            return type("R", (), {"text": text, "usage": {"completion_tokens": 9}})()
    return Fake


def test_questions_are_fresh_balanced_and_one_per_theory(setup):
    m, args, _ = setup
    qs = m.questions(Path(args.proofwriter), 2, 0)
    assert len(qs) == 24 and len({q.id.rsplit("/", 1)[0] for q in qs}) == 24
    assert not any("number 0 " in q.sentences[0] for q in qs)  # its text is in the test file
    assert all(sum((q.depth, q.label) == c for q in qs) == 2
               for c in {(q.depth, q.label) for q in qs})
    assert qs == m.questions(Path(args.proofwriter), 2, 0)


@pytest.mark.parametrize("field", ["structured_outputs", "guided_grammar"])
def test_run_resumes_and_gate_is_computed(setup, monkeypatch, field):
    m, args, tmp = setup
    import tahi.llm_client
    monkeypatch.setattr(tahi.llm_client, "LLMClient", _fake(field))
    m.run(args)
    m.run(args)
    out = tmp / "results" / "grammar_arm" / "fake-model"
    assert all(len((out / f"{a}.jsonl").read_text().splitlines()) == 24 for a in m.ARMS)
    r = m.summarize(args)
    assert r["accuracy"]["all"]["cot"] == pytest.approx(1 / 3)
    assert r["accuracy"]["provable"]["llm_parse_grammar"] == 0.5
    assert r["output"]["llm_parse"]["with_unreadable_line"] == 0  # every(big, red) is readable
    # True gains what Unknown loses, so the overall condition fails although this one passes.
    assert r["gate"] == {"beats_llm_parse_all": False, "beats_llm_parse_provable": True,
                         "pass": False}


def test_run_refuses_a_server_that_ignores_grammars(setup, monkeypatch):
    m, args, tmp = setup
    import tahi.llm_client
    monkeypatch.setattr(tahi.llm_client, "LLMClient", _fake("something_else"))
    with pytest.raises(SystemExit, match="does not enforce"):
        m.run(args)
    assert not (tmp / "results").exists()
