"""
The trainable step of the interface (milestone 2): following a relation as a sparse
matrix product, so that one step is exact on a single entity and differentiable on a
weighting. This is the operation of TensorLog and Neural LP; see docs/ARCHITECTURE.md.

What crosses the interface here is two things and nothing else:

    v   a weight on every entity in memory         [batch, entities]
    a   a weight on every relation step            [batch, steps]

    follow(v, a) = sum_k a[k] * (M_k v)

`RelationHead` is the only trained part. It reads a frozen language model's vector for
the question and writes `a` for each step, plus when to stop. Memory (the matrices) is
built from facts and is never trained. `walk` is the same step with hard choices: it
returns sets of entities and the path, which can be printed and checked.

Needs torch and scipy, so it is not imported by `tahi.coprocessor` itself.
"""
from __future__ import annotations

from collections.abc import Iterable, Sequence

import numpy as np
import scipy.sparse as sp
import torch
from torch import nn

Step = tuple[str, bool]
"""(relation, followed backwards)"""


class GraphMatrices:
    """Memory as one sparse matrix per relation and direction. Built from facts."""

    def __init__(self, triples: Iterable[tuple[str, str, str]]):
        triples = list(triples)
        self.entities: list[str] = sorted({x for h, _r, t in triples for x in (h, t)})
        self.index = {e: i for i, e in enumerate(self.entities)}
        relations = sorted({r for _h, r, _t in triples})
        self.steps: list[Step] = [(r, back) for r in relations for back in (False, True)]
        n = len(self.entities)
        self.scipy: list[sp.csr_matrix] = []
        for rel, back in self.steps:
            rows = [self.index[t if not back else h] for h, r, t in triples if r == rel]
            cols = [self.index[h if not back else t] for h, r, t in triples if r == rel]
            m = sp.csr_matrix((np.ones(len(rows), dtype=np.float32), (rows, cols)), shape=(n, n))
            m.data[:] = 1.0  # a repeated fact is still one edge
            self.scipy.append(m)
        # The soft step spreads an entity's weight evenly over its neighbours along the
        # relation (a random-walk step), so weight sent along a relation the entity does
        # not have is lost, and the loss can see it.
        walk = [m @ sp.diags(1.0 / np.maximum(np.asarray(m.sum(0)).ravel(), 1.0)) for m in self.scipy]
        edges = [m.tocoo() for m in walk]
        self._to = torch.tensor(np.concatenate([e.row for e in edges]), dtype=torch.long)
        self._from = torch.tensor(np.concatenate([e.col for e in edges]), dtype=torch.long)
        self._step = torch.tensor(np.concatenate([np.full(e.nnz, k) for k, e in enumerate(edges)]),
                                  dtype=torch.long)
        self._share = torch.tensor(np.concatenate([e.data for e in edges]), dtype=torch.float32)

    def __len__(self) -> int:
        return len(self.entities)

    def start(self, names: Sequence[str]) -> torch.Tensor:
        """All weight on the entity each question names."""
        v = torch.zeros(len(names), len(self))
        v[torch.arange(len(names)), torch.tensor([self.index[x] for x in names])] = 1.0
        return v

    def follow(self, v: torch.Tensor, a: torch.Tensor) -> torch.Tensor:
        """One soft step. v: [batch, entities], a: [batch, steps] -> [batch, entities]."""
        # Per edge: weight at its source, times the weight on its relation step, times the
        # source's even share, added at its target.
        live = (v != 0).any(0)[self._from]  # skip edges whose source holds no weight
        src, dst, step = self._from[live], self._to[live], self._step[live]
        along = v[:, src] * a[:, step] * self._share[live]
        return torch.zeros_like(v).index_add(1, dst, along)

    def walk(self, start: str, path: Sequence[int], *, drop_start: bool = True) -> set[str]:
        """The same step with hard choices: the exact set reached along `path`."""
        v = np.zeros(len(self), dtype=np.float32)
        v[self.index[start]] = 1.0
        for k in path:
            v = (self.scipy[k] @ v > 0).astype(np.float32)
            if drop_start:
                v[self.index[start]] = 0.0
        return {self.entities[i] for i in np.nonzero(v)[0]}

    def describe(self, path: Sequence[int]) -> str:
        return " -> ".join(f"{r}{'^-1' if back else ''}" for r, back in (self.steps[k] for k in path))

    def exact_paths(self, starts: Sequence[str], answers: Sequence[set[str]], *,
                    max_steps: int = 3, drop_start: bool = True) -> list[list[tuple[int, ...]]]:
        """For each question, every path of up to `max_steps` steps whose walk reaches
        exactly the answer set. No learning: this is counting over the graph."""
        n, b = len(self), len(starts)
        cols = np.arange(b)
        rows = np.array([self.index[s] for s in starts])
        start = sp.csr_matrix((np.ones(b, dtype=np.float32), (rows, cols)), shape=(n, b))
        gold = sp.csr_matrix(
            (np.ones(sum(len(a) for a in answers), dtype=np.float32),
             ([self.index[x] for a in answers for x in a],
              [j for j, a in enumerate(answers) for _ in a])), shape=(n, b))
        size = np.asarray(gold.sum(0)).ravel()
        found: list[list[tuple[int, ...]]] = [[] for _ in range(b)]

        def reach(state: sp.csr_matrix, k: int) -> sp.csr_matrix:
            out = self.scipy[k] @ state
            out.data[:] = 1.0
            if drop_start:
                out = out - out.multiply(start)
                out.eliminate_zeros()
            return out

        frontier = {(): start}
        for _depth in range(max_steps):
            nxt = {}
            for path, state in frontier.items():
                for k in range(len(self.steps)):
                    r = reach(state, k)
                    if r.nnz == 0:
                        continue
                    hit = np.asarray(r.multiply(gold).sum(0)).ravel()
                    tot = np.asarray(r.sum(0)).ravel()
                    for j in np.nonzero((hit == size) & (tot == size) & (size > 0))[0]:
                        found[j].append((*path, k))
                    nxt[(*path, k)] = r
            frontier = nxt
        return found


class RelationHead(nn.Module):
    """The trained part of language: from the frozen model's vector for a question to a
    weighting over relation steps for each step, and a weighting over when to stop."""

    def __init__(self, dim: int, n_steps: int, max_steps: int = 3, hidden: int = 256):
        super().__init__()
        self.max_steps, self.n_steps = max_steps, n_steps
        self.body = nn.Sequential(nn.Linear(dim, hidden), nn.Tanh())
        self.relation = nn.Linear(hidden, max_steps * n_steps)
        self.stop = nn.Linear(hidden, max_steps)

    def forward(self, q: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        h = self.body(q)
        a = self.relation(h).view(-1, self.max_steps, self.n_steps).softmax(-1)
        return a, self.stop(h).softmax(-1)


def soft_answer(graph: GraphMatrices, v0: torch.Tensor, a: torch.Tensor,
                stop: torch.Tensor) -> torch.Tensor:
    """Run every step softly and mix the stopping points. Each step drops the starting
    entity. The result is the chance that a walker who picks relations by `a` and a
    stopping point by `stop` ends on each entity; it sums to at most 1."""
    v, out = v0, 0.0
    for t in range(a.shape[1]):
        v = graph.follow(v, a[:, t]) * (1.0 - v0)
        out = out + stop[:, t:t + 1] * v
    return out


def answer_loss(share: torch.Tensor, gold: torch.Tensor) -> torch.Tensor:
    """Cross-entropy on the final entity weights: the share that lands on the answer set."""
    return -(share * gold).sum(1).clamp_min(1e-9).log().mean()


def hard_path(a: torch.Tensor, stop: torch.Tensor) -> list[tuple[int, ...]]:
    """Replace each soft choice with its single best option."""
    lengths = stop.argmax(1) + 1
    best = a.argmax(-1)
    return [tuple(int(k) for k in best[i, :int(n)]) for i, n in enumerate(lengths)]

