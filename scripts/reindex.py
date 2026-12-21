"""(Re)build the search index from data/docs.

    uv run python scripts/reindex.py            # incremental: only changed chunks are re-embedded
    uv run python scripts/reindex.py --full     # drop everything and rebuild

Chunks that look like instructions aimed at an AI model are quarantined (kept in the database for
review, never retrieved). The list is printed and written to data/quarantine_report.json.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import ROOT, get_settings  # noqa: E402
from app.embeddings import get_embedder  # noqa: E402
from app.store import connect, reindex  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--full", action="store_true", help="rebuild from scratch")
    ap.add_argument("--docs", type=Path, default=None, help="docs directory (default: data/docs)")
    ap.add_argument("--index", type=Path, default=None, help="index file (default: data/index.sqlite3)")
    args = ap.parse_args()

    s = get_settings()
    docs_dir = args.docs or s.docs_dir
    index_path = args.index or s.index_path
    t0 = time.time()
    embedder = get_embedder(s.embed_model, s.embed_cache)
    con = connect(index_path)
    rep = reindex(con, docs_dir, embedder, allowed_url_prefixes=s.allowed_url_prefixes,
                  max_words=s.chunk_max_words, overlap=s.chunk_overlap_sentences, full=args.full)
    con.close()

    print(f"documents: {rep.documents}  chunks: {rep.chunks_total}  embedded: {rep.chunks_embedded}  "
          f"unchanged: {rep.chunks_unchanged}  deleted: {rep.chunks_deleted}  ({time.time() - t0:.1f}s)")
    if rep.quarantined:
        print(f"quarantined {len(rep.quarantined)} chunk(s):")
        for q in rep.quarantined:
            print(f"  - {q['chunk_id']}  [{q['heading']}]  score={q['score']}  {', '.join(q['reasons'])}")
    report_path = ROOT / "data" / "quarantine_report.json"
    report_path.write_text(json.dumps(rep.quarantined, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
