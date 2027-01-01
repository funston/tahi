# Pre-registration: does the interface learn? (milestone 2, first test)

Written 2027-01-01, before any run on the MetaQA test split. Code: `scripts/run_interface_learning.py`,
`src/tahi/coprocessor/soft.py`. Design: `docs/ARCHITECTURE.md`, "What is trained, on what signal".

## Question

Given only question and answer pairs, with no labelled reasoning steps, does a small head on a
frozen language model learn which relations to follow, by gradient through the matrix-product
step? And does that training add anything over finding the paths by counting?

## What has been seen already

- The MetaQA training split: an exact walk of the right number of steps, with the start entity
  dropped after every step, reproduces the gold answer set for 288 of 300 sampled one-step, 300
  of 300 two-step and 300 of 300 three-step questions. The start-entity rule was chosen from this.
- One look at the development split, seed 0, three sizes, 3,000 sampled questions, with the
  settings below already fixed. Exact-set accuracy (one-step / two-step / three-step):

  | Training pairs | head | count | count_nn |
  | --- | --- | --- | --- |
  | 10 | 0.127 / 0.192 / 0.020 | 0.011 / 0.030 / 0.026 | 0.099 / 0.191 / 0.128 |
  | 100 | 0.637 / 0.579 / 0.301 | 0.162 / 0.165 / 0.199 | 0.623 / 0.435 / 0.341 |
  | 1,000 | 0.946 / 0.975 / 0.910 | 0.762 / 0.799 / 0.845 | 0.918 / 0.923 / 0.920 |

  No setting was changed after this look. The soft step was changed once before it, on a
  seven-fact toy graph: rescaling the weights after each step let the head put weight on a
  relation the entity does not have at no cost, so the hard walk disagreed with the soft one.
  The step now spreads weight evenly over neighbours and loses what goes nowhere.
- Nothing from the test split.

## Setup

- **Data.** MetaQA vanilla, `camazlucas/MetaQA` at revision `f83854092893610686ab19f2038c039afa9bc643`:
  134,741 facts, 43,234 entities, 9 relations (18 directed steps). Test split, all of it,
  one-, two- and three-step questions.
- **Training pairs.** n in 10, 30, 100, 300, 1,000, 3,000, 10,000, drawn from the three training
  files pooled; seeds 0, 1, 2; each size contains the smaller ones of the same seed.
- **Language part.** Qwen2.5-1.5B-Instruct, revision `989aa798`, frozen. Its vector for a question
  is the mean of its last hidden states over the wording, with the named entity replaced by
  `[entity]`. The entity itself enters through memory: MetaQA marks it in brackets, and all start
  weight goes on it. There are 521 distinct wordings across all splits.
- **Arms**, all given the same pairs:
  - `head`: two-layer head (hidden 256) giving a weighting over the 18 steps for each of up to
    3 steps and a weighting over when to stop. Adam, learning rate 0.001, batch 64, 600 updates.
    Loss: minus the log of the weight that lands on the answer set. Answers with a hard walk.
  - `count`: for each training pair, every path of up to 3 steps whose exact walk gives the
    answer set; the most common path per wording. An unseen wording gets no answer.
  - `count_nn`: the same, but an unseen wording takes the path of the nearest training wording
    by cosine on the same frozen vectors.
- **Measure.** Exact-set accuracy: the set reached by the hard walk equals the gold answer set.
  This is stricter than the hits-at-1 usually reported for MetaQA. The share of test questions
  for which any exact path exists is reported as the ceiling.

## What would stop the milestone

From the design note: it stops "if a fine-tuned 1.5B model matches it at every training size, or
if training adds nothing over the mined rules alone."

1. **Training adds something** only if, at one or more sizes, `head` is above `count_nn` in each
   of the three seeds and by 2 points or more on their mean, over all test questions pooled.
   If not, training adds nothing over counting plus a frozen model's similarity, and the
   write-up says so.
2. **The fine-tuned 1.5B baseline is not in this run.** It needs the GPU. Until it is run under
   its own pre-registration, no claim of data efficiency against a language model is made.

## What this does not test

- **Rule weights.** The reasoning part here has no parameters: the head picks relations directly.
  Starting from mined rules and refining their weights is not built.
- **A learned linker or parser.** The start entity is given, and memory is MetaQA's own graph.
- **Language variety.** With 521 wordings, this tests learning a path per wording, not reading
  new language. `wordings_in_training` is recorded for every row.
- The MetaQA score from before the graph-walk fix (design note) is not rerun here.

## What would make this result not count

- Any change to sizes, seeds, settings or the sample after seeing test results.
- A run from a tree with uncommitted changes.
