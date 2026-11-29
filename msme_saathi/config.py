"""Centralized, versioned environment, model, and sampling configuration for MSME-Incentive Saathi."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

try:
    from dotenv import load_dotenv as _dotenv_load
except ImportError:  # pragma: no cover
    _dotenv_load = None  # type: ignore[assignment]

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ENV_PATH = REPO_ROOT / ".env"

CONFIG_VERSION = "1.0.0"
PROMPT_VERSION = "1.0.0"

DEFAULT_OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_EMBEDDING_MODEL = "qwen/qwen3-embedding-8b"
DEFAULT_LLM_MODEL = "openai/gpt-4.1-mini"
DEFAULT_SUPERVISOR_MODEL = "openai/gpt-5-mini"
DEFAULT_EXTRACTOR_MODEL = "openai/gpt-5-mini"
DEFAULT_JUDGE_MODEL = "google/gemini-3.1-flash-lite"
DEFAULT_SIMULATOR_MODEL = "qwen/qwen3.7-plus"
DEFAULT_GUARDRAIL_PRIMARY = "meta-llama/llama-guard-4-12b"
DEFAULT_GUARDRAIL_SECONDARY = "openai/gpt-oss-safeguard-20b"
DEFAULT_VECTOR_PERSIST_DIR = REPO_ROOT / "data" / "qdrant"

# Locked allowlist of OpenRouter models per Capstone role (single versioned source of truth)
MODEL_CONFIG: dict[str, str] = {
    "supervisor": DEFAULT_SUPERVISOR_MODEL,
    "specialist": DEFAULT_LLM_MODEL,
    "extractor": DEFAULT_EXTRACTOR_MODEL,
    "judge": DEFAULT_JUDGE_MODEL,
    "simulator": DEFAULT_SIMULATOR_MODEL,
    "embedding": DEFAULT_EMBEDDING_MODEL,
    "guardrail_primary": DEFAULT_GUARDRAIL_PRIMARY,
    "guardrail_secondary": DEFAULT_GUARDRAIL_SECONDARY,
}

# Explicit sampling & token budgets (temperature, max_tokens, max_context_chars)
SAMPLING_CONFIG: dict[str, dict[str, Any]] = {
    "supervisor": {"temperature": 0.0, "max_tokens": 600, "max_context_chars": 12000},
    "specialist": {"temperature": 0.1, "max_tokens": 700, "max_context_chars": 12000},
    "extractor": {"temperature": 0.0, "max_tokens": 1200, "max_context_chars": 14000},
    "judge": {"temperature": 0.0, "max_tokens": 400, "max_context_chars": 10000},
    "simulator": {"temperature": 0.2, "max_tokens": 300, "max_context_chars": 8000},
    "guardrail": {"temperature": 0.0, "max_tokens": 120, "max_context_chars": 6000},
}

# Approximate per-1M token USD pricing used for cost telemetry tracking
MODEL_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "openai/gpt-5-mini": (0.25, 2.00),
    "openai/gpt-4.1-mini": (0.40, 1.60),
    "google/gemini-3.1-flash-lite": (0.10, 0.40),
    "qwen/qwen3.7-plus": (0.30, 0.90),
    "meta-llama/llama-guard-4-12b": (0.10, 0.10),
    "openai/gpt-oss-safeguard-20b": (0.15, 0.30),
}

_ENV_LOADED = False


def load_env(env_path: str | Path | None = None, *, force: bool = False) -> bool:
    """Load `.env` into `os.environ` without overriding already-set variables."""
    global _ENV_LOADED
    if _ENV_LOADED and not force and env_path is None:
        return False

    target = Path(env_path) if env_path is not None else DEFAULT_ENV_PATH
    loaded = False
    if target.exists():
        if _dotenv_load is not None:
            loaded = bool(_dotenv_load(dotenv_path=target, override=False))
        else:
            for raw_line in target.read_text(encoding="utf-8").splitlines():
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
            loaded = True

    if env_path is None:
        _ENV_LOADED = True
    return loaded


def get_openrouter_api_key() -> str | None:
    """Return `OPENROUTER_API_KEY` after ensuring `.env` is loaded."""
    load_env()
    key = os.getenv("OPENROUTER_API_KEY", "").strip()
    if not key or key == "your-openrouter-api-key-here":
        return None
    return key


def get_openrouter_base_url() -> str:
    """Return the OpenRouter OpenAI-compatible base URL."""
    load_env()
    return os.getenv("OPENROUTER_BASE_URL", DEFAULT_OPENROUTER_BASE_URL).strip().rstrip("/")


def get_embedding_model() -> str:
    """Return configured OpenRouter embedding model (default: `qwen/qwen3-embedding-8b`)."""
    load_env()
    return os.getenv("MSME_EMBEDDING_MODEL", DEFAULT_EMBEDDING_MODEL).strip() or DEFAULT_EMBEDDING_MODEL


def get_llm_model(role: str = "specialist") -> str:
    """Return configured OpenRouter model ID for `role`."""
    load_env()
    if role == "supervisor":
        return os.getenv("MSME_SUPERVISOR_MODEL", DEFAULT_SUPERVISOR_MODEL).strip() or DEFAULT_SUPERVISOR_MODEL
    if role == "judge":
        return os.getenv("MSME_JUDGE_MODEL", DEFAULT_JUDGE_MODEL).strip() or DEFAULT_JUDGE_MODEL
    if role == "simulator":
        return os.getenv("MSME_SIMULATOR_MODEL", DEFAULT_SIMULATOR_MODEL).strip() or DEFAULT_SIMULATOR_MODEL
    if role == "guardrail_primary":
        return os.getenv("MSME_GUARDRAIL_MODEL", DEFAULT_GUARDRAIL_PRIMARY).strip() or DEFAULT_GUARDRAIL_PRIMARY
    if role in MODEL_CONFIG:
        return os.getenv("MSME_LLM_MODEL", MODEL_CONFIG[role]).strip() if role == "specialist" else MODEL_CONFIG[role]
    return os.getenv("MSME_LLM_MODEL", DEFAULT_LLM_MODEL).strip() or DEFAULT_LLM_MODEL


def get_rewriter_model() -> str:
    """Return configured OpenRouter query-rewriter model (default: `openai/gpt-4.1-mini`)."""
    load_env()
    return os.getenv("MSME_REWRITER_MODEL") or get_llm_model("specialist")


def use_openrouter_embeddings() -> bool:
    """Return True when OpenRouter embeddings are enabled and an API key is configured."""
    load_env()
    flag = os.getenv("MSME_USE_OPENROUTER_EMBEDDINGS")
    if flag is not None:
        normalized = flag.strip().lower()
        if normalized in {"0", "false", "no", "off"}:
            return False
        if normalized in {"1", "true", "yes", "on"}:
            return get_openrouter_api_key() is not None
    return get_openrouter_api_key() is not None


def use_llm() -> bool:
    """Return True only when `MSME_USE_LLM=1` and a valid OpenRouter key is configured."""
    load_env()
    flag = os.getenv("MSME_USE_LLM", "0").strip().lower()
    return flag in {"1", "true", "yes", "on"} and get_openrouter_api_key() is not None


def get_vector_persist_dir() -> Path | None:
    """Return persistent local Qdrant directory path, or `None` for ephemeral in-memory mode."""
    load_env()
    raw = os.getenv("MSME_QDRANT_PERSIST_DIR") or os.getenv("MSME_CHROMA_PERSIST_DIR")
    if raw is None:
        return DEFAULT_VECTOR_PERSIST_DIR
    cleaned = raw.strip()
    if not cleaned or cleaned.lower() in {"none", "ephemeral", ":memory:"}:
        return None
    path = Path(cleaned)
    return path if path.is_absolute() else (REPO_ROOT / path)


def get_chroma_persist_dir() -> Path | None:
    """Backwards-compatible alias for `get_vector_persist_dir`."""
    return get_vector_persist_dir()
