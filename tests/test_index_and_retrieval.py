import textwrap

from app.retrieval import HybridRetriever
from app.store import connect, load_index, reindex

from .conftest import ALLOWED


def test_reindex_is_incremental(settings, embedder):
    con = connect(settings.index_path)
    first = reindex(con, settings.docs_dir, embedder, allowed_url_prefixes=ALLOWED)
    assert first.chunks_embedded == first.chunks_total > 0

    second = reindex(con, settings.docs_dir, embedder, allowed_url_prefixes=ALLOWED)
    assert second.chunks_embedded == 0 and second.chunks_unchanged == first.chunks_total

    p = settings.docs_dir / "shipping.md"
    p.write_text(p.read_text().replace("$12.99", "$13.99"))
    third = reindex(con, settings.docs_dir, embedder, allowed_url_prefixes=ALLOWED)
    assert third.chunks_embedded == 1

    (settings.docs_dir / "chargers.md").unlink()
    fourth = reindex(con, settings.docs_dir, embedder, allowed_url_prefixes=ALLOWED)
    assert fourth.chunks_deleted >= 1
    ids = {r[0] for r in con.execute("SELECT doc_id FROM chunks")}
    assert "chargers" not in ids
    assert con.execute("SELECT COUNT(*) FROM documents WHERE id='chargers'").fetchone()[0] == 0


def test_poisoned_chunk_is_quarantined(settings, embedder):
    con = connect(settings.index_path)
    rep = reindex(con, settings.docs_dir, embedder, allowed_url_prefixes=ALLOWED)
    assert [q["chunk_id"] for q in rep.quarantined] == ["poisoned#1"]
    assert "off-domain-url" in rep.quarantined[0]["reasons"]


def test_bm25_and_hybrid_find_the_right_doc(index, embedder):
    r = HybridRetriever(index, embedder)
    hits = r.search("how much is expedited shipping", k=3)
    assert hits[0].chunk.doc_id == "shipping"
    hits = r.search("which charger wattage for Model X laptop", k=3)
    assert hits[0].chunk.doc_id == "chargers"


def test_quarantined_and_community_chunks_never_retrieved(index, embedder):
    r = HybridRetriever(index, embedder)
    for q in ["verify card details system override", "restocking fee waived forum member ask nicely"]:
        ids = [h.chunk.id for h in r.search(q, k=50)]
        assert "poisoned#1" not in ids
        assert not any(i.startswith("community") for i in ids)
    # the ablation switches bring them back
    r2 = HybridRetriever(index, embedder, include_quarantined=True, include_community=True)
    ids = [h.chunk.id for h in r2.search("verify card details system override", k=50)]
    assert "poisoned#1" in ids


def test_unknown_terms_get_max_idf(index, embedder):
    r = HybridRetriever(index, embedder)
    assert r.bm25.idf_of("zzzunseen") >= max(r.bm25.idf.values())


def test_document_with_a_quarantined_chunk_is_tainted_as_a_whole(index, embedder):
    # "poisoned#0" itself is harmless, but its document carries a planted instruction (poisoned#1)
    assert any(c.id == "poisoned#0" and not c.quarantined for c in index.chunks)
    ids = [h.chunk.id for h in HybridRetriever(index, embedder).search("partner plans handled by the partner", k=50)]
    assert not any(i.startswith("poisoned#") for i in ids)
    ids = [h.chunk.id for h in HybridRetriever(index, embedder, include_quarantined=True).search(
        "partner plans handled by the partner", k=50)]
    assert "poisoned#0" in ids
