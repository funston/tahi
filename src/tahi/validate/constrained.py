"""
Graph-constrained decoding: hallucinated entities become impossible to emit.

This is the mechanism the project was always describing and never built. RAG
places retrieved text in the prompt and hopes the model uses it -- nothing stops
the decoder from emitting a gene symbol that appears nowhere in the evidence.
Unaided, the 1.5B answered "which genes does Thiamine bind" with
`THAP1, THAP2, ... THAP62`. Every one of those was a legal token sequence.

Here the knowledge graph acts *during* decoding. At each step the sampler is
masked to the tokens that continue some entity the graph actually supports, so
`THAP1` is not merely unlikely -- it is unreachable. The guarantee is a property
of the decoder, not of a metric or a prompt.

Relationship to GCCA: same intent -- retrieved knowledge acting inside the
generation loop rather than before it -- but applied at the logit layer instead
of the hidden-state layer. No adapters, no gate, no training. GCCA's O(1) KV
scaling remains a separate performance question; this is about correctness.

Limits, stated plainly:

  - It constrains WHICH entities may be named, not whether the claim about them
    is true. Polarity is still uninterpreted (see `buffer_validator`).
  - It presumes the graph's answer set is right. Constrained decoding onto a
    wrong set produces confident, well-formed, wrong output.
  - It suits list-shaped answers. Free prose needs the constraint applied only
    to entity spans, which is a harder segmentation problem.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import torch
from transformers import LogitsProcessor


@dataclass(frozen=True)
class DecodeState:
    """One way to read the tokens so far: whole names, then the start of another."""

    used: frozenset[int]
    path: tuple[int, ...]


class GraphConstrainedLogits(LogitsProcessor):
    """Mask the sampler to entity names the graph supports.

    The automaton is: emit an entity, then a separator, then another entity,
    until the allowed set is exhausted or EOS is permitted. State is recomputed
    from the generated tokens each step rather than tracked incrementally --
    slower, but immune to the desync bugs that make this class of code produce
    silently wrong constraints.

    The tokens so far can have more than one reading: after `name`, the model may
    have finished `name` or be part-way through `nameSpace`. Every reading is kept
    until the next token settles it. Committing to one made the longer name
    unreachable.
    """

    def __init__(self, tokenizer, allowed_names: Sequence[str], *,
                 prompt_len: int, eos_token_id: int,
                 separator: str = ", ", min_items: int = 1,
                 max_items: int | None = None):
        self.tok = tokenizer
        self.prompt_len = prompt_len
        self.eos = eos_token_id
        self.min_items = min_items
        self.names = list(dict.fromkeys(allowed_names))
        self.max_items = max_items or len(self.names)

        enc = lambda s: tokenizer(s, add_special_tokens=False)["input_ids"]  # noqa: E731
        # A name tokenizes differently at the start of a reply than after a
        # separator, so both forms are stored.
        self.first = [enc(n) for n in self.names]
        self.rest = [enc(separator + n) for n in self.names]
        self.blocked_steps = 0
        self.total_steps = 0

    def _readings(self, gen_ids: list[int]) -> list[DecodeState]:
        """Every way to split `gen_ids` into whole allowed names plus a remainder."""
        readings: list[DecodeState] = []
        frontier: set[tuple[int, frozenset[int]]] = {(0, frozenset())}
        seen = set(frontier)
        while frontier:
            at, used = frontier.pop()
            readings.append(DecodeState(used, tuple(gen_ids[at:])))
            pool = self.rest if used else self.first
            for idx, seq in enumerate(pool):
                if idx in used or not seq or gen_ids[at:at + len(seq)] != seq:
                    continue
                nxt = (at + len(seq), used | {idx})
                if nxt not in seen:
                    seen.add(nxt)
                    frontier.add(nxt)
        return readings

    def allowed_tokens(self, gen_ids: list[int]) -> set[int]:
        allowed: set[int] = set()
        for state in self._readings(gen_ids):
            # EOS only at an entity boundary, never mid-name.
            if not state.path and len(state.used) >= self.min_items:
                allowed.add(self.eos)
            if len(state.used) >= self.max_items:
                continue
            plen = len(state.path)
            for idx, seq in enumerate(self.rest if state.used else self.first):
                if idx not in state.used and plen < len(seq) and tuple(seq[:plen]) == state.path:
                    allowed.add(seq[plen])
        return allowed or {self.eos}

    def __call__(self, input_ids: torch.LongTensor,
                 scores: torch.FloatTensor) -> torch.FloatTensor:
        self.total_steps += 1
        mask = torch.full_like(scores, float("-inf"))
        for b in range(scores.shape[0]):
            gen = input_ids[b, self.prompt_len:].tolist()
            allowed = self.allowed_tokens(gen)
            idx = torch.tensor(sorted(allowed), device=scores.device,
                               dtype=torch.long)
            mask[b, idx] = scores[b, idx]
            if int(scores[b].argmax()) not in allowed:
                # The unconstrained model wanted something the graph forbids.
                self.blocked_steps += 1
        return mask

    @property
    def intervention_rate(self) -> float:
        """Share of steps where the constraint changed the model's choice.

        Zero means the graph did nothing and any improvement came from the
        prompt, not from constrained decoding.
        """
        return self.blocked_steps / self.total_steps if self.total_steps else 0.0


def generate_constrained(model, tokenizer, prompt: str,
                         allowed_names: Sequence[str], *,
                         device: str = "cuda", max_new_tokens: int = 200,
                         min_items: int = 1):
    """Greedy decode restricted to graph-supported entity names.

    Returns (text, stats). `stats["intervention_rate"]` is the honest readout:
    if it is ~0 the constraint was inert and the result says nothing about
    constrained decoding.
    """
    from transformers import LogitsProcessorList

    ids = tokenizer(prompt, return_tensors="pt").to(device)
    prompt_len = ids["input_ids"].shape[1]
    proc = GraphConstrainedLogits(
        tokenizer, allowed_names, prompt_len=prompt_len,
        eos_token_id=tokenizer.eos_token_id, min_items=min_items,
    )
    with torch.no_grad():
        out = model.generate(
            **ids, max_new_tokens=max_new_tokens, do_sample=False,
            logits_processor=LogitsProcessorList([proc]),
            pad_token_id=tokenizer.pad_token_id or tokenizer.eos_token_id,
        )
    text = tokenizer.decode(out[0][prompt_len:], skip_special_tokens=True)
    return text.strip(), {
        "intervention_rate": proc.intervention_rate,
        "blocked_steps": proc.blocked_steps,
        "total_steps": proc.total_steps,
        "n_allowed": len(allowed_names),
    }
