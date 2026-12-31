"""
Typed Ontology Schemas for TAHI World Models.

Provides explicit, domain-enforced ontologies governing node types, relation types,
and valid traversal paths. Prevents noisy or arbitrary edge expansion by ensuring
that graph traversal strictly follows legal ontology paths.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .rule_miner import RuleSet


@dataclass(frozen=True)
class Axiom:
    """A rule about the ontology's relations, read off the data.

    `kind` is one of symmetric, inverse, subproperty, chain or functional. For
    `relation` R and `others` S (and T): symmetric means R(x,y) implies R(y,x);
    inverse means S(y,x) implies R(x,y); subproperty means S(x,y) implies R(x,y);
    chain means S(x,a), T(a,y) implies R(x,y), so a chain of R with itself is
    transitivity; functional means x has at most one R.
    """

    kind: str
    relation: str
    others: tuple[str, ...]
    support: int
    trials: int

    @property
    def rate(self) -> float:
        return self.support / self.trials if self.trials else 0.0


@dataclass
class OntologySchema:
    domain: str
    allowed_node_types: set[str] = field(default_factory=set)
    allowed_relation_triples: set[tuple[str, str, str]] = field(default_factory=set)  # (src_type, rel, dst_type)
    evidence_node_types: set[str] = field(default_factory=set)
    traversal_seed_types: set[str] = field(default_factory=set)
    axioms: list[Axiom] = field(default_factory=list)
    """Learned rules about relations. Empty for a hand-written schema."""

    def validate_node(self, node_id: str, attrs: dict) -> bool:
        """Return True if node attrs conform to allowed node types."""
        ntype = attrs.get("type", "concept")
        if self.allowed_node_types and ntype not in self.allowed_node_types:
            return False
        return True

    def validate_relation(self, src_type: str, rel_type: str, dst_type: str) -> bool:
        """Return True if the relation (src_type, rel_type, dst_type) is permitted by ontology."""
        if not self.allowed_relation_triples:
            return True  # Permissive default if schema specifies no restriction
        return (src_type, rel_type, dst_type) in self.allowed_relation_triples or (dst_type, rel_type, src_type) in self.allowed_relation_triples


def learn_ontology(
    world_model,
    rules: RuleSet | None = None,
    *,
    min_share: float = 0.01,
    min_rate: float = 0.9,
    min_support: int = 5,
) -> OntologySchema:
    """Draft an ontology from a graph instead of writing one by hand.

    Type signatures come from counting which node types each relation joins. A
    signature is kept when it covers at least `min_share` of that relation's
    edges, so one mis-typed node in a large graph does not become a legal
    pattern. Axioms come from mined rules that hold for at least `min_rate` of
    their cases, with at least `min_support` confirming edges.

    The result is a draft for a person to review. It describes the data it was
    given: a relation that happens to be one-to-one in this graph is reported as
    functional, whether or not the domain requires it.
    """
    def node_type(node_id: str) -> str:
        return world_model.nodes.get(node_id, {}).get("type", "concept")

    signatures: dict[str, Counter] = defaultdict(Counter)
    targets: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    for src, rel, dst, *_ in world_model.edges:
        signatures[rel][(node_type(src), rel, node_type(dst))] += 1
        targets[rel][src].add(dst)

    allowed = {
        sig
        for counts in signatures.values()
        for sig, n in counts.items()
        if n >= min_share * sum(counts.values())
    }

    axioms = []
    for rel, by_source in targets.items():
        single = sum(len(found) == 1 for found in by_source.values())
        axioms.append(Axiom("functional", rel, (), single, len(by_source)))
    for rule in rules or ():
        axiom = _axiom_from_rule(rule)
        if axiom:
            axioms.append(axiom)
    axioms = [a for a in axioms if a.support >= min_support and a.rate >= min_rate]
    axioms.sort(key=lambda a: (a.kind, a.relation, a.others))

    return OntologySchema(
        domain=world_model.domain,
        allowed_node_types={node_type(n) for n in world_model.nodes},
        allowed_relation_triples=allowed,
        axioms=axioms,
    )


def _axiom_from_rule(rule) -> Axiom | None:
    """The ontology axiom a cyclic rule states, if it states one."""
    if not rule.cyclic:
        return None
    names = tuple(rel for rel, _back in rule.body)
    directions = [back for _rel, back in rule.body]
    if len(names) == 1:
        if directions[0]:
            kind = "symmetric" if names[0] == rule.head else "inverse"
        else:
            kind = "subproperty"
        others = () if kind == "symmetric" else names
        return Axiom(kind, rule.head, others, rule.support, rule.predictions)
    if len(names) == 2 and not any(directions):
        return Axiom("chain", rule.head, names, rule.support, rule.predictions)
    return None


def get_default_enterprise_rag_ontology() -> OntologySchema:
    """Standard Enterprise RAG ontology schema."""
    return OntologySchema(
        domain="enterprise_rag",
        allowed_node_types={"document", "entity", "project", "topic", "person", "location"},
        allowed_relation_triples={
            ("document", "MENTIONS", "entity"),
            ("document", "MENTIONS", "project"),
            ("document", "MENTIONS", "topic"),
            ("project", "HAS_DOC", "document"),
            ("topic", "COVERS", "document"),
            ("entity", "RELATED_TO", "entity"),
            ("project", "RELATED_TO", "project"),
        },
        evidence_node_types={"document"},
        traversal_seed_types={"entity", "project", "topic", "person", "location"},
    )
