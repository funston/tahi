"""
Learn Horn rules from a graph's own edges.

This follows the bottom-up scheme of AnyBURL (Meilicke et al., "Anytime
Bottom-Up Rule Learning for Knowledge Graph Completion", IJCAI 2019;
arXiv:2004.04412 for object identity): sample a path that starts at a known
edge, generalise it into a rule, then score that rule against the whole graph.
It is an independent, smaller implementation, not a port, and it leaves out
AnyBURL's reinforcement-learning sampler and its noisy-or variants.

Three rule shapes are learned::

    cyclic       speaks(X, Y)  <- lives_in(X, A), language_of(A, Y)
    constant     genre(X, "noir") <- directed_by(X, "Lang")
    existential  type(X, "film")  <- directed_by(X, _)

No model is involved and nothing is trained by gradient descent. What the
learner is *given* is the graph's relation vocabulary and these three shapes;
that is its prior, and any data-efficiency claim has to count it.

A derived edge is a prediction with a confidence, not a fact. `RuleSet.derive`
returns predictions separately from the graph and nothing here writes them back,
so `validate.*` never reports a prediction as SUPPORTED.
"""

from __future__ import annotations

import json
import random
from collections import defaultdict
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path

Triple = tuple[str, str, str]
Step = tuple[str, bool]
"""(relation, followed_backwards)"""

__all__ = ["DerivedEdge", "Rule", "RuleMiner", "RuleSet", "TripleIndex"]


class TripleIndex:
    """Edges indexed by relation and direction."""

    def __init__(self, triples: Iterable[Triple]):
        self.triples: list[Triple] = sorted({(h, r, t) for h, r, t in triples})
        self._next: dict[Step, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
        around: dict[str, list[tuple[Step, str]]] = defaultdict(list)
        for h, r, t in self.triples:
            self._next[(r, False)][h].add(t)
            self._next[(r, True)][t].add(h)
            around[h].append(((r, False), t))
            around[t].append(((r, True), h))
        self._around = dict(around)
        self.relations: list[str] = sorted({r for _h, r, _t in self.triples})

    def reach(self, node: str, step: Step) -> set[str]:
        by_node = self._next.get(step)
        return by_node.get(node, set()) if by_node else set()

    def starts(self, step: Step) -> list[str]:
        by_node = self._next.get(step)
        return sorted(by_node) if by_node else []

    def around(self, node: str) -> list[tuple[Step, str]]:
        return self._around.get(node, [])

    def has(self, head: str, relation: str, tail: str) -> bool:
        return tail in self.reach(head, (relation, False))

    def paths(self, start: str, body: Sequence[Step],
              avoid: str | None = None) -> Iterator[tuple[str, ...]]:
        """Every path from `start` along `body`, never revisiting a node.

        Distinct variables bind to distinct nodes ("object identity"). Without
        it, X -starred-> P <-starred- X makes every film a neighbour of itself
        and inflates the confidence of any rule built on that path. `avoid` keeps
        a constant out of the path for the same reason: likes(X, c) <-
        likes(X, A), knows(A, d) is circular when A is c.
        """
        stack: list[tuple[str, ...]] = [(start,)] if start != avoid else []
        while stack:
            path = stack.pop()
            for nxt in self.reach(path[-1], body[len(path) - 1]):
                if nxt in path or nxt == avoid:
                    continue
                if len(path) == len(body):
                    yield (*path, nxt)
                else:
                    stack.append((*path, nxt))


@dataclass(frozen=True)
class Rule:
    """`head` holds between X and the other end when `body` can be walked from X."""

    head: str
    body: tuple[Step, ...]
    support: int
    """Predictions of this rule that are edges in the graph."""
    predictions: int
    confidence: float
    head_reversed: bool = False
    """True when X is the tail of the predicted edge. Constant rules only."""
    head_constant: str | None = None
    """The fixed other end. None for a cyclic rule, whose other end is a variable."""
    body_constant: str | None = None
    """Where the body has to end. None leaves the end free."""

    @property
    def cyclic(self) -> bool:
        return self.head_constant is None

    def __str__(self) -> str:
        names = ["X", *(chr(ord("A") + i) for i in range(len(self.body)))]
        if self.cyclic:
            names[-1] = "Y"
        elif self.body_constant is not None:
            names[-1] = repr(self.body_constant)
        atoms = [
            f"{rel}({names[i + 1]}, {names[i]})" if back else f"{rel}({names[i]}, {names[i + 1]})"
            for i, (rel, back) in enumerate(self.body)
        ]
        other = "Y" if self.cyclic else repr(self.head_constant)
        head = f"{self.head}({other}, X)" if self.head_reversed else f"{self.head}(X, {other})"
        return f"{head} <- {', '.join(atoms)}  [{self.support}/{self.predictions}]"


@dataclass(frozen=True)
class DerivedEdge:
    """An edge the rules predict. Never a fact: check `rule` before trusting it."""

    source: str
    relation: str
    target: str
    confidence: float
    rule: Rule


@dataclass
class RuleSet:
    rules: list[Rule] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.rules = sorted(self.rules, key=lambda r: (-r.confidence, -r.support, str(r)))
        self._by_head: dict[str, list[Rule]] = defaultdict(list)
        for rule in self.rules:
            self._by_head[rule.head].append(rule)

    def __len__(self) -> int:
        return len(self.rules)

    def __iter__(self) -> Iterator[Rule]:
        return iter(self.rules)

    def for_head(self, relation: str) -> list[Rule]:
        return self._by_head.get(relation, [])

    def evidence(self, index: TripleIndex, node: str, relation: str, *,
                 incoming: bool = False) -> dict[str, list[Rule]]:
        """Candidate other ends for `node`, each with the rules that predict it.

        `incoming=False` answers relation(node, ?), `incoming=True` answers
        relation(?, node). Rules stay in confidence order within a candidate.
        """
        found: dict[str, list[Rule]] = defaultdict(list)
        for rule in self.for_head(relation):
            for other in self._fire(index, rule, node, incoming):
                if other != node:
                    found[other].append(rule)
        return found

    @staticmethod
    def _fire(index: TripleIndex, rule: Rule, node: str, incoming: bool) -> Iterable[str]:
        if rule.cyclic:
            body = rule.body
            if incoming:
                body = tuple((rel, not back) for rel, back in reversed(body))
            return {path[-1] for path in index.paths(node, body)}
        if rule.head_reversed == incoming:
            # `node` is the variable end, so the answer is the constant.
            return [rule.head_constant] if _body_holds(index, rule, node) else []
        if node != rule.head_constant:
            return []
        # `node` is the constant end, so every X satisfying the body is an answer.
        if rule.body_constant is not None:
            back = tuple((rel, not rev) for rel, rev in reversed(rule.body))
            return {path[-1] for path in index.paths(rule.body_constant, back, avoid=node)}
        return [x for x in index.starts(rule.body[0]) if _body_holds(index, rule, x)]

    def rank(self, index: TripleIndex, node: str, relation: str, *,
             incoming: bool = False) -> list[tuple[str, tuple[float, ...]]]:
        """Candidates best-first, by their best rule, then second best, and so on.

        This is AnyBURL's maximum aggregation. Confidences are compared, not
        added or multiplied, because rules mined from one graph overlap heavily
        and treating them as independent evidence overstates certainty.
        """
        scored = [
            (other, tuple(r.confidence for r in rules))
            for other, rules in self.evidence(index, node, relation, incoming=incoming).items()
        ]
        # The closing 0 ranks a candidate with an extra rule above one without it.
        return sorted(scored, key=lambda item: ((*(-c for c in item[1]), 0.0), item[0]))

    def derive(self, index: TripleIndex, nodes: Iterable[str], *,
               min_confidence: float = 0.8) -> list[DerivedEdge]:
        """Edges touching `nodes` that the rules predict and the graph lacks."""
        strong = RuleSet([r for r in self.rules if r.confidence >= min_confidence])
        best: dict[Triple, DerivedEdge] = {}
        for node in nodes:
            for relation in strong._by_head:
                for incoming in (False, True):
                    found = strong.evidence(index, node, relation, incoming=incoming)
                    for other, rules in found.items():
                        head, tail = (other, node) if incoming else (node, other)
                        if index.has(head, relation, tail):
                            continue
                        edge = DerivedEdge(head, relation, tail, rules[0].confidence, rules[0])
                        best.setdefault((head, relation, tail), edge)
        return sorted(best.values(), key=lambda e: (-e.confidence, e.source, e.relation, e.target))

    def save(self, path: str | Path) -> None:
        Path(path).write_text(json.dumps([asdict(r) for r in self.rules], indent=1),
                              encoding="utf-8")

    @classmethod
    def load(cls, path: str | Path) -> RuleSet:
        rows = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls([
            Rule(**{**row, "body": tuple((rel, back) for rel, back in row["body"])})
            for row in rows
        ])


def _body_holds(index: TripleIndex, rule: Rule, x: str) -> bool:
    """Whether the body of a constant rule can be walked from `x`."""
    want = rule.body_constant
    return any(
        want is None or path[-1] == want
        for path in index.paths(x, rule.body, avoid=rule.head_constant)
    )


class RuleMiner:
    """Sample paths, generalise them into rules, score each rule exactly.

    The budget is a number of samples rather than AnyBURL's seconds, so the same
    seed gives the same rules on any machine.
    """

    def __init__(self, *, samples: int = 20_000, max_body: int = 2, min_support: int = 2,
                 min_confidence: float = 0.01, prior_predictions: float = 5.0, seed: int = 0):
        if max_body < 1:
            raise ValueError("max_body must be at least 1")
        self.samples = samples
        self.max_body = max_body
        self.min_support = min_support
        self.min_confidence = min_confidence
        self.prior_predictions = prior_predictions
        """Unseen failures added to every rule's denominator, AnyBURL's `pc`. It
        stops a rule that was right 2 times out of 2 from outranking one that was
        right 95 times out of 100."""
        self.seed = seed

    def mine(self, triples: Iterable[Triple]) -> RuleSet:
        index = TripleIndex(triples)
        if not index.triples:
            return RuleSet([])
        rng = random.Random(self.seed)
        shapes: set[tuple] = set()
        for _ in range(self.samples):
            shapes.update(self._sample(index, rng))
        bodies: dict[tuple, dict[str, list[tuple[str, ...]]]] = {}
        heads = {r: {(h, t) for h, rel, t in index.triples if rel == r} for r in index.relations}
        rules = []
        for shape in sorted(shapes, key=repr):
            rule = self._score(index, shape, bodies, heads)
            if rule and rule.support >= self.min_support and rule.confidence >= self.min_confidence:
                rules.append(rule)
        return RuleSet(rules)

    def _sample(self, index: TripleIndex, rng: random.Random) -> list[tuple]:
        """Walk from one end of a random edge and return the rule shapes it supports."""
        h, r, t = rng.choice(index.triples)
        reverse = rng.random() < 0.5
        start, other = (t, h) if reverse else (h, t)
        if start == other:
            return []
        length = rng.randint(1, self.max_body)
        node, seen, body = start, {start}, []
        for i in range(length):
            options = [
                (step, nxt) for step, nxt in index.around(node)
                if nxt not in seen and not (i == 0 and step == (r, reverse) and nxt == other)
            ]
            if not options:
                return []
            step, node = rng.choice(options)
            body.append(step)
            seen.add(node)
            if node == other and i + 1 < length:
                return []
        steps = tuple(body)
        if node == other:
            if reverse:
                steps = tuple((rel, not back) for rel, back in reversed(steps))
            return [(r, False, steps, None, None)]
        return [(r, reverse, steps, other, node), (r, reverse, steps, other, None)]

    def _score(self, index: TripleIndex, shape: tuple, bodies: dict, heads: dict) -> Rule | None:
        head, reverse, body, constant, body_constant = shape
        if body not in bodies:
            by_end: dict[str, list[tuple[str, ...]]] = defaultdict(list)
            for x in index.starts(body[0]):
                for path in index.paths(x, body):
                    by_end[path[-1]].append(path)
            bodies[body] = dict(by_end)
        by_end = bodies[body]
        if constant is None:
            pairs = {(path[0], end) for end, paths in by_end.items() for path in paths}
            predictions, support = len(pairs), len(pairs & heads[head])
        else:
            ends = by_end.values() if body_constant is None else [by_end.get(body_constant, [])]
            xs = {path[0] for paths in ends for path in paths if constant not in path}
            predictions = len(xs)
            support = len(xs & index.reach(constant, (head, not reverse)))
        if not predictions:
            return None
        return Rule(
            head=head, body=body, support=support, predictions=predictions,
            confidence=support / (predictions + self.prior_predictions),
            head_reversed=reverse, head_constant=constant, body_constant=body_constant,
        )
