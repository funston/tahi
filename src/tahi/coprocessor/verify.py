"""Check a proof step by step against a theory, without trusting whoever made it.

The checker does not run inference except for one case: an ``absent`` leaf in a
closed world says an atom cannot be derived, and the only way to check that is to
compute the closure. That closure is computed here, from the theory alone.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .executor import Proof, close
from .logic import Atom, Theory


@dataclass
class Verdict:
    ok: bool
    problems: list[str] = field(default_factory=list)
    steps: int = 0


def verify(proof: Proof, theory: Theory) -> Verdict:
    problems: list[str] = []
    rules = set(theory.rules)
    closure_cache: list = []

    def closure():
        if not closure_cache:
            closure_cache.append(close(theory).facts)
        return closure_cache[0]

    steps = 0

    def check(p: Proof) -> None:
        nonlocal steps
        if p.kind == "premise":
            if p.conclusion not in theory.facts:
                problems.append(f"{p.conclusion} is cited as given but is not a premise")
            return
        if p.kind == "absent":
            if theory.world != "closed":
                problems.append(f"{p.conclusion}: 'not derivable' is only valid in a closed world")
            elif not p.conclusion.negated:
                problems.append(f"{p.conclusion}: an absence leaf must be a negated atom")
            elif p.conclusion.positive() in closure():
                problems.append(f"{p.conclusion.positive()} is derivable, so its absence is false")
            return
        if p.kind != "rule":
            problems.append(f"unknown step kind {p.kind!r}")
            return
        steps += 1
        if p.rule not in rules:
            problems.append(f"step for {p.conclusion} uses a rule not in the theory: {p.rule}")
            return
        theta = dict(p.theta)
        if p.rule.head.substitute(theta) != p.conclusion:
            problems.append(f"rule head {p.rule.head} under {theta} is not {p.conclusion}")
        if len(p.children) != len(p.rule.body):
            problems.append(f"step for {p.conclusion} has {len(p.children)} supports, "
                            f"rule needs {len(p.rule.body)}")
            return
        for lit, child in zip(p.rule.body, p.children, strict=True):
            want = lit.substitute(theta)
            if not want.ground:
                problems.append(f"body literal {lit} is not ground under {theta}")
            elif child.conclusion != want:
                problems.append(f"support {child.conclusion} does not match {want}")
            check(child)

    check(proof)
    return Verdict(not problems, problems, steps)


def entails_by_proof(proof: Proof, theory: Theory, query: Atom) -> bool:
    """The proof verifies and concludes the query (or its negation, for a False answer)."""
    if proof.conclusion not in (query, query.negate()):
        return False
    return verify(proof, theory).ok


__all__ = ["Verdict", "entails_by_proof", "verify"]
