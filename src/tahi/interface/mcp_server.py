"""tahi's reasoner and memory as MCP tools, one per call. DRAFT v0alpha1.

    python -m tahi.interface.mcp_server        # stdio

Each tool takes and returns the protobuf JSON form of its message. There is no session:
``load`` returns a TheoryRef and the caller passes it back on every later call. Versions
live in this process's memory and are gone when it stops.
"""

from __future__ import annotations

from typing import Any

from google.protobuf import json_format
from mcp.server import MCPServer

from . import reasoning_pb2 as pb
from .service import Reasoner

mcp = MCPServer("tahi-reasoner")
reasoner = Reasoner()


def _call(method, request_type, request: dict[str, Any]) -> dict[str, Any]:
    return json_format.MessageToDict(method(json_format.ParseDict(request, request_type())))


@mcp.tool()
def describe() -> dict[str, Any]:
    """What this reasoner supports: worlds, arity, negation, questions with variables."""
    return json_format.MessageToDict(reasoner.describe())


@mcp.tool()
def load(request: dict[str, Any]) -> dict[str, Any]:
    """Load a theory (LoadRequest). Returns its TheoryRef and every rejected fact or rule."""
    return _call(reasoner.load, pb.LoadRequest, request)


@mcp.tool()
def edit(request: dict[str, Any]) -> dict[str, Any]:
    """Remove and add facts or rules (EditRequest). Returns a new version's TheoryRef."""
    return _call(reasoner.edit, pb.EditRequest, request)


@mcp.tool()
def solve(request: dict[str, Any]) -> dict[str, Any]:
    """Answer a question (SolveRequest): TRUE or FALSE with a proof, or UNKNOWN with a reason."""
    return _call(reasoner.solve, pb.SolveRequest, request)


@mcp.tool()
def verify(request: dict[str, Any]) -> dict[str, Any]:
    """Check a proof step by step (VerifyRequest) and name its weakest sources."""
    return _call(reasoner.verify, pb.VerifyRequest, request)


@mcp.tool()
def store(request: dict[str, Any]) -> dict[str, Any]:
    """Store records, as text, logic or both (StoreRequest). Returns a new version's TheoryRef."""
    return _call(reasoner.store, pb.StoreRequest, request)


@mcp.tool()
def recall(request: dict[str, Any]) -> dict[str, Any]:
    """Recall stored records by text, by a fact pattern, or both (RecallRequest). No inference."""
    return _call(reasoner.recall, pb.RecallRequest, request)


@mcp.tool()
def forget(request: dict[str, Any]) -> dict[str, Any]:
    """Forget records and drop every earlier version of the memory (ForgetRequest)."""
    return _call(reasoner.forget, pb.ForgetRequest, request)


if __name__ == "__main__":
    mcp.run("stdio")
