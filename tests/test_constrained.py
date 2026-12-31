"""The decoder must be able to emit every allowed name, and nothing else."""
from __future__ import annotations

import pytest

pytest.importorskip("transformers")

from tahi.validate.constrained import GraphConstrainedLogits  # noqa: E402

EOS = 0


class CharTokenizer:
    def __call__(self, text, add_special_tokens=False):
        return {"input_ids": [ord(c) for c in text]}


def answers(names, **options):
    proc = GraphConstrainedLogits(CharTokenizer(), names, prompt_len=0, eos_token_id=EOS, **options)
    done, stack = set(), [[]]
    while stack:
        ids = stack.pop()
        for token in proc.allowed_tokens(ids):
            if token == EOS:
                done.add("".join(map(chr, ids)))
            else:
                stack.append([*ids, token])
    return done


def test_a_name_that_begins_another_does_not_hide_it():
    assert answers(["name", "nameSpace"], max_items=1) == {"name", "nameSpace"}


def test_lists_use_each_name_once():
    assert answers(["IL1", "IL1B"]) == {"IL1", "IL1B", "IL1, IL1B", "IL1B, IL1"}


def test_a_name_containing_the_separator_is_still_reachable():
    assert answers(["Smith", "Smith, John"], max_items=1) == {"Smith", "Smith, John"}
