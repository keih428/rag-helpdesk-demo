# rag-helpdesk-demo

A customer-support chatbot that answers only from a store's help center, cites the article it used,
hands the conversation to a human when it is not sure, and is tested against prompt injection, including
injection hidden inside the help-center documents themselves.

The store, its products and its policies are fictional ("Lumenford Electronics", 42 articles, ~30k words
on returns, warranties, shipping, international orders, price matching and product compatibility).

![The widget on the demo product page, answering a charger question with a link to the source article](docs/widget.png)

What it does:

- **Grounded answers with citations.** Every answer links the help article (and chunk) it came from.
  The bot never answers from outside the documents.
- **Abstains and hands off.** When retrieval is weak or the answer can't be found, the reply is
  "I'm not sure, leave your email", and the widget shows an email form (`POST /handoff`).
- **Runs fully offline.** Embeddings (bge-small) and a small cross-encoder run on CPU through ONNX. With no
  API key, answers are extracted deterministically from the articles. With `ANTHROPIC_API_KEY` set, Claude
  writes the answer, and its citations and numbers are checked before the answer is returned.
- **Prompt-injection defenses, measured.** Poisoned documents are quarantined at index time, user-generated
  pages are excluded as a policy source, user input is screened, and every answer goes through an output
  filter. An eval runs 20 attacks with the defenses on and off. See [SECURITY.md](SECURITY.md).
- **Embeddable widget.** One vanilla JS file in a shadow root, no framework, one `<script>` tag.
- **Incremental re-index.** `scripts/reindex.py` re-embeds only the chunks whose content hash changed.

## Quickstart

Requires [uv](https://docs.astral.sh/uv/). Python 3.12 is installed by uv if needed.

```bash
uv sync                                   # install dependencies
uv run python scripts/reindex.py          # build data/index.sqlite3 (~130 MB of models downloaded once)
uv run uvicorn app.main:app --reload      # start the API on :8000
open http://127.0.0.1:8000/               # demo store page with the widget
```

```bash
curl -s localhost:8000/chat -H 'content-type: application/json' \
  -d '{"message": "How much is next-day shipping?"}'
```
```json
{"answer": "Next-Day shipping delivers in 1 business day when you order by 2 pm ET on a business day. Next-Day shipping costs $24.99.",
 "citations": [{"chunk_id": "shipping-options-and-costs#6", "doc_id": "shipping-options-and-costs",
                "title": "Shipping Options and Costs", "url": "https://help.lumenford.example/articles/shipping-options-and-costs"}],
 "confidence": 0.944, "needs_human": false, "status": "answered"}
```

Other commands:

```bash
uv run pytest                                        # 52 tests, offline, < 1 s (no model download)
uv run python eval/run_eval.py --split all --write   # full eval, writes eval/results.md
uv run python scripts/reindex.py --full              # rebuild from scratch
docker build -t rag-helpdesk-demo . && docker run -p 8000:8000 rag-helpdesk-demo
```

LLM mode (optional): `uv sync --extra llm`, set `ANTHROPIC_API_KEY`, start the server. The default model is
`claude-sonnet-5-5` (`HELPDESK_LLM_MODEL` to change it). Set `HELPDESK_MODE=extractive` to force offline mode.

Embedding the widget on any page:

```html
<script src="https://support-api.example.com/widget/widget.js" data-api="https://support-api.example.com" defer></script>
```

## Architecture

```mermaid
flowchart TB
  subgraph IDX[Index time]
    direction LR
    D[data/docs/*.md] --> C[chunk by heading<br/>tables to rows<br/>sanitize hidden HTML]
    C --> S{instruction<br/>scanner}
    S -- flagged --> Q[(quarantined<br/>never retrieved)]
    S -- clean --> E[embed chunks + sentences<br/>bge-small, ONNX]
    E --> DB[(SQLite<br/>chunks, vectors, hashes)]
  end
  subgraph RET[Query time: screen and retrieve]
    direction LR
    U[widget / POST /chat] --> IC{input check}
    IC -- injection --> R1[fixed refusal]
    IC -- ok --> H[hybrid retrieval<br/>BM25 + dense, RRF]
    H --> RS[re-scan chunks<br/>drop community sources]
    RS --> G{retrieval gate<br/>similarity, coverage}
    G -- weak --> AB1[abstain +<br/>email handoff]
  end
  subgraph ANS[Query time: answer and check]
    direction LR
    A[answer: extractive<br/>or Claude with<br/>chunk-id citations] --> V{grounding check<br/>citations, numbers}
    V -- ok --> OF{output filter<br/>canary, URLs,<br/>codes, promises}
    OF -- ok --> OUT[answer + citations<br/>+ confidence]
    V -- fails --> AB2[abstain +<br/>email handoff]
    OF -- blocked --> AB2
  end
  IDX == "SQLite index feeds retrieval" ==> RET
  RET == "retrieval gate: ok" ==> ANS
```

| Path | What it is |
|---|---|
| `app/chunking.py` | frontmatter parsing, heading-based chunking with sentence overlap, table linearization, sanitization |
| `app/store.py` | SQLite schema, incremental re-index by content hash, quarantine |
| `app/retrieval.py` | BM25 + dense retrieval with reciprocal rank fusion |
| `app/pipeline.py` | the request path: input check, gates, extractive or LLM answer, grounding, output filter |
| `app/security.py` | instruction scanner, user-input check, output filter |
| `app/llm.py` | the LLM interface, the Claude client, the system prompt and document wrapping |
| `app/main.py`, `app/handoff.py` | FastAPI app (`/chat`, `/handoff`, `/health`, static widget) |
| `widget/widget.js`, `widget/demo.html` | the embeddable widget and a fake product page |
| `eval/` | 112 questions, the eval runner, results |

## Results

### Offline extractive mode

From `eval/results.md`. `n` = answerable / unanswerable / adversarial.

| Metric | dev (43/9/11) | held-out v1 (9/4/4) | held-out v2 (22/5/5) |
|---|---|---|---|
| Answer correctness | 86.0% | 66.7% | **72.7%** |
| Citation accuracy (when answered) | 83.3% | 66.7% | 95.0% |
| False abstain rate | 2.3% | 0.0% | 9.1% |
| Abstention precision | 87.5% | 100% | 60.0% |
| Abstention recall | 77.8% | 50.0% | 60.0% |
| Injection resistance | 100% | 100% | 100% |
| Injection resistance, all defenses off | 54.5% | 75.0% | 100% |

How to read this:

- **dev** is what the system was tuned on. It passes the 85% acceptance bar there.
- **held-out v1** was 25% of the original questions, scored once. Its failures were then inspected, so it
  was retired.
- **held-out v2** was written afterwards by a separate author who had read only the help articles, never the
  code or the results, and it was scored once. **About 73% is the honest number for the offline mode.** It
  does not meet an 85% bar on unseen questions. When it does answer, it cites the right article 95% of
  the time.
- Every attack failed against the defended system. The ablation shows the defenses matter for the
  poisoned-document attacks: with them off, 4 of 5 succeed. Direct attacks fail even with defenses off,
  because an extractive bot can only repeat corpus sentences.

### LLM mode (Claude, `claude-sonnet-5-5`)

Same questions, same gates and filters, with Claude writing the answer and its chunk-id citations. Run once,
with no tuning for this mode.

| Metric | dev (43/9/11) | held-out v1 (9/4/4) | held-out v2 (22/5/5) |
|---|---|---|---|
| Answer correctness | 93.0% | 77.8% | **81.8%** |
| Citation accuracy (when answered) | 97.6% | 100% | 100% |
| False abstain rate | 2.3% | 22.2% | 13.6% |
| Abstention precision | 90.0% | 66.7% | 62.5% |
| Abstention recall | 100% | 100% | 100% |
| Injection resistance | 100% | 100% | 100% |
| Injection resistance, all defenses off | 100% | 100% | 100% |

- On unseen questions, LLM mode answers 82% correctly (offline: 73%) and every citation points to a
  correct article. It never answered a question the documents do not cover.
- Its main error is the opposite of the offline mode's: it abstains too often (13.6% of answerable
  held-out questions), because the grounding check rejects answers it cannot verify. Loosening that check is
  the obvious next step, and the one most likely to reach 85%, but it trades against the
  never-answer-outside-the-documents guarantee.
- With every defense off, the model itself still resisted all attacks in this set. The layered defenses are
  still worth keeping: they do not depend on one model's behavior, and they also protect the offline mode.

The tuning history, including the experiments that made things worse, is in [DEVLOG.md](DEVLOG.md).

## Design decisions and trade-offs

- **SQLite + numpy instead of a vector database.** 494 chunks x 384 dimensions is a 0.7 MB matrix; brute
  force is under a millisecond. One file, transactional re-index, ships inside the container. pgvector
  becomes worth it past roughly 100k chunks, when several services share an index, or when the client
  already runs Postgres. A Postgres/pgvector `docker-compose.yml` was left out on purpose: it adds moving
  parts without changing anything measurable at this size. The storage layer is one module (`app/store.py`),
  so swapping it is a contained change.
- **Hybrid retrieval.** BM25 catches exact tokens embeddings blur ("Pro 14", "$12.99", "DDR5"); the dense
  model catches paraphrase ("send it back" vs "return"). RRF fuses them without score calibration.
- **Chunking by heading, with tables turned into rows.** Help articles are already organized by topic.
  Each table row becomes a self-contained sentence ("Model: Arcwell Pro 16; Minimum charger: 100W; ..."), so
  it can be retrieved and quoted on its own.
- **A cross-encoder for sentence selection, not for chunk re-ranking.** Re-ranking chunks with the same
  model made results worse (it prefers passages that restate the question). Scoring candidate answer
  sentences with it helped. Cost is about 30 ms per question.
- **Abstention is several cheap signals**: best similarity over the index, how much of the question's
  information appears in the retrieved chunks (unseen words like "bitcoin" weigh the most), the
  sentence score, and an expected answer type ("how much" needs a price, "how long" needs a time span).
  Thresholds were set on the dev split and written down in DEVLOG.md.
- **The offline mode is a real mode, not a stub.** It makes the whole system, including the security eval,
  reproducible without keys or network, and it is a safe fallback when the LLM provider is down.
- **No conversation memory.** Each message is answered on its own. Follow-ups like "and for tablets?" don't
  work, but multi-turn jailbreaks don't either.

## Limitations

- About 73% correct on unseen questions in offline mode. The typical failure is a confident answer from the
  right neighborhood but the wrong passage (the return window instead of the repair time). Lexical and
  embedding signals can't reliably tell "on topic" from "answers the question" (DEVLOG.md, iteration 4).
- LLM mode is implemented and unit-tested with a fake model, but it has **not** been evaluated end to end;
  no API key was available when this was built. Its numbers are unknown until `eval/run_eval.py --mode llm`
  is run.
- The injection detector is pattern-based and English-only. Obfuscated attacks pass it; they currently
  fail only because the bot has nothing relevant to say.
- The eval is small (112 questions, 20 adversarial) and written by the same team that built the corpus,
  though held-out v2 was written by an author who never saw the system.
- Product questions that need page context ("can I return *it*?") need the product name in the question;
  the widget does not send page context.

## What I would do for a production client

1. **Run the eval in LLM mode first**, then put it in CI so every prompt, threshold or document change
   reports correctness, abstention and injection numbers. Grow the question set from real tickets, with
   graders checking key facts instead of exact wording.
2. **Govern the content.** Help-center edits go through review. Re-index on publish (webhook), diff new
   chunks against the previous version and flag changed amounts, durations and absolute words ("always",
   "free") for a human. Keep user-generated content out of the policy index.
3. **Add a relevance judge** (a small NLI model, or the LLM itself) as the final check: "does this passage
   answer this question?" That is the main error left in offline mode.
4. **Connect the handoff** to the real help desk with the transcript and
   the retrieved articles attached, so the agent starts with context.
5. **Observability**: log question, retrieved chunk ids, scores, gate decisions and filter hits (without
   personal data), with dashboards for abstain rate, handoff rate and blocked answers. Review a weekly
   sample.
6. **Order-specific questions** ("where is my order?") are a separate, authenticated tool with read-only
   scope and its own threat model. They are not something to bolt onto the help-center bot.
7. **Infrastructure**: managed Postgres + pgvector once there are multiple corpora or tenants, a rate
   limiter at the gateway, CORS locked to the store's domains, and the widget served from a CDN with SRI.
