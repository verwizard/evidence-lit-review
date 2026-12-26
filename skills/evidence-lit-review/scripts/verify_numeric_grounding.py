#!/usr/bin/env python3
"""Deterministic numeric grounding verifier against cached paper full texts for evidence-lit-review."""

from __future__ import annotations

import argparse
import bisect
import csv
import json
import math
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

try:
    from atomic_io import atomic_write_json, read_csv_rows
    from schema import record_verification_tool
except ImportError:  # pragma: no cover
    from .atomic_io import atomic_write_json, read_csv_rows
    from .schema import record_verification_tool

FENCED_CODE_RE = re.compile(r"```.*?```", re.DOTALL)
REF_HEADING_RE = re.compile(r"^##\s+(?:参考文献|References)\s*$", re.MULTILINE)
SKIP_DRAFT_SECTION_RE = re.compile(
    r"方法|检索|筛选|覆盖|范围|AI\s*辅助|人工复核|透明度|披露|摘要|概述|引\s*言"
    r"|methodolog|search\s+strategy|screening|coverage|scope|ai\s+assistance|disclosure|transparency|abstract|overview",
    re.IGNORECASE,
)

# Reference extraction
REF_NUM_RE = re.compile(r"(?<![A-Za-z0-9_])\[(\d+)\](?!\s*[\(:])")
REF_RANGE_RE = re.compile(
    r"(?<![A-Za-z0-9_])\[(\d+)\]\s*[–—-]\s*\[(\d+)\](?!\s*[\(:])"
    r"|(?<![A-Za-z0-9_])\[(\d+)\s*[–—-]\s*(\d+)\](?!\s*[\(:])"
)
RECORD_ID_RE = re.compile(r"\bR\d{2,4}\b")

# Noise strippers applied ONLY to claims/evidence/draft before extracting candidate numbers
URL_DOI_ARXIV_RE = re.compile(
    r"https?://\S+|10\.\d{4,9}/\S+|\b\d{4}\.\d{4,5}(?:v\d+)?\b|\bcommit\s+[0-9a-f]{6,40}\b",
    re.IGNORECASE,
)
HEX_HASH_RE = re.compile(r"\b(?=[0-9a-fA-F]*[a-fA-F])(?=[0-9a-fA-F]*\d)[0-9a-fA-F]{7,40}\b")
ID_TAG_RE = re.compile(r"\b(?:R|S|Q|C|CF|CMP|RT)\d{1,4}\b")
EN_LOCATOR_RE = re.compile(
    r"\b(?:Sec(?:tion)?s?\.?|Tab(?:le)?s?\.?|Fig(?:ure)?s?\.?|Eq(?:uation)?s?\.?"
    r"|Appendix|App\.?|Chap(?:ter)?s?\.?|Vol\.?|No\.?|Issue|pp?\.?|pages?)"
    r"\s*(?:\(?\s*(?:[A-Z]\.?\d+|\d+(?:\.\d+)*)\s*\)?"
    r"(?:\s*(?:[–—\-~,/&]|and)\s*\(?\s*(?:[A-Z]\.?\d+|\d+(?:\.\d+)*)\s*\)?)*)",
    re.IGNORECASE,
)
ZH_LOCATOR_RE = re.compile(
    r"第\s*\d+(?:\.\d+)?(?:\s*[–—\-~,、]\s*\d+(?:\.\d+)?)?\s*[节章页卷期步轮跳项类篇条]"
    r"|(?:表|图|式|公式|附录)\s*[A-Z]?\d+(?:\.\d+)*(?:\s*[–—\-~,、]\s*[A-Z]?\d+(?:\.\d+)*)*"
)
ISO_DATE_RE = re.compile(r"\b(?:19|20)\d{2}[-/.]\d{1,2}[-/.]\d{1,2}\b")
YEAR_RANGE_RE = re.compile(r"\b(?:199\d|20[0-3]\d)\s*[–—\-~]\s*(?:199\d|20[0-3]\d)\b")
YEAR_RE = re.compile(r"(?<![.\d])(?:199\d|20[0-3]\d)(?:年|s)?(?![.\d%])")
CITATION_BRACKET_RE = re.compile(
    r"(?<![A-Za-z0-9_])\[\d+(?:\s*[,，–—\-]\s*\d+)*\](?:\s*[–—\-]\s*\[\d+\])?"
)
P_VALUE_RE = re.compile(r"\bp\s*[<≤>≥=]\s*0?\.\d+\b", re.IGNORECASE)

# Model names, benchmark names, hardware, metric cutoffs, version tags (CJK-adjacent safe boundaries)
MODEL_AND_BENCH_RE = re.compile(
    r"(?:(?<![A-Za-z0-9_])(?:GPT|Llama|Qwen|Claude|Gemini|Mistral|DeepSeek|Gemma|Phi|BERT|RoBERTa|T5|CLIP|SigLIP|DINO"
    r"|ResNet|ViT|EfficientNet|ConvNeXt|YOLO|ColBERT|OpenVLA|Octo|RT|Cosmos|Predict|Jaco|UR|SO|Franka|Wan"
    r"|ManiSkill|BridgeData|HippoRAG|RAPTOR|NV-Embed|all-mpnet-base|MiniLM|BGE|E5|GTE"
    r"|SmolVLA|TinyVLA|DexVLA|X-VLA|CogACT|OpenVLA-OFT|LIBERO|ALOHA|Meta-World|RoboCasa)"
    r"(?:[-_\s]?(?:v?\d+(?:\.\d+)*|Predict\d+|base|large|mini|pro|flash|turbo|VL|OFT))"
    r"(?:[-_](?:v?\d+(?:\.\d+)*|Predict\d+|base|large|mini|pro|flash|turbo|VL|OFT|\d+(?:\.\d+)?[BMKbm]|128k|256k|4k|16k))*(?![A-Za-z0-9_])"
    r"|(?<![A-Za-z0-9_])(?:RTX|GTX)\s*\d{4}(?:\s*Ti)?(?![A-Za-z0-9_])"
    r"|(?<![A-Za-z0-9_])(?:A6000|A5000|A4000|A100|A40|A10|H100|H200|B200|V100|L40S?|T4|8×H100|8xH100|4×A100|8×A100)(?![A-Za-z0-9_])"
    r"|π\s*0(?:\.5)?|(?<![A-Za-z0-9_])pi\s*0(?:\.5)?(?![A-Za-z0-9_])"
    r"|(?<![A-Za-z0-9_])(?:2Wiki(?:MultiHopQA)?|3DGS|6DoF|2D|3D|4D|FP16|BF16|INT8|INT4|v\d+(?:\.\d+)*)(?![A-Za-z0-9_])"
    r"|(?<![A-Za-z0-9_])(?:top|R|Recall|Hit|Hits|Pass|P|Prec|MRR|MAP|NDCG|ROUGE|BLEU|LR|L)\s*[-@]\s*\d+(?:\s*/\s*@?\d+)*(?![A-Za-z0-9_])"
    r"|(?<![A-Za-z0-9_])F1\*?(?![A-Za-z0-9_])"
    r"|(?:亚|sub-)\d+(?:\.\d+)?[BMK](?![A-Za-z0-9_]))",
    re.IGNORECASE,
)

# Structural Chinese counters (plain integers only)
ZH_STRUCTURAL_INT_RE = re.compile(
    r"(?<![.\d+-])\d+(?:\s*[–—\-~]\s*\d+)?\s*"
    r"(?:篇|类|条|种|组|套|个(?:数据集|基准|维度|模型|任务|指标|套件|场景|路线|源|阶段|步骤|样本)?|轮|跳|步|阶段|版|层|级|项|维|人|次|题|集|问|句|段|页|节|章)"
)
EN_STRUCTURAL_INT_RE = re.compile(
    r"(?<![.\d+-])\b\d{1,2}\s+(?:datasets?|benchmarks?|tasks?|routes?|stages?|steps?|hops?|rounds?|papers?|studies|models?|methods?|suites?|dimensions?|axes|categories|classes|variants?|seeds?|runs?)\b",
    re.IGNORECASE,
)

# Candidate number regex (supports leading-dot decimals like .120 without breaking .. ranges)
CAND_NUM_RE = re.compile(
    r"(?P<sign>[+\-±])?\s*"
    r"(?P<num>(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|(?<![.\d])\.\d+(?!\.\d)))"
    r"(?P<unit>\s*(?:%|pt|pts|pp|百分点|倍|×|x(?![A-Za-z0-9])|万|千|k(?![A-Za-z0-9])|K(?![A-Za-z0-9])|M(?![A-Za-z0-9])|B(?![A-Za-z0-9])|ms|s(?![A-Za-z0-9])|h(?![A-Za-z0-9])|Hz|GB|MB|cm|mm|deg|°))?"
)

# Raw number regex for source full-text indexing (supports leading-dot decimals like .120)
SOURCE_NUM_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?P<num>(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|(?<![.\d])\.\d+(?!\.\d)))"
    r"(?P<unit>\s*(?:%|k(?![A-Za-z0-9])|K(?![A-Za-z0-9])|M(?![A-Za-z0-9])|B(?![A-Za-z0-9])|万|千))?"
)
# Secondary extractor for PDF-glued percentages like "of34.7%overthe"
GLUED_PCT_RE = re.compile(r"(?<=[A-Za-z])(?P<num>\d+(?:\.\d+)?)\s*%")

DELTA_CUE_RE = re.compile(
    r"[+±]|\b(?:pt|pts|pp|gain|gains|drop|drops|increase|increased|decrease|decreased|improve|improved|"
    r"improvement|reduce|reduced|reduction|higher|lower|more|less|delta|gap|margin|ahead|behind|by)\b"
    r"|百分点|提升|提高|下降|暴跌|降低|减少|增加|增长|高出|低于|多|少|差|增幅|降幅|净增|微降|反超|落后|→|->",
    re.IGNORECASE,
)
RATIO_CUE_RE = re.compile(
    r"(?:倍|×|\b\d+(?:\.\d+)?\s*x\b|\b(?:times|faster|slower|speedup|speed-up|ratio|fold|smaller|larger|cheaper)\b)",
    re.IGNORECASE,
)

SENTENCE_SPLIT_RE = re.compile(r"(?<=[。！？!?])\s*|\.(?=\s+[A-Z\u4e00-\u9fff\[])|\n+")


@dataclass
class SourceNumberIndex:
    record_id: str
    cache_path: Path
    source_mode: str = ""
    values: set[float] = field(default_factory=set)
    sorted_vals: list[float] = field(default_factory=list)
    pct_sorted_vals: list[float] = field(default_factory=list)
    local_blocks: list[list[float]] = field(default_factory=list)

    def finalize(self) -> None:
        self.sorted_vals = sorted(self.values)
        pct_set = set(self.values)
        for v in self.values:
            if 0.0 < v <= 1.0:
                pct_set.add(v * 100.0)
        self.pct_sorted_vals = sorted(pct_set)


@dataclass
class CandidateNumber:
    raw: str
    value: float
    decimals: int
    unit: str
    scale_mult: float
    is_delta: bool
    is_ratio: bool
    start: int
    end: int
    context: str


def cell(row: dict, col: str) -> str:
    return (row.get(col) or "").strip()


def parse_refs_from_text(text: str) -> set[int]:
    refs: set[int] = set()
    for m in REF_NUM_RE.finditer(text or ""):
        refs.add(int(m.group(1)))
    for m in REF_RANGE_RE.finditer(text or ""):
        a = int(m.group(1) or m.group(3))
        b = int(m.group(2) or m.group(4))
        if a <= b and (b - a) <= 10:
            for num in range(a, b + 1):
                refs.add(num)
    return refs


def unit_scale(unit: str) -> float:
    u = (unit or "").strip()
    if u in {"k", "K", "千"}:
        return 1_000.0
    if u == "万":
        return 10_000.0
    if u == "M":
        return 1_000_000.0
    if u == "B":
        return 1_000_000_000.0
    return 1.0


def extract_numbers_from_raw_block(text: str) -> list[float]:
    nums: list[float] = []
    for m in SOURCE_NUM_RE.finditer(text or ""):
        num_s = m.group("num").replace(",", "")
        unit = (m.group("unit") or "").strip()
        try:
            val = float(num_s)
        except ValueError:
            continue
        if not math.isfinite(val):
            continue
        nums.append(val)
        mult = unit_scale(unit)
        if mult > 1.0:
            nums.append(val * mult)
        # Also store common scaled representations for large counts (e.g. 22,900 -> 22.9 for 22.9k)
        if val >= 1000.0 and mult == 1.0:
            nums.append(val / 1000.0)
            if val >= 10_000.0:
                nums.append(val / 10_000.0)
            if val >= 1_000_000.0:
                nums.append(val / 1_000_000.0)
    for gm in GLUED_PCT_RE.finditer(text or ""):
        try:
            gval = float(gm.group("num"))
        except ValueError:
            continue
        if math.isfinite(gval):
            nums.append(gval)
    return nums


def index_source_card(record_id: str, cache_path: Path) -> SourceNumberIndex | None:
    text = cache_path.read_text(encoding="utf-8", errors="replace")
    mode_m = re.search(r"-\s+\*\*source_mode\*\*:\s*`([^`]+)`", text)
    source_mode = mode_m.group(1).strip() if mode_m else ""
    if source_mode == "unavailable":
        return None

    idx = SourceNumberIndex(record_id=record_id, cache_path=cache_path, source_mode=source_mode)
    # Strip the top metadata header lines (which only contain year/doi/date) before indexing body
    body_start = text.find("\n## ")
    body_text = text[body_start:] if body_start != -1 else text

    # Parse Markdown tables into row & column local blocks, and prose into paragraph blocks
    lines = body_text.splitlines()
    i = 0
    para_buf: list[str] = []

    def flush_para() -> None:
        if not para_buf:
            return
        para_str = " ".join(para_buf)
        para_buf.clear()
        p_nums = extract_numbers_from_raw_block(para_str)
        if p_nums:
            idx.values.update(p_nums)
            # Keep distinct values in local paragraph block
            if len(p_nums) >= 2:
                idx.local_blocks.append(sorted(set(p_nums)))

    while i < len(lines):
        ln = lines[i].strip()
        if ln.startswith("|") and ln.endswith("|"):
            flush_para()
            tbl_lines: list[str] = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                tbl_lines.append(lines[i].strip())
                i += 1
            # Parse table cells by row and column
            parsed_rows: list[list[str]] = []
            for tl in tbl_lines:
                cells = [c.strip() for c in tl.strip("|").split("|")]
                # Skip separator row (---)
                if all(re.fullmatch(r":?-{2,}:?", c or "---") for c in cells):
                    continue
                parsed_rows.append(cells)
            max_cols = max((len(r) for r in parsed_rows), default=0)
            col_nums: list[list[float]] = [[] for _ in range(max_cols)]
            for r in parsed_rows:
                row_vals: list[float] = []
                for c_idx, cell_text in enumerate(r):
                    c_vals = extract_numbers_from_raw_block(cell_text)
                    if c_vals:
                        idx.values.update(c_vals)
                        row_vals.extend(c_vals)
                        if c_idx < max_cols:
                            col_nums[c_idx].extend(c_vals)
                if len(row_vals) >= 2:
                    idx.local_blocks.append(sorted(set(row_vals)))
            for c_vals in col_nums:
                if len(c_vals) >= 2:
                    idx.local_blocks.append(sorted(set(c_vals)))
            continue
        elif not ln or ln.startswith("#"):
            flush_para()
        else:
            para_buf.append(ln)
        i += 1
    flush_para()
    idx.finalize()
    return idx if idx.values else None


def load_cache_index(cache_dir: Path, record_id: str) -> SourceNumberIndex | None:
    full_path = cache_dir / f"{record_id}.full.md"
    if full_path.is_file():
        return index_source_card(record_id, full_path)
    card_path = cache_dir / f"{record_id}.md"
    if card_path.is_file():
        return index_source_card(record_id, card_path)
    return None


def mask_non_metric_noise(text: str) -> str:
    """Replace non-metric numbers with same-length spaces so character offsets stay aligned."""
    buf = list(text)

    def blank_pattern(pat: re.Pattern[str]) -> None:
        current = "".join(buf)
        for m in pat.finditer(current):
            for pos in range(m.start(), m.end()):
                buf[pos] = " "

    for pat in (
        URL_DOI_ARXIV_RE,
        HEX_HASH_RE,
        ISO_DATE_RE,
        YEAR_RANGE_RE,
        CITATION_BRACKET_RE,
        EN_LOCATOR_RE,
        ZH_LOCATOR_RE,
        P_VALUE_RE,
        MODEL_AND_BENCH_RE,
        ID_TAG_RE,
        YEAR_RE,
        ZH_STRUCTURAL_INT_RE,
        EN_STRUCTURAL_INT_RE,
    ):
        blank_pattern(pat)
    return "".join(buf)


def extract_candidate_numbers(text: str) -> list[CandidateNumber]:
    if not text or not text.strip():
        return []
    masked = mask_non_metric_noise(text)
    candidates: list[CandidateNumber] = []

    for m in CAND_NUM_RE.finditer(masked):
        raw_num = m.group("num")
        sign = (m.group("sign") or "").strip()
        unit = (m.group("unit") or "").strip()
        num_clean = raw_num.replace(",", "")
        try:
            val = float(num_clean)
        except ValueError:
            continue
        if not math.isfinite(val):
            continue

        decimals = len(num_clean.split(".")[1]) if "." in num_clean else 0
        mult = unit_scale(unit)
        unit_low = unit.lower()

        # Skip small plain integers (0-15) with no decimal, no unit, and no delta sign
        if decimals == 0 and not unit and not sign and 0.0 <= val <= 15.0:
            continue

        # Also skip bare integers 0-1000 that sit inside obvious ratio/fraction descriptors like "7B", "8B" already missed
        ctx_start = max(0, m.start() - 28)
        ctx_end = min(len(text), m.end() + 28)
        window = text[ctx_start:ctx_end]

        is_ratio = unit_low in {"x", "×", "倍"} or bool(RATIO_CUE_RE.search(window))
        is_delta = (
            sign in {"+", "-", "±"}
            or unit_low in {"pt", "pts", "pp", "百分点"}
            or bool(DELTA_CUE_RE.search(window))
        )

        # Skip pure small integer ratios like "2倍" if value <= 1? No, 2x is fine and meaningful!
        raw_token = text[m.start() : m.end()].strip()
        ctx_snip = re.sub(r"\s+", " ", text[max(0, m.start() - 40) : min(len(text), m.end() + 40)]).strip()
        candidates.append(
            CandidateNumber(
                raw=raw_token,
                value=val,
                decimals=decimals,
                unit=unit,
                scale_mult=mult,
                is_delta=is_delta,
                is_ratio=is_ratio,
                start=m.start(),
                end=m.end(),
                context=ctx_snip,
            )
        )
    return candidates


def has_near_value(sorted_vals: list[float], target: float, tol: float) -> bool:
    if not sorted_vals:
        return False
    pos = bisect.bisect_left(sorted_vals, target - tol)
    if pos < len(sorted_vals) and abs(sorted_vals[pos] - target) <= tol:
        return True
    if pos > 0 and abs(sorted_vals[pos - 1] - target) <= tol:
        return True
    return False


def match_candidate_against_indices(
    cand: CandidateNumber,
    indices: list[SourceNumberIndex],
    same_text_grounded_vals: list[float] | None = None,
) -> str | None:
    """Return match tier ('exact', 'scaled_percent', 'rounded', 'derived_delta_or_ratio') or None."""
    val = cand.value
    scaled_val = val * cand.scale_mult
    unit_low = cand.unit.lower()

    # Precision-derived rounding half-step tolerance
    if cand.decimals > 0:
        round_tol = 0.55 * (10.0 ** (-cand.decimals))
    else:
        round_tol = 0.505
    scaled_round_tol = round_tol * cand.scale_mult

    # Tier 1: Exact match
    for idx in indices:
        if has_near_value(idx.sorted_vals, val, 1e-6):
            return "exact"
        if cand.scale_mult > 1.0 and has_near_value(idx.sorted_vals, scaled_val, 1e-6):
            return "exact"

    # Tier 2: Scaled percent <-> decimal proportion (92% <-> 0.92, 0.470 <-> 47%)
    for idx in indices:
        if unit_low in {"%", "pt", "pts", "pp", "百分点"} or (0.0 < val <= 100.0 and cand.decimals >= 1):
            frac = val / 100.0
            frac_tol = (round_tol / 100.0) if cand.decimals > 0 else 0.0055
            if has_near_value(idx.sorted_vals, frac, 1e-6):
                return "scaled_percent"
            if has_near_value(idx.sorted_vals, frac, frac_tol):
                return "scaled_percent"
        if 0.0 < val < 1.0 and cand.scale_mult == 1.0:
            pct = val * 100.0
            pct_tol = max(0.055, round_tol * 100.0)
            if has_near_value(idx.sorted_vals, pct, pct_tol):
                return "scaled_percent"

    # Tier 3: Rounding match (e.g., source 73.79 -> claim 73.8%, or source 66,581 -> claim 6.7万)
    for idx in indices:
        if has_near_value(idx.sorted_vals, val, round_tol):
            return "rounded"
        if cand.scale_mult > 1.0 and has_near_value(idx.sorted_vals, scaled_val, scaled_round_tol):
            return "rounded"
        if unit_low == "%" and has_near_value(idx.pct_sorted_vals, val, round_tol):
            return "rounded"

    # Tier 4: Derived delta or ratio within local blocks (same table row/col, same paragraph, or same sentence)
    if cand.is_delta or cand.is_ratio:
        blocks: list[list[float]] = []
        if same_text_grounded_vals and len(same_text_grounded_vals) >= 2:
            blocks.append(sorted(set(same_text_grounded_vals)))
        for idx in indices:
            blocks.extend(idx.local_blocks)

        delta_tol = max(0.06 if cand.decimals <= 1 else 0.015, round_tol * 1.35)
        if cand.decimals == 0:
            delta_tol = max(delta_tol, 0.6)

        if cand.is_delta and val > 0.0:
            targets_to_check = [(val, delta_tol)]
            if unit_low in {"%", "pt", "pts", "pp", "百分点"}:
                targets_to_check.append((val / 100.0, delta_tol / 100.0))
            elif cand.scale_mult > 1.0:
                targets_to_check.append((scaled_val, delta_tol * cand.scale_mult))

            for blk in blocks:
                if len(blk) < 2:
                    continue
                for tgt, dtol in targets_to_check:
                    for a in blk:
                        if has_near_value(blk, a + tgt, dtol):
                            return "derived_delta_or_ratio"
                        # Percentage-point delta between two decimals in (0, 1]
                        if 0.0 < a <= 1.0 and unit_low in {"%", "pt", "pts", "pp", "百分点"}:
                            if has_near_value(blk, a + (val / 100.0), delta_tol / 100.0):
                                return "derived_delta_or_ratio"

        if cand.is_ratio and val > 1.0:
            # Allow modest rounding tolerance for ratios like 4.6x or 10x
            rel_tol = 0.03 if cand.decimals >= 1 else 0.12
            for blk in blocks:
                if len(blk) < 2:
                    continue
                for a in blk:
                    if a <= 0.0:
                        continue
                    expected = a * val
                    if has_near_value(blk, expected, max(0.05, expected * rel_tol)):
                        return "derived_delta_or_ratio"

    return None


def verify_text_candidates(
    text: str,
    indices: list[SourceNumberIndex],
    *,
    surface: str,
    location: str,
    record_ids: list[str],
    tier_counts: dict[str, int],
    ungrounded_out: list[dict[str, object]],
) -> tuple[int, int]:
    """Verify all extracted empirical numbers in `text` against `indices`. Return (checked, grounded)."""
    cands = extract_candidate_numbers(text)
    if not cands:
        return 0, 0

    # Two-pass verification: first pass grounds direct values with character offsets so second pass
    # only uses nearby same-clause grounded operands (within +/-80 chars) for derived deltas/ratios.
    matched_tiers: list[str | None] = [None] * len(cands)
    direct_grounded_spans: list[tuple[int, float]] = []

    for i, cand in enumerate(cands):
        # First try exact/scaled/rounded without derived
        saved_delta, saved_ratio = cand.is_delta, cand.is_ratio
        cand.is_delta, cand.is_ratio = False, False
        tier = match_candidate_against_indices(cand, indices)
        cand.is_delta, cand.is_ratio = saved_delta, saved_ratio
        if tier is not None:
            matched_tiers[i] = tier
            direct_grounded_spans.append((cand.start, cand.value))
            if cand.scale_mult > 1.0:
                direct_grounded_spans.append((cand.start, cand.value * cand.scale_mult))

    checked = 0
    grounded = 0
    for i, cand in enumerate(cands):
        checked += 1
        tier = matched_tiers[i]
        if tier is None and (cand.is_delta or cand.is_ratio):
            nearby_vals = [val for pos, val in direct_grounded_spans if abs(pos - cand.start) <= 80]
            tier = match_candidate_against_indices(cand, indices, same_text_grounded_vals=nearby_vals)
        if tier is not None:
            grounded += 1
            tier_counts[tier] = tier_counts.get(tier, 0) + 1
        else:
            ungrounded_out.append(
                {
                    "surface": surface,
                    "location": location,
                    "record_ids": record_ids,
                    "raw_token": cand.raw,
                    "value": cand.value,
                    "context": cand.context,
                }
            )
    return checked, grounded


def verify_project(
    project: Path,
    *,
    cache_dir: Path | None = None,
    record_filter: set[str] | None = None,
) -> dict[str, object]:
    cdir = cache_dir if cache_dir else (project / "_fulltext_cache")
    screening = read_csv_rows(project / "screening.csv")
    evidence = read_csv_rows(project / "evidence_table.csv")
    ref_map = read_csv_rows(project / "reference_map.csv")
    claims = read_csv_rows(project / "claim_registry.csv")
    draft_path = project / "review_draft.md"

    keep_ids = {cell(r, "record_id") for r in screening if cell(r, "final_decision") == "keep" and cell(r, "record_id")}
    if not keep_ids:
        keep_ids = {cell(r, "record_id") for r in evidence if cell(r, "record_id")}

    target_ids = sorted(keep_ids & record_filter) if record_filter else sorted(keep_ids)

    # Map ref_no -> record_id
    ref_to_rid: dict[int, str] = {}
    for row in ref_map:
        rid = cell(row, "record_id")
        m = REF_NUM_RE.search(cell(row, "ref_no"))
        if rid and m:
            ref_to_rid[int(m.group(1))] = rid
    for row in evidence:
        rid = cell(row, "record_id")
        m = REF_NUM_RE.search(cell(row, "ref_no"))
        if rid and m and int(m.group(1)) not in ref_to_rid:
            ref_to_rid[int(m.group(1))] = rid

    # Load source number indices for all relevant records
    ev_by_rid = {cell(r, "record_id"): r for r in evidence if cell(r, "record_id")}
    index_by_rid: dict[str, SourceNumberIndex | None] = {}
    record_reports: list[dict[str, object]] = []
    for rid in target_ids:
        src_idx = load_cache_index(cdir, rid)
        ev_strength = cell(ev_by_rid.get(rid, {}), "evidence_strength")
        status = "indexed" if src_idx is not None else "skipped_no_cache"
        # Do not check full-text 'strong' records against an abstract-only fallback cache
        if src_idx is not None and ev_strength == "strong" and src_idx.source_mode in {"arxiv_abstract", "doi_abstract"}:
            status = "skipped_abstract_only_cache"
            src_idx = None
        index_by_rid[rid] = src_idx
        record_reports.append(
            {
                "record_id": rid,
                "status": status,
                "cache_file": str(src_idx.cache_path) if src_idx is not None else "",
                "source_mode": src_idx.source_mode if src_idx is not None else "",
                "indexed_numbers": len(src_idx.values) if src_idx is not None else 0,
                "checked": 0,
                "grounded": 0,
                "ungrounded": 0,
            }
        )
    rec_report_map = {str(r["record_id"]): r for r in record_reports}

    tier_counts = {"exact": 0, "scaled_percent": 0, "rounded": 0, "derived_delta_or_ratio": 0}
    ungrounded_findings: list[dict[str, object]] = []
    surface_totals = {
        "evidence_table.csv": {"checked": 0, "grounded": 0, "ungrounded": 0},
        "claim_registry.csv": {"checked": 0, "grounded": 0, "ungrounded": 0},
        "review_draft.md": {"checked": 0, "grounded": 0, "ungrounded": 0},
    }

    # Surface 1: evidence_table.csv (outcomes, key_findings, citable_claim)
    for rid in target_ids:
        src_idx = index_by_rid.get(rid)
        row = ev_by_rid.get(rid)
        if src_idx is None or row is None:
            continue
        for col in ("outcomes", "key_findings", "citable_claim"):
            text = cell(row, col)
            if not text:
                continue
            before_len = len(ungrounded_findings)
            chk, grd = verify_text_candidates(
                text,
                [src_idx],
                surface="evidence_table.csv",
                location=f"{rid}.{col}",
                record_ids=[rid],
                tier_counts=tier_counts,
                ungrounded_out=ungrounded_findings,
            )
            ung = len(ungrounded_findings) - before_len
            surface_totals["evidence_table.csv"]["checked"] += chk
            surface_totals["evidence_table.csv"]["grounded"] += grd
            surface_totals["evidence_table.csv"]["ungrounded"] += ung
            rec_report_map[rid]["checked"] = int(rec_report_map[rid]["checked"]) + chk
            rec_report_map[rid]["grounded"] = int(rec_report_map[rid]["grounded"]) + grd
            rec_report_map[rid]["ungrounded"] = int(rec_report_map[rid]["ungrounded"]) + ung

    # Surface 2: claim_registry.csv (non-coverage claims)
    for row in claims:
        cid = cell(row, "claim_id") or "claim"
        if cell(row, "claim_type").lower() == "coverage":
            continue
        claim_text = cell(row, "claim")
        if not claim_text:
            continue
        refs = (
            parse_refs_from_text(cell(row, "supporting_refs"))
            | parse_refs_from_text(cell(row, "contradicting_refs"))
            | parse_refs_from_text(claim_text)
        )
        cited_rids = sorted({ref_to_rid[r] for r in refs if r in ref_to_rid})
        if record_filter:
            cited_rids = [r for r in cited_rids if r in record_filter]
        # Only verify when every cited record has a loaded index (or at least one and no uncached ref)
        avail_indices = [index_by_rid[r] for r in cited_rids if index_by_rid.get(r) is not None]
        if not avail_indices or len(avail_indices) < len(cited_rids):
            continue
        before_len = len(ungrounded_findings)
        chk, grd = verify_text_candidates(
            claim_text,
            avail_indices,
            surface="claim_registry.csv",
            location=f"{cid}.claim",
            record_ids=cited_rids,
            tier_counts=tier_counts,
            ungrounded_out=ungrounded_findings,
        )
        ung = len(ungrounded_findings) - before_len
        surface_totals["claim_registry.csv"]["checked"] += chk
        surface_totals["claim_registry.csv"]["grounded"] += grd
        surface_totals["claim_registry.csv"]["ungrounded"] += ung

    # Surface 3: review_draft.md (empirical sentences citing [N])
    if draft_path.is_file():
        draft_raw = draft_path.read_text(encoding="utf-8", errors="replace")
        ref_cut = REF_HEADING_RE.search(draft_raw)
        prose = draft_raw[: ref_cut.start()] if ref_cut else draft_raw
        prose = FENCED_CODE_RE.sub("", prose)

        sec_blocks = re.split(r"(?m)^(?=##\s+)", prose)
        for sec_idx, block in enumerate(sec_blocks, start=1):
            lines = block.splitlines()
            if not lines:
                continue
            heading = lines[0].lstrip("#").strip() if lines[0].startswith("##") else "Intro"
            if SKIP_DRAFT_SECTION_RE.search(heading):
                continue
            sec_body = "\n".join(lines[1:]) if lines[0].startswith("##") else block
            for para_idx, para in enumerate(re.split(r"\n\s*\n", sec_body), start=1):
                para_clean = para.strip()
                if not para_clean or para_clean.startswith("#") or para_clean.startswith("|"):
                    continue
                para_refs = parse_refs_from_text(para_clean)
                if not para_refs:
                    continue
                para_rids = sorted({ref_to_rid[r] for r in para_refs if r in ref_to_rid})
                for sent_idx, sent in enumerate(SENTENCE_SPLIT_RE.split(para_clean), start=1):
                    sent = sent.strip()
                    if not sent:
                        continue
                    sent_refs = parse_refs_from_text(sent)
                    if not sent_refs:
                        continue
                    sent_rids = sorted({ref_to_rid[r] for r in sent_refs if r in ref_to_rid})
                    if record_filter:
                        sent_rids = [r for r in sent_rids if r in record_filter]
                    if not sent_rids:
                        continue
                    # Use sentence refs + paragraph fallback refs when all cited refs in paragraph are cached
                    use_rids = sorted(set(sent_rids) | (set(para_rids) if not record_filter else set()))
                    if any(index_by_rid.get(r) is None for r in use_rids):
                        # Fall back to sentence-only refs if all sentence refs are cached
                        if any(index_by_rid.get(r) is None for r in sent_rids):
                            continue
                        use_rids = sent_rids
                    avail_indices = [index_by_rid[r] for r in use_rids if index_by_rid.get(r) is not None]
                    if not avail_indices:
                        continue
                    before_len = len(ungrounded_findings)
                    chk, grd = verify_text_candidates(
                        sent,
                        avail_indices,
                        surface="review_draft.md",
                        location=f"{heading} (para {para_idx}, sent {sent_idx})",
                        record_ids=sent_rids,
                        tier_counts=tier_counts,
                        ungrounded_out=ungrounded_findings,
                    )
                    ung = len(ungrounded_findings) - before_len
                    surface_totals["review_draft.md"]["checked"] += chk
                    surface_totals["review_draft.md"]["grounded"] += grd
                    surface_totals["review_draft.md"]["ungrounded"] += ung

    total_checked = sum(v["checked"] for v in surface_totals.values())
    total_grounded = sum(v["grounded"] for v in surface_totals.values())
    total_ungrounded = len(ungrounded_findings)
    records_with_cache = sum(1 for r in record_reports if r["status"] == "indexed")

    report = {
        "project_dir": str(project),
        "cache_dir": str(cdir),
        "status": "pass" if total_ungrounded == 0 else "warning",
        "summary": {
            "records_targeted": len(target_ids),
            "records_with_cache": records_with_cache,
            "records_skipped_no_cache": len(target_ids) - records_with_cache,
            "total_numbers_checked": total_checked,
            "grounded": total_grounded,
            "grounded_rate": round(total_grounded / total_checked, 4) if total_checked else 1.0,
            "grounded_by_tier": tier_counts,
            "ungrounded": total_ungrounded,
            "ungrounded_by_surface": {k: v["ungrounded"] for k, v in surface_totals.items()},
            "surface_totals": surface_totals,
        },
        "records": record_reports,
        "ungrounded_findings": ungrounded_findings,
    }
    return report


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project_dir", help="Path to the evidence-lit-review project directory")
    parser.add_argument(
        "--cache-dir",
        default=None,
        help="Full-text cache directory (default: <project_dir>/_fulltext_cache)",
    )
    parser.add_argument(
        "--records",
        default=None,
        help="Optional comma-separated record_ids to check (e.g. R01,R02)",
    )
    parser.add_argument(
        "--output",
        default=None,
        help="Output report path (default: <project_dir>/numeric_grounding_report.json)",
    )
    parser.add_argument(
        "--fail-on-ungrounded",
        action="store_true",
        help="Return exit code 1 if any ungrounded numbers are detected (default returns 0 with warning status)",
    )
    args = parser.parse_args(argv)

    project = Path(args.project_dir).expanduser().resolve()
    if not project.is_dir():
        raise SystemExit(f"Project directory does not exist: {project}")

    cache_dir = Path(args.cache_dir).expanduser().resolve() if args.cache_dir else (project / "_fulltext_cache")
    rec_filter = {tok.strip() for tok in (args.records or "").split(",") if tok.strip()} or None

    report = verify_project(project, cache_dir=cache_dir, record_filter=rec_filter)
    out_path = Path(args.output).expanduser().resolve() if args.output else (project / "numeric_grounding_report.json")
    atomic_write_json(
        out_path,
        report,
        project_dir=project if out_path.parent == project else None,
        caller="verify_numeric_grounding.py",
    )
    record_verification_tool(project / "metadata.json", "verify_numeric_grounding.py")
    print(json.dumps(report, ensure_ascii=False, indent=2))

    if args.fail_on_ungrounded and report["summary"]["ungrounded"] > 0:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
