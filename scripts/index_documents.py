"""CLI indexer: builds persistent Qdrant + BM25 collections for both the 42 curated schemes
and Prinsu's 147 imported myScheme Central schemes using OpenRouter embeddings (`qwen/qwen3-embedding-8b`)
with SQLite disk caching.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any

from msme_saathi.knowledge.hybrid_retriever import HybridPolicyRetriever
from msme_saathi.knowledge.ingestion import DEFAULT_CORPUS_PATH, DEFAULT_MYSCHEME_CORPUS_PATH
from scripts.import_prinsu_myscheme import import_myscheme_corpus


def _summarize_retriever(label: str, retriever: HybridPolicyRetriever) -> dict[str, Any]:
    return {
        "corpus": label,
        "collection_name": retriever._collection_name,
        "persist_directory": str(retriever.persist_directory) if retriever.persist_directory else ":memory:",
        "official_schemes_indexed": retriever.report.official_schemes_indexed,
        "total_clause_chunks": retriever.report.total_clause_chunks,
        "flagged_sources": [f.policy_id for f in retriever.report.flagged_sources],
        "embedding_model_id": retriever.embedding_model_id,
        "embedding_backend": retriever._embedder.last_backend,
        "fallback_error": retriever.fallback_error,
        "index_loaded_from_cache": retriever.index_loaded_from_cache,
        "openrouter_api_calls": retriever._embedder.api_calls,
        "cache_hits": retriever._embedder.cache_hits,
        "cache_misses": retriever._embedder.cache_misses,
    }


def index_all(*, offline: bool = False, reimport: bool = False) -> dict[str, Any]:
    """Ensure imported corpus exists and index both corpora into persistent Qdrant collections."""
    use_openrouter = False if offline else None

    if reimport or not DEFAULT_MYSCHEME_CORPUS_PATH.exists():
        import_myscheme_corpus(output_path=DEFAULT_MYSCHEME_CORPUS_PATH)

    print("[index_documents] Indexing 42 curated schemes into Qdrant...", file=sys.stderr, flush=True)
    core_retriever = HybridPolicyRetriever(
        corpus_path=DEFAULT_CORPUS_PATH,
        include_untrusted_for_audit=True,
        use_openrouter=use_openrouter,
    )
    print(
        f"[index_documents] Core ready: {core_retriever._collection_name} "
        f"(backend={core_retriever._embedder.last_backend}, cached={core_retriever.index_loaded_from_cache})",
        file=sys.stderr,
        flush=True,
    )
    print("[index_documents] Indexing 147 myScheme schemes into Qdrant...", file=sys.stderr, flush=True)
    myscheme_retriever = HybridPolicyRetriever(
        corpus_path=DEFAULT_MYSCHEME_CORPUS_PATH,
        include_untrusted_for_audit=False,
        use_openrouter=use_openrouter,
    )
    print(
        f"[index_documents] myScheme ready: {myscheme_retriever._collection_name} "
        f"(backend={myscheme_retriever._embedder.last_backend}, cached={myscheme_retriever.index_loaded_from_cache})",
        file=sys.stderr,
        flush=True,
    )

    sample_queries = [
        "Bank Loan Processing Fee Reimbursement",
        "Biotechnology Ignition Grant",
        "PRISM prototype innovation grant",
    ]
    sample_results: dict[str, list[dict[str, Any]]] = {}
    for q in sample_queries:
        hits = myscheme_retriever.search_policies(q, broadened=True, top_k=3)
        sample_results[q] = [
            {
                "policy_id": h["policy_id"],
                "scheme_name": h["scheme_name"],
                "score": h["score"],
                "source_url": h["source_url"],
            }
            for h in hits
        ]

    return {
        "collections": [
            _summarize_retriever("core_42_curated", core_retriever),
            _summarize_retriever("prinsu_147_myscheme", myscheme_retriever),
        ],
        "sample_queries_myscheme": sample_results,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Index curated & Prinsu myScheme corpora into Qdrant.")
    parser.add_argument("--offline", action="store_true", help="Use deterministic offline hash embeddings.")
    parser.add_argument("--reimport", action="store_true", help="Re-extract myScheme JSONs from git branch.")
    args = parser.parse_args()

    result = index_all(offline=args.offline, reimport=args.reimport)
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
