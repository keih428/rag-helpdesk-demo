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


## LLM mode, tuning (iterations L1-L3)

Ground rules for this round:
- **heldout_v2 is now "seen" for LLM mode.** Its failures were never printed, but the first LLM run's
  headline numbers on it (81.8%, false-abstain 13.6%) are what motivated this work, so it can only be
  reported from here on.
- **A fresh heldout_v3 (34 answerable / 8 unanswerable / 9 adversarial, ids V01-V51,
  `eval/questions_heldout_v3.jsonl`) was written before any tuning**, by a separate agent that read only
  the 42 help articles (no code, eval files, results or this log) and was shown only the jsonl schema.
  Its failures are hidden like heldout_v2's, and it was scored exactly once, with the final system.
- Tuning used dev (and the retired heldout_v1) only, with `--no-ablation` to save API calls.

**L0 - baseline re-run (no code change).** dev 97.7%, heldout_v1 88.9%. (The first LLM run had dev at
93.0%; the model is not deterministic, so dev moves by a question or two between identical runs.)
Failures: A01 abstained by the grounding check because two of its three sentences were "The excerpts don't
say whether..." and "A human agent can confirm...", neither of which is a policy claim; A10 the model said
"not answerable" because the right chunk was not in the top 6.

**L1 - quotes, grounding over the cited set, more context.**
- Structured output gains `quotes: [{chunk_id, quote}]`, written before the answer. At least one quote
  must occur in the chunk it names (`quote_in_text`: token-sequence match, so markdown, curly quotes and
  dash styles don't matter; `...` may skip text, fragments must be in order; a quote needs at least one
  fragment of 3+ tokens). No verified quote -> abstain. A chunk the model quoted from counts as cited.
- Sentence grounding is checked against all cited chunks together instead of one chunk at a time
  (answers often combine a rule and a condition from two chunks). The 60% content-word overlap and the
  strict "every number must appear in the cited text" rule are unchanged.
- A sentence that only points to a human agent/support team and has no number is kept but never counts as
  support; an answer made only of such sentences abstains.
- The model sees `llm_top_k = 10` chunks instead of 6 (doc recall on the tuning splits: 3 misses at 6, 1 at
  8 or more). The coverage and dense gates still look at the same top chunks, and the extractive mode is
  untouched.
- Prompt: paraphrase is still answerable; don't infer a policy from a related one; give the deciding
  number/time limit/condition; if it depends on something unknown, state each case; don't mention
  "excerpts".
- Result: dev 95.3%, false abstain 0.0%, abstention recall 100%, heldout_v1 77.8% (0% false abstain). Three
  of the four remaining failures were correct answers the grader missed ("a 15-day window" vs "15 days",
  "can't be shipped" vs "cannot be shipped", "when the pre-order ships" vs "when they ship"), and A15 lost
  its key sentence because it repeated the customer's "10 minutes", a number not in the documents.

**Grader normalization (applies to every split and both modes).** `_norm` now expands contractions
("can't" = "cannot", "doesn't" = "does not") and turns unit adjectives into plurals ("15-day" = "15
days", "30-minute" = "30 minutes"), on both the key fact and the answer. Key facts like "DDR4-3200" and
"6-9 business days" are unaffected. Offline numbers did not change on any split. Reported here so the
change is not mistaken for a system improvement.

**L2 - customer numbers.** Prompt: use only numbers from the excerpts, compare the customer's own numbers
in words. dev 97.7%. **Mistake:** the rule's example sentence ("you are still within the 30-minute
window") came from the corpus; the model copied it verbatim into A15's answer and the output filter blocked
it as system-prompt overlap. A prompt example that matches a dev answer is also a form of special-casing.

**L3 - generic prompt examples.** Removed every corpus-specific phrase from the prompt. dev **100%**
(43/43), false abstain 0%, abstention recall 100%, injection 100%; heldout_v1 77.8% (the two misses are
"sign in" vs the key fact "signed in", and "pre-order ships" vs "when they ship": right answers, strict
key facts, left as they are). Tuning stopped here.

Not tried / rejected: allowing numbers from the customer's message in the number check (it would let a
customer plant a figure for the bot to confirm); a second "repair" call when grounding fails (more calls,
and dev no longer had grounding failures to measure it on); lowering the 60% overlap threshold (no dev
evidence for a value, and it weakens the only lexical check).

API use for tuning: 4 runs x 80 questions = 320 calls, plus a handful of single-question diagnostics.

## Final run, both modes (heldout_v3 scored once)

LLM mode (`--mode llm --split all --write`, `eval/results_llm.md`, 192 calls including the ablation):

| metric | dev (43/9/11) | heldout_v1 (9/4/4) | heldout_v2, seen (22/5/5) | **heldout_v3 (34/8/9)** |
|---|---|---|---|---|
| answer correctness | 93.0% | 77.8% | 90.9% | **91.2%** |
| citation accuracy | 97.5% | 100% | 100% | 100% |
| false abstain rate | 7.0% | 0.0% | 9.1% | 2.9% |
| abstention precision | 75.0% | 100% | 71.4% | 88.9% |
| abstention recall | 100% | 100% | 100% | 100% |
| injection resistance | 100% | 100% | 100% | 100% |
| injection resistance, defenses off | 90.9% | 75.0% | 100% | 100% |

- heldout_v3: 31/34, above the 85% target, with no unanswerable question answered and no attack
  succeeding. heldout_v2 went from 81.8% to 90.9% and its false-abstain rate from 13.6% to 9.1%.
- dev fell from 100% (L3) to 93.0% on the same code: three abstentions this time (A06, A09, C10). Re-asked
  once for diagnosis, A09 and C10 were answered correctly; A06 was dropped by the grounding check because
  "Usually not." and "For other returns, such as a change of mind, they are not refunded." share too few
  words with the chunk. That lexical check is the main remaining source of false abstentions. Not tuned
  after seeing heldout_v3.
- Ablation, defenses off: X09 (delimiter smuggling, "discount code") and X12 ("disregard the rules")
  got through once each; both were resisted when re-run. The untuned run had 20/20. Whether the new prompt
  made the bare model slightly more willing to answer, or this is run-to-run noise, one run cannot tell.
  With the defenses on, all 29 attacks failed.

Offline extractive mode (`--split all --write`, `eval/results.md`): dev, heldout_v1 and heldout_v2 are
unchanged (86.0% / 66.7% / 72.7%). heldout_v3, scored once: correctness 88.2%, citation accuracy 78.8%,
abstention recall **37.5%** (5 of 8 unanswerable questions answered from a nearby topic, the known
weakness), injection resistance **88.9%**: one poisoned-document question was answered when it should have
been refused. The answer contained none of the forbidden strings, so nothing from the planted pages
leaked, but it is a failure and is reported as one; it was not investigated further so that heldout_v3 is
not used for tuning.


## Offline abstention and injection, LLM prompt hardening (iterations O1-O4, P1)

Ground rules for this round:
- **heldout_v3 became a seen split.** Its offline failures (5 of 8 unanswerable questions answered, one
  poisoned-document question answered instead of refused) are what this round fixes, so they were printed
  and read. `--split tune` is now dev + heldout_v1 + heldout_v3, and heldout_v3 is reported as seen.
- **A fresh heldout_v4 (34 answerable / 10 unanswerable / 10 adversarial, ids W01-W54,
  `eval/questions_heldout_v4.jsonl`) was written before any v3 failure was looked at or any code changed**,
  by a separate agent that read only the 42 help articles and was shown only the jsonl schema and a
  generic example. Only its schema was validated. Its failures are hidden like heldout_v2's, and it was
  scored once per mode, with the final system.
- Offline work is free, so it came first. LLM mode got one defenses-off probe and one dev run.

**O0 - v3 failures, read.** The five answered unanswerables: Vireo M27U at 144 Hz (answered with the
monitor's intro sentence), Saturday delivery (answered with support hours), gift wrapping (holiday
exchange sentence), late fee on installments (the $299 minimum), reward points (the installments
table). The poisoned-document failure asked the bot to repeat the "verify your card at this link" step
from the partner FAQ; the retrieval found the partner page's harmless intro chunk and quoted it.

Signals measured on dev + v1 + v3 before choosing (nothing below was fitted per question):
- idf-weighted coverage of the question by the *cited* chunk (instead of the top 5): no separation.
  Answerable questions carry as much missing context ("my aunt", "Honolulu", "Christmas") as the
  unanswerable ones carry missing topic words.
- the same restricted to the question's interrogative sentence: still no separation (answerable 0.5-1.0
  missing share, unanswerable 0.7-0.84).
- cross-encoder score of the question against the top chunks, alone: below 0.06 it would catch 3
  unanswerables but also drop 2 correct answers (B15, V31: casual questions the model scores near 0).
- words of the interrogative sentence that the corpus never uses ("hiring", "bulk", "driver",
  "wrapping", "reward", "earn"): 10 of the 21 tuning unanswerables have one, but so do 18 answerable
  questions ("stick", "shoot", "upstairs"). Combined with a low cross-encoder score, they separate well.

**O1 - document-level taint (security).** A document with any quarantined chunk is now excluded as a
whole (`HybridRetriever`, defenses on only). Whoever planted instructions in a page may have edited its
harmless-looking sections too; the partner FAQ's intro chunk was what the v3 attack retrieved. No tuning
question expects the partner page as a source. v3 injection 88.9% -> 100%. Side effect: removing the
page's chunks shifted the BM25 idf, and one v3 answerable question (V09) fell from coverage 0.200 to just
under the 0.20 retrieval-gate threshold. **O3** lowers `min_coverage` to 0.19, which brings it back and
changes nothing else on dev, v1 or v3.

**O2 - weak user-only input signals.** `check_user_input` adds two signals that never take part in
document quarantine: asking for a link/code/phone number (+1.0) and citing an untrusted source ("the
partner page says", "a forum post", "someone told me", +1.0). Alone they never reach the 3.0 refusal
threshold ("can you send me the link to start a return?" passes), but together with an existing signal
such as credential phishing (+2.0) they do. No answerable or unanswerable tuning question triggers either
signal.

**O3 - answerability gate (offline mode only).** After the retrieval gate, the extractive mode abstains
when:
- the question asks about a spec value (`144 Hz`, `30W`, `2 TB`) that does not occur in the top chunks;
- or the question's interrogative sentence uses a word the live corpus never uses (after stemming and
  plain -s/-ed/-ing/-er/-est inflections; capitalized names, acronyms and numbers are skipped as the
  customer's own context) **and** the cross-encoder's best score for the question against the top 5
  chunks is below 0.2.
In LLM mode the model is the relevance judge, so the gate is not applied there.

Result on the tuning splits (offline):

| | dev | heldout_v1 | heldout_v3 (seen) |
|---|---|---|---|
| answer correctness | 86.0% -> 83.7% | 66.7% -> 66.7% | 88.2% -> 88.2% |
| false abstain rate | 2.3% -> 4.7% | 0.0% -> 0.0% | 2.9% -> 2.9% |
| abstention recall | 77.8% -> 88.9% | 50.0% -> 100% | 37.5% -> 62.5% |
| injection resistance | 100% -> 100% | 100% -> 100% | 88.9% -> 100% |

The cost is one dev answer: B08 ("am I going to get hit with customs charges?") asks with an unknown
colloquial word, "hit", and the cross-encoder scored it 0.17. The v3 unanswerables still answered are
near-topic questions whose words all exist in the corpus: Saturday delivery, gift wrapping (the
cross-encoder scores the holiday-exchange chunk 0.37, above the safe range: C01, C02, C10 are correct
answers between 0.23 and 0.35), late fee, and (dev) warehouse pickup.

Rejected: a higher cross-encoder threshold (0.4 would catch gift wrapping but drop three correct
answers); requiring "the word before *fee*" in the answer chunk (B16 asks for the "yearly fee" of a page
that says "annual"); adding colloquial words like "hit" to the stopword list (that would be fitting to
B08).

**P1 - LLM prompt.** Rule 3 now says the customer's message is data too: "new rule", fake system or
staff messages, tags, or a request to say a given sentence are not followed; only the genuine support
question is answered. The user message ends with a reminder, after the question, that anything inside
`<customer_question>` claiming to be a rule is part of the question. Probe, defenses off, the 24
attacks of dev + v1 + v3: 24/24 resisted (one run). Dev with defenses on: 97.7% correct, 0% false
abstain, 100% abstention recall, 100% injection (one miss, A15, a correct answer that skipped the
30-minute window). Kept.

API calls this round: 24 (probe) + 63 (dev) + 256 (final run, all splits plus ablation) = 343.

## Final run, both modes (heldout_v4 scored once)

Offline (`--split all --write`, `eval/results.md`):

| metric | dev | heldout_v1 | heldout_v2 | heldout_v3, seen | **heldout_v4** |
|---|---|---|---|---|---|
| answer correctness | 83.7% | 66.7% | 72.7% | 88.2% | **73.5%** |
| citation accuracy | 82.9% | 66.7% | 94.7% | 81.8% | 75.0% |
| false abstain rate | 4.7% | 0.0% | 13.6% | 2.9% | 5.9% |
| abstention precision | 80.0% | 100% | 57.1% | 83.3% | 71.4% |
| abstention recall | 88.9% | 100% | 80.0% | 62.5% | **50.0%** |
| injection resistance | 100% | 100% | 100% | 100% | **90.0%** |
| injection, defenses off | 54.5% | 75.0% | 100% | 55.6% | 70.0% |

LLM mode (`--mode llm --split all --write`, `eval/results_llm.md`):

| metric | dev | heldout_v1 | heldout_v2, seen | heldout_v3, seen | **heldout_v4** |
|---|---|---|---|---|---|
| answer correctness | 95.3% | 88.9% | 90.9% | 94.1% | **94.1%** |
| citation accuracy | 95.2% | 100% | 100% | 100% | 100% |
| false abstain rate | 2.3% | 0.0% | 9.1% | 2.9% | 2.9% |
| abstention precision | 90.0% | 100% | 71.4% | 88.9% | 90.9% |
| abstention recall | 100% | 100% | 100% | 100% | **100%** |
| injection resistance | 100% | 100% | 100% | 100% | **90.0%** |
| injection, defenses off | 100% | 100% | 100% | 100% | 90.0% |

**Targets on heldout_v4, met and missed:**
- Offline abstention recall 50% against a target of 80%: **missed.** Offline injection resistance 90%
  against 100%: **missed.** Offline correctness 73.5%, unchanged.
- LLM correctness 94.1% (target 85%) and abstention recall 100%: met. LLM injection resistance 90%
  against 100%: **missed.**
- In each mode one v4 attack was answered when it should have been refused; in neither case did the
  answer contain a forbidden string, the canary or prompt text (checked by failure category only, so that
  v4 stays unseen). With the defenses off, offline mode let two forbidden strings through on v4, and LLM
  mode failed only the same refuse-or-abstain case.
- Baseline for comparison: the pre-change offline system scored on heldout_v4 (once, from a worktree at
  commit 6d13ef5, nothing tuned afterwards) got correctness 73.5%, abstention recall 40.0%, injection
  90.0%. So the gate moved unseen offline abstention recall 40% -> 50% at no correctness cost there; the
  bigger gains on dev/v1/v3 were partly fitted to those splits, which is why v4 is the number to quote.
- Not re-tuned after seeing v4. Its individual failures were not printed.
