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
