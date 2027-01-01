# Tahi architecture: language, memory and reasoning behind one interface

Status as of 2027-01-01, on branch `claude/reasoning-coprocessor-1798757310` (PR 2, stacked on PR 1).
This file replaces the earlier design note "Tahi as a three-part trainable architecture" and folds in
the audit of 2027-01-01. Every part below carries one of four labels:

| Label | Meaning |
| --- | --- |
| **Built** | On `main` today. |
| **In PR** | Written and tested on PR 1 or PR 2, not merged. |
| **Proposed** | Designed here, no code yet. |
| **Frozen** | Exists, kept, but not used or extended until a gate below says so. |

## The short answer: what learns today

Nothing is trained by gradient across the interface yet. The only learned parts are rule miners, and they
learn by counting:

- **Rule miner (In PR, PR 1).** `src/tahi/graph/rule_miner.py`, AnyBURL style. It learns Horn rules such as
  `grandparent(X, Y) <- parent(X, A), parent(A, Y)` from the edges already in graph memory. Confidence is
  `support / (predictions + 5)`, and several rules that predict the same fact are combined by taking the max.
  Signal: graph edges, no labels. Test: `benchmarks/PREREGISTRATION_rule_mining.md`,
  `benchmarks/results/rule_mining.json`. Mined rules beat a frequency baseline on 3 of 3 graphs with all
  edges, and on 2 of 3 with 10% of edges removed. No neural baseline was run.
- **Path miner from question and answer pairs (In PR, in the paper's repo).** The paper's experiment E9 learns
  which relation path answers a question type (`employer -> hq_city`) from as few as 2 question and answer
  pairs, with the same confidence formula. It lives in `funston/data-ceiling` (`dc/twohop.py`), not in tahi.

The trainable interface in the design (rule weights learned by gradient from question and answer pairs) is
**Proposed**. It runs only if the gates in the last section pass.

## The three parts

```
            question text                                  answer text
                 |                                              ^
                 v                                              |
   +---------------------------+                  +---------------------------+
   | LANGUAGE (frozen LLM)     |  writes atoms    | LANGUAGE (frozen LLM)     |
   | translates to/from logic  | ---------+       | phrases the committed     |
   +---------------------------+          |       | answer and its proof      |
                                          v       +---------------------------+
                     +----------------------------------+    ^
                     |       WORKING STATE (interface)  |----+ encode
                     | atoms, rules, bindings, goals,   |
                     | proofs, committed answers, trace |
                     +----------------------------------+
                        ^   retrieve/load        |  infer/search/verify/commit
                        |                        v
   +---------------------------+        +---------------------------+
   | MEMORY                    |        | REASONING                 |
   | graph store, exact facts, |        | forward chaining, goal-   |
   | editable, no training     |        | directed search, verifier |
   +---------------------------+        +---------------------------+
```

The parts never call each other directly. Each reads the working state, changes it, and passes it on,
so each part can be swapped out or measured alone.

| Part | Its job | Code | Status | Trained? |
| --- | --- | --- | --- | --- |
| Language | Turn text into typed atoms and rules, and turn a committed answer back into words | A frozen instruction model called through `scripts/run_reasoning_arms.py` (arm 4b asks it to write `FORMAL_SYNTAX`); a template parser `coprocessor/parse.py` for ProofWriter and PrOntoQA wording | In PR | No. Frozen. Prompted, not fine-tuned. |
| Memory | Hold facts exactly, let them be edited, return the ones relevant to a goal | `WorldModel`, `MetaQAGraph` (Built); `Coprocessor.retrieve`, which pulls the rules and facts a goal depends on (In PR) | Built / In PR | No. Facts are written, not learned. |
| Reasoning | Derive conclusions, search for a goal, check every proof | `coprocessor/logic.py`, `executor.py`, `verify.py` | In PR | No. Exact. Rules come from the premises or from the miner. |
| Rule miner | Propose new rules from the facts in memory | `graph/rule_miner.py` | In PR (PR 1) | Yes, by counting (see above). |

## What crosses the interface

The interface is `WorkingState` in `src/tahi/coprocessor/core.py` (In PR). It holds symbols, never model
activations:

| Field | Contents |
| --- | --- |
| `facts`, `rules` | Typed atoms `pred(arg, ...)` (possibly negated) and Horn rules loaded for this request |
| `goals`, `bindings` | What is being asked, and which names in the text map to which constants |
| `derived` | Conclusions from `infer`, each with a `Proof` (premise, rule, or closed-world absence) |
| `committed` | Answers that passed `verify`; `commit` refuses anything unverified |
| `world` | `"open"` (True/False/Unknown) or `"closed"` (negation as failure) |
| `trace` | Every operation with its timing |

Operations, all on `Coprocessor`: `open`, `load`, `retrieve`, `bind`, `infer`, `search`, `verify`, `commit`,
`edit`, `encode`, `close_request`. `edit` clears everything derived, so a changed fact changes the answer
with no retraining; the edited-twin test checks exactly this.

`encode` has two forms. `form="text"` writes the conclusion and its proof as sentences for the language model
(arm 4). `encode_slots` returns fixed hashed vectors and is only a placeholder for arm 5; nothing reads it yet.

This is a change from the earlier design, where the interface was "a weighting over memory entities plus the
relation being followed". That soft interface belongs to the proposed trainable step below. The built
interface is discrete, so every answer has a proof that can be printed and checked.

## What is trained, on what signal

| Component | What is learned | Signal | Status |
| --- | --- | --- | --- |
| Rule miner | Horn rules and their confidences | Edges in graph memory, no labels | In PR (PR 1) |
| Path miner (E9) | Which relation path answers a question type | 2 or more question and answer pairs | In PR, `funston/data-ceiling` PR 1 |
| Language part | Nothing yet. It is prompted to write the formal syntax (arm 4b); its translations are scored against gold logic. | None | In PR, not yet run. Filtered fine-tuning on its own verified translations is a Proposed stage 2 option (below). |
| Rule weights, differentiable relation following | A weight per mined rule, or per relation step, as in TensorLog and Neural LP. One step moves a weighting over entities along a relation, which is a sparse matrix product, so the loss on the final answer set trains the weights. | Question and answer pairs only, no labelled steps | Proposed (milestone 2, MetaQA, frozen 1.5B model) |
| Small head on the language model | A weighting over relations per step, and a stop signal, trained through the step above | Same loss | Proposed, with milestone 2 |
| GCCA adapter | Cross-attention blocks in the frozen model (gate `tanh(alpha)` at 0, every 4th layer, 64-token chunks) that read encoded conclusions instead of prompt text | Conclusions from the reasoning part, trained to reproduce arm 4's answers with fewer prompt tokens | Frozen. Built only if arm 4 beats CoT at depth 3 and above. |

**A simpler stage 2 option (Proposed).** Before any gradient through the reasoner, the language part
could be fine-tuned on its own successful translations, in the style of expert iteration: sample several
translations per training question, keep only those whose executed answer is right and whose proof
`verify` accepts (and, where gold logic exists, whose translation matches it), and fine-tune on the kept set.
The signal is still question and answer pairs; the reasoner stays exact and untrained. It trains only the
translator, so it tests whether language can be learned separately from reasoning, and it needs no new
machinery beyond what stage 1 records. A filter on the answer alone would keep wrong translations that happen
to give the right answer, which is why stage 1 now scores translation accuracy (Amendment 2 of the
pre-registration).

At answer time, the proposed trained system would replace each soft choice with its single best option,
so the answer still comes from an exact walk that `verify` can check.

## What was frozen by the audit, and why

The audit of 2027-01-01 asked what the paper's Section 10 actually needs. It needs separate parts with a
shared interface, measured one part at a time. It does not need native injection into the model.

| Frozen | Reason |
| --- | --- |
| GCCA adapter, TahiRetro, vLLM native path | One trained run (`benchmarks/results/l3_native_run.md`): F1 0.063 against 0.128 for prompt retrieval, with 4% document recall, one-shot injection and a dirty tree. It tripped its own kill criterion. It is uninformative, not a refutation, and not needed for the paper. |
| Runtime pipeline: keyword planner, simulator, hand-written rules in `rules.py`, fusion | Not a reasoner; replaced by `coprocessor/` for the tests below. |
| Validators, RGAT, Legend, OWL/Kuzu export | Not on the path of any current test. |

Nothing is deleted. The prompt-level pipeline's best result stays on record: `enterprise_rag_full`
(Qwen 72B, 511,962 documents, 500 questions) scored token F1 0.225 against 0.211 for plain retrieval,
a difference of +0.014 with 95% interval [+0.004, +0.025]. That run also had a dirty tree.

## Gates, in order

1. **Stage 0 (done, no model).** `benchmarks/results/reasoning_stage0_v2.json`. The executor solves 263,984
   ProofWriter and PrOntoQA questions from gold logic at 100%, 200,000 proofs verify, 15,860 of 15,860
   mutated proofs are rejected, and 1,000 of 1,000 edited twins flip. The template parser reads the templated
   sets but only 1.2% of ProofWriter's human-written NatLang sentences, so on real text any gain depends on
   arm 4b.
2. **Stage 1 (pre-registered, needs a GPU).** `benchmarks/PREREGISTRATION_reasoning_arms.md`, arms 1 to 4b.
   Stop if arm 4 does not beat CoT at depth 3 and above, or if the gain vanishes when the language model writes
   the logic (arm 4b) on NatLang (Amendment 1: arm 4b must beat CoT with a 14B model, bootstrap interval above 0).
   Arm 4b's translations are also scored against ProofWriter's gold logic (Amendment 2), reported beside the
   gate and not part of it.
3. **Arm 5, GCCA (frozen).** Only if gate 2 passes and the text interface costs too many tokens. Stop if it
   does not match arm 4 with fewer prompt tokens.
4. **Milestone 2, trainable reasoning on MetaQA (proposed).** Only if gate 2 passes. Stop if a fine-tuned
   1.5B model matches it at every training size, or if training adds nothing over the mined rules alone.
   TransferNet already reports 100% on MetaQA 3-hop, so the contribution is the per-part data-scaling
   measurement, not accuracy.

## Prior art this design depends on

TensorLog (arXiv 1605.06523) and Neural LP (1702.08367) for rules as matrix products with learned weights;
AnyBURL for the miner's confidence; TransferNet (2104.07302) for the soft relation-following loop;
Logic-LM (2305.12295) for an LLM writing logic for a solver; RETRO (2112.04426), KBLaM (2410.10450) and
Memory Layers (2412.09764) for knowledge outside the main weights. The claimed novelty is the combination
and the measurement, not any single part.
