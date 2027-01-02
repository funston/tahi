from google.protobuf.internal import containers as _containers
from google.protobuf.internal import enum_type_wrapper as _enum_type_wrapper
from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from collections.abc import Iterable as _Iterable, Mapping as _Mapping
from typing import ClassVar as _ClassVar, Optional as _Optional, Union as _Union

DESCRIPTOR: _descriptor.FileDescriptor

class World(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    WORLD_UNSPECIFIED: _ClassVar[World]
    OPEN: _ClassVar[World]
    CLOSED: _ClassVar[World]

class Status(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    STATUS_UNSPECIFIED: _ClassVar[Status]
    TRUE: _ClassVar[Status]
    FALSE: _ClassVar[Status]
    UNKNOWN: _ClassVar[Status]

class UnknownReason(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    UNKNOWN_REASON_UNSPECIFIED: _ClassVar[UnknownReason]
    NOT_ENTAILED: _ClassVar[UnknownReason]
    LIMIT_REACHED: _ClassVar[UnknownReason]
    OUT_OF_VOCABULARY: _ClassVar[UnknownReason]
    UNSUPPORTED: _ClassVar[UnknownReason]

class SteerMode(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    STEER_MODE_UNSPECIFIED: _ClassVar[SteerMode]
    WRITE: _ClassVar[SteerMode]
    ASSERT: _ClassVar[SteerMode]
WORLD_UNSPECIFIED: World
OPEN: World
CLOSED: World
STATUS_UNSPECIFIED: Status
TRUE: Status
FALSE: Status
UNKNOWN: Status
UNKNOWN_REASON_UNSPECIFIED: UnknownReason
NOT_ENTAILED: UnknownReason
LIMIT_REACHED: UnknownReason
OUT_OF_VOCABULARY: UnknownReason
UNSUPPORTED: UnknownReason
STEER_MODE_UNSPECIFIED: SteerMode
WRITE: SteerMode
ASSERT: SteerMode

class Term(_message.Message):
    __slots__ = ("constant", "variable")
    CONSTANT_FIELD_NUMBER: _ClassVar[int]
    VARIABLE_FIELD_NUMBER: _ClassVar[int]
    constant: str
    variable: str
    def __init__(self, constant: _Optional[str] = ..., variable: _Optional[str] = ...) -> None: ...

class Atom(_message.Message):
    __slots__ = ("predicate", "args", "negated")
    PREDICATE_FIELD_NUMBER: _ClassVar[int]
    ARGS_FIELD_NUMBER: _ClassVar[int]
    NEGATED_FIELD_NUMBER: _ClassVar[int]
    predicate: str
    args: _containers.RepeatedCompositeFieldContainer[Term]
    negated: bool
    def __init__(self, predicate: _Optional[str] = ..., args: _Optional[_Iterable[_Union[Term, _Mapping]]] = ..., negated: _Optional[bool] = ...) -> None: ...

class Signature(_message.Message):
    __slots__ = ("predicates", "constants")
    class Predicate(_message.Message):
        __slots__ = ("name", "arg_types", "gloss")
        NAME_FIELD_NUMBER: _ClassVar[int]
        ARG_TYPES_FIELD_NUMBER: _ClassVar[int]
        GLOSS_FIELD_NUMBER: _ClassVar[int]
        name: str
        arg_types: _containers.RepeatedScalarFieldContainer[str]
        gloss: str
        def __init__(self, name: _Optional[str] = ..., arg_types: _Optional[_Iterable[str]] = ..., gloss: _Optional[str] = ...) -> None: ...
    class Constant(_message.Message):
        __slots__ = ("name", "type", "aliases")
        NAME_FIELD_NUMBER: _ClassVar[int]
        TYPE_FIELD_NUMBER: _ClassVar[int]
        ALIASES_FIELD_NUMBER: _ClassVar[int]
        name: str
        type: str
        aliases: _containers.RepeatedScalarFieldContainer[str]
        def __init__(self, name: _Optional[str] = ..., type: _Optional[str] = ..., aliases: _Optional[_Iterable[str]] = ...) -> None: ...
    PREDICATES_FIELD_NUMBER: _ClassVar[int]
    CONSTANTS_FIELD_NUMBER: _ClassVar[int]
    predicates: _containers.RepeatedCompositeFieldContainer[Signature.Predicate]
    constants: _containers.RepeatedCompositeFieldContainer[Signature.Constant]
    def __init__(self, predicates: _Optional[_Iterable[_Union[Signature.Predicate, _Mapping]]] = ..., constants: _Optional[_Iterable[_Union[Signature.Constant, _Mapping]]] = ...) -> None: ...

class Provenance(_message.Message):
    __slots__ = ("origin", "source_uri", "quote", "produced_by", "support", "predictions")
    class Origin(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
        __slots__ = ()
        ORIGIN_UNSPECIFIED: _ClassVar[Provenance.Origin]
        STATED: _ClassVar[Provenance.Origin]
        TRANSLATED: _ClassVar[Provenance.Origin]
        MINED: _ClassVar[Provenance.Origin]
        ASSUMED: _ClassVar[Provenance.Origin]
    ORIGIN_UNSPECIFIED: Provenance.Origin
    STATED: Provenance.Origin
    TRANSLATED: Provenance.Origin
    MINED: Provenance.Origin
    ASSUMED: Provenance.Origin
    ORIGIN_FIELD_NUMBER: _ClassVar[int]
    SOURCE_URI_FIELD_NUMBER: _ClassVar[int]
    QUOTE_FIELD_NUMBER: _ClassVar[int]
    PRODUCED_BY_FIELD_NUMBER: _ClassVar[int]
    SUPPORT_FIELD_NUMBER: _ClassVar[int]
    PREDICTIONS_FIELD_NUMBER: _ClassVar[int]
    origin: Provenance.Origin
    source_uri: str
    quote: str
    produced_by: str
    support: int
    predictions: int
    def __init__(self, origin: _Optional[_Union[Provenance.Origin, str]] = ..., source_uri: _Optional[str] = ..., quote: _Optional[str] = ..., produced_by: _Optional[str] = ..., support: _Optional[int] = ..., predictions: _Optional[int] = ...) -> None: ...

class Fact(_message.Message):
    __slots__ = ("id", "atom", "provenance")
    ID_FIELD_NUMBER: _ClassVar[int]
    ATOM_FIELD_NUMBER: _ClassVar[int]
    PROVENANCE_FIELD_NUMBER: _ClassVar[int]
    id: str
    atom: Atom
    provenance: Provenance
    def __init__(self, id: _Optional[str] = ..., atom: _Optional[_Union[Atom, _Mapping]] = ..., provenance: _Optional[_Union[Provenance, _Mapping]] = ...) -> None: ...

class Rule(_message.Message):
    __slots__ = ("id", "head", "body", "provenance")
    ID_FIELD_NUMBER: _ClassVar[int]
    HEAD_FIELD_NUMBER: _ClassVar[int]
    BODY_FIELD_NUMBER: _ClassVar[int]
    PROVENANCE_FIELD_NUMBER: _ClassVar[int]
    id: str
    head: Atom
    body: _containers.RepeatedCompositeFieldContainer[Atom]
    provenance: Provenance
    def __init__(self, id: _Optional[str] = ..., head: _Optional[_Union[Atom, _Mapping]] = ..., body: _Optional[_Iterable[_Union[Atom, _Mapping]]] = ..., provenance: _Optional[_Union[Provenance, _Mapping]] = ...) -> None: ...

class Theory(_message.Message):
    __slots__ = ("world", "facts", "rules", "signature")
    WORLD_FIELD_NUMBER: _ClassVar[int]
    FACTS_FIELD_NUMBER: _ClassVar[int]
    RULES_FIELD_NUMBER: _ClassVar[int]
    SIGNATURE_FIELD_NUMBER: _ClassVar[int]
    world: World
    facts: _containers.RepeatedCompositeFieldContainer[Fact]
    rules: _containers.RepeatedCompositeFieldContainer[Rule]
    signature: Signature
    def __init__(self, world: _Optional[_Union[World, str]] = ..., facts: _Optional[_Iterable[_Union[Fact, _Mapping]]] = ..., rules: _Optional[_Iterable[_Union[Rule, _Mapping]]] = ..., signature: _Optional[_Union[Signature, _Mapping]] = ...) -> None: ...

class TheoryRef(_message.Message):
    __slots__ = ("theory_id", "version", "content_hash")
    THEORY_ID_FIELD_NUMBER: _ClassVar[int]
    VERSION_FIELD_NUMBER: _ClassVar[int]
    CONTENT_HASH_FIELD_NUMBER: _ClassVar[int]
    theory_id: str
    version: int
    content_hash: str
    def __init__(self, theory_id: _Optional[str] = ..., version: _Optional[int] = ..., content_hash: _Optional[str] = ...) -> None: ...

class Binding(_message.Message):
    __slots__ = ("variable", "constant")
    VARIABLE_FIELD_NUMBER: _ClassVar[int]
    CONSTANT_FIELD_NUMBER: _ClassVar[int]
    variable: str
    constant: str
    def __init__(self, variable: _Optional[str] = ..., constant: _Optional[str] = ...) -> None: ...

class ProofStep(_message.Message):
    __slots__ = ("conclusion", "fact_id", "rule", "absent")
    CONCLUSION_FIELD_NUMBER: _ClassVar[int]
    FACT_ID_FIELD_NUMBER: _ClassVar[int]
    RULE_FIELD_NUMBER: _ClassVar[int]
    ABSENT_FIELD_NUMBER: _ClassVar[int]
    conclusion: Atom
    fact_id: str
    rule: RuleStep
    absent: Absence
    def __init__(self, conclusion: _Optional[_Union[Atom, _Mapping]] = ..., fact_id: _Optional[str] = ..., rule: _Optional[_Union[RuleStep, _Mapping]] = ..., absent: _Optional[_Union[Absence, _Mapping]] = ...) -> None: ...

class RuleStep(_message.Message):
    __slots__ = ("rule_id", "bindings", "supports")
    RULE_ID_FIELD_NUMBER: _ClassVar[int]
    BINDINGS_FIELD_NUMBER: _ClassVar[int]
    SUPPORTS_FIELD_NUMBER: _ClassVar[int]
    rule_id: str
    bindings: _containers.RepeatedCompositeFieldContainer[Binding]
    supports: _containers.RepeatedScalarFieldContainer[int]
    def __init__(self, rule_id: _Optional[str] = ..., bindings: _Optional[_Iterable[_Union[Binding, _Mapping]]] = ..., supports: _Optional[_Iterable[int]] = ...) -> None: ...

class Absence(_message.Message):
    __slots__ = ()
    def __init__(self) -> None: ...

class Proof(_message.Message):
    __slots__ = ("theory", "steps")
    THEORY_FIELD_NUMBER: _ClassVar[int]
    STEPS_FIELD_NUMBER: _ClassVar[int]
    theory: TheoryRef
    steps: _containers.RepeatedCompositeFieldContainer[ProofStep]
    def __init__(self, theory: _Optional[_Union[TheoryRef, _Mapping]] = ..., steps: _Optional[_Iterable[_Union[ProofStep, _Mapping]]] = ...) -> None: ...

class Answer(_message.Message):
    __slots__ = ("query", "status", "unknown_reason", "proof", "bindings", "contradiction")
    QUERY_FIELD_NUMBER: _ClassVar[int]
    STATUS_FIELD_NUMBER: _ClassVar[int]
    UNKNOWN_REASON_FIELD_NUMBER: _ClassVar[int]
    PROOF_FIELD_NUMBER: _ClassVar[int]
    BINDINGS_FIELD_NUMBER: _ClassVar[int]
    CONTRADICTION_FIELD_NUMBER: _ClassVar[int]
    query: Atom
    status: Status
    unknown_reason: UnknownReason
    proof: Proof
    bindings: _containers.RepeatedCompositeFieldContainer[Binding]
    contradiction: bool
    def __init__(self, query: _Optional[_Union[Atom, _Mapping]] = ..., status: _Optional[_Union[Status, str]] = ..., unknown_reason: _Optional[_Union[UnknownReason, str]] = ..., proof: _Optional[_Union[Proof, _Mapping]] = ..., bindings: _Optional[_Iterable[_Union[Binding, _Mapping]]] = ..., contradiction: _Optional[bool] = ...) -> None: ...

class DescribeRequest(_message.Message):
    __slots__ = ()
    def __init__(self) -> None: ...

class Capabilities(_message.Message):
    __slots__ = ("name", "version", "worlds", "max_arity", "negation", "variable_queries", "steering", "memory")
    NAME_FIELD_NUMBER: _ClassVar[int]
    VERSION_FIELD_NUMBER: _ClassVar[int]
    WORLDS_FIELD_NUMBER: _ClassVar[int]
    MAX_ARITY_FIELD_NUMBER: _ClassVar[int]
    NEGATION_FIELD_NUMBER: _ClassVar[int]
    VARIABLE_QUERIES_FIELD_NUMBER: _ClassVar[int]
    STEERING_FIELD_NUMBER: _ClassVar[int]
    MEMORY_FIELD_NUMBER: _ClassVar[int]
    name: str
    version: str
    worlds: _containers.RepeatedScalarFieldContainer[World]
    max_arity: int
    negation: bool
    variable_queries: bool
    steering: bool
    memory: bool
    def __init__(self, name: _Optional[str] = ..., version: _Optional[str] = ..., worlds: _Optional[_Iterable[_Union[World, str]]] = ..., max_arity: _Optional[int] = ..., negation: _Optional[bool] = ..., variable_queries: _Optional[bool] = ..., steering: _Optional[bool] = ..., memory: _Optional[bool] = ...) -> None: ...

class LoadRequest(_message.Message):
    __slots__ = ("theory",)
    THEORY_FIELD_NUMBER: _ClassVar[int]
    theory: Theory
    def __init__(self, theory: _Optional[_Union[Theory, _Mapping]] = ...) -> None: ...

class Problem(_message.Message):
    __slots__ = ("item_id", "message")
    ITEM_ID_FIELD_NUMBER: _ClassVar[int]
    MESSAGE_FIELD_NUMBER: _ClassVar[int]
    item_id: str
    message: str
    def __init__(self, item_id: _Optional[str] = ..., message: _Optional[str] = ...) -> None: ...

class LoadResponse(_message.Message):
    __slots__ = ("theory", "rejected")
    THEORY_FIELD_NUMBER: _ClassVar[int]
    REJECTED_FIELD_NUMBER: _ClassVar[int]
    theory: TheoryRef
    rejected: _containers.RepeatedCompositeFieldContainer[Problem]
    def __init__(self, theory: _Optional[_Union[TheoryRef, _Mapping]] = ..., rejected: _Optional[_Iterable[_Union[Problem, _Mapping]]] = ...) -> None: ...

class EditRequest(_message.Message):
    __slots__ = ("theory", "remove_ids", "add_facts", "add_rules")
    THEORY_FIELD_NUMBER: _ClassVar[int]
    REMOVE_IDS_FIELD_NUMBER: _ClassVar[int]
    ADD_FACTS_FIELD_NUMBER: _ClassVar[int]
    ADD_RULES_FIELD_NUMBER: _ClassVar[int]
    theory: TheoryRef
    remove_ids: _containers.RepeatedScalarFieldContainer[str]
    add_facts: _containers.RepeatedCompositeFieldContainer[Fact]
    add_rules: _containers.RepeatedCompositeFieldContainer[Rule]
    def __init__(self, theory: _Optional[_Union[TheoryRef, _Mapping]] = ..., remove_ids: _Optional[_Iterable[str]] = ..., add_facts: _Optional[_Iterable[_Union[Fact, _Mapping]]] = ..., add_rules: _Optional[_Iterable[_Union[Rule, _Mapping]]] = ...) -> None: ...

class Limits(_message.Message):
    __slots__ = ("max_answers", "max_ms")
    MAX_ANSWERS_FIELD_NUMBER: _ClassVar[int]
    MAX_MS_FIELD_NUMBER: _ClassVar[int]
    max_answers: int
    max_ms: int
    def __init__(self, max_answers: _Optional[int] = ..., max_ms: _Optional[int] = ...) -> None: ...

class SolveRequest(_message.Message):
    __slots__ = ("theory", "query", "limits")
    THEORY_FIELD_NUMBER: _ClassVar[int]
    QUERY_FIELD_NUMBER: _ClassVar[int]
    LIMITS_FIELD_NUMBER: _ClassVar[int]
    theory: TheoryRef
    query: Atom
    limits: Limits
    def __init__(self, theory: _Optional[_Union[TheoryRef, _Mapping]] = ..., query: _Optional[_Union[Atom, _Mapping]] = ..., limits: _Optional[_Union[Limits, _Mapping]] = ...) -> None: ...

class SolveResponse(_message.Message):
    __slots__ = ("answers", "complete")
    ANSWERS_FIELD_NUMBER: _ClassVar[int]
    COMPLETE_FIELD_NUMBER: _ClassVar[int]
    answers: _containers.RepeatedCompositeFieldContainer[Answer]
    complete: bool
    def __init__(self, answers: _Optional[_Iterable[_Union[Answer, _Mapping]]] = ..., complete: _Optional[bool] = ...) -> None: ...

class VerifyRequest(_message.Message):
    __slots__ = ("proof", "theory")
    PROOF_FIELD_NUMBER: _ClassVar[int]
    THEORY_FIELD_NUMBER: _ClassVar[int]
    proof: Proof
    theory: Theory
    def __init__(self, proof: _Optional[_Union[Proof, _Mapping]] = ..., theory: _Optional[_Union[Theory, _Mapping]] = ...) -> None: ...

class Verdict(_message.Message):
    __slots__ = ("ok", "problems", "weakest_sources")
    OK_FIELD_NUMBER: _ClassVar[int]
    PROBLEMS_FIELD_NUMBER: _ClassVar[int]
    WEAKEST_SOURCES_FIELD_NUMBER: _ClassVar[int]
    ok: bool
    problems: _containers.RepeatedScalarFieldContainer[str]
    weakest_sources: _containers.RepeatedScalarFieldContainer[str]
    def __init__(self, ok: _Optional[bool] = ..., problems: _Optional[_Iterable[str]] = ..., weakest_sources: _Optional[_Iterable[str]] = ...) -> None: ...

class Record(_message.Message):
    __slots__ = ("id", "text", "fact", "rule", "provenance")
    ID_FIELD_NUMBER: _ClassVar[int]
    TEXT_FIELD_NUMBER: _ClassVar[int]
    FACT_FIELD_NUMBER: _ClassVar[int]
    RULE_FIELD_NUMBER: _ClassVar[int]
    PROVENANCE_FIELD_NUMBER: _ClassVar[int]
    id: str
    text: str
    fact: Fact
    rule: Rule
    provenance: Provenance
    def __init__(self, id: _Optional[str] = ..., text: _Optional[str] = ..., fact: _Optional[_Union[Fact, _Mapping]] = ..., rule: _Optional[_Union[Rule, _Mapping]] = ..., provenance: _Optional[_Union[Provenance, _Mapping]] = ...) -> None: ...

class StoreRequest(_message.Message):
    __slots__ = ("memory", "world", "records")
    MEMORY_FIELD_NUMBER: _ClassVar[int]
    WORLD_FIELD_NUMBER: _ClassVar[int]
    RECORDS_FIELD_NUMBER: _ClassVar[int]
    memory: TheoryRef
    world: World
    records: _containers.RepeatedCompositeFieldContainer[Record]
    def __init__(self, memory: _Optional[_Union[TheoryRef, _Mapping]] = ..., world: _Optional[_Union[World, str]] = ..., records: _Optional[_Iterable[_Union[Record, _Mapping]]] = ...) -> None: ...

class StoreResponse(_message.Message):
    __slots__ = ("memory", "stored", "rejected")
    MEMORY_FIELD_NUMBER: _ClassVar[int]
    STORED_FIELD_NUMBER: _ClassVar[int]
    REJECTED_FIELD_NUMBER: _ClassVar[int]
    memory: TheoryRef
    stored: _containers.RepeatedScalarFieldContainer[str]
    rejected: _containers.RepeatedCompositeFieldContainer[Problem]
    def __init__(self, memory: _Optional[_Union[TheoryRef, _Mapping]] = ..., stored: _Optional[_Iterable[str]] = ..., rejected: _Optional[_Iterable[_Union[Problem, _Mapping]]] = ...) -> None: ...

class RecallRequest(_message.Message):
    __slots__ = ("memory", "text", "pattern", "max_records")
    MEMORY_FIELD_NUMBER: _ClassVar[int]
    TEXT_FIELD_NUMBER: _ClassVar[int]
    PATTERN_FIELD_NUMBER: _ClassVar[int]
    MAX_RECORDS_FIELD_NUMBER: _ClassVar[int]
    memory: TheoryRef
    text: str
    pattern: Atom
    max_records: int
    def __init__(self, memory: _Optional[_Union[TheoryRef, _Mapping]] = ..., text: _Optional[str] = ..., pattern: _Optional[_Union[Atom, _Mapping]] = ..., max_records: _Optional[int] = ...) -> None: ...

class Recalled(_message.Message):
    __slots__ = ("record", "score")
    RECORD_FIELD_NUMBER: _ClassVar[int]
    SCORE_FIELD_NUMBER: _ClassVar[int]
    record: Record
    score: float
    def __init__(self, record: _Optional[_Union[Record, _Mapping]] = ..., score: _Optional[float] = ...) -> None: ...

class RecallResponse(_message.Message):
    __slots__ = ("records", "complete")
    RECORDS_FIELD_NUMBER: _ClassVar[int]
    COMPLETE_FIELD_NUMBER: _ClassVar[int]
    records: _containers.RepeatedCompositeFieldContainer[Recalled]
    complete: bool
    def __init__(self, records: _Optional[_Iterable[_Union[Recalled, _Mapping]]] = ..., complete: _Optional[bool] = ...) -> None: ...

class ForgetRequest(_message.Message):
    __slots__ = ("memory", "ids")
    MEMORY_FIELD_NUMBER: _ClassVar[int]
    IDS_FIELD_NUMBER: _ClassVar[int]
    memory: TheoryRef
    ids: _containers.RepeatedScalarFieldContainer[str]
    def __init__(self, memory: _Optional[_Union[TheoryRef, _Mapping]] = ..., ids: _Optional[_Iterable[str]] = ...) -> None: ...

class ForgetResponse(_message.Message):
    __slots__ = ("memory", "forgotten", "rejected")
    MEMORY_FIELD_NUMBER: _ClassVar[int]
    FORGOTTEN_FIELD_NUMBER: _ClassVar[int]
    REJECTED_FIELD_NUMBER: _ClassVar[int]
    memory: TheoryRef
    forgotten: _containers.RepeatedScalarFieldContainer[str]
    rejected: _containers.RepeatedCompositeFieldContainer[Problem]
    def __init__(self, memory: _Optional[_Union[TheoryRef, _Mapping]] = ..., forgotten: _Optional[_Iterable[str]] = ..., rejected: _Optional[_Iterable[_Union[Problem, _Mapping]]] = ...) -> None: ...

class AdmissibleRequest(_message.Message):
    __slots__ = ("theory", "mode", "pattern", "limits")
    THEORY_FIELD_NUMBER: _ClassVar[int]
    MODE_FIELD_NUMBER: _ClassVar[int]
    PATTERN_FIELD_NUMBER: _ClassVar[int]
    LIMITS_FIELD_NUMBER: _ClassVar[int]
    theory: TheoryRef
    mode: SteerMode
    pattern: Atom
    limits: Limits
    def __init__(self, theory: _Optional[_Union[TheoryRef, _Mapping]] = ..., mode: _Optional[_Union[SteerMode, str]] = ..., pattern: _Optional[_Union[Atom, _Mapping]] = ..., limits: _Optional[_Union[Limits, _Mapping]] = ...) -> None: ...

class Choice(_message.Message):
    __slots__ = ("text", "atom", "status")
    TEXT_FIELD_NUMBER: _ClassVar[int]
    ATOM_FIELD_NUMBER: _ClassVar[int]
    STATUS_FIELD_NUMBER: _ClassVar[int]
    text: str
    atom: Atom
    status: Status
    def __init__(self, text: _Optional[str] = ..., atom: _Optional[_Union[Atom, _Mapping]] = ..., status: _Optional[_Union[Status, str]] = ...) -> None: ...

class AdmissibleResponse(_message.Message):
    __slots__ = ("choices", "grammar", "complete", "abstain_text")
    CHOICES_FIELD_NUMBER: _ClassVar[int]
    GRAMMAR_FIELD_NUMBER: _ClassVar[int]
    COMPLETE_FIELD_NUMBER: _ClassVar[int]
    ABSTAIN_TEXT_FIELD_NUMBER: _ClassVar[int]
    choices: ChoiceList
    grammar: str
    complete: bool
    abstain_text: str
    def __init__(self, choices: _Optional[_Union[ChoiceList, _Mapping]] = ..., grammar: _Optional[str] = ..., complete: _Optional[bool] = ..., abstain_text: _Optional[str] = ...) -> None: ...

class ChoiceList(_message.Message):
    __slots__ = ("choices",)
    CHOICES_FIELD_NUMBER: _ClassVar[int]
    choices: _containers.RepeatedCompositeFieldContainer[Choice]
    def __init__(self, choices: _Optional[_Iterable[_Union[Choice, _Mapping]]] = ...) -> None: ...

class CommitRequest(_message.Message):
    __slots__ = ("theory", "mode", "text")
    THEORY_FIELD_NUMBER: _ClassVar[int]
    MODE_FIELD_NUMBER: _ClassVar[int]
    TEXT_FIELD_NUMBER: _ClassVar[int]
    theory: TheoryRef
    mode: SteerMode
    text: str
    def __init__(self, theory: _Optional[_Union[TheoryRef, _Mapping]] = ..., mode: _Optional[_Union[SteerMode, str]] = ..., text: _Optional[str] = ...) -> None: ...

class CommitResponse(_message.Message):
    __slots__ = ("answer", "loaded")
    ANSWER_FIELD_NUMBER: _ClassVar[int]
    LOADED_FIELD_NUMBER: _ClassVar[int]
    answer: Answer
    loaded: LoadResponse
    def __init__(self, answer: _Optional[_Union[Answer, _Mapping]] = ..., loaded: _Optional[_Union[LoadResponse, _Mapping]] = ...) -> None: ...
