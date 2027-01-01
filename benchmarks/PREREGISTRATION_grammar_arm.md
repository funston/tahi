# Pre-registration: does enforcing the logic syntax improve the model's translations?

Written 2027-01-01, before any run of the new arm. Criteria below do not change after
results are seen. If one turns out to be wrong, a new version is committed and the old
result is reported next to the new one.

## Question

In stage 1 the language model writes the premises as logic and tahi solves it (arm 4b,
`llm_parse`). The translation is the weak step. This test asks whether the inference
engine can improve it by allowing only text in tahi's syntax while the model writes.

It is also the first test of level 2 (`WRITE` mode) of the draft reasoning interface. The
grammar controls form only. It cannot make a well-formed translation correct.

## What was already known when this was written

Stage 1's results were seen first, and they shaped this design. Three things found in its
14B rows, all after the fact (`scripts/reread_stage1_translations.py` recomputes them):

1. **Tahi's reader rejected good logic over layout.** It does not accept a list mark, so
   `- red(bob)` counts as unreadable. Rereading the same stored outputs after removing list
   marks, headings and full stops (`strip_layout`) moves arm 4b from 59.8% to 81.2% on
   templated open-world questions and from 48.2% to 51.1% on NatLang. Enforcing the syntax
   would gain that too, but fixing the reader gets it for free.
2. **"Unknown" is a strong guess on NatLang.** 368 of the 955 questions are Unknown, so
   always answering Unknown scores 38.5%. Chain of thought scored 43.9% and arm 4b 48.2%.
3. **Stage 1's NatLang questions are not independent.** The 955 come from 401 theories.
   Resampling theories instead of questions widens the interval of arm 4b's gain from
   [+1.7, +6.9] to [+1.2, +7.5] points.

So this test compares against the repaired reader, balances the labels, and takes one
question per theory. None of this changes stage 1's gates or its reported results.

## Data

1,200 questions from the train and dev files of ProofWriter `OWA/NatLang`, one per theory:
100 for each combination of proof depth (0, 1, 2, 3) and label (True, False, Unknown),
seed 0. Stage 1 used only the test file, and theories whose text also appears there are left
out. The model is frozen, so the train file trains nothing. Always answering Unknown scores
33.3%.

## Arms

| Arm | Prompt | Output |
| --- | --- | --- |
| `cot` | Stage 1's arm 2 | Free |
| `llm_parse` | Stage 1's arm 4b | Free; read after `strip_layout` |
| `llm_parse_grammar` | The same as `llm_parse`, word for word | Only text in `FORMAL_GRAMMAR`; read the same way |

`llm_parse` is also scored with stage 1's strict reader, for reference.

Models: Qwen2.5-14B-Instruct decides the gate. Qwen2.5-1.5B-Instruct is reported beside it.
Temperature 0, max 512 generated tokens, as in stage 1.

## Pass mark

With the 14B model, `llm_parse_grammar` must beat `llm_parse` (repaired reader), with the
paired bootstrap 95% interval of the difference above 0, on **both**:

1. all 1,200 questions, and
2. the 800 whose answer is True or False.

The second condition is there because a translation that loses premises drifts toward
"Unknown", and a change in how often the model lands there can move the total without any
better reasoning.

If either fails, enforcing the syntax is not worth building for this model, the cheap reader
fix is used instead, and `WRITE` mode stays out of the interface's claims.

## Reported, with no pass mark

- `llm_parse_grammar` against `cot` and against `llm_parse` with the strict reader. A gain
  over the strict reader alone is not evidence for the grammar.
- Translation accuracy against the gold logic, as in stage 1's Amendment 2.
- Accuracy by depth, and the whole comparison for the 1.5B model.
- Outputs that hit the token limit. A model held to a grammar can repeat statements until it
  runs out; such an output has no `QUERY` line and counts as wrong.

## What would make this result not count

- A server that ignores the grammar. The script checks this first, by forcing a phrase the
  model would not say, and refuses to run if it is not enforced.
- Any fallback call, or a change to the grammar, `strip_layout`, the prompts or the sample
  after a model run.
- A dirty git tree.

## Commands

```bash
TAHI_LLM_PROVIDER=vllm TAHI_LLM_MODEL=Qwen/Qwen2.5-14B-Instruct VLLM_BASE_URL=http://localhost:8000/v1 \
python scripts/run_grammar_arm.py run --proofwriter <proofwriter-dataset-V2020.12.3> --workers 24
python scripts/run_grammar_arm.py summarize --model Qwen/Qwen2.5-14B-Instruct
```

Then the same with `Qwen/Qwen2.5-1.5B-Instruct`. Rows go to
`benchmarks/results/grammar_arm/<model>/`, the summary to
`benchmarks/results/grammar_arm_<model>.json`. Stage 1's files are not touched.

## Results

Not run.
