"""Mined rules: does the miner recover rules planted in a graph, and no others?"""
from __future__ import annotations

import pytest

from tahi import TahiRuntime, WorldModel
from tahi.graph.ontology import learn_ontology
from tahi.graph.rule_miner import Rule, RuleMiner, RuleSet, TripleIndex
from tahi.rules import LearnedRules, RuleEngine


def family(n: int = 30) -> list[tuple[str, str, str]]:
    """parent is stored throughout; child_of and grandparent only for some families."""
    triples = []
    for i in range(n):
        a, b, c = f"a{i}", f"b{i}", f"c{i}"
        triples += [(a, "parent", b), (b, "parent", c), (a, "married", f"s{i}"),
                    (f"s{i}", "married", a)]
        if i > 0:
            triples += [(b, "child_of", a), (a, "grandparent", c)]
    return triples


@pytest.fixture(scope="module")
def world() -> WorldModel:
    wm = WorldModel(domain="family")
    for h, r, t in family():
        wm.upsert_node(h, type="person", label=h.upper())
        wm.upsert_node(t, type="person", label=t.upper())
        wm.add_edge(h, r, t)
    return wm


@pytest.fixture(scope="module")
def rules(world) -> RuleSet:
    return world.learn_rules(samples=3000)


def find(rules, head, body):
    return next((r for r in rules if r.cyclic and r.head == head and r.body == body), None)


def test_recovers_a_two_step_rule_with_exact_counts(rules):
    rule = find(rules, "grandparent", (("parent", False), ("parent", False)))
    assert (rule.support, rule.predictions) == (29, 30)
    assert rule.confidence == pytest.approx(29 / 35)


def test_no_rule_is_its_own_body(rules):
    assert not [r for r in rules if r.cyclic and r.body == ((r.head, False),)]


def test_same_seed_gives_the_same_rules(world, rules):
    assert [str(r) for r in world.learn_rules(samples=3000)] == [str(r) for r in rules]


def test_derives_only_the_missing_edges_and_leaves_the_graph_alone(world, rules):
    before = list(world.edges)
    index = TripleIndex((s, r, t) for s, r, t, _ in world.edges)
    derived = rules.derive(index, ["a0"])
    assert [(e.source, e.relation, e.target) for e in derived] == [("a0", "grandparent", "c0")]
    assert world.edges == before


def test_incoming_and_outgoing_queries_agree():
    """relation(x, ?) and relation(?, y) must accept the same pairs, for every rule shape."""
    triples = family(8) + [(f"b{i}", "likes", "tea") for i in range(6)] \
        + [(f"b{i}", "born_in", "Hilo") for i in range(7)]
    index = TripleIndex(triples)
    mined = RuleMiner(samples=3000).mine(triples)
    assert any(not r.cyclic and r.body_constant for r in mined)
    assert any(not r.cyclic and not r.body_constant for r in mined)
    nodes = sorted({e for h, _r, t in triples for e in (h, t)})
    for rule in mined:
        one = RuleSet([rule])
        out = {(n, o) for n in nodes for o in one.evidence(index, n, rule.head)}
        inn = {(o, n) for n in nodes for o in one.evidence(index, n, rule.head, incoming=True)}
        assert out == inn, str(rule)
        assert len(out) == rule.predictions, str(rule)
        assert sum(index.has(h, rule.head, t) for h, t in out) == rule.support, str(rule)


def test_an_extra_supporting_rule_ranks_a_candidate_higher():
    index = TripleIndex([("x", "p", "one"), ("x", "p", "two"), ("x", "q", "two")])
    ranked = RuleSet([
        Rule("r", (("p", False),), 9, 10, 0.9), Rule("r", (("q", False),), 5, 10, 0.5),
    ]).rank(index, "x", "r")
    assert [name for name, _ in ranked] == ["two", "one"]


def test_save_and_load_round_trip(rules, tmp_path):
    rules.save(tmp_path / "rules.json")
    assert list(RuleSet.load(tmp_path / "rules.json")) == list(rules)


def test_learned_ontology_reports_planted_axioms(world, rules):
    ontology = learn_ontology(world, rules)
    kinds = {(a.kind, a.relation, a.others) for a in ontology.axioms}
    assert ("symmetric", "married", ()) in kinds
    # Every child_of edge reverses a parent edge, but half the parent edges lack one.
    assert ("inverse", "parent", ("child_of",)) in kinds
    assert ("inverse", "child_of", ("parent",)) not in kinds
    assert ("chain", "grandparent", ("parent", "parent")) in kinds
    assert not any(kind == "symmetric" and rel == "parent" for kind, rel, _ in kinds)
    assert ontology.validate_relation("person", "parent", "person")
    assert not ontology.validate_relation("person", "parent", "place")


def test_rare_type_signatures_are_dropped():
    wm = WorldModel()
    for i in range(200):
        wm.upsert_node(f"p{i}", type="person")
        wm.add_edge(f"p{i}", "lives_in", "hilo")
    wm.upsert_node("hilo", type="place")
    wm.upsert_node("typo", type="colour")
    wm.add_edge("p0", "lives_in", "typo")
    ontology = learn_ontology(wm)
    assert ontology.validate_relation("person", "lives_in", "place")
    assert not ontology.validate_relation("person", "lives_in", "colour")


def test_runtime_reports_predictions_as_hypotheses_not_relations(world, rules):
    engine = RuleEngine(learned=LearnedRules(world, rules))
    state = TahiRuntime(world, rules=engine, top_k=1).infer("A0")
    assert [e.id for e in state.entities] == ["a0"]
    learned = [h for h in state.hypotheses if h.kind == "learned_rule"]
    assert [h.text for h in learned] == [
        "Predicted, not stored in the graph: A0 grandparent C0."]
    assert not any(r.relation == "grandparent" for r in state.relations)


def test_default_runtime_applies_no_learned_rules(world):
    state = TahiRuntime(world, top_k=1).infer("A0")
    assert not [h for h in state.hypotheses if h.kind == "learned_rule"]
