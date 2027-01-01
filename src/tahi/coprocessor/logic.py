"""Terms, atoms, rules and theories for the reasoning part.

A variable is a string that starts with ``?``. Everything else is a constant.
Predicates take one or two arguments: ``red(bob)``, ``likes(bob, cat)``.

Two readings of ``not`` are supported, chosen per theory:

* ``closed`` world: a negated body literal holds when the atom cannot be derived
  (negation as failure). Rule heads must be positive. Theories must be stratified.
* ``open`` world: ``not p`` is a fact or conclusion in its own right. A query is
  True if derived, False if its negation is derived, otherwise Unknown.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field


def is_var(term: str) -> bool:
    return term.startswith("?")


@dataclass(frozen=True, order=True)
class Atom:
    pred: str
    args: tuple[str, ...]
    negated: bool = False

    def __post_init__(self) -> None:
        if not self.args:
            raise ValueError(f"atom {self.pred} has no arguments")

    @property
    def ground(self) -> bool:
        return not any(is_var(a) for a in self.args)

    def positive(self) -> Atom:
        return Atom(self.pred, self.args) if self.negated else self

    def negate(self) -> Atom:
        return Atom(self.pred, self.args, not self.negated)

    def substitute(self, theta: Mapping[str, str]) -> Atom:
        return Atom(self.pred, tuple(theta.get(a, a) for a in self.args), self.negated)

    def variables(self) -> set[str]:
        return {a for a in self.args if is_var(a)}

    def __str__(self) -> str:
        core = f"{self.pred}({', '.join(self.args)})"
        return f"not {core}" if self.negated else core


@dataclass(frozen=True)
class Rule:
    head: Atom
    body: tuple[Atom, ...]
    name: str = field(default="", compare=False)
    """A label only (``rule3``, ``s12``): two rules with the same logic are equal."""

    def __post_init__(self) -> None:
        if not self.body:
            raise ValueError("a rule needs a body; state facts as facts")
        bound = set().union(*(b.variables() for b in self.body))
        loose = self.head.variables() - bound
        if loose:
            raise ValueError(f"rule {self}: head variables {sorted(loose)} not bound by the body")

    def __str__(self) -> str:
        return f"{' and '.join(map(str, self.body))} -> {self.head}"


@dataclass(frozen=True)
class Theory:
    facts: frozenset[Atom]
    rules: tuple[Rule, ...]
    world: str = "open"
    names: Mapping[str, str] = field(default_factory=dict, compare=False, hash=False)
    """Optional id -> source sentence, for facts and rules that came from text."""

    def __post_init__(self) -> None:
        if self.world not in ("open", "closed"):
            raise ValueError(f"world must be 'open' or 'closed', not {self.world!r}")
        bad = [f for f in self.facts if not f.ground]
        if bad:
            raise ValueError(f"facts must be ground: {bad[:3]}")
        if self.world == "closed":
            if any(f.negated for f in self.facts):
                raise ValueError("a closed-world theory states only positive facts")
            if any(r.head.negated for r in self.rules):
                raise ValueError("a closed-world theory has only positive rule heads")

    @classmethod
    def of(cls, facts: Iterable[Atom], rules: Iterable[Rule], world: str = "open",
           names: Mapping[str, str] | None = None) -> Theory:
        return cls(frozenset(facts), tuple(rules), world, dict(names or {}))

    def constants(self) -> set[str]:
        out = {a for f in self.facts for a in f.args}
        for r in self.rules:
            for atom in (r.head, *r.body):
                out.update(a for a in atom.args if not is_var(a))
        return out


def unify(pattern: Atom, fact: Atom, theta: Mapping[str, str]) -> dict[str, str] | None:
    """Extend ``theta`` so that ``pattern`` matches the ground ``fact``, ignoring sign."""
    if pattern.pred != fact.pred or len(pattern.args) != len(fact.args):
        return None
    out = dict(theta)
    for p, f in zip(pattern.args, fact.args, strict=True):
        if is_var(p):
            seen = out.get(p)
            if seen is None:
                out[p] = f
            elif seen != f:
                return None
        elif p != f:
            return None
    return out


class FactIndex:
    """Ground atoms by (predicate, sign), for joins."""

    def __init__(self, atoms: Iterable[Atom] = ()) -> None:
        self._by: dict[tuple[str, bool], set[Atom]] = {}
        self._all: set[Atom] = set()
        for a in atoms:
            self.add(a)

    def add(self, atom: Atom) -> bool:
        if atom in self._all:
            return False
        self._all.add(atom)
        self._by.setdefault((atom.pred, atom.negated), set()).add(atom)
        return True

    def __contains__(self, atom: object) -> bool:
        return atom in self._all

    def __len__(self) -> int:
        return len(self._all)

    def __iter__(self) -> Iterator[Atom]:
        return iter(self._all)

    def candidates(self, pattern: Atom) -> set[Atom]:
        return self._by.get((pattern.pred, pattern.negated), set())
