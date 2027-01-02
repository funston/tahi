"""Acceptance tests for level 1 of the draft reasoning interface (build brief, section 6)."""
import asyncio
import json
import random
import sys
import time
from pathlib import Path

import pytest

pytest.importorskip("google.protobuf")

from google.protobuf import json_format  # noqa: E402

from tahi.coprocessor import Atom, NotStratified, Rule, Theory, close, solve, verify  # noqa: E402
from tahi.coprocessor.parse import from_representation  # noqa: E402
from tahi.interface import reasoning_pb2 as pb  # noqa: E402
from tahi.interface import service  # noqa: E402
from tahi.interface.convert import (atom_from_pb, atom_to_pb, build, proof_from_pb,  # noqa: E402
                                    proof_to_pb, theory_to_pb)
from tahi.interface.service import Reasoner  # noqa: E402


def A(text: str) -> Atom:
    neg = text.startswith("not ")
    pred, rest = text.removeprefix("not ").split("(")
    return Atom(pred, tuple(a.strip() for a in rest.rstrip(")").split(",")), neg)


def R(text: str, name: str = "") -> Rule:
    body, head = text.split(" -> ")
    return Rule(A(head), tuple(A(b) for b in body.split(" and ")), name=name)


def fact(i: str, text: str, origin: int = 0) -> pb.Fact:
    return pb.Fact(id=i, atom=atom_to_pb(A(text)), provenance=pb.Provenance(origin=origin))


def rule(i: str, text: str, origin: int = 0) -> pb.Rule:
    r = R(text)
    return pb.Rule(id=i, head=atom_to_pb(r.head), body=[atom_to_pb(b) for b in r.body],
                   provenance=pb.Provenance(origin=origin))


def ask(reasoner: Reasoner, ref: pb.TheoryRef, text: str, **limits) -> pb.SolveResponse:
    return reasoner.solve(pb.SolveRequest(theory=ref, query=atom_to_pb(A(text)),
                                          limits=pb.Limits(**limits)))


CATS = pb.Theory(world=pb.OPEN, facts=[
    fact("f1", "cat(tom)", pb.Provenance.STATED),
    fact("f2", "cat(tom)", pb.Provenance.TRANSLATED),
    fact("f3", "not cat(rex)"),
    fact("f4", "chases(tom, jerry)"),
], rules=[
    rule("r1", "cat(?x) -> animal(?x)", pb.Provenance.MINED),
    rule("r2", "animal(?x) and chases(?x, ?y) -> hunter(?x)"),
    rule("r3", "hunter(?x) -> not tame(?x)"),
])


def random_theory(rng: random.Random, world: str) -> Theory:
    consts = ["a", "b", "c", "d"]
    unary, binary = ["p", "q", "r", "s"], ["e", "f"]

    def atom(args, negated=False) -> Atom:
        if rng.random() < 0.7:
            return Atom(rng.choice(unary), (args[0],), negated)
        return Atom(rng.choice(binary), (args[0], args[1]), negated)

    facts = {atom(rng.sample(consts, 2), world == "open" and rng.random() < 0.2)
             for _ in range(rng.randint(3, 8))}
    rules = []
    for i in range(rng.randint(2, 6)):
        body = [atom(["?x", "?y"])]
        if rng.random() < 0.5:
            body.append(atom(["?x", "?y"], rng.random() < 0.3))
        bound = sorted(set().union(*(b.variables() for b in body)))
        head = Atom(rng.choice(unary), (rng.choice(bound),),
                    world == "open" and rng.random() < 0.2)
        rules.append(Rule(head, tuple(body), name=f"rule{i}"))
    return Theory.of(facts, dict.fromkeys(rules), world)  # tahi treats same-logic rules as one


def test_theories_and_proofs_survive_round_trips_and_tampering_is_caught():
    rng = random.Random(0)
    proofs = 0
    for n in range(300):
        theory = random_theory(rng, "open" if n % 2 else "closed")
        try:
            closure = close(theory)
        except NotStratified:
            continue
        message = theory_to_pb(theory)
        for wire in (pb.Theory.FromString(message.SerializeToString()),
                     json_format.Parse(json_format.MessageToJson(message), pb.Theory())):
            built, problems = build(wire)
            assert not problems and built.theory == theory
        want = list(closure.proofs.values())
        if theory.world == "closed":  # a False answer's proof is an absence leaf
            want.append(closure.answer(Atom("p", ("zz",))).proof)
        for proof in want:
            sent = proof_to_pb(proof, built)
            for wire in (pb.Proof.FromString(sent.SerializeToString()),
                         json_format.Parse(json_format.MessageToJson(sent), pb.Proof())):
                back, problems = proof_from_pb(wire, built)
                assert not problems and back == proof
                assert verify(back, built.theory).ok
            tampered = pb.Proof()
            tampered.CopyFrom(sent)
            tampered.steps[-1].conclusion.negated = not tampered.steps[-1].conclusion.negated
            back, problems = proof_from_pb(tampered, built)
            assert back is None or not verify(back, built.theory).ok
            proofs += 1
    assert proofs > 1000


def test_solve_gives_a_proof_that_verifies_and_names_its_weakest_sources():
    reasoner = Reasoner()
    loaded = reasoner.load(pb.LoadRequest(theory=CATS))
    assert not loaded.rejected and loaded.theory.version == 1 and loaded.theory.content_hash
    answer = ask(reasoner, loaded.theory, "tame(tom)").answers[0]
    assert answer.status == pb.FALSE and answer.proof.theory == loaded.theory
    verdict = reasoner.verify(pb.VerifyRequest(proof=answer.proof))
    assert verdict.ok
    # f1 (stated) is cited, not its translated duplicate f2; the mined rule r1 is weak.
    assert list(verdict.weakest_sources) == ["r1"]
    # The same proof checked against a theory passed in the request, not a stored version.
    assert reasoner.verify(pb.VerifyRequest(proof=answer.proof, theory=CATS)).ok


@pytest.mark.parametrize("tamper", ["wrong_premise", "wrong_rule", "changed_conclusion",
                                    "support_forward", "support_out_of_range"])
def test_tampered_proofs_are_rejected(tamper):
    reasoner = Reasoner()
    ref = reasoner.load(pb.LoadRequest(theory=CATS)).theory
    proof = ask(reasoner, ref, "hunter(tom)").answers[0].proof
    assert reasoner.verify(pb.VerifyRequest(proof=proof)).ok
    rule_steps = [s for s in proof.steps if s.WhichOneof("why") == "rule"]
    if tamper == "wrong_premise":
        next(s for s in proof.steps if s.fact_id == "f1").fact_id = "f3"
    elif tamper == "wrong_rule":
        rule_steps[0].rule.rule_id = "r3"
    elif tamper == "changed_conclusion":
        proof.steps[-1].conclusion.args[0].constant = "jerry"
    elif tamper == "support_forward":
        rule_steps[0].rule.supports[0] = len(proof.steps) - 1
    else:
        rule_steps[-1].rule.supports[0] = 99
    verdict = reasoner.verify(pb.VerifyRequest(proof=proof))
    assert not verdict.ok and verdict.problems


def test_edit_makes_a_new_version_and_an_old_proof_does_not_carry_over():
    reasoner = Reasoner()
    v1 = reasoner.load(pb.LoadRequest(theory=CATS)).theory
    proof = ask(reasoner, v1, "animal(tom)").answers[0].proof
    # Removing one of two ids for the same fact keeps the fact.
    v2 = reasoner.edit(pb.EditRequest(theory=v1, remove_ids=["f1"])).theory
    assert v2.version == 2 and v2.content_hash != v1.content_hash
    assert ask(reasoner, v2, "animal(tom)").answers[0].status == pb.TRUE
    v3 = reasoner.edit(pb.EditRequest(theory=v2, remove_ids=["f2", "nope"]))
    assert [p.item_id for p in v3.rejected] == ["nope"]
    gone = ask(reasoner, v3.theory, "animal(tom)").answers[0]
    assert gone.status == pb.UNKNOWN and gone.unknown_reason == pb.NOT_ENTAILED
    assert not gone.HasField("proof")
    # Version 1 is unchanged, and its proof is a proof about version 1 only.
    assert ask(reasoner, v1, "animal(tom)").answers[0].status == pb.TRUE
    assert reasoner.verify(pb.VerifyRequest(proof=proof)).ok
    proof.theory.CopyFrom(v3.theory)
    assert not reasoner.verify(pb.VerifyRequest(proof=proof)).ok
    added = reasoner.edit(pb.EditRequest(theory=v3.theory, add_facts=[fact("f9", "cat(tom)")]))
    assert ask(reasoner, added.theory, "animal(tom)").answers[0].status == pb.TRUE
    with pytest.raises(service.UnknownTheory):
        ask(reasoner, pb.TheoryRef(theory_id=v1.theory_id, version=1, content_hash="0"), "cat(tom)")


def test_nothing_is_dropped_silently():
    theory = pb.Theory(world=pb.CLOSED, facts=[
        fact("f1", "cat(tom)"), fact("f1", "cat(rex)"), fact("", "cat(sam)"),
        fact("f2", "not cat(rex)"), fact("f3", "cat(?x)"),
        pb.Fact(id="f4", atom=pb.Atom(predicate="gives", args=[pb.Term(constant=c) for c in "abc"])),
    ], rules=[rule("r1", "cat(?x) -> animal(?x)"), rule("r2", "cat(?x) -> not dog(?x)"),
              pb.Rule(id="r3", head=atom_to_pb(A("animal(?y)")), body=[atom_to_pb(A("cat(?x)"))]),
              pb.Rule(id="r4", head=atom_to_pb(A("animal(tom)")))])
    loaded = Reasoner().load(pb.LoadRequest(theory=theory))
    assert [p.item_id for p in loaded.rejected] == ["f1", "", "f2", "f3", "f4", "r2", "r3", "r4"]
    assert all(p.message for p in loaded.rejected)
    none = Reasoner().load(pb.LoadRequest(theory=pb.Theory(facts=[fact("f1", "cat(tom)")])))
    assert not none.HasField("theory") and none.rejected


def test_each_unknown_reason(monkeypatch):
    def reason(response: pb.SolveResponse) -> int:
        (answer,) = response.answers
        assert answer.status == pb.UNKNOWN and not answer.HasField("proof")
        return answer.unknown_reason

    reasoner = Reasoner()
    ref = reasoner.load(pb.LoadRequest(theory=CATS)).theory
    assert reason(ask(reasoner, ref, "cat(jerry)")) == pb.NOT_ENTAILED
    assert reason(ask(reasoner, ref, "wolf(?x)")) == pb.NOT_ENTAILED
    # Without a signature an unseen name is simply not entailed.
    assert reason(ask(reasoner, ref, "unicorn(bob)")) == pb.NOT_ENTAILED
    three = pb.Atom(predicate="gives", args=[pb.Term(constant=c) for c in "abc"])
    assert reason(reasoner.solve(pb.SolveRequest(theory=ref, query=three))) == pb.UNSUPPORTED

    signed = pb.Theory()
    signed.CopyFrom(CATS)
    for name, n in (("cat", 1), ("animal", 1), ("chases", 2), ("hunter", 1), ("tame", 1)):
        signed.signature.predicates.add(name=name, arg_types=["thing"] * n)
    for name in ("tom", "rex", "jerry"):
        signed.signature.constants.add(name=name)
    loaded = reasoner.load(pb.LoadRequest(theory=signed))
    assert not loaded.rejected
    assert reason(ask(reasoner, loaded.theory, "unicorn(tom)")) == pb.OUT_OF_VOCABULARY
    assert reason(ask(reasoner, loaded.theory, "cat(bob)")) == pb.OUT_OF_VOCABULARY
    assert reason(ask(reasoner, loaded.theory, "cat(jerry)")) == pb.NOT_ENTAILED

    # A closed-world theory whose negation runs through a cycle has no single answer.
    cycle = pb.Theory(world=pb.CLOSED, facts=[fact("f1", "n(a)")], rules=[
        rule("r1", "n(?x) and not q(?x) -> p(?x)"), rule("r2", "n(?x) and not p(?x) -> q(?x)")])
    ref2 = reasoner.load(pb.LoadRequest(theory=cycle)).theory
    assert reason(ask(reasoner, ref2, "p(a)")) == pb.UNSUPPORTED

    # A search cut short must not answer False in a closed world.
    chain = pb.Theory(world=pb.CLOSED, facts=[fact("f1", "p0(a)")], rules=[
        rule(f"r{i}", f"p{i}(?x) -> p{i + 1}(?x)") for i in range(6)])
    short = Reasoner(max_rounds=3)
    cut = ask(short, short.load(pb.LoadRequest(theory=chain)).theory, "p6(a)")
    assert reason(cut) == pb.LIMIT_REACHED and not cut.complete
    ref3 = reasoner.load(pb.LoadRequest(theory=chain)).theory
    assert ask(reasoner, ref3, "p6(a)").answers[0].status == pb.TRUE
    slow = service.close
    monkeypatch.setattr(service, "close", lambda *a, **k: time.sleep(0.5) or slow(*a, **k))
    assert reason(ask(reasoner, ref3, "p6(a)", max_ms=20)) == pb.LIMIT_REACHED
    assert ask(reasoner, ref3, "p6(a)", max_ms=5000).answers[0].status == pb.TRUE


def test_questions_with_variables_and_contradictions():
    reasoner = Reasoner()
    theory = pb.Theory()
    theory.CopyFrom(CATS)
    theory.facts.extend([fact("f5", "cat(sam)"), fact("f6", "cat(rex)"), fact("f7", "cat(ann)")])
    ref = reasoner.load(pb.LoadRequest(theory=theory)).theory
    every = ask(reasoner, ref, "animal(?who)")
    assert every.complete and [a.bindings[0].constant for a in every.answers] == [
        "ann", "rex", "sam", "tom"]
    assert all(a.status == pb.TRUE and reasoner.verify(pb.VerifyRequest(proof=a.proof)).ok
               for a in every.answers)
    capped = ask(reasoner, ref, "animal(?who)", max_answers=2)
    assert len(capped.answers) == 2 and not capped.complete
    pair = ask(reasoner, ref, "chases(?a, ?b)").answers[0]
    assert {b.variable: b.constant for b in pair.bindings} == {"a": "tom", "b": "jerry"}
    # rex is stated to be a cat and not a cat: the answer says so, it is not hidden.
    assert ask(reasoner, ref, "cat(rex)").answers[0].contradiction
    assert not ask(reasoner, ref, "cat(tom)").answers[0].contradiction

    closed = pb.Theory(world=pb.CLOSED, facts=[fact("f1", "cat(tom)")])
    ref = reasoner.load(pb.LoadRequest(theory=closed)).theory
    none = ask(reasoner, ref, "dog(?x)")
    assert not none.answers and none.complete
    absent = ask(reasoner, ref, "cat(rex)").answers[0]
    assert absent.status == pb.FALSE and absent.proof.steps[0].WhichOneof("why") == "absent"
    assert reasoner.verify(pb.VerifyRequest(proof=absent.proof)).ok
    assert atom_from_pb(atom_to_pb(A("likes(?x, bob)"))) == A("likes(?x, bob)")


PROOFWRITER = Path.home() / "data/proofwriter/proofwriter-dataset-V2020.12.3"


@pytest.mark.skipif(not PROOFWRITER.exists(), reason="ProofWriter is not on this machine")
@pytest.mark.parametrize("world", ["OWA", "CWA"])
def test_solve_agrees_with_tahi_on_stage_1_gold_theories(world):
    reasoner = Reasoner()
    asked = 0
    with (PROOFWRITER / world / "depth-5" / "meta-test.jsonl").open(encoding="utf-8") as fh:
        for line in list(fh)[:150]:
            x = json.loads(line)
            rules = [Rule(r.head, r.body, name=k) for k, v in x["rules"].items()
                     for r in [from_representation(v["representation"])]]
            theory = Theory.of([from_representation(v["representation"])
                                for v in x["triples"].values()], rules,
                               "open" if world == "OWA" else "closed")
            loaded = reasoner.load(pb.LoadRequest(theory=theory_to_pb(theory)))
            assert not loaded.rejected
            for q in x["questions"].values():
                query = from_representation(q["representation"])
                want = solve(theory, query)
                (got,) = reasoner.solve(pb.SolveRequest(theory=loaded.theory,
                                                        query=atom_to_pb(query))).answers
                assert got.status == service.STATUS[want.value]
                assert got.contradiction == want.contradiction
                if want.proof is not None:
                    assert reasoner.verify(pb.VerifyRequest(proof=got.proof)).ok
                asked += 1
    assert asked > 1000


def test_mcp_client_can_load_solve_verify_and_edit_over_stdio():
    pytest.importorskip("mcp")
    from mcp import Client
    from mcp.client.stdio import StdioServerParameters

    async def session() -> None:
        server = StdioServerParameters(command=sys.executable,
                                       args=["-m", "tahi.interface.mcp_server"])
        async with Client(server) as client:
            async def call(tool: str, request: dict | None = None) -> dict:
                result = await client.call_tool(tool, {"request": request} if request else {})
                assert not result.is_error, result.content
                return result.structured_content

            assert (await call("describe"))["name"] == "tahi"
            loaded = await call("load", {"theory": json_format.MessageToDict(CATS)})
            ref = loaded["theory"]
            query = json_format.MessageToDict(atom_to_pb(A("animal(tom)")))
            (answer,) = (await call("solve", {"theory": ref, "query": query}))["answers"]
            assert answer["status"] == "TRUE"
            assert (await call("verify", {"proof": answer["proof"]}))["ok"]
            edited = await call("edit", {"theory": ref, "removeIds": ["f1", "f2"]})
            assert edited["theory"]["version"] == "2"
            (answer,) = (await call("solve", {"theory": edited["theory"], "query": query}))["answers"]
            assert answer["status"] == "UNKNOWN" and answer["unknownReason"] == "NOT_ENTAILED"

    asyncio.run(session())


def test_memory_store_recall_forget_and_reasoning_share_one_store():
    reasoner = Reasoner()
    assert reasoner.describe().memory
    assert reasoner.store(pb.StoreRequest(records=[pb.Record(text="hi")])).rejected  # no world
    first = reasoner.store(pb.StoreRequest(world=pb.OPEN, records=[
        pb.Record(id="m1", text="Tom is a cat.", fact=fact("", "cat(tom)"),
                  provenance=pb.Provenance(origin=pb.Provenance.TRANSLATED, produced_by="qwen")),
        pb.Record(id="m2", text="Cats are animals.", rule=rule("", "cat(?x) -> animal(?x)")),
        pb.Record(text="Tom was adopted in March."),          # text only, id minted
        pb.Record(id="m1", text="again"), pb.Record(id="m5"),  # id in use; nothing to store
        pb.Record(id="m6", fact=fact("", "cat(?x)")),          # not a fact
    ]))
    assert list(first.stored[:2]) == ["m1", "m2"] and len(first.stored) == 3
    note = first.stored[2]
    assert [p.item_id for p in first.rejected] == ["m1", "m5", "m6"]

    # The memory is a theory: Solve reasons over it and Verify names the translated fact.
    answer = ask(reasoner, first.memory, "animal(tom)").answers[0]
    assert answer.status == pb.TRUE
    assert list(reasoner.verify(pb.VerifyRequest(proof=answer.proof)).weakest_sources) == ["m1"]

    def recall(ref, **kw):
        return reasoner.recall(pb.RecallRequest(memory=ref, **kw))

    by_text = recall(first.memory, text="when was Tom adopted?")
    assert by_text.records[0].record.id == note and by_text.complete
    assert by_text.records[0].score > by_text.records[1].score
    by_pattern = recall(first.memory, pattern=atom_to_pb(A("cat(?who)")))
    assert [r.record.id for r in by_pattern.records] == ["m1"]
    assert by_pattern.records[0].record.provenance.produced_by == "qwen"
    # Recall does not infer: animal(tom) follows but was never stored.
    assert not recall(first.memory, pattern=atom_to_pb(A("animal(?who)"))).records
    everything = recall(first.memory, max_records=2)
    assert len(everything.records) == 2 and not everything.complete

    second = reasoner.store(pb.StoreRequest(memory=first.memory, records=[
        pb.Record(id="m7", text="Rex is a cat.", fact=fact("", "cat(rex)"))]))
    assert second.memory.version == 2 and second.memory.content_hash != first.memory.content_hash
    assert len(recall(first.memory).records) == 3  # a Store keeps the earlier version

    left = reasoner.forget(pb.ForgetRequest(memory=second.memory, ids=["m1", note, "nope"]))
    assert list(left.forgotten) == ["m1", note] and [p.item_id for p in left.rejected] == ["nope"]
    assert left.memory.version == 3
    assert [r.record.id for r in recall(left.memory).records] == ["m2", "m7"]
    assert ask(reasoner, left.memory, "animal(tom)").answers[0].status == pb.UNKNOWN
    # Forgetting drops the earlier versions too, and proofs that named them.
    for old in (first.memory, second.memory):
        with pytest.raises(service.UnknownTheory):
            recall(old)
    assert not reasoner.verify(pb.VerifyRequest(proof=answer.proof)).ok
    assert reasoner.forget(pb.ForgetRequest(memory=left.memory, ids=["nope"])).memory == left.memory
