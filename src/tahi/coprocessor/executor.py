"""Exact inference over a `Theory`, with a proof for every conclusion.

Forward chaining runs in rounds. A round only uses facts that existed before it
started, so the first proof recorded for a fact is one of least height (the number
of rule steps on its longest branch), which is what ProofWriter's ``QDep`` counts.

Closed-world theories are evaluated stratum by stratum, so ``not p`` is only
checked once everything that could derive ``p`` has run. A variable that appears
only under ``not`` ranges over every constant in the theory.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from itertools import product

from .logic import Atom, FactIndex, Rule, Theory, unify


class NotStratified(ValueError):
    """A closed-world theory whose negation runs through a cycle has no single answer."""


@dataclass(frozen=True)
class Proof:
    conclusion: Atom
    kind: str
    """``premise`` (a stated fact), ``rule`` (one rule step) or ``absent`` (closed world:
    the positive atom is not in the closure)."""
    rule: Rule | None = None
    theta: tuple[tuple[str, str], ...] = ()
    children: tuple[Proof, ...] = ()

    @property
    def depth(self) -> int:
        if self.kind != "rule":
            return 0
        return 1 + max((c.depth for c in self.children), default=0)

    def steps(self) -> Iterator[Proof]:
        """Rule steps, premises first."""
        for c in self.children:
            yield from c.steps()
        if self.kind == "rule":
            yield self

    def leaves(self) -> Iterator[Proof]:
        if self.kind != "rule":
            yield self
            return
        for c in self.children:
            yield from c.leaves()

    def lines(self) -> list[str]:
        """The proof as numbered steps, one conclusion per line."""
        out: list[str] = []
        seen: set[Atom] = set()
        for leaf in self.leaves():
            if leaf.conclusion not in seen:
                seen.add(leaf.conclusion)
                tag = "given" if leaf.kind == "premise" else "not derivable"
                out.append(f"{leaf.conclusion} ({tag})")
        for step in self.steps():
            if step.conclusion not in seen:
                seen.add(step.conclusion)
                out.append(f"{step.conclusion} (by {step.rule.name or step.rule})")
        return out


@dataclass
class Answer:
    query: Atom
    value: str
    """``True``, ``False`` or ``Unknown``."""
    proof: Proof | None
    contradiction: bool = False


@dataclass
class Closure:
    theory: Theory
    facts: FactIndex
    proofs: dict[Atom, Proof]
    rounds: int = 0
    rules_used: tuple[Rule, ...] = ()
    contradictions: list[Atom] = field(default_factory=list)

    def answer(self, query: Atom) -> Answer:
        if self.theory.world == "closed":
            pos = query.positive()
            held = pos in self.facts
            if query.negated:
                if held:
                    return Answer(query, "False", self.proofs[pos])
                return Answer(query, "True", Proof(query, "absent"))
            if held:
                return Answer(query, "True", self.proofs[pos])
            return Answer(query, "False", Proof(query.negate(), "absent"))
        yes, no = query in self.facts, query.negate() in self.facts
        if yes and no:
            return Answer(query, "True", self.proofs[query], contradiction=True)
        if yes:
            return Answer(query, "True", self.proofs[query])
        if no:
            return Answer(query, "False", self.proofs[query.negate()])
        return Answer(query, "Unknown", None)

    def derived(self) -> list[Atom]:
        return sorted(a for a, p in self.proofs.items() if p.kind == "rule")


def strata(theory: Theory) -> list[list[Rule]]:
    """Group rules so that every predicate under ``not`` is finished before it is read."""
    preds = {r.head.pred for r in theory.rules} | {
        b.pred for r in theory.rules for b in r.body
    } | {f.pred for f in theory.facts}
    level = dict.fromkeys(preds, 0)
    limit = len(preds) + 1
    changed = True
    while changed:
        changed = False
        for r in theory.rules:
            for b in r.body:
                need = level[b.pred] + (1 if b.negated and theory.world == "closed" else 0)
                if level[r.head.pred] < need:
                    level[r.head.pred] = need
                    changed = True
                    if need > limit:
                        raise NotStratified(f"negation cycle through {r.head.pred}")
    groups: dict[int, list[Rule]] = {}
    for r in theory.rules:
        groups.setdefault(level[r.head.pred], []).append(r)
    return [groups[k] for k in sorted(groups)]


def _matches(rule: Rule, facts: FactIndex, domain: list[str], closed: bool
             ) -> Iterator[tuple[dict[str, str], list[Atom]]]:
    """Every substitution that satisfies the body, with the body instances it used."""
    matched = [b for b in rule.body if not (closed and b.negated)]
    absent = [b for b in rule.body if closed and b.negated]

    def walk(i: int, theta: dict[str, str]):
        if i == len(matched):
            yield theta
            return
        pattern = matched[i]
        for fact in facts.candidates(pattern):
            nxt = unify(pattern, fact, theta)
            if nxt is not None:
                yield from walk(i + 1, nxt)

    for theta in walk(0, {}):
        free = sorted(set().union(*(b.variables() for b in absent)) - theta.keys()) if absent else []
        for values in product(domain, repeat=len(free)) if free else [()]:
            full = {**theta, **dict(zip(free, values, strict=True))}
            if all(b.positive().substitute(full) not in facts for b in absent):
                yield full, [b.substitute(full) for b in rule.body]


def _ground_strata(theory: Theory, rules: tuple[Rule, ...], domain: list[str]
                   ) -> list[list[tuple[Rule, dict[str, str]]]]:
    """Stratify rule instances rather than predicates.

    ``eats(x, cat) <- not eats(x, dog)`` cycles at the level of predicates, but no
    ground atom depends negatively on itself, so the theory still has one meaning
    (it is locally stratified). Theories here are small enough to ground.
    """
    instances: list[tuple[Rule, dict[str, str]]] = []
    for r in rules:
        names = sorted(set().union(*(b.variables() for b in r.body)))
        for values in product(domain, repeat=len(names)):
            instances.append((r, dict(zip(names, values, strict=True))))
    level: dict[Atom, int] = {}
    limit = len(instances) + 1
    changed = True
    while changed:
        changed = False
        for r, theta in instances:
            head = r.head.substitute(theta)
            need = max(
                level.get(b.positive().substitute(theta), 0) + (1 if b.negated else 0)
                for b in r.body
            )
            if level.get(head, 0) < need:
                level[head] = need
                changed = True
                if need > limit:
                    raise NotStratified(f"{head} depends on its own negation")
    groups: dict[int, list[tuple[Rule, dict[str, str]]]] = {}
    for r, theta in instances:
        groups.setdefault(level.get(r.head.substitute(theta), 0), []).append((r, theta))
    return [groups[k] for k in sorted(groups)]


def close(theory: Theory, rules: Iterable[Rule] | None = None, max_rounds: int = 1000
          ) -> Closure:
    """Everything the theory entails, each with a proof of least height."""
    closed = theory.world == "closed"
    chosen = tuple(theory.rules if rules is None else rules)
    sub = Theory(theory.facts, chosen, theory.world, theory.names)
    facts = FactIndex(theory.facts)
    proofs: dict[Atom, Proof] = {f: Proof(f, "premise") for f in theory.facts}
    domain = sorted(theory.constants())
    rounds = 0

    def run(matcher) -> None:
        nonlocal rounds
        while rounds < max_rounds:
            rounds += 1
            new: dict[Atom, Proof] = {}
            for rule, theta, body in matcher():
                head = rule.head.substitute(theta)
                if head in facts or head in new:
                    continue
                kids = tuple(
                    Proof(b, "absent") if closed and b.negated else proofs[b] for b in body
                )
                new[head] = Proof(head, "rule", rule, tuple(sorted(theta.items())), kids)
            if not new:
                return
            for atom, proof in new.items():
                facts.add(atom)
                proofs[atom] = proof

    matchers = []
    try:
        groups = strata(sub) if chosen else []
        for group in groups:
            matchers.append(lambda g=group: (
                (rule, theta, body) for rule in g
                for theta, body in _matches(rule, facts, domain, closed)
            ))
            run(matchers[-1])
    except NotStratified:
        if not closed:
            raise
        for inst in _ground_strata(sub, chosen, domain):
            matchers.append(lambda g=inst: (
                (rule, theta, [b.substitute(theta) for b in rule.body]) for rule, theta in g
                if all((b.positive().substitute(theta) not in facts) if b.negated
                       else (b.substitute(theta) in facts) for b in rule.body)
            ))
            run(matchers[-1])
    _shorten(proofs, matchers, closed)
    contradictions = sorted(a for a in facts if not a.negated and a.negate() in facts)
    return Closure(theory, facts, proofs, rounds, chosen, contradictions)


def _shorten(proofs: dict[Atom, Proof], matchers, closed: bool) -> None:
    """Replace each proof by one of least height.

    Rounds give least height within one stratum, but a fact from a lower stratum can
    arrive with a tall proof and make a later round's first proof taller than needed.
    This relaxes heights over every derivation of the final closure until stable.
    """
    best: dict[Atom, tuple[int, Rule | None, tuple, tuple[Atom, ...]]] = {
        a: (p.depth, p.rule, p.theta, tuple(c.conclusion for c in p.children))
        for a, p in proofs.items()
    }

    def height(atom: Atom) -> int:
        return 0 if closed and atom.negated else best[atom][0]

    changed = True
    while changed:
        changed = False
        for matcher in matchers:
            for rule, theta, body in matcher():
                head = rule.head.substitute(theta)
                if head not in best:  # closure was cut short by max_rounds
                    continue
                h = 1 + max(height(b) for b in body)
                if h < best[head][0]:
                    best[head] = (h, rule, tuple(sorted(theta.items())), tuple(body))
                    changed = True
    built: dict[Atom, Proof] = {}

    def build(atom: Atom) -> Proof:
        if closed and atom.negated:
            return Proof(atom, "absent")
        if atom not in built:
            h, rule, theta, body = best[atom]
            if rule is None:
                built[atom] = Proof(atom, "premise")
            else:
                built[atom] = Proof(atom, "rule", rule, theta, tuple(build(b) for b in body))
        return built[atom]

    for atom in list(proofs):
        proofs[atom] = build(atom)


def relevant_rules(theory: Theory, goal: Atom) -> list[Rule]:
    """Rules that can contribute to the goal's predicate, found backwards from it."""
    wanted = {goal.pred}
    keep: list[Rule] = []
    changed = True
    while changed:
        changed = False
        for r in theory.rules:
            if r in keep or r.head.pred not in wanted:
                continue
            keep.append(r)
            for b in r.body:
                if b.pred not in wanted:
                    wanted.add(b.pred)
                    changed = True
            changed = True
    order = {id(r): i for i, r in enumerate(theory.rules)}
    return sorted(keep, key=lambda r: order[id(r)])


def solve(theory: Theory, query: Atom, goal_directed: bool = True) -> Answer:
    rules = relevant_rules(theory, query) if goal_directed else None
    return close(theory, rules).answer(query)
