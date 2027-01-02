"""Level 1 of the draft reasoning interface: tahi's reasoner behind the ``Reasoner`` calls.

Plain Python over the messages, no transport. Four rules hold for every call:

1. A TRUE or FALSE answer carries a proof. UNKNOWN carries a reason and no proof.
2. Load and Edit make a new version and never change an old one. A proof names its version.
3. Nothing is dropped silently: every rejected fact or rule is listed.
4. A valid proof means "follows from these facts", not "is true". Verify names the facts and
   rules in the proof that a model translated, that were mined, or that were assumed.
"""

from __future__ import annotations

import threading
import uuid
from importlib.metadata import PackageNotFoundError, version

from tahi.coprocessor.executor import Closure, NotStratified, close, relevant_rules
from tahi.coprocessor.logic import Atom, unify
from tahi.coprocessor.verify import verify as check_proof

from . import reasoning_pb2 as pb
from .convert import (MAX_ARITY, WEAK_ORIGINS, Built, Unsupported, atom_from_pb, atom_to_pb,
                      build, out_of_vocabulary, proof_from_pb, proof_to_pb, sources)

DEFAULT_MAX_ANSWERS = 100
STATUS = {"True": pb.TRUE, "False": pb.FALSE, "Unknown": pb.UNKNOWN}


class UnknownTheory(KeyError):
    """The caller passed a TheoryRef this server did not mint, or one whose hash differs."""


def _within(fn, max_ms: int):
    """Run ``fn``, giving up after ``max_ms`` (0 = no limit)."""
    if not max_ms:
        return fn()
    box: list = []

    def work() -> None:
        try:
            box.append((True, fn()))
        except Exception as exc:  # re-raised in the caller below
            box.append((False, exc))

    # ponytail: an abandoned search keeps its thread busy until it finishes. Run the
    # search in a subprocess that can be killed if runaway searches become a problem.
    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    thread.join(max_ms / 1000)
    if not box:
        raise TimeoutError
    ok, value = box[0]
    if not ok:
        raise value
    return value


class Reasoner:
    def __init__(self, max_rounds: int = 1000) -> None:
        self.max_rounds = max_rounds
        self._versions: dict[tuple[str, int], tuple[pb.TheoryRef, Built]] = {}

    # ---- versions ----

    def _mint(self, theory_id: str, number: int, built: Built) -> pb.TheoryRef:
        ref = pb.TheoryRef(theory_id=theory_id, version=number, content_hash=built.content_hash())
        self._versions[(theory_id, number)] = (ref, built)
        return ref

    def _get(self, ref: pb.TheoryRef) -> tuple[pb.TheoryRef, Built]:
        found = self._versions.get((ref.theory_id, ref.version))
        if found is None:
            raise UnknownTheory(f"no theory {ref.theory_id!r} version {ref.version}")
        if ref.content_hash and ref.content_hash != found[0].content_hash:
            raise UnknownTheory(f"theory {ref.theory_id!r} version {ref.version} has a "
                                "different content hash")
        return found

    # ---- calls ----

    def describe(self, request: pb.DescribeRequest | None = None) -> pb.Capabilities:
        try:
            tahi_version = version("tahi")
        except PackageNotFoundError:
            tahi_version = "unknown"
        return pb.Capabilities(name="tahi", version=tahi_version, worlds=[pb.OPEN, pb.CLOSED],
                               max_arity=MAX_ARITY, negation=True, variable_queries=True,
                               steering=False)

    def load(self, request: pb.LoadRequest) -> pb.LoadResponse:
        built, problems = build(request.theory)
        if built is None:
            return pb.LoadResponse(rejected=problems)
        return pb.LoadResponse(theory=self._mint(uuid.uuid4().hex, 1, built), rejected=problems)

    def edit(self, request: pb.EditRequest) -> pb.LoadResponse:
        ref, old = self._get(request.theory)
        gone = set(request.remove_ids)
        missing = [pb.Problem(item_id=i, message="no fact or rule with this id to remove")
                   for i in sorted(gone - old.facts.keys() - old.rules.keys())]
        changed = pb.Theory(world=old.message.world, signature=old.message.signature)
        changed.facts.extend(f for f in old.message.facts if f.id not in gone)
        changed.rules.extend(r for r in old.message.rules if r.id not in gone)
        changed.facts.extend(request.add_facts)
        changed.rules.extend(request.add_rules)
        built, problems = build(changed)
        return pb.LoadResponse(theory=self._mint(ref.theory_id, ref.version + 1, built),
                               rejected=[*missing, *problems])

    def solve(self, request: pb.SolveRequest) -> pb.SolveResponse:
        ref, built = self._get(request.theory)

        def unknown(reason: int, complete: bool = True) -> pb.SolveResponse:
            answer = pb.Answer(query=request.query, status=pb.UNKNOWN, unknown_reason=reason)
            return pb.SolveResponse(answers=[answer], complete=complete)

        try:
            query = atom_from_pb(request.query)
        except ValueError:  # malformed, or more arguments than tahi takes
            return unknown(pb.UNSUPPORTED)
        signature = built.message.signature
        if (signature.predicates or signature.constants) and out_of_vocabulary([query], signature):
            return unknown(pb.OUT_OF_VOCABULARY)
        closed = built.theory.world == "closed"
        if closed and query.negated and not query.ground:
            return unknown(pb.UNSUPPORTED)
        try:
            closure: Closure = _within(
                lambda: close(built.theory, relevant_rules(built.theory, query), self.max_rounds),
                request.limits.max_ms)
        except NotStratified:
            return unknown(pb.UNSUPPORTED)
        except TimeoutError:
            return unknown(pb.LIMIT_REACHED, complete=False)
        if closure.rounds >= self.max_rounds:
            # The search was cut short (or ended exactly on its last allowed round, which
            # close() does not tell apart). What it found so far cannot be trusted either:
            # in a closed world "not derivable" may only mean "not derived yet".
            return unknown(pb.LIMIT_REACHED, complete=False)

        def answer(ground: Atom, theta: dict[str, str]) -> pb.Answer:
            got = closure.answer(ground)
            out = pb.Answer(query=atom_to_pb(ground), status=STATUS[got.value],
                            contradiction=got.contradiction)
            if got.proof is None:
                out.unknown_reason = pb.NOT_ENTAILED
            else:
                out.proof.CopyFrom(proof_to_pb(got.proof, built, ref))
            for var, const in sorted(theta.items()):
                out.bindings.add(variable=var[1:], constant=const)
            return out

        if query.ground:
            return pb.SolveResponse(answers=[answer(query, {})], complete=True)
        matches = sorted(f for f in closure.facts.candidates(query)
                         if unify(query, f, {}) is not None)
        if not matches:
            return pb.SolveResponse(complete=True) if closed else unknown(pb.NOT_ENTAILED)
        cap = request.limits.max_answers or DEFAULT_MAX_ANSWERS
        return pb.SolveResponse(answers=[answer(f, unify(query, f, {})) for f in matches[:cap]],
                                complete=len(matches) <= cap)

    def verify(self, request: pb.VerifyRequest) -> pb.Verdict:
        if request.HasField("theory"):
            built, problems = build(request.theory)
            if problems:
                return pb.Verdict(ok=False, problems=[
                    f"theory: {p.item_id or 'world'}: {p.message}" for p in problems])
        else:
            try:
                _, built = self._get(request.proof.theory)
            except UnknownTheory as exc:
                return pb.Verdict(ok=False, problems=[str(exc.args[0])])
        proof, problems = proof_from_pb(request.proof, built)
        if proof is None:
            return pb.Verdict(ok=False, problems=problems)
        try:
            verdict = check_proof(proof, built.theory)
        except NotStratified as exc:
            return pb.Verdict(ok=False, problems=[f"unsupported theory: {exc}"])
        weakest = [i for i in sources(request.proof)
                   if built.provenance(i).origin in WEAK_ORIGINS]
        return pb.Verdict(ok=verdict.ok, problems=verdict.problems, weakest_sources=weakest)
