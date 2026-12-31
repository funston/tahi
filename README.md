# Tahi

**Tahi is a world-model coprocessor framework for LLMs.**

It is built around a simple premise: specialized knowledge work should not require either retraining a base model or forcing the model to reconstruct structure from long retrieved prompts. Tahi builds explicit world state at runtime, reasons over that state, and returns structured control to the model.

Version: `0.1.0`

## Why Tahi

- **More structured than RAG:** Tahi operates over typed entities, relations, constraints, and provenance, not only retrieved passages.
- **More flexible than retraining:** domain specialization happens in the runtime world model, not by training a separate base model for each domain state.
- **Built for integration:** the core runtime emits a control packet and fused signal that can be consumed by black-box or open-weight model paths.
- **Well suited to specialized domains:** biotech, scientific interpretation, and enterprise data systems where domain structure matters more than generic text recall.

## What we are building now: TahiRetro

**Keep the model frozen, and let it re-aim retrieval while it is writing** — every 64
generated tokens, keyed on the text it just produced, injected into the residual stream
instead of the prompt. The retrieval substrate is Tahi's graph (vector seeding plus typed
edge expansion) rather than RETRO's flat text chunks.

This is RETRO's chunked cross-attention schedule with Tahi's structured substrate. The
schedule is the bet: single-shot retrieval cannot fetch what the question does not name,
so multi-hop questions with a hidden bridge entity are unreachable until the model has
written the bridge itself.

- Spec, arms, and kill criteria: **[docs/TAHIRETRO_SPEC.md](docs/TAHIRETRO_SPEC.md)**
- Mechanism: `src/tahi/native/chunked_decode.py`, `src/tahi/native/gcca_layer.py`
- Verified properties (Tier 1): `tests/test_chunked_gcca.py`
- See it fire: `PYTHONPATH=src python examples/tahiretro_chunked_demo.py`

Status: mechanics built and verified — `alpha=0` bit-identical to the base model, no
causal leak across chunk boundaries, O(1) resident memory. **No accuracy claim has been
made.** The earlier Level 3 benchmark measured one-shot injection, not this schedule.

## Architecture Highlights

Tahi follows the **FTI MLOps pattern** for world model management:

- **World Model Pipeline** (Feature Pipeline): Pre-build and version domain knowledge graphs
- **Coprocessor Pipeline** (Inference Pipeline): Runtime retrieval, planning, and fusion
- **No Training Pipeline**: Model-agnostic by design—domain logic in graphs, not weights

This approach separates knowledge engineering from model deployment.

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
 The current whitepaper draft.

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

## Learning rules from the graph

Tahi can mine rules from a graph's own edges instead of having them written by hand. The
method follows AnyBURL: sample paths, generalise them into rules, and score each rule
against the whole graph. It needs no language model and no training.

```python
from tahi import TahiRuntime, WorldModel
from tahi.graph.ontology import learn_ontology
from tahi.rules import LearnedRules, RuleEngine

world = WorldModel.load_json("my_graph.json")
rules = world.learn_rules()                    # confidence and counts on every rule
ontology = learn_ontology(world, rules)        # a draft ontology for a person to review
runtime = TahiRuntime(world, rules=RuleEngine(learned=LearnedRules(world, rules)))
```

Edges the rules predict appear as hypotheses with a confidence. They are never added to the
graph, so the validators do not treat them as facts.

On held-out edges from three small public graphs, the mined rules beat a frequency baseline
at full training size. With only 10% of the edges they lost to it on two of the three.
Results and limits: [benchmarks/PREREGISTRATION_rule_mining.md](benchmarks/PREREGISTRATION_rule_mining.md).

## A separate reasoning part

`tahi.coprocessor` does inference exactly and returns a proof that can be checked step
by step. It keeps a working state for each request, and a language model (or a test
harness) works on it through a small set of operations: `retrieve`, `bind`, `infer`,
`search`, `verify`, `commit`, `edit` and `encode`.

```python
from tahi.coprocessor import Coprocessor, Parser

parser = Parser()
parsed = parser.theory("Max is a wumpus. Every wumpus is a tumpus. Tumpuses are not red.",
                       extra=["Max is red."])
cop = Coprocessor()
state = cop.open("request-1")
state.nouns = parser.nouns
cop.load(state, parsed.theory, {item: s for s, item in parsed.by_sentence.items()})
answer = cop.search(state, parser.query("Max is red."))
cop.commit(state, answer)           # refuses an answer whose proof does not verify
print(cop.encode(state, answer))    # Answer: False. Proof: ...
```

It handles open-world theories (an answer can be Unknown) and closed-world theories
with negation as failure. The parser only covers the ProofWriter and PrOntoQA
templates; a sentence it does not recognise is reported, not guessed.

**What has been measured.** Without any language model, on the ProofWriter test files
and PrOntoQA-OOD (`benchmarks/results/reasoning_stage0_v2.json`):

- Given ProofWriter's own logical forms, it answers every question correctly at every
  depth, in both closed and open world.
- 200,000 of its proofs were checked and all verified. Every one of 15,860 deliberately
  broken proofs was rejected.
- Its parser reads 100% of the templated `depth-*` sentences, 99.2% of `birds-electricity`
  (after a fix made on seeing that set, so not held out), and 1% of the human paraphrases
  in `NatLang`.

This shows the reasoning part is correct on these sets. It says nothing yet about
whether it helps a language model. That is the five-arm test in
`benchmarks/PREREGISTRATION_reasoning_arms.md`, run with `scripts/run_reasoning_arms.py
stage1` on a machine that serves a model.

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

## Status

The core runtime is real and runnable today:

- `TahiRuntime`
- `BlackBoxIntegration`
- `NativeIntegration`
- `WeightedBlendFusion`
- `WorldModel`
- reference world-model demos and tests

Important distinction:

- structured control mode works today and can be used without a native model backend
- native coprocessor mode is the stronger target and requires backend support

The deepest native backend remains a prototype path. What is already implemented and reviewable is the runtime, the integration contract, and the pattern for building reference world models on top of the core package.
