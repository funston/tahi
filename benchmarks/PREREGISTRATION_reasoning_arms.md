# Pre-registration: does a separate reasoning part help a frozen language model?

Written before any run. Criteria below do not change after results are seen; if a
criterion turns out to be wrong, a new version of this file is committed and the old
result is reported next to the new one.

## Question

Section 10 of the paper proposes that language, memory and reasoning should be
separate parts that talk through one shared interface. This test asks the narrow
version of that claim that can be checked now: when a frozen language model is
given a reasoning part that does the inference exactly, does the model answer
multi-step questions better, with fewer generated tokens, and does its answer track
changes to the premises?

It does **not** test the data-ceiling claim. Templated reasoning sets reward an exact
solver by construction (Logic-LM, arXiv 2305.12295, already showed gains from a
solver on ProofWriter and PrOntoQA). The new parts here are arm 5 (conclusions
delivered through GCCA instead of the prompt) and the edited-premise test.

## Data

| Set | Source | Labels | Used for |
| --- | --- | --- | --- |
| ProofWriter | AllenAI, proofwriter-dataset-V2020.12.3, `{CWA,OWA}/depth-*/meta-test.jsonl` | True / False (CWA), True / False / Unknown (OWA), proof depth `QDep` | Accuracy by depth; parser accuracy against the gold `representation` of every sentence |
| ProofWriter NatLang | same release, `NatLang` and `depth-3ext-NatLang` | as above | Parser on human-written paraphrases |
| PrOntoQA-OOD | asaparov/prontoqa, `generated_ood_data.zip`, `*ProofsOnly*` | "Prove:" queries, gold chain of thought | Proof validity against the gold chain |
| Edited twins | `tahi.coprocessor.synthetic` (PrOntoQA-style, made-up words; not PrOntoQA itself) | True / False by construction | Does the answer flip when one premise on the proof path flips |

The data is downloaded by the user; nothing is committed. File hashes go in the
result manifest.

## Arms

| Arm | The frozen model gets |
| --- | --- |
| 1 `direct` | Premises and question, answer only |
| 2 `cot` | Premises and question, reason step by step, then answer |
| 3 `retrieve` | Only the premises tahi's `retrieve` marks as relevant, no derivations |
| 4 `derived_text` | tahi's answer and verified proof, as text |
| 4b `llm_parse` | The model translates premises into tahi's logic syntax; tahi executes it |
| 5 `gcca` | tahi's answer and proof as slot vectors through GCCA, not in the prompt |

Arms 1 to 4b need no training. Arm 5 needs an adapter trained on encoded conclusions
and is built only if the stage-1 criterion below passes.

Models: Qwen2.5-1.5B-Instruct and Qwen2.5-14B-Instruct through vLLM on the DGX Spark,
temperature 0, max 512 generated tokens. Sample: per set and closed/open world, up to
200 questions per `QDep` value, seed 0.

## Metrics

- Accuracy by depth.
- Proof validity: every proof tahi returns is checked by `verify`; for arm 2, the
  chain of thought is parsed and each step checked the same way, reported as the share
  of answers whose steps all verify.
- Generated tokens and wall-clock latency per question.
- Edited-twin consistency: share of twin pairs where both answers are right.
- Parser accuracy: share of sentences whose parse equals the gold representation,
  and share of questions where every sentence parses.

## Stage 0: checks that need no language model (run first, in this repo)

| Check | Pass if |
| --- | --- |
| Executor on gold ProofWriter representations | ≥ 99.5% of questions answered as the gold label, every depth, CWA and OWA |
| Every proof tahi returns passes `verify` | 100% |
| `verify` rejects mutated proofs (one premise swapped, one rule swapped, one conclusion changed) | 100% |
| Parser on templated ProofWriter (`depth-*`, `birds-electricity`) | ≥ 99% of sentences equal the gold representation |
| Parser on NatLang | Reported only. Predicted to be far lower; this is where arm 4's gain would hide parser work |
| PrOntoQA-OOD ProofsOnly | Query proved for ≥ 99% of items from the parsed text |
| Edited twins | Executor right on both items of ≥ 99.9% of pairs |

A failed stage-0 check is a bug to fix before any model run, and is reported as found.

## Stage 1 (arms 1 to 4b), decided before running

1. **Arm 4 helps.** Arm 4 beats arm 2 at `QDep` ≥ 3 on ProofWriter OWA, paired
   bootstrap 95% interval of the difference above 0, for the 1.5B model. If not, a
   separate exact reasoner does not help even when its output is handed over as text,
   and the native route (arm 5) is not built.
2. **The gain is not only the parser.** Arm 4b is reported beside arm 4. If arm 4b is
   no better than arm 2, the gain comes from tahi's hand-written parser, and the paper
   may not claim more than "an exact solver helps when the logic is given".
3. **Premise edits.** Arm 4's twin consistency minus arm 2's is reported with a
   bootstrap interval. No pass mark: this is the measurement Section 10 needs.

## Stage 2 (arm 5), only if stage 1 point 1 passes

Arm 5 must reach at least arm 4's accuracy minus 2 points, with fewer prompt tokens,
on the same items. If it does not, native integration adds nothing over handing the
model text, and the paper says so.

## What would make this result not count

- Any run with `strict_mode` off, a fallback LLM call or a fallback encoder.
- Any change to the sample after looking at per-item results.

## Amendment 1 (2027-01-01, before any stage 1 run)

Added after the audit of 1 January, with no model results seen. Stage 0 showed that tahi's
template parser reads 1.2% of ProofWriter's human-written NatLang sentences. On real text,
then, a separate reasoner is only useful if the language model can write the logic itself.

- Stage 1 also samples ProofWriter `OWA/NatLang/meta-test.jsonl`, up to 200 questions per
  `QDep`, seed 0. Arms 3 and 4 need tahi's parse and skip these items. Arms 1, 2 and 4b run
  on them.
- **New gate, decided now:** on NatLang, arm 4b must beat arm 2, with the paired bootstrap
  95% interval above 0, with Qwen2.5-14B-Instruct, over all depths. If it does not, a separate
  reasoner helps only when someone hand-writes the logic, and the paper says so. The same
  comparison at `QDep` ≥ 3, and for the 1.5B model, is reported beside it.
- The script reports arm 4b against arm 2 on the templated OWA set as well, so the parsing
  cost on human text can be separated from the reasoning gain.

## Amendment 2 (2027-01-01, before any stage 1 run)

Added with no model results seen. The verifier checks a proof against the theory it is given,
so when the language model writes the logic (arm 4b) it cannot tell a wrong translation from a
right one. A wrong translation can still give the right answer, and then arm 4b's accuracy
overstates what the model understood.

- **Secondary measure, translation accuracy.** For every ProofWriter item in arm 4b, the
  statements the model writes are compared with ProofWriter's gold logic
  (`translation_match` in `coprocessor/parse.py`): the share of gold statements written
  (recall), the share of written statements that are gold (precision), whether the whole
  theory matches exactly, and whether the query matches. Rules are compared after renaming
  variables and sorting the body. Matching is otherwise strict, predicate and constant spelling
  included, so it undercounts translations that are right under other names. The synthetic
  twins have no gold logic and are not scored.
- The summary reports these per source, and arm 4b's accuracy split by whether the theory
  matched exactly.
- **No pass mark changes.** The gates of the original plan and Amendment 1 stand as written.
  Translation accuracy is reported beside them, not used to pass or fail anything.

## Results

### Stage 0, first run (`results/reasoning_stage0.json`, commit a64165e)

One check failed. The parser read 67.2% (closed world) and 67.9% (open world) of
`birds-electricity` sentences against the 99% mark, because it did not know the
irregular verb *have* or the phrasal verb *runs through*. Every other check passed.

### Stage 0, rerun after the fix (`results/reasoning_stage0_v2.json`)

The fix was written after seeing the failing test sentences, so the rerun's
`birds-electricity` number is not held out. Nothing else changed.

| Check | Result | Pass |
| --- | --- | --- |
| Executor on gold representations, every depth, CWA and OWA | 100% in every cell (about 260,000 questions) | yes |
| Proofs verified (first 200,000 checked) | 200,000 of 200,000 | yes |
| Broken proofs rejected | 15,860 of 15,860 (4 kinds of change) | yes |
| Parser, templated `depth-*` sets | 100% | yes |
| Parser, `birds-electricity` | 99.2% CWA, 99.2% OWA (not held out) | yes |
| Parser, `NatLang` (human paraphrase) | 1.2% of theory sentences; no theory fully parsed | reported only |
| Parser, `depth-3ext-NatLang` | 87% of theory sentences; 83% of theories fully parsed | reported only |
| PrOntoQA-OOD ProofsOnly, query proved from text | 1,400 of 1,400; every step is in the gold chain | yes |
| Edited twins, both items right | 1,000 of 1,000 pairs | yes |

Context size on 310 sampled ProofWriter OWA depth-5 questions: all premises average
121.8 words, the retrieved premises 91.8, and the derived answer with proof 40.8.

**What this does and does not show.** The executor and verifier are correct on these
sets, and the templated parser is close to exact. None of this involves a language
model, and an exact solver is expected to be exact on templated logic. The NatLang
result is the important caveat: on human-written text tahi's parser is useless, so on
that text the reasoning part depends entirely on the model writing the logic (arm 4b).
Stage 1 has not been run.
