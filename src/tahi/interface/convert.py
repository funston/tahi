"""Between the draft reasoning-interface messages and ``tahi.coprocessor``.

The messages name every fact and rule by id. tahi does not: its facts are a set, and two
rules with the same logic are equal whatever they are called. So a ``Built`` theory keeps
its own id maps next to the tahi ``Theory``, and two ids may point at the same atom.

tahi writes a variable as ``?x``. The messages store ``x`` in ``Term.variable``.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from tahi.coprocessor.executor import Proof
from tahi.coprocessor.logic import Atom, Rule, Theory, is_var

from . import reasoning_pb2 as pb

MAX_ARITY = 2
WORLDS = {pb.OPEN: "open", pb.CLOSED: "closed"}
WEAK_ORIGINS = (pb.Provenance.TRANSLATED, pb.Provenance.MINED, pb.Provenance.ASSUMED)


class Unsupported(ValueError):
    """Well-formed, but outside what tahi handles (more than two arguments)."""


def atom_to_pb(atom: Atom) -> pb.Atom:
    terms = [pb.Term(variable=a[1:]) if is_var(a) else pb.Term(constant=a) for a in atom.args]
    return pb.Atom(predicate=atom.pred, args=terms, negated=atom.negated)


def atom_from_pb(message: pb.Atom) -> Atom:
    if not message.predicate:
        raise ValueError("an atom needs a predicate")
    args = []
    for term in message.args:
        kind = term.WhichOneof("kind")
        if kind == "variable" and term.variable:
            args.append("?" + term.variable)
        elif kind == "constant" and term.constant and not is_var(term.constant):
            args.append(term.constant)
        else:
            raise ValueError(f"{message.predicate}: a term must be a named constant or variable")
    if not args:
        raise ValueError(f"{message.predicate}: an atom needs one or two arguments")
    if len(args) > MAX_ARITY:
        raise Unsupported(f"{message.predicate}: {len(args)} arguments, tahi takes one or two")
    return Atom(message.predicate, tuple(args), message.negated)


def _vocabulary(signature: pb.Signature) -> tuple[dict[str, int], set[str]]:
    predicates = {p.name: len(p.arg_types) for p in signature.predicates}
    return predicates, {c.name for c in signature.constants}


def out_of_vocabulary(atoms: list[Atom], signature: pb.Signature) -> str:
    """The first name the signature does not allow, or ''. An empty list of predicates or
    constants allows any. Argument types are not checked: tahi does not type its terms."""
    predicates, constants = _vocabulary(signature)
    for atom in atoms:
        if predicates:
            if atom.pred not in predicates:
                return f"predicate {atom.pred!r} is not in the signature"
            if predicates[atom.pred] not in (0, len(atom.args)):
                return f"predicate {atom.pred!r} takes {predicates[atom.pred]} arguments"
        if constants:
            for a in atom.args:
                if not is_var(a) and a not in constants:
                    return f"constant {a!r} is not in the signature"
    return ""


@dataclass(frozen=True)
class Built:
    message: pb.Theory
    """Only the facts and rules that were accepted."""
    theory: Theory
    facts: dict[str, Atom]
    rules: dict[str, Rule]

    def provenance(self, item_id: str) -> pb.Provenance:
        for item in (*self.message.facts, *self.message.rules):
            if item.id == item_id:
                return item.provenance
        return pb.Provenance()

    def content_hash(self) -> str:
        """Protobuf bytes are not a stable hash input, so hash the text instead."""
        lines = sorted(f"{i}\t{a}" for i, a in self.facts.items())
        lines += sorted(f"{i}\t{r}" for i, r in self.rules.items())
        text = "\n".join([self.theory.world, *lines])
        return hashlib.sha256(text.encode("utf-8")).hexdigest()


def build(message: pb.Theory) -> tuple[Built | None, list[pb.Problem]]:
    """Check a theory item by item. Every item that is left out is named in the problems.
    The result is None only when the world is not given."""
    if message.world not in WORLDS:
        return None, [pb.Problem(message="world must be OPEN or CLOSED")]
    world = WORLDS[message.world]
    problems: list[pb.Problem] = []
    facts: dict[str, Atom] = {}
    rules: dict[str, Rule] = {}
    kept = pb.Theory(world=message.world, signature=message.signature)

    def check(item_id: str, atoms: list[Atom]) -> None:
        if not item_id:
            raise ValueError("no id")
        if item_id in facts or item_id in rules:
            raise ValueError("this id is already in use")
        bad = out_of_vocabulary(atoms, message.signature)
        if bad:
            raise ValueError(bad)

    for fact in message.facts:
        try:
            atom = atom_from_pb(fact.atom)
            check(fact.id, [atom])
            if not atom.ground:
                raise ValueError(f"a fact must not have variables: {atom}")
            if world == "closed" and atom.negated:
                raise ValueError("a closed-world theory states only positive facts")
        except ValueError as exc:
            problems.append(pb.Problem(item_id=fact.id, message=str(exc)))
            continue
        facts[fact.id] = atom
        kept.facts.append(fact)
    for rule in message.rules:
        try:
            head = atom_from_pb(rule.head)
            body = tuple(atom_from_pb(b) for b in rule.body)
            check(rule.id, [head, *body])
            if world == "closed" and head.negated:
                raise ValueError("a closed-world theory has only positive rule heads")
            made = Rule(head, body, name=rule.id)
        except ValueError as exc:
            problems.append(pb.Problem(item_id=rule.id, message=str(exc)))
            continue
        rules[rule.id] = made
        kept.rules.append(rule)
    theory = Theory.of(facts.values(), dict.fromkeys(rules.values()), world)
    return Built(kept, theory, facts, rules), problems


def theory_to_pb(theory: Theory) -> pb.Theory:
    """A tahi theory as a message. Facts get ids f1, f2, ... in sorted order; a rule keeps
    its name when that is unique. The source sentence, when tahi has it, goes in the quote."""
    out = pb.Theory(world=pb.CLOSED if theory.world == "closed" else pb.OPEN)
    for i, atom in enumerate(sorted(theory.facts), 1):
        out.facts.add(id=f"f{i}", atom=atom_to_pb(atom))
    used: set[str] = set()
    for i, rule in enumerate(theory.rules, 1):
        rid = rule.name if rule.name and rule.name not in used else f"r{i}"
        used.add(rid)
        made = out.rules.add(id=rid, head=atom_to_pb(rule.head),
                             body=[atom_to_pb(b) for b in rule.body])
        if rule.name in theory.names:
            made.provenance.quote = theory.names[rule.name]
    return out


def proof_to_pb(proof: Proof, built: Built, ref: pb.TheoryRef | None = None) -> pb.Proof:
    """A proof tree as numbered steps, premises first. A step that is used twice is
    listed once."""
    fact_id = {}
    for i in sorted(built.facts):
        fact_id.setdefault(built.facts[i], i)
    rule_id = {}
    for i in sorted(built.rules):
        rule_id.setdefault(built.rules[i], i)
    out = pb.Proof(theory=ref)
    index: dict[tuple[Atom, str], int] = {}

    def add(p: Proof) -> int:
        key = (p.conclusion, p.kind)
        if key in index:
            return index[key]
        supports = [add(c) for c in p.children]
        step = pb.ProofStep(conclusion=atom_to_pb(p.conclusion))
        if p.kind == "premise":
            step.fact_id = fact_id[p.conclusion]
        elif p.kind == "absent":
            step.absent.SetInParent()
        else:
            step.rule.rule_id = rule_id[p.rule]
            step.rule.supports.extend(supports)
            for var, const in p.theta:
                step.rule.bindings.add(variable=var[1:], constant=const)
        out.steps.append(step)
        index[key] = len(out.steps) - 1
        return index[key]

    add(proof)
    return out


def proof_from_pb(message: pb.Proof, built: Built) -> tuple[Proof | None, list[str]]:
    """Numbered steps back to a proof tree. This checks only what the tree cannot express
    (ids that exist, supports that point backwards); ``tahi.coprocessor.verify`` checks the
    logic."""
    problems: list[str] = []
    made: list[Proof | None] = []
    for i, step in enumerate(message.steps):
        made.append(None)
        try:
            conclusion = atom_from_pb(step.conclusion)
        except ValueError as exc:
            problems.append(f"step {i}: {exc}")
            continue
        why = step.WhichOneof("why")
        if why == "fact_id":
            if step.fact_id not in built.facts:
                problems.append(f"step {i}: no fact with id {step.fact_id!r}")
            elif built.facts[step.fact_id] != conclusion:
                problems.append(f"step {i}: fact {step.fact_id!r} is "
                                f"{built.facts[step.fact_id]}, not {conclusion}")
            else:
                made[i] = Proof(conclusion, "premise")
        elif why == "absent":
            made[i] = Proof(conclusion, "absent")
        elif why == "rule":
            rule = built.rules.get(step.rule.rule_id)
            if rule is None:
                problems.append(f"step {i}: no rule with id {step.rule.rule_id!r}")
                continue
            bad = [s for s in step.rule.supports if s >= i]
            if bad:
                problems.append(f"step {i}: supports {bad} do not point at earlier steps")
                continue
            children = [made[s] for s in step.rule.supports]
            if any(c is None for c in children):
                problems.append(f"step {i}: rests on a step that was rejected")
                continue
            theta = tuple(sorted(("?" + b.variable, b.constant) for b in step.rule.bindings))
            made[i] = Proof(conclusion, "rule", rule, theta, tuple(children))
        else:
            problems.append(f"step {i}: no reason given")
    if not made:
        problems.append("the proof has no steps")
    if problems or made[-1] is None:
        return None, problems
    return made[-1], problems


def sources(message: pb.Proof) -> list[str]:
    """Ids of the facts and rules a proof uses, in order of first use."""
    out: dict[str, None] = {}
    for step in message.steps:
        why = step.WhichOneof("why")
        if why == "fact_id":
            out[step.fact_id] = None
        elif why == "rule":
            out[step.rule.rule_id] = None
    return list(out)
