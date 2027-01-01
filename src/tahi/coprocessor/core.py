"""The reasoning coprocessor: a working state that lasts for a request, and the
operations a language model (or a test harness) calls on it.

``retrieve``  copy the premises that can bear on a goal from memory into the state
``bind``      record which constant a mention in the question refers to
``infer``     forward-chain over the state's premises
``search``    goal-directed: run only the rules that can reach the goal
``verify``    check a proof step by step against the premises
``commit``    adopt a verified conclusion; refuses unverified ones
``edit``      change a premise; everything derived from the old premises is dropped
``encode``    hand the result back, as text (arm 4) or as slot vectors (arm 5)

The state is the shared interface between the parts: it holds only typed atoms,
rules and proofs, never model activations.
"""

from __future__ import annotations

import hashlib
import math
import time
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

from .executor import Answer, Proof, close, relevant_rules, solve
from .logic import Atom, Rule, Theory
from .verify import Verdict, verify


@dataclass
class Op:
    name: str
    detail: str
    ms: float


@dataclass
class WorkingState:
    request_id: str
    world: str = "open"
    goals: list[Atom] = field(default_factory=list)
    bindings: dict[str, str] = field(default_factory=dict)
    facts: set[Atom] = field(default_factory=set)
    rules: list[Rule] = field(default_factory=list)
    derived: dict[Atom, Proof] = field(default_factory=dict)
    committed: dict[Atom, Answer] = field(default_factory=dict)
    sentences: dict[object, str] = field(default_factory=dict)
    """Source sentence of a premise (fact or rule), for encoding proofs as text."""
    nouns: set[str] = field(default_factory=set)
    definite: set[str] = field(default_factory=set)
    version: int = 0
    trace: list[Op] = field(default_factory=list)

    def theory(self) -> Theory:
        return Theory.of(self.facts, self.rules, world=self.world)


class Coprocessor:
    def __init__(self) -> None:
        self.states: dict[str, WorkingState] = {}

    def open(self, request_id: str, world: str = "open") -> WorkingState:
        state = self.states.get(request_id)
        if state is None:
            state = self.states[request_id] = WorkingState(request_id, world)
        return state

    def close_request(self, request_id: str) -> None:
        self.states.pop(request_id, None)

    @staticmethod
    def _log(state: WorkingState, name: str, detail: str, t0: float) -> None:
        state.trace.append(Op(name, detail, (time.perf_counter() - t0) * 1000))

    # -- memory -> state -----------------------------------------------------------

    def load(self, state: WorkingState, theory: Theory,
             sentences: Mapping[object, str] | None = None) -> None:
        """Put a whole theory in the state (arms 1, 2 and 4 see every premise)."""
        t0 = time.perf_counter()
        state.facts |= set(theory.facts)
        state.rules.extend(r for r in theory.rules if r not in state.rules)
        state.sentences.update(sentences or {})
        state.derived.clear()
        state.version += 1
        self._log(state, "load", f"{len(theory.facts)} facts, {len(theory.rules)} rules", t0)

    def retrieve(self, state: WorkingState, memory: Theory, goal: Atom,
                 sentences: Mapping[object, str] | None = None) -> list[object]:
        """Copy in the rules that can reach the goal's predicate and the facts they
        could use. No inference: this is what arm 3 shows the model."""
        t0 = time.perf_counter()
        rules = relevant_rules(memory, goal)
        preds = {goal.pred} | {b.pred for r in rules for b in r.body}
        facts = [f for f in memory.facts if f.pred in preds]
        state.facts |= set(facts)
        state.rules.extend(r for r in rules if r not in state.rules)
        state.sentences.update(sentences or {})
        state.derived.clear()
        state.version += 1
        self._log(state, "retrieve", f"{len(facts)} facts, {len(rules)} rules for {goal}", t0)
        return [*facts, *rules]

    def bind(self, state: WorkingState, mentions: Mapping[str, str]) -> dict[str, str]:
        t0 = time.perf_counter()
        state.bindings.update({k.lower(): v for k, v in mentions.items()})
        self._log(state, "bind", ", ".join(f"{k}={v}" for k, v in mentions.items()), t0)
        return dict(state.bindings)

    # -- reasoning -----------------------------------------------------------------

    def infer(self, state: WorkingState) -> list[Atom]:
        t0 = time.perf_counter()
        closure = close(state.theory())
        new = {a: p for a, p in closure.proofs.items() if p.kind == "rule"}
        state.derived.update(new)
        self._log(state, "infer", f"{len(new)} derived in {closure.rounds} rounds", t0)
        return sorted(new)

    def search(self, state: WorkingState, goal: Atom) -> Answer:
        t0 = time.perf_counter()
        if goal not in state.goals:
            state.goals.append(goal)
        answer = solve(state.theory(), goal, goal_directed=True)
        if answer.proof is not None and answer.proof.kind == "rule":
            state.derived[answer.proof.conclusion] = answer.proof
        self._log(state, "search", f"{goal}: {answer.value}", t0)
        return answer

    def verify(self, state: WorkingState, proof: Proof) -> Verdict:
        t0 = time.perf_counter()
        verdict = verify(proof, state.theory())
        self._log(state, "verify", f"{proof.conclusion}: {'ok' if verdict.ok else 'rejected'}", t0)
        return verdict

    def commit(self, state: WorkingState, answer: Answer) -> bool:
        """Adopt an answer. A True or False answer must carry a proof that verifies;
        Unknown is committed as Unknown, with nothing to check."""
        t0 = time.perf_counter()
        if answer.value != "Unknown":
            if answer.proof is None or not verify(answer.proof, state.theory()).ok:
                self._log(state, "commit", f"refused {answer.query}", t0)
                return False
        state.committed[answer.query] = answer
        self._log(state, "commit", f"{answer.query} = {answer.value}", t0)
        return True

    def edit(self, state: WorkingState, remove: Iterable[Atom | Rule] = (),
             add: Iterable[Atom | Rule] = ()) -> None:
        """Change premises. Derived facts and committed answers no longer follow from
        the premises, so they are dropped rather than left to look current."""
        t0 = time.perf_counter()
        for item in remove:
            if isinstance(item, Rule):
                state.rules = [r for r in state.rules if r != item]
            else:
                state.facts.discard(item)
        for item in add:
            if isinstance(item, Rule):
                state.rules.append(item)
            else:
                state.facts.add(item)
        state.derived.clear()
        state.committed.clear()
        state.version += 1
        self._log(state, "edit", f"version {state.version}", t0)

    # -- state -> language ---------------------------------------------------------

    def encode(self, state: WorkingState, answer: Answer, form: str = "text",
               dim: int = 64) -> str | list[list[float]]:
        if form == "text":
            return encode_text(answer, state.sentences, state.nouns, state.definite)
        if form == "slots":
            return encode_slots(answer, dim)
        raise ValueError(f"unknown form {form!r}")


def say(atom: Atom, nouns: Iterable[str] = (), definite: Iterable[str] = ()) -> str:
    """Plain English for one atom, in the templates' own style."""
    definite = set(definite)

    def name(term: str) -> str:
        if term.startswith("?"):
            return "something"
        return f"the {term}" if term in definite else term.capitalize()

    subj = name(atom.args[0])
    if len(atom.args) == 1:
        article = "a " if atom.pred in set(nouns) else ""
        return f"{subj} is {'not ' if atom.negated else ''}{article}{atom.pred}"
    obj = name(atom.args[1])
    verb = atom.pred[:-2] if atom.pred.endswith("es") and atom.pred[-3] in "sxz" else atom.pred[:-1]
    return f"{subj} does not {verb} {obj}" if atom.negated else f"{subj} {atom.pred} {obj}"


def encode_text(answer: Answer, sentences: Mapping[object, str] | None = None,
                nouns: Iterable[str] = (), definite: Iterable[str] = ()) -> str:
    sentences = sentences or {}
    nouns, definite = set(nouns), set(definite)

    def sentence(atom: Atom) -> str:
        text = say(atom, nouns, definite)
        return text[0].upper() + text[1:] + "."

    lines = [f"Answer: {answer.value}."]
    if answer.proof is None:
        lines.append("Neither the statement nor its negation follows from the premises.")
        return "\n".join(lines)
    lines.append("Proof:")
    seen: set[Atom] = set()
    n = 0
    for leaf in answer.proof.leaves():
        if leaf.conclusion in seen:
            continue
        seen.add(leaf.conclusion)
        n += 1
        if leaf.kind == "premise":
            lines.append(f"{n}. {sentences.get(leaf.conclusion) or sentence(leaf.conclusion)} (given)")
        else:
            lines.append(f"{n}. {sentence(leaf.conclusion.positive())[:-1]} cannot be derived.")
    for step in answer.proof.steps():
        if step.conclusion in seen:
            continue
        seen.add(step.conclusion)
        n += 1
        rule = sentences.get(step.rule) or str(step.rule)
        lines.append(f"{n}. {sentence(step.conclusion)} (by: {rule})")
    return "\n".join(lines)


def _feature(token: str, dim: int) -> list[float]:
    raw = hashlib.sha256(token.encode("utf-8")).digest()
    vec = [(raw[i % len(raw)] / 127.5) - 1.0 for i in range(dim)]
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


def encode_slots(answer: Answer, dim: int = 64) -> list[list[float]]:
    """One vector per proof line: hashed features of predicate, arguments, sign and
    role. A fixed stand-in so arm 5's plumbing can be tested; the trained adapter
    that GCCA reads replaces it, and no result may be reported from this stub."""
    out = []
    lines = [(answer.query, "query")]
    if answer.proof is not None:
        lines += [(p.conclusion, p.kind) for p in answer.proof.leaves()]
        lines += [(p.conclusion, "rule") for p in answer.proof.steps()]
    for atom, role in lines:
        parts = [f"pred:{atom.pred}", f"role:{role}", f"neg:{atom.negated}", f"value:{answer.value}"]
        parts += [f"arg{i}:{a}" for i, a in enumerate(atom.args)]
        vecs = [_feature(p, dim) for p in parts]
        out.append([sum(col) / len(vecs) for col in zip(*vecs, strict=True)])
    return out
