"""The trainable step: exact on one entity, differentiable on a weighting, and the head
learns a two-step path from question and answer pairs alone."""
import pytest

torch = pytest.importorskip("torch")
pytest.importorskip("scipy")

from tahi.coprocessor.soft import (  # noqa: E402
    GraphMatrices,
    RelationHead,
    answer_loss,
    hard_path,
    soft_answer,
)

FACTS = [("ann", "acted_in", "tide"), ("ann", "acted_in", "glass"), ("bo", "acted_in", "tide"),
         ("tide", "directed_by", "ines"), ("glass", "directed_by", "tom"),
         ("tide", "year", "1999"), ("glass", "year", "2004")]


def test_hard_walk_is_exact_and_soft_step_matches_it_on_one_hot_weights():
    g = GraphMatrices(FACTS)
    acted, directed = g.steps.index(("acted_in", False)), g.steps.index(("directed_by", False))
    assert g.walk("ann", [acted, directed]) == {"ines", "tom"}
    assert g.walk("tide", [g.steps.index(("acted_in", True))]) == {"ann", "bo"}
    # co-stars: the start entity is dropped, so ann is not her own co-star
    assert g.walk("ann", [acted, g.steps.index(("acted_in", True))]) == {"bo"}
    v = g.start(["ann"])
    a = torch.zeros(1, len(g.steps))
    a[0, acted] = 1.0
    moved = g.follow(v, a)
    assert {g.entities[i] for i in moved[0].nonzero().ravel().tolist()} == {"tide", "glass"}
    assert g.describe([acted, directed]) == "acted_in -> directed_by"


def test_exact_paths_finds_the_path_by_counting():
    g = GraphMatrices(FACTS)
    found = g.exact_paths(["ann", "tide"], [{"ines", "tom"}, {"1999"}], max_steps=2)
    assert g.describe(found[0][0]) == "acted_in -> directed_by"
    assert [g.describe(p) for p in found[1]] == ["year"]


def test_head_learns_paths_from_question_answer_pairs_only():
    torch.manual_seed(0)
    g = GraphMatrices(FACTS)
    # two question types, told apart only by the question vector
    q = torch.tensor([[1.0, 0.0], [1.0, 0.0], [0.0, 1.0], [0.0, 1.0]])
    starts = ["ann", "bo", "tide", "glass"]
    answers = [{"ines", "tom"}, {"ines"}, {"1999"}, {"2004"}]
    gold = torch.zeros(4, len(g))
    for i, ans in enumerate(answers):
        gold[i, [g.index[x] for x in ans]] = 1.0
    head = RelationHead(2, len(g.steps), max_steps=2, hidden=16)
    opt = torch.optim.Adam(head.parameters(), lr=0.05)
    for _ in range(200):
        a, stop = head(q)
        loss = answer_loss(soft_answer(g, g.start(starts), a, stop), gold)
        opt.zero_grad()
        loss.backward()
        opt.step()
    paths = hard_path(*head(q))
    assert [g.walk(s, p) for s, p in zip(starts, paths, strict=True)] == answers
    assert g.describe(paths[0]) == "acted_in -> directed_by" and g.describe(paths[2]) == "year"
