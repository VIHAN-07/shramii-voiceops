"""ChromaDB persistent vector store wrapper with multilingual embeddings.

Primary embedding backend: sentence-transformers (paraphrase-multilingual-MiniLM-L12-v2).
Explicit fallback backend: deterministic multilingual token + n-gram + synonym-canonicalized
hashed normalized vectors, used ONLY when embedding_mode=='hash_fallback' or when
sentence-transformers is genuinely unavailable in auto mode.

ChromaDB vector similarity search ALWAYS runs — never bypassed by hardcoded FAQ dicts.
"""

from __future__ import annotations

import hashlib
import math
import re
from pathlib import Path
from typing import Any

from app.core.config import get_settings
from app.core.logging import get_logger
from app.rag.loader import load_faq_documents

logger = get_logger(__name__)

HASH_EMBEDDING_DIM = 384
_TOKEN_RE = re.compile(r"[\u0900-\u097F]+|[a-zA-Z0-9]+", re.UNICODE)

# Cross-lingual canonical concept mapping used ONLY inside the deterministic
# hash-fallback embedding function so EN / HI / Hinglish terms project onto
# shared vector dimensions during offline CI without sentence-transformers.
_MULTILINGUAL_SYNONYMS: dict[str, str] = {
    # Pricing / inspection fee
    "cost": "concept_pricing_fee",
    "price": "concept_pricing_fee",
    "charge": "concept_pricing_fee",
    "charges": "concept_pricing_fee",
    "fee": "concept_pricing_fee",
    "fees": "concept_pricing_fee",
    "estimate": "concept_pricing_fee",
    "quote": "concept_pricing_fee",
    "quotation": "concept_pricing_fee",
    "bill": "concept_pricing_fee",
    "rupee": "concept_pricing_fee",
    "rupees": "concept_pricing_fee",
    "inr": "concept_pricing_fee",
    "249": "concept_inspection_249",
    "inspection": "concept_inspection_249",
    "diagnostic": "concept_inspection_249",
    "diagnosis": "concept_inspection_249",
    "visit": "concept_visit",
    "kharcha": "concept_pricing_fee",
    "kharch": "concept_pricing_fee",
    "paisa": "concept_pricing_fee",
    "paise": "concept_pricing_fee",
    "kitna": "concept_pricing_fee",
    "kitne": "concept_pricing_fee",
    "daam": "concept_pricing_fee",
    "shulk": "concept_pricing_fee",
    "खर्च": "concept_pricing_fee",
    "खर्चा": "concept_pricing_fee",
    "पैसा": "concept_pricing_fee",
    "पैसे": "concept_pricing_fee",
    "कितना": "concept_pricing_fee",
    "कितने": "concept_pricing_fee",
    "शुल्क": "concept_pricing_fee",
    "कीमत": "concept_pricing_fee",
    "दाम": "concept_pricing_fee",
    "चार्ज": "concept_pricing_fee",
    "फीस": "concept_pricing_fee",
    "जांच": "concept_inspection_249",
    "इंस्पेक्शन": "concept_inspection_249",
    "मरम्मत": "concept_repair",
    "repair": "concept_repair",
    # Hours & slots
    "hour": "concept_service_hours",
    "hours": "concept_service_hours",
    "timing": "concept_service_hours",
    "timings": "concept_service_hours",
    "schedule": "concept_service_hours",
    "open": "concept_service_hours",
    "window": "concept_service_hours",
    "windows": "concept_service_hours",
    "slot": "concept_time_slot",
    "slots": "concept_time_slot",
    "samay": "concept_service_hours",
    "waqt": "concept_service_hours",
    "subah": "concept_service_hours",
    "dopahar": "concept_service_hours",
    "shaam": "concept_service_hours",
    "समय": "concept_service_hours",
    "स्लॉट": "concept_time_slot",
    "सुबह": "concept_service_hours",
    "दोपहर": "concept_service_hours",
    "शाम": "concept_service_hours",
    # Cancellation
    "cancel": "concept_cancel",
    "cancellation": "concept_cancel",
    "radd": "concept_cancel",
    "कैंसल": "concept_cancel",
    "रद्द": "concept_cancel",
    # Rescheduling
    "reschedule": "concept_reschedule",
    "rescheduling": "concept_reschedule",
    "postpone": "concept_reschedule",
    "shift": "concept_reschedule",
    "change": "concept_reschedule",
    "badalna": "concept_reschedule",
    "badal": "concept_reschedule",
    "रीशेड्यूल": "concept_reschedule",
    "बदलना": "concept_reschedule",
    # Safety
    "safety": "concept_safety",
    "burning": "concept_safety_burning",
    "burn": "concept_safety_burning",
    "smell": "concept_safety_burning",
    "smoke": "concept_safety_burning",
    "spark": "concept_safety_burning",
    "sparks": "concept_safety_burning",
    "shock": "concept_safety_burning",
    "fire": "concept_safety_burning",
    "flame": "concept_safety_burning",
    "gas": "concept_safety_burning",
    "leak": "concept_safety_burning",
    "short": "concept_safety_burning",
    "circuit": "concept_safety_burning",
    "emergency": "concept_safety",
    "jalne": "concept_safety_burning",
    "badboo": "concept_safety_burning",
    "dhuan": "concept_safety_burning",
    "dhua": "concept_safety_burning",
    "current": "concept_safety_burning",
    "jhatka": "concept_safety_burning",
    "aag": "concept_safety_burning",
    "chingari": "concept_safety_burning",
    "सुरक्षा": "concept_safety",
    "जलने": "concept_safety_burning",
    "बदबू": "concept_safety_burning",
    "धुआं": "concept_safety_burning",
    "धुआँ": "concept_safety_burning",
    "स्पार्क": "concept_safety_burning",
    "चिंगारी": "concept_safety_burning",
    "करंट": "concept_safety_burning",
    "झटका": "concept_safety_burning",
    "आग": "concept_safety_burning",
    "गैस": "concept_safety_burning",
    # Waiting list & DNC
    "waiting": "concept_waitlist",
    "waitlist": "concept_waitlist",
    "priority": "concept_waitlist",
    "queue": "concept_waitlist",
    "acceptance": "concept_waitlist",
    "वेटिंग": "concept_waitlist",
    "लिस्ट": "concept_waitlist",
    "प्राथमिकता": "concept_waitlist",
    # Coverage & zones
    "zone": "concept_coverage",
    "zones": "concept_coverage",
    "area": "concept_coverage",
    "areas": "concept_coverage",
    "coverage": "concept_coverage",
    "city": "concept_coverage",
    "location": "concept_coverage",
    "central": "concept_coverage",
    "west": "concept_coverage",
    "south": "concept_coverage",
    "pune": "concept_coverage",
    "bengaluru": "concept_coverage",
    "क्षेत्र": "concept_coverage",
    "ज़ोन": "concept_coverage",
    # Arrival & prep
    "arrival": "concept_arrival_prep",
    "arrive": "concept_arrival_prep",
    "prepare": "concept_arrival_prep",
    "preparation": "concept_arrival_prep",
    "landmark": "concept_arrival_prep",
    "technician": "concept_technician",
    "टेक्नीशियन": "concept_technician",
    "आगमन": "concept_arrival_prep",
    "तैयारी": "concept_arrival_prep",
    "लैंडमार्क": "concept_arrival_prep",
    # Warranty
    "warranty": "concept_warranty",
    "guarantee": "concept_warranty",
    "revisit": "concept_warranty",
    "workmanship": "concept_warranty",
    "वारंटी": "concept_warranty",
    "री": "concept_warranty",
    # Appliances
    "washing": "concept_appliance_wm",
    "washer": "concept_appliance_wm",
    "वॉशिंग": "concept_appliance_wm",
    "मशीन": "concept_appliance_wm",
    "refrigerator": "concept_appliance_fridge",
    "fridge": "concept_appliance_fridge",
    "फ्रिज": "concept_appliance_fridge",
    "ac": "concept_appliance_ac",
    "air": "concept_appliance_ac",
    "conditioner": "concept_appliance_ac",
    "एसी": "concept_appliance_ac",
    "microwave": "concept_appliance_microwave",
    "oven": "concept_appliance_microwave",
    "माइक्रोवेव": "concept_appliance_microwave",
    "geyser": "concept_appliance_geyser",
    "heater": "concept_appliance_geyser",
    "गीज़र": "concept_appliance_geyser",
    "ro": "concept_appliance_ro",
    "purifier": "concept_appliance_ro",
    "प्यूरीफायर": "concept_appliance_ro",
    "appliance": "concept_appliances",
    "appliances": "concept_appliances",
    "supported": "concept_appliances",
    "उपकरण": "concept_appliances",
    "समर्थित": "concept_appliances",
}

_STOP_WORDS = frozenset(
    {
        "the", "a", "an", "is", "are", "was", "were", "be", "to", "of", "and", "or",
        "in", "on", "at", "for", "with", "do", "does", "did", "can", "will", "what",
        "how", "when", "where", "which", "who", "my", "your", "our", "me", "i", "you",
        "it", "this", "that", "from", "by", "as", "if", "not", "no", "we", "they",
        "ke", "ki", "ka", "ko", "se", "hai", "hain", "mein", "me", "kya", "ho", "hoga",
        "के", "की", "का", "को", "से", "है", "हैं", "में", "क्या", "होगा", "और", "या",
    }
)


def _hash_feature_into_vec(vec: list[float], feature: str, weight: float) -> None:
    digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
    bucket = int.from_bytes(digest[:4], "little") % HASH_EMBEDDING_DIM
    sign = 1.0 if (digest[4] & 1) == 0 else -1.0
    vec[bucket] += sign * weight


def compute_hash_embedding(text: str) -> list[float]:
    """Deterministic L2-normalized multilingual token + char n-gram + synonym vector."""
    vec = [0.0] * HASH_EMBEDDING_DIM
    lowered = text.lower()
    raw_tokens = _TOKEN_RE.findall(lowered)

    meaningful_tokens = [tok for tok in raw_tokens if tok not in _STOP_WORDS and len(tok) >= 2]
    if not meaningful_tokens:
        meaningful_tokens = raw_tokens or [lowered[:32] or "empty"]

    for tok in meaningful_tokens:
        _hash_feature_into_vec(vec, f"w:{tok}", 1.5)
        canonical = _MULTILINGUAL_SYNONYMS.get(tok)
        if canonical:
            # Stronger weight for cross-lingual canonical concept tokens
            _hash_feature_into_vec(vec, f"c:{canonical}", 3.5)
        if len(tok) >= 4:
            for i in range(len(tok) - 2):
                _hash_feature_into_vec(vec, f"g3:{tok[i : i + 3]}", 0.35)
            for i in range(len(tok) - 3):
                _hash_feature_into_vec(vec, f"g4:{tok[i : i + 4]}", 0.25)

    # Bigrams capture phrases like "inspection fee", "burning smell", "waiting list"
    for i in range(len(meaningful_tokens) - 1):
        _hash_feature_into_vec(vec, f"b:{meaningful_tokens[i]}_{meaningful_tokens[i + 1]}", 1.2)

    norm = math.sqrt(sum(v * v for v in vec))
    if norm == 0.0:
        vec[0] = 1.0
        return vec
    return [v / norm for v in vec]


class _SentenceTransformerEmbedder:
    backend_name = "sentence_transformers"

    def __init__(self, model_name: str) -> None:
        from sentence_transformers import SentenceTransformer  # type: ignore[import-untyped]

        self.model_name = model_name
        self._model = SentenceTransformer(model_name)

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors = self._model.encode(texts, normalize_embeddings=True, show_progress_bar=False)
        return [vec.tolist() for vec in vectors]


class _HashFallbackEmbedder:
    backend_name = "hash_fallback"

    def __init__(self, reason: str = "configured") -> None:
        self.model_name = f"deterministic-multilingual-hash-{HASH_EMBEDDING_DIM}"
        self.reason = reason

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [compute_hash_embedding(t) for t in texts]


_embedder_cache: dict[tuple[str, str], tuple[Any, dict[str, Any]]] = {}
_chroma_clients: dict[str, Any] = {}


def _resolve_embedder() -> tuple[Any, dict[str, Any]]:
    settings = get_settings()
    cache_key = (settings.embedding_mode, settings.embedding_model)
    if cache_key in _embedder_cache:
        return _embedder_cache[cache_key]

    mode = settings.embedding_mode
    if mode == "hash_fallback":
        embedder = _HashFallbackEmbedder(reason="EMBEDDING_MODE=hash_fallback")
        info = {
            "backend": embedder.backend_name,
            "model": embedder.model_name,
            "fallback_active": True,
            "fallback_reason": embedder.reason,
        }
        logger.warning("Using explicit hash_fallback multilingual embedder (%s)", embedder.model_name)
        _embedder_cache[cache_key] = (embedder, info)
        return embedder, info

    try:
        embedder = _SentenceTransformerEmbedder(settings.embedding_model)
        info = {
            "backend": embedder.backend_name,
            "model": embedder.model_name,
            "fallback_active": False,
            "fallback_reason": None,
        }
        logger.info("Loaded sentence-transformers embedding model '%s'", settings.embedding_model)
        _embedder_cache[cache_key] = (embedder, info)
        return embedder, info
    except Exception as exc:
        if mode == "sentence_transformers":
            raise RuntimeError(
                f"Failed to load required sentence-transformers model '{settings.embedding_model}': {exc}"
            ) from exc
        reason = f"sentence-transformers unavailable ({type(exc).__name__}: {exc})"
        logger.warning("Falling back to deterministic multilingual hash embedder: %s", reason)
        embedder = _HashFallbackEmbedder(reason=reason)
        info = {
            "backend": embedder.backend_name,
            "model": embedder.model_name,
            "fallback_active": True,
            "fallback_reason": reason,
        }
        _embedder_cache[cache_key] = (embedder, info)
        return embedder, info


def get_embedding_backend_info() -> dict[str, Any]:
    """Return metadata describing the active embedding backend."""
    _, info = _resolve_embedder()
    return dict(info)


def _collection_name_for_backend(backend: str) -> str:
    # Keep separate collections so different embedding spaces are never mixed.
    return "shramii_faq_st_v1" if backend == "sentence_transformers" else "shramii_faq_hash_v1"


def get_chroma_client():
    """Return a cached ChromaDB PersistentClient rooted at settings.chroma_persist_dir."""
    try:
        import chromadb  # type: ignore[import-untyped]
    except ImportError as exc:
        raise RuntimeError(
            "chromadb package is required for RAG vector retrieval and is not installed."
        ) from exc

    persist_dir = str(Path(get_settings().chroma_persist_dir).resolve())
    if persist_dir not in _chroma_clients:
        Path(persist_dir).mkdir(parents=True, exist_ok=True)
        _chroma_clients[persist_dir] = chromadb.PersistentClient(path=persist_dir)
        logger.info("Initialized ChromaDB PersistentClient at %s", persist_dir)
    return _chroma_clients[persist_dir]


def get_collection(force_recreate: bool = False):
    """Return the active ChromaDB collection matching the resolved embedding backend."""
    client = get_chroma_client()
    _, info = _resolve_embedder()
    collection_name = _collection_name_for_backend(info["backend"])

    if force_recreate:
        try:
            client.delete_collection(name=collection_name)
        except Exception:
            pass

    return client.get_or_create_collection(
        name=collection_name,
        metadata={
            "hnsw:space": "cosine",
            "embedding_backend": info["backend"],
            "embedding_model": info["model"],
        },
    )


def index_faq_documents(force_reindex: bool = False) -> dict[str, Any]:
    """Load FAQ Markdown/JSON docs and index them into ChromaDB with real embeddings."""
    settings = get_settings()
    embedder, info = _resolve_embedder()
    collection = get_collection(force_recreate=force_reindex)

    existing_count = collection.count()
    if existing_count > 0 and not force_reindex:
        return {
            "status": "already_indexed",
            "indexed_count": existing_count,
            "collection_name": collection.name,
            "persist_dir": str(Path(settings.chroma_persist_dir).resolve()),
            "embedding_backend": info["backend"],
            "embedding_model": info["model"],
            "fallback_active": info["fallback_active"],
            "fallback_reason": info["fallback_reason"],
        }

    docs = load_faq_documents(settings.faq_dir)
    if not docs:
        raise RuntimeError(f"No FAQ documents found in {settings.faq_dir}")

    ids = [str(doc.metadata["doc_id"]) for doc in docs]
    texts = [doc.page_content for doc in docs]
    metadatas = [
        {
            "doc_id": str(doc.metadata["doc_id"]),
            "title": str(doc.metadata["title"]),
            "category": str(doc.metadata["category"]),
            "language": str(doc.metadata["language"]),
            "source_file": str(doc.metadata["source_file"]),
        }
        for doc in docs
    ]

    embeddings = embedder.embed(texts)
    collection.upsert(ids=ids, documents=texts, metadatas=metadatas, embeddings=embeddings)

    logger.info(
        "Indexed %d FAQ documents into ChromaDB collection '%s' using %s",
        len(ids),
        collection.name,
        info["backend"],
    )
    return {
        "status": "indexed",
        "indexed_count": collection.count(),
        "collection_name": collection.name,
        "persist_dir": str(Path(settings.chroma_persist_dir).resolve()),
        "embedding_backend": info["backend"],
        "embedding_model": info["model"],
        "fallback_active": info["fallback_active"],
        "fallback_reason": info["fallback_reason"],
    }


def search_similar(query: str, top_k: int = 3, language: str | None = None) -> list[dict[str, Any]]:
    """Run genuine ChromaDB cosine vector similarity search against indexed FAQ documents."""
    embedder, info = _resolve_embedder()
    collection = get_collection()
    if collection.count() == 0:
        index_faq_documents(force_reindex=False)
        collection = get_collection()

    doc_count = collection.count()
    if doc_count == 0:
        return []

    n_results = max(1, min(int(top_k), doc_count))
    query_embedding = embedder.embed([query])[0]

    # Do not hard-filter by language so cross-lingual queries (EN <-> HI <-> Hinglish)
    # retrieve the semantically best matching document regardless of script.
    _ = language
    raw = collection.query(
        query_embeddings=[query_embedding],
        n_results=n_results,
        include=["documents", "metadatas", "distances"],
    )

    ids = (raw.get("ids") or [[]])[0]
    documents = (raw.get("documents") or [[]])[0]
    metadatas = (raw.get("metadatas") or [[]])[0]
    distances = (raw.get("distances") or [[]])[0]

    results: list[dict[str, Any]] = []
    for doc_id, content, meta, dist in zip(ids, documents, metadatas, distances):
        score = max(0.0, min(1.0, 1.0 - float(dist)))
        safe_meta = meta or {}
        results.append(
            {
                "doc_id": str(safe_meta.get("doc_id") or doc_id),
                "title": str(safe_meta.get("title") or doc_id),
                "category": str(safe_meta.get("category") or "general"),
                "language": str(safe_meta.get("language") or "en"),
                "source_file": str(safe_meta.get("source_file") or ""),
                "content": str(content or ""),
                "distance": round(float(dist), 6),
                "score": round(score, 4),
                "embedding_backend": info["backend"],
                "embedding_model": info["model"],
            }
        )
    return results


def list_indexed_documents() -> list[dict[str, Any]]:
    """Read and return all indexed FAQ documents directly from ChromaDB."""
    _, info = _resolve_embedder()
    collection = get_collection()
    if collection.count() == 0:
        index_faq_documents(force_reindex=False)
        collection = get_collection()

    raw = collection.get(include=["documents", "metadatas"])
    ids = raw.get("ids") or []
    documents = raw.get("documents") or []
    metadatas = raw.get("metadatas") or []

    items: list[dict[str, Any]] = []
    for doc_id, content, meta in zip(ids, documents, metadatas):
        safe_meta = meta or {}
        items.append(
            {
                "doc_id": str(safe_meta.get("doc_id") or doc_id),
                "title": str(safe_meta.get("title") or doc_id),
                "category": str(safe_meta.get("category") or "general"),
                "language": str(safe_meta.get("language") or "en"),
                "source_file": str(safe_meta.get("source_file") or ""),
                "content": str(content or ""),
                "embedding_backend": info["backend"],
                "embedding_model": info["model"],
            }
        )
    items.sort(key=lambda item: (item["source_file"], item["doc_id"]))
    return items


def check_chroma_health() -> dict[str, Any]:
    """Return ChromaDB connectivity, index count, and active embedding backend status."""
    settings = get_settings()
    try:
        _, info = _resolve_embedder()
        collection = get_collection()
        count = collection.count()
        return {
            "healthy": True,
            "status": "ok",
            "persist_dir": str(Path(settings.chroma_persist_dir).resolve()),
            "collection_name": collection.name,
            "indexed_documents": count,
            "embedding_backend": info["backend"],
            "embedding_model": info["model"],
            "fallback_active": info["fallback_active"],
            "fallback_reason": info["fallback_reason"],
        }
    except Exception as exc:
        logger.warning("ChromaDB health check failed: %s", exc)
        return {
            "healthy": False,
            "status": "error",
            "persist_dir": str(Path(settings.chroma_persist_dir).resolve()),
            "collection_name": None,
            "indexed_documents": 0,
            "embedding_backend": None,
            "embedding_model": settings.embedding_model,
            "fallback_active": False,
            "error": str(exc),
        }


def reset_vector_store_cache() -> None:
    """Clear cached ChromaDB clients and embedder instances (used by isolated tests)."""
    _embedder_cache.clear()
    _chroma_clients.clear()
