"""A separate reasoning part for tahi: exact inference with proofs, over a working
state that lasts for one request. See benchmarks/PREREGISTRATION_reasoning_arms.md."""

from .core import Coprocessor, WorkingState, encode_slots, encode_text, say
from .executor import Answer, Closure, NotStratified, Proof, close, relevant_rules, solve
from .logic import Atom, Rule, Theory
from .parse import ParseError, Parser, from_representation
from .verify import Verdict, verify

__all__ = [
    "Answer", "Atom", "Closure", "Coprocessor", "NotStratified", "ParseError", "Parser",
    "Proof", "Rule", "Theory", "Verdict", "WorkingState", "close", "encode_slots",
    "encode_text", "from_representation", "relevant_rules", "say", "solve", "verify",
]
