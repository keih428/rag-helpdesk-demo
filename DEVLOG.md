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
