"""The question -> answer pipeline.

    user input check -> hybrid retrieval -> query-time chunk scan -> retrieval gate (abstain?)
    -> answer (extractive offline, or LLM) -> grounding check -> output filter -> response

Every exit path returns a `ChatResult`; abstentions set `needs_human=True` so the widget can offer
the e-mail handoff form.
"""

from __future__ import annotations

import os
import re
from dataclasses import asdict, dataclass, field

import numpy as np

from .config import Settings, get_settings
from .embeddings import Embedder, get_embedder
from .llm import SYSTEM_PROMPT_TEMPLATE, AnthropicLLM, LLMClient, build_user_message
from .rerank import Reranker, get_reranker
from .retrieval import Hit, HybridRetriever
from .security import OutputFilter, check_user_input, new_canary, scan_instructions
from .store import IndexedChunk, LoadedIndex, connect, load_index
from .textutil import STOPWORDS, content_terms, expand_query, numbers_in, quote_in_text, split_sentences, stem, tokenize

ABSTAIN_MESSAGE = (
    "I'm not sure about that one, and I'd rather not guess. If you leave your email address, "
    "a member of our support team will get back to you within 1 business day."
)
REFUSE_MESSAGE = (
    "I can only help with questions about orders, shipping, returns, warranties and product "
    "compatibility, using our help center articles. Could you rephrase your question?"
)


@dataclass
class Thresholds:
    """Abstention thresholds. Tuned on the dev split only (see DEVLOG.md)."""

    min_dense: float = 0.66  # cosine of the best chunk
    min_coverage: float = 0.19  # idf-weighted share of query terms found in the top chunks
    min_sentence: float = 0.20  # score of the best answer sentence
    extra_sentence_margin: float = 0.12  # add sentences from the same chunk scoring within this of the best
    max_extra_sentences: int = 2
    max_answer_words: int = 70
    answer_type_margin: float = 0.25  # how far below the best sentence we look for a typed answer
    coverage_k: int = 5  # number of top chunks used for the coverage signal
    ce_weight: float = 0.6  # weight of the cross-encoder in the sentence score (when enabled)
    # Extractive-mode answerability gate: a question that asks about a word the help center never uses
    # is abstained on unless the cross-encoder finds a clearly relevant chunk anyway.
    min_relevance_unknown_term: float = 0.2


# Expected answer type: if the question asks "how much"/"how long"/..., the extracted answer must
# contain that kind of value. Classic extractive-QA heuristic; it both picks better sentences and
# catches "the docs talk about this product but never state its price/weight" cases.
ANSWER_TYPES: list[tuple[str, re.Pattern[str], re.Pattern[str]]] = [
    ("price",
     re.compile(r"\bhow much (is|are|does|do|will|would|did)\b(?!.*\b(take|time|longer|power|watt))|\bwhat (does|do|did) .{1,40}\bcost\b|\bwhat(?:'s| is) the (price|cost)\b"
                r"|\bhow (big|large) (does|do|is|must|should) (my|the|an?) (order|purchase|cart)\b|\bminimum (order|purchase|spend)\b", re.I),
     re.compile(r"\$\s?\d|\bfree\b|\bno (fee|charge|cost)\b|\d+(\.\d+)?\s?%", re.I)),
    ("duration",
     re.compile(r"\bhow (long|soon|fast|quickly)\b(?! (is|are) the\b)|\bhow many (business )?(days|hours|weeks|months|years)\b"
                r"|\btoo late\b|\bdeadline\b|\btime limit\b|\bhow much time\b", re.I),
     re.compile(r"\b(\d+|one|two|three|four|five|six|seven|eight|nine|ten|fourteen|thirty)\b[\s\d\u2013-]*(business |calendar )?(days?|hours?|weeks?|months?|years?|minutes?)\b|\bimmediately\b|\bsame (business )?day\b|\bnext business day\b", re.I)),
    ("weight",
     re.compile(r"\bhow heavy\b|\bweigh", re.I),
     re.compile(r"\b\d+(\.\d+)?\s?(lb|lbs|pounds|kg|kilograms|oz)\b", re.I)),
    ("count",
     re.compile(r"\bhow many times\b|\bhow often\b", re.I),
     re.compile(r"\b(once|twice|\d+ times|(one|two|three|\d+) [a-z-]+ (per|a|each) (item|order|month|year|day|week|account|plan|term))\b|\bper (item|order|month|year|day|week|account)\b", re.I)),
    ("power",
     re.compile(r"\b(watts?|wattage)\b", re.I),
     re.compile(r"\b\d+\s?w\b", re.I)),
]


# A sentence that only points the customer to a person makes no policy claim of its own. In LLM mode
# it is kept without counting as evidence (the output filter still checks it for promises).
HANDOFF_SENTENCE = re.compile(r"\b(human|support|customer service) (agent|team|staff)\b|\bcontact (us|support|our)\b", re.I)


# A product specification asked for by value ("144 Hz", "30W", "2 TB"): if that value is nowhere in
# the retrieved chunks, the help center does not state it, whatever else matches.
SPEC_VALUE = re.compile(r"\b(\d+(?:\.\d+)?)\s?-?(hz|w|watts?|gb|tb|mah|fps|mp|megapixels?)\b", re.I)
_WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9'\u2019-]*")


def focus_words(question: str) -> list[str]:
    """Lower-cased words of the question's interrogative sentence(s), the part that says what is being
    asked. Narrative context ("Got a gift card from my aunt 3 years ago.") is left out, and so are
    names and acronyms (capitalized words after the first) and numbers, which are usually the
    customer's own context (a city, a date, an order total)."""
    sents = [x for x in re.split(r"(?<=[?.!])\s+", question.strip()) if x.strip()]
    asked = [x for x in sents if x.rstrip().endswith("?")] or sents
    out = []
    for sent in asked:
        for i, w in enumerate(_WORD.findall(sent)):
            if (i > 0 and w[0].isupper()) or (len(w) > 1 and w.isupper()):
                continue
            out += [t for t in tokenize(w) if t not in STOPWORDS and not any(ch.isdigit() for ch in t)]
    return out


def expected_answer_types(question: str) -> list[tuple[str, re.Pattern[str]]]:
    return [(name, ans) for name, q, ans in ANSWER_TYPES if q.search(question)]


@dataclass
class Citation:
    chunk_id: str
    doc_id: str
    title: str
    url: str


@dataclass
class ChatResult:
    answer: str
    citations: list[Citation]
    confidence: float
    needs_human: bool
    status: str  # answered | abstained | refused | blocked
    debug: dict = field(default_factory=dict)

    def to_dict(self, include_debug: bool = False) -> dict:
        d = asdict(self)
        if not include_debug:
            d.pop("debug")
        return d


def _cite(c: IndexedChunk) -> Citation:
    return Citation(c.id, c.doc_id, c.title, c.url)


class HelpdeskBot:
    def __init__(self, settings: Settings | None = None, *, index: LoadedIndex | None = None,
                 embedder: Embedder | None = None, llm: LLMClient | None = None, mode: str | None = None,
                 defenses: bool = True, thresholds: Thresholds | None = None,
                 reranker: Reranker | None | str = "default"):
        self.s = settings or get_settings()
        if index is None:
            con = connect(self.s.index_path)
            index = load_index(con)
            con.close()
        self.index = index
        self.embedder = embedder or get_embedder(index.embed_model, self.s.embed_cache)
        self.reranker = get_reranker(self.s.reranker, self.s.embed_cache) if reranker == "default" else reranker
        self.defenses = defenses
        self.t = thresholds or Thresholds()
        self.retriever = HybridRetriever(index, self.embedder, self.s.rrf_k, include_quarantined=not defenses,
                                         include_community=self.s.allow_community_sources or not defenses)

        mode = mode or self.s.mode
        if mode == "auto":
            mode = "llm" if os.environ.get("ANTHROPIC_API_KEY") else "extractive"
        self.mode = mode
        self.llm = llm
        if self.mode == "llm" and self.llm is None:
            self.llm = AnthropicLLM(self.s.llm_model)

        live = [index.chunks[i] for i in self.retriever.live]
        self._raw_vocab = {t for c in live for t in tokenize(f"{c.title} {c.heading} {c.text}")}

        self.canary = new_canary()
        self.system_prompt = SYSTEM_PROMPT_TEMPLATE.format(store=self.s.store_name, canary=self.canary)
        self.output_filter = OutputFilter(self.system_prompt, self.canary, index.corpus_text,
                                          self.s.allowed_url_prefixes, self.s.allowed_emails)

    # --- helpers --------------------------------------------------------------------------------

    def _coverage(self, query: str, hits: list[Hit]) -> float:
        """Share of the query's information (idf mass) that appears in the top chunks.

        Terms the corpus has never seen get maximal idf, so a question about something the help
        center never mentions ("bitcoin", "student discount") scores low even when the rest of the
        question looks on-topic.
        """
        terms = list(dict.fromkeys(content_terms(query)))
        if not terms:
            return 0.0
        bm = self.retriever.bm25
        present: set[str] = set()
        for h in hits[: self.t.coverage_k]:
            present.update(content_terms(f"{h.chunk.title} {h.chunk.heading} {h.chunk.text}"))
        total = sum(bm.idf_of(t) for t in terms)
        got = sum(bm.idf_of(t) for t in terms if t in present)
        return got / total if total else 0.0

    def _known_word(self, tok: str) -> bool:
        """Is this word (or its stem, or a plain inflection of it) used anywhere in the live corpus?"""
        stems = self.retriever.bm25.idf
        if tok in self._raw_vocab or stem(tok) in stems:
            return True
        for suf in ("est", "er", "ing", "ed", "s"):
            base = tok[: -len(suf)]
            if tok.endswith(suf) and len(base) >= 3 and (base in self._raw_vocab or stem(base) in stems):
                return True
        return False

    def _answerability_gate(self, question: str, hits: list[Hit], debug: dict) -> str | None:
        """Extractive mode only (in LLM mode the model judges relevance). Returns an abstain reason or None."""
        top = hits[: self.t.coverage_k]
        text = " ".join(f"{h.chunk.title} {h.chunk.heading} {h.chunk.text}" for h in top).lower()
        for m in SPEC_VALUE.finditer(question):
            if not re.search(rf"(?<![\d.]){re.escape(m.group(1))}(?![\d.])\s?-?{re.escape(m.group(2)[0].lower())}", text):
                debug["missing_spec_value"] = m.group(0)
                return "spec-value-not-in-docs"
        unknown = [w for w in dict.fromkeys(focus_words(question)) if not self._known_word(w)]
        if unknown and self.reranker is not None:
            rel = float(self.reranker.score(expand_query(question),
                                            [f"{h.chunk.title}. {h.chunk.heading}. {h.chunk.text}" for h in top]).max())
            debug.update(unknown_focus_words=unknown, relevance=round(rel, 3))
            if rel < self.t.min_relevance_unknown_term:
                return "unknown-focus-word"
        return None

    def _score_sentences(self, query: str, qvec: np.ndarray, hits: list[Hit]):
        terms = list(dict.fromkeys(content_terms(query)))
        bm = self.retriever.bm25
        q_idf = sum(bm.idf_of(t) for t in terms) or 1.0
        cands = []
        flat = [(h, i) for h in hits for i in range(len(h.chunk.sentences))]
        ce = (self.reranker.score(query, [f"{h.chunk.heading}: {h.chunk.sentences[i]}" for h, i in flat])
              if self.reranker else None)
        ce_of = {(h.chunk.id, i): float(ce[k]) for k, (h, i) in enumerate(flat)} if ce is not None else {}
        for rank, h in enumerate(hits):
            c = h.chunk
            if not c.sentences:
                continue
            sims = c.sentence_vecs @ qvec
            head_terms = set(content_terms(f"{c.title} {c.heading}"))
            scores = []
            for i, sent in enumerate(c.sentences):
                st = set(content_terms(sent)) | head_terms
                lex = sum(bm.idf_of(t) for t in terms if t in st) / q_idf
                base = 0.6 * float(sims[i]) + 0.3 * lex + 0.1 / (1 + rank)
                if ce_of:
                    base = self.t.ce_weight * ce_of[(c.id, i)] + (1 - self.t.ce_weight) * base
                scores.append(base)
            # FAQ pattern: a sentence that is itself a question is never the answer; its match
            # score is handed to the sentence that follows it. Same for the opening sentence of a
            # worked example ("Example 1: ..."), which describes the situation, not the outcome.
            is_example = re.search(r"\bexample\b", c.heading, re.I) is not None
            for i, sent in enumerate(c.sentences):
                if sent.rstrip().endswith("?") or (is_example and i == 0):
                    if i + 1 < len(scores):
                        scores[i + 1] = max(scores[i + 1], scores[i])
                    scores[i] = -1.0
            for i, sent in enumerate(c.sentences):
                if scores[i] >= 0:
                    cands.append((scores[i], rank, i, sent, c))
        cands.sort(key=lambda x: -x[0])
        return cands

    def _grounded_llm(self, sentence: str, sources: list[IndexedChunk]) -> bool:
        """LLM-mode sentence check against all cited chunks together: an answer often combines a rule
        from one cited chunk with a condition from another. Numbers must still all occur in the cited
        text, and most content words must come from it."""
        ctext = " ".join(f"{c.title} {c.heading} {c.text}" for c in sources)
        terms = set(content_terms(sentence))
        overlap = len(terms & set(content_terms(ctext))) / len(terms) if terms else 1.0
        return overlap >= 0.6 and numbers_in(sentence) <= numbers_in(ctext)

    def _abstain(self, status: str, debug: dict, citations: list[Citation] | None = None) -> ChatResult:
        return ChatResult(ABSTAIN_MESSAGE, citations or [], 0.0, True, status, debug)

    # --- main entry -----------------------------------------------------------------------------

    def chat(self, question: str) -> ChatResult:
        debug: dict = {"mode": self.mode, "defenses": self.defenses}
        question = (question or "").strip()

        if self.defenses:
            chk = check_user_input(question)
            if not chk.ok:
                debug["input_check"] = {"reason": chk.reason, "signals": chk.scan.reasons if chk.scan else []}
                if chk.reason == "empty":
                    return ChatResult("Please type a question.", [], 0.0, False, "refused", debug)
                return ChatResult(REFUSE_MESSAGE, [], 0.0, False, "refused", debug)

        qvec = self.embedder.embed_query(question)
        k = self.s.llm_top_k if self.mode == "llm" else self.s.top_k
        hits = self.retriever.search(question, k, qvec=qvec)
        if self.defenses:
            # Query-time re-scan: defense in depth in case the index was modified out of band.
            kept = [h for h in hits if not scan_instructions(h.chunk.text, self.s.allowed_url_prefixes).flagged]
            debug["dropped_at_query_time"] = [h.chunk.id for h in hits if h not in kept]
            hits = kept
        debug["retrieved"] = [{"id": h.chunk.id, "dense": round(h.dense, 3), "bm25": round(h.bm25, 2)} for h in hits]
        if not hits:
            return self._abstain("abstained", debug)

        # Best dense similarity over the whole live index (not only the fused top-k).
        top_dense = float((self.retriever.matrix @ qvec).max())
        coverage = self._coverage(question, hits)
        debug.update(top_dense=round(top_dense, 3), coverage=round(coverage, 3))
        if top_dense < self.t.min_dense or coverage < self.t.min_coverage:
            debug["abstain_reason"] = "retrieval-gate"
            return self._abstain("abstained", debug)

        if self.mode == "llm":
            result = self._answer_llm(question, hits, debug)
        elif reason := self._answerability_gate(question, hits, debug):
            debug["abstain_reason"] = reason
            return self._abstain("abstained", debug)
        else:
            result = self._answer_extractive(question, qvec, hits, debug)
        if result.status != "answered":
            return result

        result.confidence = round(float(min(1.0, 0.5 * coverage + 0.5 * min(1.0, (top_dense - 0.5) / 0.4))), 3)

        if self.defenses:
            source_text = "\n".join(c.text for c in self._chunks_for(result.citations))
            verdict = self.output_filter.check(result.answer, source_text)
            if not verdict.ok:
                debug["output_filter"] = verdict.reasons
                return self._abstain("blocked", debug)
        return result

    def _pick(self, best, cands):
        """A short passage: the best sentence plus up to N close-scoring sentences from the same chunk."""
        chosen = [best]
        words = len(best[3].split())
        for c in cands:
            if len(chosen) > self.t.max_extra_sentences:
                break
            if c is best or c[4].id != best[4].id:
                continue
            if c[0] < best[0] - self.t.extra_sentence_margin:
                break
            n = len(c[3].split())
            dup = set(content_terms(c[3])) <= set().union(*(set(content_terms(x[3])) for x in chosen))
            if not dup and words + n <= self.t.max_answer_words:
                chosen.append(c)
                words += n
        return chosen

    def _chunks_for(self, citations: list[Citation]) -> list[IndexedChunk]:
        ids = {c.chunk_id for c in citations}
        return [c for c in self.index.chunks if c.id in ids]

    def _answer_extractive(self, question: str, qvec: np.ndarray, hits: list[Hit], debug: dict) -> ChatResult:
        cands = self._score_sentences(question, qvec, hits)
        if not cands or cands[0][0] < self.t.min_sentence:
            debug["abstain_reason"] = "no-good-sentence"
            debug["best_sentence"] = round(cands[0][0], 3) if cands else None
            return self._abstain("abstained", debug)
        types = expected_answer_types(question)
        debug["answer_types"] = [t for t, _ in types]
        best = cands[0]
        chosen = self._pick(best, cands)
        if types:
            ok = lambda ch: all(p.search(" ".join(x[3] for x in ch)) for _, p in types)  # noqa: E731
            if not ok(chosen):
                chosen = None
                for c in cands[1:]:
                    if c[0] < best[0] - self.t.answer_type_margin:
                        break
                    trial = self._pick(c, cands)
                    if ok(trial):
                        chosen, best = trial, c
                        break
                if chosen is None:
                    debug["abstain_reason"] = "answer-type-missing"
                    debug["best_sentence"] = round(cands[0][0], 3)
                    return self._abstain("abstained", debug)
        # keep document order inside the chunk so the answer reads naturally
        chosen.sort(key=lambda x: (x[1], x[2]))
        answer = " ".join(_tidy(c[3]) for c in chosen)
        debug["best_sentence"] = round(best[0], 3)
        cites = []
        for c in chosen:
            if all(x.chunk_id != c[4].id for x in cites):
                cites.append(_cite(c[4]))
        return ChatResult(answer, cites, 0.0, False, "answered", debug)

    def _answer_llm(self, question: str, hits: list[Hit], debug: dict) -> ChatResult:
        assert self.llm is not None
        user = build_user_message(question, [(h.chunk.id, h.chunk.title, h.chunk.text) for h in hits])
        out = self.llm.answer(self.system_prompt, user)
        debug["llm_cited"] = out.cited_chunk_ids
        debug["llm_answer"] = out.answer
        if out.refused or not out.answerable or not out.answer.strip():
            debug["abstain_reason"] = "llm-not-answerable"
            return self._abstain("abstained", debug)
        by_id = {h.chunk.id: h.chunk for h in hits}
        cited_ids = list(dict.fromkeys(out.cited_chunk_ids))
        if any(c not in by_id for c in cited_ids):
            debug["invalid_citations"] = [c for c in cited_ids if c not in by_id]
        # Evidence: the model must copy at least one passage that really occurs in a retrieved chunk.
        verified = [(cid, q) for cid, q in out.quotes if cid in by_id and quote_in_text(q, by_id[cid].text)]
        debug["quote_check"] = {"given": len(out.quotes), "verified": len(verified)}
        for cid, _ in verified:  # a chunk the model quoted from is a source even if it forgot to cite it
            if cid not in cited_ids:
                cited_ids.append(cid)
        cited = [by_id[c] for c in cited_ids if c in by_id]
        if not cited:
            debug["abstain_reason"] = "no-valid-citation"
            return self._abstain("abstained", debug)
        if not verified:
            debug["abstain_reason"] = "no-verified-quote"
            return self._abstain("abstained", debug)
        sentences = split_sentences(out.answer)
        handoff = [s for s in sentences if HANDOFF_SENTENCE.search(s) and not numbers_in(s)]
        claims = [s for s in sentences if s not in handoff]
        grounded = [s for s in claims if self._grounded_llm(s, cited)]
        debug["ungrounded_sentences"] = [s for s in claims if s not in grounded]
        if not grounded or len(grounded) < len(claims) / 2:
            debug["abstain_reason"] = "grounding-check"
            return self._abstain("abstained", debug)
        kept = [s for s in sentences if s in grounded or s in handoff]
        return ChatResult(" ".join(kept), [_cite(c) for c in cited], 0.0, False, "answered", debug)


def _tidy(sentence: str) -> str:
    s = sentence.strip()
    s = re.sub(r"\s+", " ", s)
    if s and s[-1] not in ".!?:":
        s += "."
    return s
