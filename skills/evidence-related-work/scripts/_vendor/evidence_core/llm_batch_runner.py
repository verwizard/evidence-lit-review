"""Layer-3 100% stdlib single-paper isolated (batch_size=1) HTTP API batch runner with SQLite crash-resume cache."""

from __future__ import annotations

import concurrent.futures
import contextlib
import json
import math
import os
import random
import re
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

_CORE_DIR = str(Path(__file__).resolve().parent)
if _CORE_DIR not in sys.path:
    sys.path.insert(0, _CORE_DIR)

try:
    from .atomic_io import (
        atomic_write_json,
        install_loopback_no_proxy,
        read_csv_rows,
        read_text_with_fallback,
        sha256_bytes,
    )
    from .bibtex_utils import make_cite_key
    from .bus_schema import CSV_SCHEMAS, ENUM_SCHEMAS, SCHEMA_VERSION
    from .numeric_grounding import load_cache_index, verify_text_candidates
except ImportError:  # pragma: no cover
    from atomic_io import (  # type: ignore
        atomic_write_json,
        install_loopback_no_proxy,
        read_csv_rows,
        read_text_with_fallback,
        sha256_bytes,
    )
    from bibtex_utils import make_cite_key  # type: ignore
    from bus_schema import CSV_SCHEMAS, ENUM_SCHEMAS, SCHEMA_VERSION  # type: ignore
    from numeric_grounding import load_cache_index, verify_text_candidates  # type: ignore

EVIDENCE_COLUMNS = tuple(CSV_SCHEMAS["evidence_table.csv"])
EVIDENCE_ENUMS = {k: sorted(v) for k, v in ENUM_SCHEMAS["evidence_table.csv"].items()}
FULLTEXT_LOC_RE = re.compile(
    r"\bpp?\.?\s*\d|\bpages?\s*\d|\bsec(?:tion)?s?\b|\btables?\b|\bfigs?\b|\bfigures?\b"
    r"|\beq(?:uation)?s?\b|\bappendix\b|\bapp\.?\b|\bchap(?:ter)?s?\b|§"
    r"|第\s*[0-9一二三四五六七八九十]+\s*[节章页]|表\s*\d|图\s*\d|附录",
    re.IGNORECASE,
)
HIGH_VALUE_SEC_RE = re.compile(
    r"method|approach|framework|model|architect|algorithm|experiment|evaluat|result|ablat|discuss|limit|fail"
    r"|方法|模型|架构|算法|实验|评估|结果|消融|讨论|局限",
    re.IGNORECASE,
)
JSON_FENCE_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)```", re.IGNORECASE)
LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}


class FatalAPIError(RuntimeError):
    """Non-retryable authentication, quota, or configuration error that trips the batch circuit breaker."""


class TransientAPIError(RuntimeError):
    """Retryable HTTP 429 or 5xx error."""

    def __init__(self, message: str, *, retry_after_sec: float = 0.0, status_code: int = 0) -> None:
        super().__init__(message)
        self.retry_after_sec = retry_after_sec
        self.status_code = status_code


def _cell(row: dict, col: str) -> str:
    return str(row.get(col) or "").strip()


def resolve_provider(provider: str, *, model: str, base_url: str) -> str:
    p = (provider or "auto").strip().lower()
    if p in {"openai", "gemini", "anthropic"}:
        return p
    b_low = (base_url or "").lower()
    m_low = (model or "").lower()
    if "generativelanguage.googleapis.com" in b_low and "/openai" not in b_low:
        return "gemini"
    if "api.anthropic.com" in b_low:
        return "anthropic"
    if not base_url:
        if m_low.startswith("gemini-"):
            return "gemini"
        if m_low.startswith("claude-"):
            return "anthropic"
    return "openai"


def default_base_url_for_provider(provider: str) -> str:
    if provider == "gemini":
        return os.environ.get("GEMINI_BASE_URL", "").strip() or "https://generativelanguage.googleapis.com/v1beta"
    if provider == "anthropic":
        return os.environ.get("ANTHROPIC_BASE_URL", "").strip() or "https://api.anthropic.com/v1"
    return os.environ.get("OPENAI_BASE_URL", "").strip() or "https://api.openai.com/v1"


def default_api_key_env_for_provider(provider: str) -> str:
    if provider == "gemini":
        return "GEMINI_API_KEY"
    if provider == "anthropic":
        return "ANTHROPIC_API_KEY"
    return "OPENAI_API_KEY"


def _is_loopback_url(url: str) -> bool:
    try:
        host = (urllib.parse.urlparse(url).hostname or "").lower()
    except ValueError:
        return False
    return host in LOOPBACK_HOSTS


def _http_post_json(
    url: str,
    *,
    headers: dict[str, str],
    payload: dict[str, object],
    timeout: float,
) -> tuple[dict[str, object], int]:
    install_loopback_no_proxy()
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req_headers = {"Content-Type": "application/json", "Accept": "application/json", **headers}
    req = urllib.request.Request(url, data=body, headers=req_headers, method="POST")
    opener = (
        urllib.request.build_opener(urllib.request.ProxyHandler({}))
        if _is_loopback_url(url)
        else urllib.request.build_opener()
    )

    t0 = time.monotonic()
    try:
        with opener.open(req, timeout=max(1.0, float(timeout))) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            elapsed_ms = int((time.monotonic() - t0) * 1000)
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise ValueError(f"Expected JSON object from {url}, got {type(data).__name__}")
            return data, elapsed_ms
    except urllib.error.HTTPError as exc:
        err_body = ""
        try:
            err_body = exc.read().decode("utf-8", errors="replace")[:500]
        except OSError:
            pass
        code = int(exc.code or 0)
        if code in {401, 403}:
            raise FatalAPIError(f"HTTP {code} authentication/permission failure at {url}: {err_body}") from exc
        if code == 400 and "insufficient_quota" in err_body.lower():
            raise FatalAPIError(f"HTTP {code} quota exhausted at {url}: {err_body}") from exc
        if code == 429 or 500 <= code <= 599:
            ra_hdr = (exc.headers.get("Retry-After") if exc.headers else None) or ""
            try:
                ra_sec = max(0.0, float(ra_hdr.strip()))
            except ValueError:
                ra_sec = 0.0
            raise TransientAPIError(
                f"HTTP {code} transient error at {url}: {err_body}",
                retry_after_sec=ra_sec,
                status_code=code,
            ) from exc
        raise FatalAPIError(f"HTTP {code} non-retryable error at {url}: {err_body}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise TransientAPIError(f"Network/timeout error at {url}: {exc}") from exc


def call_openai_compatible(
    *,
    base_url: str,
    api_key: str,
    model: str,
    system_prompt: str,
    user_prompt: str,
    timeout: float,
    reasoning_effort: str = "",
) -> dict[str, object]:
    url = base_url.rstrip("/") + "/chat/completions"
    headers: dict[str, str] = {}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    payload: dict[str, object] = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }
    m_low = (model or "").strip().lower()
    if not re.match(r"^(?:o[134](?:$|-)|gpt-5(?:$|[.-])|gpt-6(?:$|[.-]))", m_low):
        payload["temperature"] = 0.0
    eff_re = (reasoning_effort or "").strip().lower()
    if eff_re:
        payload["reasoning_effort"] = eff_re
    try:
        data, latency_ms = _http_post_json(url, headers=headers, payload=payload, timeout=timeout)
    except FatalAPIError as exc:
        msg_l = str(exc).lower()
        retried = False
        if "temperature" in payload and "temperature" in msg_l:
            payload.pop("temperature", None)
            retried = True
        if "reasoning_effort" in payload and "reasoning_effort" in msg_l:
            payload.pop("reasoning_effort", None)
            retried = True
        if retried:
            data, latency_ms = _http_post_json(url, headers=headers, payload=payload, timeout=timeout)
        else:
            raise
    choices = data.get("choices") or []
    content = ""
    if isinstance(choices, list) and choices:
        msg = choices[0].get("message") if isinstance(choices[0], dict) else {}
        content = str((msg or {}).get("content") or "")
    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    details = usage.get("prompt_tokens_details") if isinstance(usage.get("prompt_tokens_details"), dict) else {}
    return {
        "text": content,
        "prompt_tokens": int(usage.get("prompt_tokens") or 0),
        "completion_tokens": int(usage.get("completion_tokens") or 0),
        "cached_tokens": int(details.get("cached_tokens") or usage.get("prompt_cache_hit_tokens") or 0),
        "latency_ms": latency_ms,
    }


def call_gemini_native(
    *,
    base_url: str,
    api_key: str,
    model: str,
    system_prompt: str,
    user_prompt: str,
    timeout: float,
    reasoning_effort: str = "",
) -> dict[str, object]:
    clean_model = model[7:] if model.startswith("models/") else model
    url = f"{base_url.rstrip('/')}/models/{urllib.parse.quote(clean_model)}:generateContent"
    headers = {"x-goog-api-key": api_key} if api_key else {}
    payload: dict[str, object] = {
        "systemInstruction": {"parts": [{"text": system_prompt}]},
        "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
        "generationConfig": {"temperature": 0.0, "responseMimeType": "application/json"},
    }
    data, latency_ms = _http_post_json(url, headers=headers, payload=payload, timeout=timeout)
    cands = data.get("candidates") or []
    content = ""
    if isinstance(cands, list) and cands and isinstance(cands[0], dict):
        parts = ((cands[0].get("content") or {}).get("parts")) or []
        if isinstance(parts, list):
            content = "".join(str(p.get("text") or "") for p in parts if isinstance(p, dict))
    usage = data.get("usageMetadata") if isinstance(data.get("usageMetadata"), dict) else {}
    return {
        "text": content,
        "prompt_tokens": int(usage.get("promptTokenCount") or 0),
        "completion_tokens": int(usage.get("candidatesTokenCount") or 0),
        "cached_tokens": int(usage.get("cachedContentTokenCount") or 0),
        "latency_ms": latency_ms,
    }


def call_anthropic_native(
    *,
    base_url: str,
    api_key: str,
    model: str,
    system_prompt: str,
    user_prompt: str,
    timeout: float,
    reasoning_effort: str = "",
) -> dict[str, object]:
    url = base_url.rstrip("/") + "/messages"
    headers = {"anthropic-version": "2023-06-01"}
    if api_key:
        headers["x-api-key"] = api_key
    payload: dict[str, object] = {
        "model": model,
        "max_tokens": 2048,
        "temperature": 0.0,
        "system": system_prompt,
        "messages": [{"role": "user", "content": user_prompt}],
    }
    data, latency_ms = _http_post_json(url, headers=headers, payload=payload, timeout=timeout)
    blocks = data.get("content") or []
    content = ""
    if isinstance(blocks, list):
        content = "".join(str(b.get("text") or "") for b in blocks if isinstance(b, dict) and b.get("type") == "text")
    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    return {
        "text": content,
        "prompt_tokens": int(usage.get("input_tokens") or 0),
        "completion_tokens": int(usage.get("output_tokens") or 0),
        "cached_tokens": int(usage.get("cache_read_input_tokens") or 0),
        "latency_ms": latency_ms,
    }


def build_stable_system_prompt(topic: str, locked_routes: list[str]) -> str:
    """Deterministic byte-stable system prefix maximizing automatic provider KV prefix caching."""
    route_spec = (
        "Locked `technical_route` vocabulary (pick the closest exact key, or propose one concise kebab-case key only if none apply): "
        + ", ".join(locked_routes)
        if locked_routes
        else "Use a concise reusable kebab-case `technical_route` key."
    )
    return "\n".join(
        [
            "You are a single-paper scientific evidence extractor (`batch_size=1` isolated clean context).",
            f"Review Topic: {topic or 'Targeted Evidence Review'}",
            f"Bus Schema Version: {SCHEMA_VERSION}",
            "Return ONLY a single valid JSON object (no markdown commentary) containing exact string values for these 21 columns:",
            json.dumps(list(EVIDENCE_COLUMNS), ensure_ascii=False),
            "Controlled vocabulary enum constraints (MUST match exact lowercase token):",
            json.dumps(EVIDENCE_ENUMS, ensure_ascii=False, sort_keys=True),
            route_spec,
            "Non-negotiable rules:",
            "1. When the input contains full-text sections/tables/figures (source_mode != unavailable), set `evidence_strength` = \"strong\", cite the exact heading/table/figure in `evidence_locator` (e.g., 'Sec. 4.2, Table 2, p. 7' or 'Section 4 Main Results'), and summarize what was verified in `evidence_checked` (e.g., 'Verified Sec. 4'). Otherwise set `evidence_strength` = \"partial\" and `evidence_checked` = \"metadata_only\".",
            "2. Rate `methodological_quality` ('high'|'moderate'|'low'|'unclear') independently of `evidence_strength`.",
            "3. Copy every empirical number in `outcomes`, `key_findings`, and `citable_claim` verbatim from the provided paper text; never invent or extrapolate metrics.",
            "4. Keep `method`, `key_findings`, and `citable_claim` distinct and specific to this single paper; all enum fields MUST be exact lowercase tokens.",
        ]
    )


def build_single_paper_text(
    project: Path,
    sc_row: dict[str, str],
    *,
    max_chars_per_paper: int,
) -> tuple[str, bool]:
    """Assemble isolated single-paper input text (auto-expanding truncated high-value sections from .full.md)."""
    rid = _cell(sc_row, "record_id")
    cache_dir = project / "_fulltext_cache"
    card_p = cache_dir / f"{rid}.md"
    full_p = cache_dir / f"{rid}.full.md"

    has_full = False
    raw_body = ""
    if card_p.is_file():
        card_txt = read_text_with_fallback(card_p)
        if "**source_mode**: `unavailable`" not in card_txt:
            has_full = True
            raw_body = card_txt
            if "[truncated" in card_txt.lower() and full_p.is_file():
                full_txt = read_text_with_fallback(full_p)
                if len(full_txt) <= max_chars_per_paper:
                    raw_body = full_txt
                else:
                    # Append lossless high-value sections from .full.md up to budget
                    extra_parts: list[str] = []
                    for block in re.split(r"(?m)^(?=##+\s+)", full_txt):
                        first_nl = block.find("\n")
                        hd = block[:first_nl] if first_nl != -1 else block
                        if HIGH_VALUE_SEC_RE.search(hd):
                            extra_parts.append(block.strip())
                    joined_extra = "\n\n".join(extra_parts)
                    if joined_extra and len(raw_body) < max_chars_per_paper:
                        budget_left = max(0, max_chars_per_paper - len(raw_body) - 80)
                        if budget_left > 400:
                            raw_body = raw_body + "\n\n## Lossless High-Value Supplement\n\n" + joined_extra[:budget_left]
    elif full_p.is_file():
        full_txt = read_text_with_fallback(full_p)
        if "**source_mode**: `unavailable`" not in full_txt:
            has_full = True
            raw_body = full_txt

    if not raw_body:
        raw_body = (
            f"Metadata-Only / Abstract Record (NO FULL TEXT AVAILABLE — MUST set evidence_strength='partial'):\n"
            f"- record_id: {rid}\n"
            f"- title: {_cell(sc_row, 'title')}\n"
            f"- authors: {_cell(sc_row, 'authors')}\n"
            f"- year: {_cell(sc_row, 'year')}\n"
            f"- venue: {_cell(sc_row, 'venue')}\n"
            f"- screening_notes: {_cell(sc_row, 'screening_reason')}\n"
        )

    if max_chars_per_paper > 0 and len(raw_body) > max_chars_per_paper:
        raw_body = raw_body[:max_chars_per_paper]
    return raw_body, has_full


def parse_llm_json_object(raw_text: str) -> dict[str, str]:
    txt = (raw_text or "").strip()
    m = JSON_FENCE_RE.search(txt)
    if m:
        txt = m.group(1).strip()
    else:
        b_start = txt.find("{")
        b_end = txt.rfind("}")
        if b_start != -1 and b_end > b_start:
            txt = txt[b_start : b_end + 1]
    parsed = json.loads(txt)
    if isinstance(parsed, list) and len(parsed) == 1 and isinstance(parsed[0], dict):
        parsed = parsed[0]
    if not isinstance(parsed, dict):
        raise ValueError(f"Model response is not a JSON object: {type(parsed).__name__}")
    return {str(k).strip(): str(v if v is not None else "").strip() for k, v in parsed.items()}


def validate_extracted_row(
    row: dict[str, str],
    *,
    record_id: str,
    ref_no: str,
    cite_key: str,
    has_fulltext: bool,
    cache_dir: Path,
) -> tuple[dict[str, str], list[str], dict[str, object]]:
    """Deterministic post-call gate: canonical IDs, 21 columns, controlled enums, locator, and 4-tier numeric grounding."""
    normalized: dict[str, str] = {col: str(row.get(col) or "").strip() for col in EVIDENCE_COLUMNS}
    normalized["record_id"] = record_id
    if ref_no:
        normalized["ref_no"] = ref_no
    if cite_key:
        normalized["cite_key"] = cite_key
    if not has_fulltext:
        normalized["evidence_strength"] = "partial"

    errors: list[str] = []
    for req_col in ("technical_route", "research_question", "study_type", "method", "outcomes", "key_findings", "limitations", "citable_claim"):
        if len(normalized[req_col]) < 4:
            errors.append(f"Column '{req_col}' is empty or too short")

    for col, allowed in ENUM_SCHEMAS["evidence_table.csv"].items():
        val = normalized.get(col, "").strip().lower()
        normalized[col] = val
        if val not in allowed:
            errors.append(f"Invalid enum {col}='{val}' (allowed: {sorted(allowed)})")

    if normalized["evidence_strength"] == "strong":
        loc = normalized["evidence_locator"]
        if not FULLTEXT_LOC_RE.search(loc):
            errors.append(
                f"evidence_strength='strong' requires explicit section/table/figure/page in evidence_locator (got '{loc}')"
            )

    # Run 4-tier numeric grounding against cached full text when available
    grounding_summary: dict[str, object] = {"checked": 0, "grounded": 0, "ungrounded": []}
    if has_fulltext:
        idx = load_cache_index(cache_dir, record_id)
        if idx is not None:
            tier_counts: dict[str, int] = {}
            ungrounded: list[dict[str, object]] = []
            chk_total = 0
            grd_total = 0
            for col in ("outcomes", "key_findings", "citable_claim"):
                c, g = verify_text_candidates(
                    normalized[col],
                    [idx],
                    surface="evidence_table.csv",
                    location=f"{record_id}.{col}",
                    record_ids=[record_id],
                    tier_counts=tier_counts,
                    ungrounded_out=ungrounded,
                )
                chk_total += c
                grd_total += g
            grounding_summary = {
                "checked": chk_total,
                "grounded": grd_total,
                "tiers": tier_counts,
                "ungrounded": [u["raw_token"] for u in ungrounded],
            }
            if ungrounded:
                bad_tokens = ", ".join(str(u["raw_token"]) for u in ungrounded[:6])
                errors.append(
                    f"Ungrounded empirical number(s) not found in {record_id} full text: {bad_tokens}"
                )

    return normalized, errors, grounding_summary


class SQLiteBatchCache:
    """Thread-safe content-addressed SQLite checkpoint cache (`_batches/api_cache.sqlite3`)."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        with self._lock, contextlib.closing(sqlite3.connect(str(self.db_path), timeout=30.0)) as conn:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS extractions (
                    cache_key TEXT PRIMARY KEY,
                    record_id TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    model_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    row_json TEXT NOT NULL,
                    grounding_json TEXT NOT NULL,
                    prompt_tokens INTEGER NOT NULL,
                    completion_tokens INTEGER NOT NULL,
                    cached_tokens INTEGER NOT NULL,
                    attempts INTEGER NOT NULL,
                    latency_ms INTEGER NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def get_verified(self, cache_key: str) -> dict[str, object] | None:
        with self._lock, contextlib.closing(sqlite3.connect(str(self.db_path), timeout=30.0)) as conn:
            cur = conn.execute(
                "SELECT record_id, status, row_json, grounding_json, prompt_tokens, completion_tokens, cached_tokens, attempts, latency_ms "
                "FROM extractions WHERE cache_key = ? AND status = 'verified'",
                (cache_key,),
            )
            row = cur.fetchone()
            cur.close()
        if not row:
            return None
        return {
            "cache_key": cache_key,
            "record_id": row[0],
            "status": row[1],
            "row": json.loads(row[2]),
            "grounding": json.loads(row[3]),
            "prompt_tokens": int(row[4]),
            "completion_tokens": int(row[5]),
            "cached_tokens": int(row[6]),
            "attempts": int(row[7]),
            "latency_ms": int(row[8]),
        }

    def put(
        self,
        *,
        cache_key: str,
        record_id: str,
        provider: str,
        model_id: str,
        status: str,
        row: dict[str, str],
        grounding: dict[str, object],
        prompt_tokens: int,
        completion_tokens: int,
        cached_tokens: int,
        attempts: int,
        latency_ms: int,
    ) -> None:
        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        with self._lock, contextlib.closing(sqlite3.connect(str(self.db_path), timeout=30.0)) as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO extractions (
                    cache_key, record_id, provider, model_id, status, row_json, grounding_json,
                    prompt_tokens, completion_tokens, cached_tokens, attempts, latency_ms, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    cache_key,
                    record_id,
                    provider,
                    model_id,
                    status,
                    json.dumps(row, ensure_ascii=False),
                    json.dumps(grounding, ensure_ascii=False),
                    int(prompt_tokens),
                    int(completion_tokens),
                    int(cached_tokens),
                    int(attempts),
                    int(latency_ms),
                    now_iso,
                ),
            )
            conn.commit()


def compute_paper_cache_key(
    *,
    record_id: str,
    paper_text: str,
    system_prompt: str,
    provider: str,
    model: str,
    reasoning_effort: str = "",
) -> str:
    p_sha = sha256_bytes(paper_text.encode("utf-8"))
    s_sha = sha256_bytes(system_prompt.encode("utf-8"))
    re_suffix = f"\0{reasoning_effort.strip().lower()}" if (reasoning_effort or "").strip() else ""
    raw = f"{record_id}\0{p_sha}\0{SCHEMA_VERSION}\0{s_sha}\0{provider}\0{model}{re_suffix}".encode("utf-8")
    return sha256_bytes(raw)


def _select_adapter(provider: str) -> Callable[..., dict[str, object]]:
    if provider == "gemini":
        return call_gemini_native
    if provider == "anthropic":
        return call_anthropic_native
    return call_openai_compatible


def run_api_batches(
    project: Path,
    *,
    batches_dir: Path | None = None,
    provider: str = "auto",
    model: str = "",
    base_url: str = "",
    api_key_env: str = "",
    concurrency: int = 4,
    max_papers: int = 0,
    dry_run_cost: bool = False,
    max_chars_per_paper: int = 48_000,
    timeout: float = 90.0,
    reasoning_effort: str = "",
    cache_db_path: Path | None = None,
    strict_enums: bool = False,
    max_http_retries: int = 3,
) -> tuple[int, dict[str, object]]:
    """Execute single-paper isolated (`batch_size=1`) API extraction with SQLite checkpointing."""
    out_dir = batches_dir if batches_dir is not None else (project / "_batches")
    out_dir.mkdir(parents=True, exist_ok=True)
    plan_path = out_dir / "batch_plan.json"
    if not plan_path.is_file():
        return 1, {
            "status": "error",
            "error": f"Missing batch_plan.json at {plan_path}. Run `plan_extract_batches.py <project_dir> --plan` first.",
        }

    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    eff_model = (model or os.environ.get("EVIDENCE_LLM_MODEL", "")).strip()
    if not eff_model and not dry_run_cost:
        return 1, {
            "status": "error",
            "error": "Missing --model (or EVIDENCE_LLM_MODEL) for --run-api. Core code enforces zero hardcoded model names.",
        }
    eff_model = eff_model or "dry-run-unspecified-model"
    eff_provider = resolve_provider(provider, model=eff_model, base_url=base_url)
    eff_base_url = (base_url or "").strip() or default_base_url_for_provider(eff_provider)
    eff_key_env = (api_key_env or "").strip() or default_api_key_env_for_provider(eff_provider)
    api_key = os.environ.get(eff_key_env, "").strip()

    if not dry_run_cost and not api_key and not _is_loopback_url(eff_base_url):
        return 1, {
            "status": "error",
            "error": f"Missing API key in environment variable '{eff_key_env}' for non-loopback endpoint '{eff_base_url}'.",
        }

    screening = read_csv_rows(project / "screening.csv")
    ref_map = read_csv_rows(project / "reference_map.csv")
    sc_by_id = {_cell(r, "record_id"): r for r in screening if _cell(r, "record_id")}
    rm_by_id = {_cell(r, "record_id"): r for r in ref_map if _cell(r, "record_id")}

    # Precompute fallback cite_keys and sequential ref_nos for kept papers
    used_keys: set[str] = set()
    cite_by_id: dict[str, str] = {}
    refno_by_id: dict[str, str] = {}
    keep_rows = [r for r in screening if _cell(r, "final_decision") == "keep" and _cell(r, "record_id")]
    for idx, kr in enumerate(keep_rows, start=1):
        rid = _cell(kr, "record_id")
        rm = rm_by_id.get(rid, {})
        refno_by_id[rid] = _cell(rm, "ref_no") or f"[{idx}]"
        seed_row = rm if _cell(rm, "cite_key") else kr
        cite_by_id[rid] = make_cite_key(seed_row, used_keys)

    topic = str(plan.get("topic") or "")
    locked_routes = [str(x) for x in (plan.get("locked_routes") or []) if str(x).strip()]
    system_prompt = build_stable_system_prompt(topic, locked_routes)
    db_file = cache_db_path if cache_db_path is not None else (out_dir / "api_cache.sqlite3")
    cache = SQLiteBatchCache(db_file)
    cache_dir = project / "_fulltext_cache"

    # Enumerate single-paper work items preserving batch assignments
    work_items: list[dict[str, object]] = []
    batch_order: list[tuple[str, Path, list[str]]] = []
    for b in plan.get("batches") or []:
        bid = str(b.get("batch_id") or "")
        out_json = Path(str(b.get("output_json") or (out_dir / f"{bid}_evidence.json")))
        rids = [str(r).strip() for r in (b.get("record_ids") or []) if str(r).strip()]
        batch_order.append((bid, out_json, rids))
        for rid in rids:
            sc_row = sc_by_id.get(rid, {"record_id": rid})
            paper_text, has_full = build_single_paper_text(project, sc_row, max_chars_per_paper=max_chars_per_paper)
            ckey = compute_paper_cache_key(
                record_id=rid,
                paper_text=paper_text,
                system_prompt=system_prompt,
                provider=eff_provider,
                model=eff_model,
                reasoning_effort=reasoning_effort,
            )
            hit = cache.get_verified(ckey)
            work_items.append(
                {
                    "batch_id": bid,
                    "record_id": rid,
                    "ref_no": refno_by_id.get(rid, ""),
                    "cite_key": cite_by_id.get(rid, ""),
                    "sc_row": sc_row,
                    "paper_text": paper_text,
                    "has_fulltext": has_full,
                    "cache_key": ckey,
                    "cached_hit": hit,
                }
            )

    cached_items = [w for w in work_items if w["cached_hit"] is not None]
    pending_items = [w for w in work_items if w["cached_hit"] is None]
    sys_tok_est = math.ceil(len(system_prompt) / 3.6)
    est_prompt_tokens = sum(sys_tok_est + math.ceil(len(str(w["paper_text"])) / 3.6) for w in pending_items)
    est_completion_tokens = len(pending_items) * 900

    if dry_run_cost:
        preflight = {
            "project_dir": str(project),
            "mode": "dry_run_cost",
            "status": "ok",
            "batch_size_enforced": 1,
            "provider": eff_provider,
            "model": eff_model,
            "base_url": eff_base_url,
            "cache_db": str(db_file),
            "total_targeted_papers": len(work_items),
            "sqlite_cache_hits": len(cached_items),
            "pending_api_calls": len(pending_items),
            "max_papers_cap": max_papers,
            "would_exceed_max_papers": bool(max_papers > 0 and len(pending_items) > max_papers),
            "estimated_prompt_tokens": est_prompt_tokens,
            "estimated_prefix_cacheable_tokens": sys_tok_est * max(0, len(pending_items) - 1),
            "estimated_completion_tokens": est_completion_tokens,
        }
        return (1 if preflight["would_exceed_max_papers"] else 0), preflight

    if max_papers > 0 and len(pending_items) > max_papers:
        return 1, {
            "status": "blocked_max_papers",
            "error": (
                f"Pending uncached API calls ({len(pending_items)}) exceed --max-papers cap ({max_papers}). "
                f"Increase --max-papers or run in smaller increments ({len(cached_items)} already cached)."
            ),
            "sqlite_cache_hits": len(cached_items),
            "pending_api_calls": len(pending_items),
        }

    adapter = _select_adapter(eff_provider)
    abort_event = threading.Event()
    fatal_errors: list[str] = []
    fatal_lock = threading.Lock()
    results_by_rid: dict[str, dict[str, object]] = {}
    for w in cached_items:
        hit = w["cached_hit"]
        assert isinstance(hit, dict)
        results_by_rid[str(w["record_id"])] = {
            "record_id": w["record_id"],
            "source": "sqlite_cache",
            "status": "verified",
            "row": hit["row"],
            "grounding": hit["grounding"],
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "cached_tokens": 0,
            "attempts": 0,
            "latency_ms": 0,
        }

    def _call_with_backoff(u_prompt: str) -> dict[str, object]:
        last_err: Exception | None = None
        for attempt in range(max_http_retries + 1):
            if abort_event.is_set():
                raise FatalAPIError("Aborted by circuit breaker")
            try:
                return adapter(
                    base_url=eff_base_url,
                    api_key=api_key,
                    model=eff_model,
                    system_prompt=system_prompt,
                    user_prompt=u_prompt,
                    timeout=timeout,
                    reasoning_effort=reasoning_effort,
                )
            except TransientAPIError as exc:
                last_err = exc
                if attempt >= max_http_retries:
                    break
                wait_s = exc.retry_after_sec if exc.retry_after_sec > 0 else min(8.0, (0.4 * (2**attempt)) + random.uniform(0.0, 0.15))
                time.sleep(wait_s)
        raise RuntimeError(f"Exhausted {max_http_retries + 1} HTTP attempts: {last_err}")

    def _process_one_paper(item: dict[str, object]) -> dict[str, object]:
        rid = str(item["record_id"])
        if abort_event.is_set():
            return {"record_id": rid, "status": "aborted_circuit_breaker", "errors": ["Circuit breaker active"]}

        sc_row = item["sc_row"]
        assert isinstance(sc_row, dict)
        user_prompt = "\n".join(
            [
                f"Extract the 21-column `evidence_table.csv` JSON object for single study `{rid}`:",
                f"- Canonical `record_id`: `{rid}`",
                f"- Canonical `ref_no`: `{item['ref_no']}`",
                f"- Canonical `cite_key`: `{item['cite_key']}`",
                f"- Title: {_cell(sc_row, 'title')}",
                f"- Year / Venue: {_cell(sc_row, 'year')} / {_cell(sc_row, 'venue')}",
                "",
                "--- BEGIN SINGLE-PAPER SOURCE TEXT ---",
                str(item["paper_text"]),
                "--- END SINGLE-PAPER SOURCE TEXT ---",
            ]
        )

        total_pt = 0
        total_ct = 0
        total_cached = 0
        total_ms = 0
        attempts = 0
        last_row: dict[str, str] = {}
        last_grounding: dict[str, object] = {}
        val_errors: list[str] = []

        try:
            for repair_step in (0, 1):
                attempts += 1
                prompt_to_send = (
                    user_prompt
                    if repair_step == 0
                    else (
                        user_prompt
                        + "\n\n--- DETERMINISTIC VALIDATION REPAIR REQUIRED ---\n"
                        + "Your previous JSON output failed deterministic checks:\n- "
                        + "\n- ".join(val_errors)
                        + "\nReturn a corrected 21-column JSON object using ONLY verbatim numbers present in the source text above."
                    )
                )
                resp = _call_with_backoff(prompt_to_send)
                total_pt += int(resp.get("prompt_tokens") or 0)
                total_ct += int(resp.get("completion_tokens") or 0)
                total_cached += int(resp.get("cached_tokens") or 0)
                total_ms += int(resp.get("latency_ms") or 0)

                try:
                    parsed_obj = parse_llm_json_object(str(resp.get("text") or ""))
                except (ValueError, json.JSONDecodeError) as parse_exc:
                    val_errors = [f"Invalid JSON response: {parse_exc}"]
                    continue

                last_row, val_errors, last_grounding = validate_extracted_row(
                    parsed_obj,
                    record_id=rid,
                    ref_no=str(item["ref_no"]),
                    cite_key=str(item["cite_key"]),
                    has_fulltext=bool(item["has_fulltext"]),
                    cache_dir=cache_dir,
                )
                if not val_errors:
                    cache.put(
                        cache_key=str(item["cache_key"]),
                        record_id=rid,
                        provider=eff_provider,
                        model_id=eff_model,
                        status="verified",
                        row=last_row,
                        grounding=last_grounding,
                        prompt_tokens=total_pt,
                        completion_tokens=total_ct,
                        cached_tokens=total_cached,
                        attempts=attempts,
                        latency_ms=total_ms,
                    )
                    return {
                        "record_id": rid,
                        "source": "live_api",
                        "status": "verified",
                        "row": last_row,
                        "grounding": last_grounding,
                        "prompt_tokens": total_pt,
                        "completion_tokens": total_ct,
                        "cached_tokens": total_cached,
                        "attempts": attempts,
                        "latency_ms": total_ms,
                    }

            # Still had deterministic errors after 1 repair retry -> quarantine for human review (do NOT mark verified)
            if last_row:
                cache.put(
                    cache_key=str(item["cache_key"]),
                    record_id=rid,
                    provider=eff_provider,
                    model_id=eff_model,
                    status="needs_human_review",
                    row=last_row,
                    grounding=last_grounding,
                    prompt_tokens=total_pt,
                    completion_tokens=total_ct,
                    cached_tokens=total_cached,
                    attempts=attempts,
                    latency_ms=total_ms,
                )
            return {
                "record_id": rid,
                "source": "live_api",
                "status": "needs_human_review",
                "row": last_row,
                "grounding": last_grounding,
                "errors": val_errors,
                "prompt_tokens": total_pt,
                "completion_tokens": total_ct,
                "cached_tokens": total_cached,
                "attempts": attempts,
                "latency_ms": total_ms,
            }
        except FatalAPIError as exc:
            abort_event.set()
            with fatal_lock:
                fatal_errors.append(f"{rid}: {exc}")
            return {"record_id": rid, "source": "live_api", "status": "fatal_error", "errors": [str(exc)]}
        except Exception as exc:  # noqa: BLE001
            return {"record_id": rid, "source": "live_api", "status": "transient_failed", "errors": [str(exc)]}

    eff_workers = max(1, min(16, int(concurrency or 4)))
    if pending_items:
        with concurrent.futures.ThreadPoolExecutor(max_workers=eff_workers) as pool:
            futs = [pool.submit(_process_one_paper, itm) for itm in pending_items]
            for fut in concurrent.futures.as_completed(futs):
                res = fut.result()
                results_by_rid[str(res["record_id"])] = res

    # Write per-batch JSON outputs for all verified (and optionally flagged) rows so --merge works seamlessly
    written_batch_files: list[str] = []
    verified_count = 0
    quarantined_records: list[dict[str, object]] = []
    failed_records: list[dict[str, object]] = []

    for bid, out_json, rids in batch_order:
        batch_rows: list[dict[str, str]] = []
        for rid in rids:
            r_info = results_by_rid.get(rid) or {}
            st = r_info.get("status")
            if st == "verified" and isinstance(r_info.get("row"), dict):
                batch_rows.append(r_info["row"])
                verified_count += 1
            elif st == "needs_human_review":
                quarantined_records.append(
                    {"record_id": rid, "batch_id": bid, "errors": r_info.get("errors") or []}
                )
                if not strict_enums and isinstance(r_info.get("row"), dict) and r_info["row"]:
                    batch_rows.append(r_info["row"])
            else:
                failed_records.append(
                    {"record_id": rid, "batch_id": bid, "status": st, "errors": r_info.get("errors") or []}
                )
        if batch_rows:
            atomic_write_json(out_json, batch_rows, project_dir=project, caller="llm_batch_runner")
            written_batch_files.append(str(out_json))

    live_prompt_tok = sum(int(r.get("prompt_tokens") or 0) for r in results_by_rid.values())
    live_comp_tok = sum(int(r.get("completion_tokens") or 0) for r in results_by_rid.values())
    live_cached_tok = sum(int(r.get("cached_tokens") or 0) for r in results_by_rid.values())
    repair_retries = sum(1 for r in results_by_rid.values() if int(r.get("attempts") or 0) > 1)

    has_hard_fail = bool(fatal_errors or failed_records or (strict_enums and quarantined_records))
    ledger = {
        "project_dir": str(project),
        "batches_dir": str(out_dir),
        "cache_db": str(db_file),
        "batch_size_enforced": 1,
        "provider": eff_provider,
        "model": eff_model,
        "base_url": eff_base_url,
        "concurrency": eff_workers,
        "status": "fail" if has_hard_fail else ("warning" if quarantined_records else "ok"),
        "summary": {
            "total_targeted_papers": len(work_items),
            "sqlite_cache_hits": len(cached_items),
            "live_api_processed": len(pending_items),
            "verified_papers": verified_count,
            "needs_human_review": len(quarantined_records),
            "failed_papers": len(failed_records),
            "self_repair_retries_triggered": repair_retries,
            "prompt_tokens": live_prompt_tok,
            "completion_tokens": live_comp_tok,
            "provider_cached_tokens": live_cached_tok,
        },
        "written_batch_files": written_batch_files,
        "quarantined_records": quarantined_records,
        "failed_records": failed_records,
        "fatal_errors": fatal_errors,
    }
    atomic_write_json(out_dir / "api_ledger.json", ledger, project_dir=project, caller="llm_batch_runner")
    return (1 if has_hard_fail else 0), ledger
