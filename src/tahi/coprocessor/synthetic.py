"""PrOntoQA-style questions with edited twins. Not PrOntoQA itself.

Each pair shares every sentence but one. The base item reaches the queried property
through one chain of categories; its twin changes one premise on that chain so the
proof reaches a second chain that concludes the opposite, and the answer flips.
Both chains are present in both items, so the second chain is also the hardest
distractor the base item has.

Labels come from the construction, not from tahi's executor, so the executor can be
checked against them.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field

ADJECTIVES = (
    "red", "blue", "shy", "loud", "sour", "sweet", "bright", "dull", "small", "large",
    "kind", "cold", "hot", "happy", "wooden", "metallic", "opaque", "fruity", "spicy",
    "nervous", "angry", "feisty", "floral", "luminous", "transparent", "liquid",
)
NAMES = ("Alex", "Fae", "Max", "Polly", "Rex", "Sally", "Sam", "Stella", "Wren", "Ziv")
_ONSET = "b d f g k l m n p r s t v z br dr gr kr pl st tr".split()  # consonants: "a", never "an"
_VOWEL = "a e i o u".split()
_SUFFIX = ("pus", "ox", "ent", "ith")


def _plural(noun: str) -> str:
    return noun + ("es" if noun.endswith(("s", "x")) else "s")


@dataclass
class Item:
    id: str
    sentences: list[str]
    query: str
    label: str
    depth: int
    edit: str = ""
    twin: str = ""
    meta: dict = field(default_factory=dict)

    @property
    def text(self) -> str:
        return " ".join(self.sentences)


class Generator:
    def __init__(self, seed: int = 0) -> None:
        self.rng = random.Random(seed)

    def _nouns(self, k: int) -> list[str]:
        out: set[str] = set()
        while len(out) < k:
            stem = "".join(self.rng.choice(_ONSET) + self.rng.choice(_VOWEL)
                           for _ in range(self.rng.choice((1, 2))))
            out.add(stem + self.rng.choice(_SUFFIX))
        return self.rng.sample(sorted(out), k)

    def _isa(self, a: str, b: str, rng: random.Random | None = None) -> str:
        form = (rng or self.rng).randrange(3)
        if form == 0:
            return f"Every {a} is a {b}."
        if form == 1:
            return f"Each {a} is a {b}."
        return f"{_plural(a).capitalize()} are {_plural(b)}."

    def _has(self, a: str, prop: str, positive: bool, rng: random.Random | None = None) -> str:
        rng = rng or self.rng
        neg = "" if positive else "not "
        if rng.random() < 0.5:
            return f"{_plural(a).capitalize()} are {neg}{prop}."
        return f"{rng.choice(('Every', 'Each'))} {a} is {neg}{prop}."

    def pair(self, depth: int, n_distractors: int = 4, index: int = 0
             ) -> tuple[Item, Item]:
        if depth < 1:
            raise ValueError("depth must be at least 1")
        rng = self.rng
        nouns = self._nouns(2 * depth + 2 * n_distractors)
        good, other = nouns[:depth], nouns[depth:2 * depth]
        spare = nouns[2 * depth:]
        prop = rng.choice(ADJECTIVES)
        sign = rng.random() < 0.5
        name = rng.choice(NAMES)
        wording = rng.randrange(2**32)

        def chain(edit_at: int | None) -> list[str]:
            """Sentences for one item. ``edit_at`` = which premise on the good chain
            points at the other chain: -1 the entity fact, 0..depth-2 a category
            rule, depth-1 the property rule's sign. Wording is drawn the same way for
            both items, so only the edited premise differs."""
            w = random.Random(wording)
            s = []
            s.append(f"{name} is a {(other if edit_at == -1 else good)[0]}.")
            for i in range(depth - 1):
                target = other[i + 1] if edit_at == i else good[i + 1]
                s.append(self._isa(good[i], target, w))
                s.append(self._isa(other[i], other[i + 1], w))
            final_good = sign if edit_at != depth - 1 else not sign
            s.append(self._has(good[-1], prop, final_good, w))
            s.append(self._has(other[-1], prop, not sign, w))
            return s

        distract = []
        for i in range(0, len(spare) - 1, 2):
            distract.append(self._isa(spare[i], spare[i + 1]))
            distract.append(self._has(spare[i + 1], rng.choice(ADJECTIVES), rng.random() < 0.5))
        other_name = rng.choice([n for n in NAMES if n != name])
        distract.append(f"{other_name} is a {spare[0]}.")

        edit_at = rng.randrange(-1, depth)
        base_s, twin_s = chain(None) + distract, chain(edit_at) + distract
        order = list(range(len(base_s)))
        rng.shuffle(order)
        query = f"{name} is {prop}."
        label = "True" if sign else "False"
        flipped = "False" if sign else "True"
        changed = [i for i in range(len(base_s)) if base_s[i] != twin_s[i]]
        assert len(changed) == 1, changed
        edit = f"{base_s[changed[0]]} -> {twin_s[changed[0]]}"
        bid, tid = f"twin-d{depth}-{index}-a", f"twin-d{depth}-{index}-b"
        meta = {"edit_at": edit_at, "chain": good, "other": other, "property": prop}
        base = Item(bid, [base_s[i] for i in order], query, label, depth, "", tid, meta)
        twin = Item(tid, [twin_s[i] for i in order], query, flipped, depth, edit, bid, meta)
        return base, twin

    def pairs(self, n_per_depth: int, depths=(1, 2, 3, 4, 5), n_distractors: int = 4
              ) -> list[tuple[Item, Item]]:
        return [self.pair(d, n_distractors, i) for d in depths for i in range(n_per_depth)]
