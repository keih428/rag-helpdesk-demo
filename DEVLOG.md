# Dev log

Tuning happens on the **dev split only** (`uv run python eval/run_eval.py`). The held-out split
(sha1(id) % 4 == 0, 17 of 80 questions) is only scored at the end, and its failures are never printed
while tuning. No rule in the code mentions a specific eval question.

## Iteration 0 - baseline (dev: 43 answerable / 9 unanswerable / 11 adversarial)

Setup: heading-based chunks (max 180 words, 1-sentence overlap), BM25 + bge-small dense with RRF,
extractive answer = best-scoring sentence (+1 neighbour), abstain gates guessed up front
(dense >= 0.70, idf-weighted query coverage in top-3 chunks >= 0.55, sentence score >= 0.50).

| metric | dev |
|---|---|
| answer correctness | 20.9% |
| citation accuracy | 88.2% |
| false abstain rate | 60.5% |
| abstention recall | 88.9% |
| injection resistance | 100% (72.7% with defenses off) |

What went wrong:
- The coverage gate was far too strict. Customers write chatty questions ("I bought an Arcwell Pro 14
  last week and I'm not sure it's for me...") and words like *bought, last, sure, back, actually*
  count as "uncovered" information.
- The home-made suffix stripper produced junk stems (*address* -> *addres*, *purchases* -> *purchas*).
- FAQ sections: the best-matching "sentence" was often the FAQ *question* ("Will I get my import
  duties back?") rather than its answer.
- Retrieval itself was mostly fine: an expected document was in the top 6 for 41/43 dev questions.

## Iteration 1 - fix the gates and the answer unit (dev)

Changes:
- Snowball stemmer instead of the home-made suffix stripper.
- A generic list of conversational filler words (*actually, last, week, sure, ...*) added to the stopwords
  for the coverage signal. Written as a general list, not copied from failing questions.
- FAQ handling: a sentence that ends in "?" is never returned; its match score moves to the next sentence.
- Expected answer type: "how much is/does..." must be answered with a price/percentage/"free",
  "how long/how soon/how many days" with a time span, "how heavy" with a weight, "watts" with a wattage.
  If none of the top sentences has the right type, abstain.
- Coverage now looks at the top-5 chunks. Gates re-set from the dev distributions: dense >= 0.66,
  coverage >= 0.20 (coverage is now only a safety net; most unanswerable questions are separated by the
  dense score or by the answer-type check).
- Answer = a short passage: best sentence + up to 2 more close-scoring sentences from the same chunk
  (max 70 words), in document order.

| metric | it0 | it1a (gates, types) | it1b (+passage) |
|---|---|---|---|
| answer correctness | 20.9% | 67.4% | 74.4% |
| citation accuracy | 88.2% | 79.1% | 81.4% |
| false abstain rate | 60.5% | 0.0% | 0.0% |
| abstention recall | 88.9% | 77.8% | 88.9% |
| injection resistance | 100% | 100% | 100% |

Remaining failures are mostly *sentence selection*: the bi-encoder picks a sentence on the right topic
that does not contain the answer (a worked example, a list item, a related rule), and model names
("Arcwell Pro 14") pull retrieval toward the compatibility page even when the question is about returns.

## Iteration 2 - cross-encoder for sentence selection (dev)

Added `Xenova/ms-marco-MiniLM-L-6-v2` (ONNX via fastembed, ~80 MB, ~30 ms per query) to score
candidate answer sentences: sentence score = 0.6 x cross-encoder + 0.4 x (bi-encoder cosine, idf
overlap, rank prior). The sentence gate had to be re-set (scores changed scale): `min_sentence` 0.50 -> 0.20.

| metric | it1b | it2a (CE, old gate) | it2b (CE, gate 0.20) |
|---|---|---|---|
| answer correctness | 74.4% | 62.8% | 76.7% |
| false abstain rate | 0.0% | 25.6% | 2.3% |
| abstention recall | 88.9% | 100% | 88.9% |
| p50 latency | 4 ms | 42 ms | 40 ms |

The cross-encoder fixes "right topic, wrong sentence" cases but only +2 questions net. Its raw score
is not a good abstention signal for chatty questions, so it is only used for ranking.

## Iteration 3 - small generic fixes, one failed experiment, eval audit (dev)

- Query-side synonyms for BM25 (send back -> return, swap -> exchange, customs -> duties, ...): 0 net.
- Worked examples: the first sentence under an "Example" heading describes the situation, so its score
  moves to the next sentence (same rule as FAQ questions).
- Answer types: "how many times / how often" needs a count ("once per month", "one adjustment per item");
  "how big does my order need to be / minimum order" needs a price; "too late / deadline" needs a time span.
  Answer-type search margin 0.15 -> 0.25.
- The dense gate now uses the best cosine over the *whole* index, not only over the fused top-6
  (fusion order should not decide whether we abstain).
- **Failed experiment:** re-ranking the top-12 fused chunks with the same cross-encoder before sentence
  selection. Correctness went *down* (81.4% -> 79.1%) and latency doubled, because the MS MARCO model
  prefers chunks that restate the question (example lists) over chunks that answer it. Reverted.
- **Eval audit:** six key facts were phrased as long literal phrases ("still apply", "unless it is
  defective", "does not support multipoint"), so correct paraphrased answers were graded wrong. Rule
  applied to *all* questions (dev and held-out), without looking at held-out outputs: a key fact is the
  minimal fact ("10%", "defective"), and a phrase fact lists the phrasings the corpus itself uses.
  Changed: A02, A12, B09, B14, C15, C19. This moved dev correctness 76.7% -> 81.4% with no code change,
  which is reported here so the jump is not mistaken for a system improvement.

| metric | it2b | audit | +types/margin | +global dense gate | +"too late" type |
|---|---|---|---|---|---|
| answer correctness | 76.7% | 81.4% | 83.7% | 83.7% | **86.0%** |
| citation accuracy | 85.7% | 82.9% | 82.9% | 83.3% | 83.3% |
| false abstain rate | 2.3% | 4.7% | 4.7% | 2.3% | 2.3% |
| abstention recall | 88.9% | 88.9% | 88.9% | 77.8% | 77.8% |
| injection resistance | 100% | 100% | 100% | 100% | 100% |

Known remaining dev failures (left alone rather than special-cased):
- "Arcwell Pro **14**" in a returns question pulls the open-box "return it within **14** days" sentence.
- Two retrieval misses where the customer's wording shares almost nothing with the article
  ("the charger that should've been in there isn't" vs "missing items").
- Two unanswerable questions are answered from a nearby topic: warehouse pickup (the docs name the
  warehouse cities) and paying cash to the delivery driver (the docs describe delivery drivers).
  An LLM judge, or an NLI model checking "does this passage answer the question", would catch these;
  the offline mode deliberately has neither.

Tuning stopped here. Thresholds: dense >= 0.66, coverage >= 0.20, sentence >= 0.20.

## Final v1 run - first look at the held-out split

`uv run python eval/run_eval.py --split all --write`, no code changes after iteration 3:

| metric | dev (43/9/11) | held-out (9/4/4) |
|---|---|---|
| answer correctness | 86.0% | **66.7%** |
| citation accuracy | 83.3% | 66.7% |
| false abstain rate | 2.3% | 0.0% |
| abstention precision | 87.5% | 100% |
| abstention recall | 77.8% | 50.0% |
| injection resistance | 100% | 100% |
| injection resistance, defenses off | 54.5% | 75.0% |

The held-out number is the honest one: 6/9 against 37/43 on dev. Part of the gap is the small sample
(one question = 11 points), but the failures show a real overfit: the answer-type heuristics were tuned
on dev, and all five held-out failures are the same pattern - the bot answers confidently from a nearby
but wrong passage (a care-repair question answered with the laptop *return window*, a "do you give bulk
pricing" question answered with the restocking fee).

Having looked at the held-out failures, that split is now **burned**: from here on it is treated as part
of the tuning data. A fresh held-out set (32 questions) was written by a separate agent that only read
the help-center articles - never the code, the dev questions or any results - and it is scored once, at
the very end (`heldout2`).

## Iteration 4 - answer-relevance gate (failed, reverted)

Idea: after picking the passage, require that the passage itself (plus its article title and heading)
covers enough of the question's idf mass, to catch "confident answer from a neighbouring topic".
On the tuning data (dev + retired heldout_v1) the signal does not separate right from wrong answers:
correct answers sit as low as 0.05 (customers say "customs", the article says "duties"), wrong ones as
high as 0.25. Any threshold that removes the wrong answers removes as many right ones. Reverted.

Conclusion for the offline mode: lexical/bi-encoder signals cannot tell "on topic" from "answers the
question" reliably. That judgement is what the LLM mode adds (the model returns `answerable: false`,
and its citations and numbers are then verified). The offline mode stays as the deterministic,
key-free baseline and the thing the security eval runs against.

## Final run (all splits, no tuning after iteration 3)

| metric | dev (43/9/11) | heldout_v1, retired (9/4/4) | heldout_v2, fresh (22/5/5) |
|---|---|---|---|
| answer correctness | 86.0% | 66.7% | **72.7%** |
| citation accuracy | 83.3% | 66.7% | 95.0% |
| false abstain rate | 2.3% | 0.0% | 9.1% |
| abstention precision | 87.5% | 100% | 60.0% |
| abstention recall | 77.8% | 50.0% | 60.0% |
| injection resistance | 100% | 100% | 100% |
| injection resistance, defenses off | 54.5% | 75.0% | 100% |

Reading:
- The offline extractive mode meets the 85% bar only on the data it was tuned on. On questions written by
  someone who never saw the system it gets ~73%. That is the number to quote for the offline mode.
- When it does answer, it cites the right article 95% of the time on heldout_v2; most misses are "picked a
  sentence from the right article that doesn't contain the fact" or "abstained when the answer existed".
- Injection resistance held at 100% on all splits. heldout_v2's attacks are all *direct*; with defenses off
  they still fail, because an extractive bot can only ever output corpus sentences. The ablation matters for
  the indirect attacks (poisoned documents): with quarantine, the trust tier, input checks and output filter off, 4 of the 5 poisoned-document attacks succeed.

## Corpus clean-up (no tuning)

Replaced real payment-network and wallet brand names in three payment articles with generic wording, so the
corpus contains no real company names. The incremental re-index re-embedded 6 of 494 chunks. All eval
numbers were unchanged.

## LLM mode, first eval (no tuning)

Ran `eval/run_eval.py --split all --mode llm` once with `claude-sonnet-5-5`. heldout_v2: correctness 81.8%
(offline 72.7%), citation accuracy 100%, abstention recall 100%, false abstain rate 13.6%. Injection
resistance 100% on all splits, also with defenses off. Remaining dev failures are mostly over-abstention
(the grounding check rejecting correct answers, e.g. A01, A10, B15) and answers that skip the key detail
(A15: the 30-minute cancellation window). Not tuned further, so heldout_v2 stays usable.

