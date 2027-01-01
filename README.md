# Tahi

**Tahi is a design for a language model built from three separate parts (language, memory
and reasoning) that train together through one shared workspace.**

Symbolic reasoning, graph databases, neural memory and transformers already exist
independently. Making them work together as one unified, trainable architecture is the
unresolved problem, and it is what this repository works on.

Version: `0.1.0`

Website: <https://kumulabs.web.app/tahi/>

Paper: [The Data Ceiling: Why Scaling Laws Imply Their Own Limit, and Why Structure Comes Next](https://claude.ai/artifact/F5Gw2D6crHfgAAhUrahXkT).
Tahi is the architecture proposed in its Section 10. The paper's experiments live in
[funston/data-ceiling](https://github.com/funston/data-ceiling).

## The design

| Part | Its job | How it learns |
| --- | --- | --- |
| Language | Turns a question into steps, and the result back into words. Stores no facts. | A small trained head on a frozen model chooses which relation to follow at each step, and when to stop. |
| Memory | Holds every fact as an edge in a typed graph. | Facts are written and edited, not trained. |
| Reasoning | Follows relations and applies rules a person can read. | Starts from rules mined from the graph; training refines them. |
| Shared workspace | Where the parts meet: a weight on each entity in memory, and the relation being followed. | Nothing to train. |

The parts never call each other. Each reads the workspace, changes it, and passes it on, so
any part can be swapped or measured on its own.

**How the interface learns.** One step of reasoning moves the weight from each entity to
its neighbours along the chosen relation. That is a sparse matrix product over the graph
(the operation of TensorLog and Neural LP), so a step is exact when the weight sits on one
entity and differentiable when it is spread out. The system trains from question and answer
pairs with no labelled reasoning steps: the loss on the final workspace flows back through
the matrix products into the language part. When answering, each soft choice is replaced by
its single best option, so the answer comes from an exact walk that can be printed and
checked.

**Why build it this way.**

- A fact changes in memory only. Edit an edge and the answer changes, with no retraining.
- A rule can be read and checked.
- The language part stores no facts, so it can stay small, and a rare fact is as easy to
  use as a common one once it is in memory.
- Each part can be measured alone: language examples, facts in memory, and rules. How fast
  each one improves with data is the measurement that ties Tahi to the paper.

None of the parts is new. Separate memory goes back to the Neural Turing Machine, and the
reasoning step is essentially TensorLog. What would be new is all three in one trainable
system, and that measurement.

## Where it stands

This is a design with some parts built. Nothing has been trained end to end.

| Piece | State |
| --- | --- |
| Graph memory (`WorldModel`, versioned store, retrieval by vector seed and typed edges) | Built, on `main` |
| Runtime pipeline and prompt integration (`TahiRuntime`) | Built, on `main`. Its planner and simulator are heuristic. |
| Rule mining from the graph | Built, in review: [PR 1](https://github.com/funston/tahi/pull/1) |
| Exact reasoner that returns a checkable proof (`tahi.coprocessor`) | Built, in review: [PR 2](https://github.com/funston/tahi/pull/2) |
| Shared workspace | Not built |
| Trainable reasoning, and training from question and answer pairs | Not built |

Two milestones come first, each with its criteria committed before any run:

1. **The five-arm reasoning test** (PR 2). Does a separate exact reasoner help a frozen
   language model at all, and does the gain survive when the model writes the logic itself
   instead of a hand-written parser?
2. **Learning on MetaQA.** The full loop above, trained from question and answer pairs with
   a frozen 1.5B model. It stops if a fine-tuned 1.5B model matches it at every training
   size, or if training adds nothing over the mined rules alone.

Open problems in the design itself: the parser that writes memory is still written by hand;
negation, numbers and quantifiers need more than entities and relations; and a weight on
every entity grows with the store, so a sparse weighting will be needed at scale.

## Earlier direction: TahiRetro (frozen)

Before this design, the bet was retrieval inside the model's layers: keep the model frozen
and let it re-aim retrieval every 64 generated tokens through gated cross-attention (RETRO's
schedule over Tahi's graph). The mechanics are built and tested (`alpha=0` bit-identical to
the base model, no causal leak across chunk boundaries, O(1) resident memory), and **no
accuracy claim has been made**. The one trained run used one-shot injection, not this
schedule. This route is frozen while the design above is tested.

- Spec: [docs/TAHIRETRO_SPEC.md](docs/TAHIRETRO_SPEC.md)
- Code: `src/tahi/native/chunked_decode.py`, `src/tahi/native/gcca_layer.py`
- Tests: `tests/test_chunked_gcca.py`

## Repository Structure

- `src/tahi/`
 The pure core package.
- `implementations/`
 First-party reference world models built on top of the core package.
- `examples/`
 Runnable demos.
- `docs/`
 Public documentation.
- `whitepaper/`
 An earlier whitepaper draft. The current paper is linked at the top.

Repository rule:

- `tahi` must not import from `implementations`
- `implementations/*` may import from `tahi`

## Quick Start

Install the core package in editable mode:

```bash
pip install -e .
```

Run the smallest end-to-end demo:

```bash
PYTHONPATH=src python examples/hello_world_coprocessor_demo.py
```

Run a knowledge-heavy demo:

```bash
PYTHONPATH=src python examples/bio_biomarker_demo.py --mode biomarker --case-id demo_her2_breast
```

Run a constrained scientific demo:

```bash
PYTHONPATH=src python examples/mass_spec_demo.py --mode spectrum --case-id demo_glucose_sodium
```

## Documentation

- [Results and honest assessment](POC.md)
- [TahiRetro spec](docs/TAHIRETRO_SPEC.md)
- [Evaluation conventions](docs/EVAL_CONVENTIONS.md)
- [Related work](docs/RELATED_WORK.md)

## Reference Implementations

- `implementations/bio`
 Biomarker interpretation, target profiling, and evidence-record ingestion.
- `implementations/mass_spec`
 Peak interpretation, analyte/adduct reasoning, and a strong counterexample to plain RAG in a scientific domain.
 Isolated SQL benchmark implementation.
- `implementations/spider`
 Isolated benchmark and stress-test implementation.

## What runs today

The core runtime is real and runnable:

- `TahiRuntime`
- `BlackBoxIntegration`
- `NativeIntegration`
- `WeightedBlendFusion`
- `WorldModel`
- reference world-model demos and tests

It is the prompt-level path: it builds explicit world state, applies hand-written rules,
and returns structured hints to a model. It is not the trainable design described above,
which is not built yet. See [Where it stands](#where-it-stands).
