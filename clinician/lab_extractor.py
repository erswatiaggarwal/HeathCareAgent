"""
Lab value extractor — finds numeric health values inside document_chunk text
using per-marker regex patterns and normalises units to mg/dL / ng/mL / etc.

Why regex instead of LLM extraction:
  Clinical decisions hinge on exact numbers — LDL 129 mg/dL is "near optimal"
  while 130 mg/dL crosses into "borderline high." An LLM can round or paraphrase
  ("about 130"), producing a false threshold band. Regex extracts the literal
  string from the PDF chunk; its failure mode is "not found" (honest), not a
  silently wrong number.

Why NOT extract at PDF ingest time (during chunking):
  The verifier and search engine need the raw text. Extracting values at ingest
  would require schema changes and a migration. Extracting here at query time
  costs ~10 ms over pre-fetched chunks — acceptable for a one-time analysis page.
"""

from __future__ import annotations
import re
from dataclasses import dataclass, field


@dataclass
class LabValue:
    marker_key:       str          # canonical key matching THRESHOLD_REGISTRY
    marker_name:      str          # display name, e.g. "LDL Cholesterol"
    raw_value:        float        # literal number from the PDF
    raw_unit:         str          # unit as found, e.g. "mmol/L"
    normalised_value: float        # in standard_unit
    normalised_unit:  str          # e.g. "mg/dL"
    report_date:      str | None
    source_filename:  str | None
    confidence:       float = 1.0  # 1.0 = regex match; future: 0.5 = heuristic


# ── Marker configs ─────────────────────────────────────────────────────────────

@dataclass
class _MarkerConfig:
    key:           str             # THRESHOLD_REGISTRY key
    name:          str             # display name
    keywords:      list[str]       # keyword substrings to find relevant chunks
    pattern:       str             # regex — group 1 = numeric value, group 2 = optional unit
    standard_unit: str
    # Conversion: multiply raw_value by this factor if detected unit is the source key
    conversions:   dict[str, float] = field(default_factory=dict)


_MARKERS: list[_MarkerConfig] = [
    _MarkerConfig(
        key="ldl", name="LDL Cholesterol",
        keywords=["ldl cholesterol", "ldl-c", "ldl:", "low-density lipoprotein", "low density lipoprotein"],
        pattern=r"(?i)ldl[^0-9\n]{0,35}(\d+\.?\d*)\s*(mg[/.]?dl|mmol[/.]?l)?",
        standard_unit="mg/dL",
        conversions={"mmol/l": 38.67},  # cholesterol: 1 mmol/L = 38.67 mg/dL
    ),
    _MarkerConfig(
        key="hdl", name="HDL Cholesterol",
        keywords=["hdl cholesterol", "hdl-c", "hdl:", "high-density lipoprotein", "high density lipoprotein"],
        pattern=r"(?i)hdl[^0-9\n]{0,35}(\d+\.?\d*)\s*(mg[/.]?dl|mmol[/.]?l)?",
        standard_unit="mg/dL",
        conversions={"mmol/l": 38.67},  # same cholesterol factor as LDL
    ),
    _MarkerConfig(
        key="total_cholesterol", name="Total Cholesterol",
        keywords=["total cholesterol", "cholesterol total", "serum cholesterol", "chol total"],
        pattern=r"(?i)(?:total\s+)?chol(?:esterol)?[^0-9\n]{0,35}(\d+\.?\d*)\s*(mg[/.]?dl|mmol[/.]?l)?",
        standard_unit="mg/dL",
        conversions={"mmol/l": 38.67},  # same cholesterol factor
    ),
    _MarkerConfig(
        key="triglycerides", name="Triglycerides",
        keywords=["triglycerides", "triglyceride", "triacylglycerol", "trig"],
        pattern=r"(?i)trig[^0-9\n]{0,35}(\d+\.?\d*)\s*(mg[/.]?dl|mmol[/.]?l)?",
        standard_unit="mg/dL",
        # Triglycerides use a different factor than cholesterol: 1 mmol/L = 88.57 mg/dL
        conversions={"mmol/l": 88.57},
    ),
    _MarkerConfig(
        key="tsh", name="TSH",
        keywords=["tsh:", "tsh level", "thyroid stimulating hormone", "thyrotropin", "tsh ("],
        pattern=r"(?i)tsh[^0-9\n]{0,35}(\d+\.?\d*)\s*(miu[/.]?l|uiu[/.]?ml|mu[/.]?l|miu/ml)?",
        standard_unit="mIU/L",
    ),
    _MarkerConfig(
        key="free_t4", name="Free T4",
        keywords=["free t4", "ft4", "free thyroxine", "t4 free", "t4,free"],
        pattern=r"(?i)(?:free\s*t4|ft4|t4[,\s]*free|free\s*thyroxine)[^0-9\n]{0,35}(\d+\.?\d*)\s*(ng[/.]?dl|pmol[/.]?l)?",
        standard_unit="ng/dL",
        # pmol/L to ng/dL: 1 pmol/L = 0.0775 ng/dL
        conversions={"pmol/l": 0.0775},
    ),
    _MarkerConfig(
        key="free_t3", name="Free T3",
        keywords=["free t3", "ft3", "free triiodothyronine", "t3 free", "t3,free"],
        pattern=r"(?i)(?:free\s*t3|ft3|t3[,\s]*free|free\s*triiodothyronine)[^0-9\n]{0,35}(\d+\.?\d*)\s*(pg[/.]?ml|pmol[/.]?l)?",
        standard_unit="pg/mL",
        # pmol/L to pg/mL: 1 pmol/L = 0.651 pg/mL
        conversions={"pmol/l": 0.651},
    ),
    _MarkerConfig(
        key="vitamin_d3", name="Vitamin D3",
        keywords=["vitamin d3", "vitamin d", "25-oh vitamin d", "25(oh)d", "calcidiol", "25-hydroxyvitamin"],
        # Require a colon/equals separator so "(25-OH)" notation is not captured as the value
        pattern=r"(?i)(?:vitamin\s*d3?|25.?oh|calcidiol)[^:=\n]*[:=]\s*(\d+\.?\d*)\s*(ng[/.]?ml|nmol[/.]?l)?",
        standard_unit="ng/mL",
        # nmol/L to ng/mL: 1 nmol/L = 0.4006 ng/mL
        conversions={"nmol/l": 0.4006},
    ),
    _MarkerConfig(
        key="vitamin_b12", name="Vitamin B12",
        keywords=["vitamin b12", "cobalamin", "b-12", "b12 ", "cyanocobalamin", "vit b12"],
        pattern=r"(?i)(?:vitamin\s*b.?12|cobalamin|b.?12)[^0-9\n]{0,35}(\d+\.?\d*)\s*(pg[/.]?ml|pmol[/.]?l)?",
        standard_unit="pg/mL",
        # pmol/L to pg/mL: 1 pmol/L = 1.3551 pg/mL
        conversions={"pmol/l": 1.3551},
    ),
    _MarkerConfig(
        key="blood_glucose", name="Fasting Blood Glucose",
        keywords=["blood glucose", "fasting glucose", "fbs", "fasting blood sugar", "blood sugar"],
        pattern=r"(?i)(?:blood\s+glucose|fasting\s+glucose|fbs|fasting\s+blood\s+sugar|blood\s+sugar)[^0-9\n]{0,35}(\d+\.?\d*)\s*(mg[/.]?dl|mmol[/.]?l)?",
        standard_unit="mg/dL",
        conversions={"mmol/l": 18.02},  # blood glucose: 1 mmol/L = 18.02 mg/dL
    ),
]

# Blood pressure is a special case — extracted from "120/80 mmHg" combined format
_BP_COMBINED_PATTERN = re.compile(
    r"(?i)(?:blood\s*pressure|bp)[^0-9\n]{0,40}(\d{2,3})\s*/\s*(\d{2,3})\s*(?:mmhg)?"
)
# Also handle standalone systolic/diastolic labels
_SYSTOLIC_PATTERN  = re.compile(r"(?i)systolic[^0-9\n]{0,30}(\d{2,3})")
_DIASTOLIC_PATTERN = re.compile(r"(?i)diastolic[^0-9\n]{0,30}(\d{2,3})")


# Pre-compiled per-marker patterns (avoids recompilation on every call)
_COMPILED: dict[str, re.Pattern] = {m.key: re.compile(m.pattern) for m in _MARKERS}


# ── Public API ─────────────────────────────────────────────────────────────────

def extract_all_markers(
    chunks: list[dict],
) -> dict[str, LabValue]:
    """
    Run extraction for every lab marker over a pre-fetched list of chunk rows.

    Each chunk row must have at least:
        {"content": str, "metadata": {"filename": str, "report_date": str|None}}

    Returns a dict: marker_key → most recent LabValue found.
    If a marker is not found in any chunk, it is absent from the dict.
    """
    results: dict[str, LabValue] = {}

    for cfg in _MARKERS:
        lab_value = _extract_marker(cfg, chunks)
        if lab_value is not None:
            results[cfg.key] = lab_value

    # Blood pressure is extracted separately
    sbp, dbp = _extract_bp(chunks)
    if sbp is not None:
        results["systolic_bp"] = sbp
    if dbp is not None:
        results["diastolic_bp"] = dbp

    return results


def extract_marker(marker_key: str, chunks: list[dict]) -> LabValue | None:
    """
    Extract a single marker by its THRESHOLD_REGISTRY key.
    Returns None if the marker is not found.
    """
    if marker_key in ("systolic_bp", "diastolic_bp"):
        sbp, dbp = _extract_bp(chunks)
        return sbp if marker_key == "systolic_bp" else dbp

    for cfg in _MARKERS:
        if cfg.key == marker_key:
            return _extract_marker(cfg, chunks)
    return None


# ── Private helpers ────────────────────────────────────────────────────────────

def _extract_marker(cfg: _MarkerConfig, chunks: list[dict]) -> LabValue | None:
    """
    Find the most recent chunk containing a keyword, then regex-extract the value.
    """
    # Filter to chunks that contain at least one keyword
    matching = _filter_chunks(cfg.keywords, chunks)
    if not matching:
        return None

    # Sort by report_date desc, pick most recent
    matching.sort(key=lambda c: c.get("metadata", {}).get("report_date") or "", reverse=True)

    for chunk in matching:
        text     = chunk.get("content", "")
        meta     = chunk.get("metadata") or {}
        filename = meta.get("filename")
        rdate    = meta.get("report_date")

        pat   = _COMPILED.get(cfg.key)
        match = pat.search(text) if pat else None
        if not match:
            continue

        raw_value_str = match.group(1)
        raw_unit_str  = (match.group(2) or "").lower().replace("/", "/").strip()

        try:
            raw_value = float(raw_value_str)
        except ValueError:
            continue

        # Normalise units FIRST so plausibility check runs against standard units
        # (e.g. 3.3 mmol/L → 127.6 mg/dL — the raw value 3.3 would fail a mg/dL check)
        norm_value, norm_unit = _normalise(raw_value, raw_unit_str, cfg)

        # Sanity guard — reject obviously impossible values (e.g. page numbers)
        if not _plausible(cfg.key, norm_value):
            continue

        return LabValue(
            marker_key=cfg.key,
            marker_name=cfg.name,
            raw_value=raw_value,
            raw_unit=raw_unit_str or cfg.standard_unit,
            normalised_value=norm_value,
            normalised_unit=norm_unit,
            report_date=rdate,
            source_filename=filename,
        )

    return None


def _extract_bp(chunks: list[dict]) -> tuple[LabValue | None, LabValue | None]:
    """
    Extract systolic and diastolic BP from chunks.
    Looks for "120/80 mmHg" combined format first, then individual labels.
    """
    bp_keywords = ["blood pressure", "systolic", "diastolic", "bp:", "mmhg"]
    matching = _filter_chunks(bp_keywords, chunks)
    if not matching:
        return None, None

    matching.sort(key=lambda c: c.get("metadata", {}).get("report_date") or "", reverse=True)

    systolic = diastolic = None

    for chunk in matching:
        text = chunk.get("content", "")
        meta = chunk.get("metadata") or {}
        fn   = meta.get("filename")
        rd   = meta.get("report_date")

        # Try combined "120/80" format first
        m = _BP_COMBINED_PATTERN.search(text)
        if m:
            try:
                sbp_val = float(m.group(1))
                dbp_val = float(m.group(2))
                if _plausible("systolic_bp", sbp_val) and _plausible("diastolic_bp", dbp_val):
                    systolic = _make_bp_value("systolic_bp", "Systolic Blood Pressure",  sbp_val, fn, rd)
                    diastolic = _make_bp_value("diastolic_bp", "Diastolic Blood Pressure", dbp_val, fn, rd)
                    return systolic, diastolic
            except ValueError:
                pass

        # Fall back to individual systolic/diastolic labels
        sm = _SYSTOLIC_PATTERN.search(text)
        if sm and systolic is None:
            try:
                v = float(sm.group(1))
                if _plausible("systolic_bp", v):
                    systolic = _make_bp_value("systolic_bp", "Systolic Blood Pressure", v, fn, rd)
            except ValueError:
                pass

        dm = _DIASTOLIC_PATTERN.search(text)
        if dm and diastolic is None:
            try:
                v = float(dm.group(1))
                if _plausible("diastolic_bp", v):
                    diastolic = _make_bp_value("diastolic_bp", "Diastolic Blood Pressure", v, fn, rd)
            except ValueError:
                pass

        if systolic and diastolic:
            break

    return systolic, diastolic


def _make_bp_value(key: str, name: str, value: float, filename: str | None, rdate: str | None) -> LabValue:
    return LabValue(
        marker_key=key, marker_name=name,
        raw_value=value, raw_unit="mmHg",
        normalised_value=value, normalised_unit="mmHg",
        report_date=rdate, source_filename=filename,
    )


def _filter_chunks(keywords: list[str], chunks: list[dict]) -> list[dict]:
    """Return chunks whose content contains at least one keyword (case-insensitive)."""
    result = []
    for chunk in chunks:
        text_lower = chunk.get("content", "").lower()
        if any(kw in text_lower for kw in keywords):
            result.append(chunk)
    return result


def _normalise(
    raw_value: float,
    raw_unit: str,
    cfg: _MarkerConfig,
) -> tuple[float, str]:
    """
    Convert raw_value from raw_unit to cfg.standard_unit.
    Returns (normalised_value, standard_unit).
    """
    unit_lower = raw_unit.lower().replace(".", "").replace("/", "/")

    for unit_key, factor in cfg.conversions.items():
        # Normalise both keys to allow "mmol/l" == "mmol/L" == "mmol.l"
        norm_key = unit_key.replace(".", "").replace("/", "/")
        norm_raw = unit_lower.replace(".", "").replace("/", "/")
        if norm_raw == norm_key or norm_raw.startswith(norm_key[:5]):
            return round(raw_value * factor, 2), cfg.standard_unit

    # Either already in standard unit, or unit not detected — return as-is
    return raw_value, cfg.standard_unit


# Plausibility guards — reject regex matches that are clearly not lab values
_PLAUSIBILITY: dict[str, tuple[float, float]] = {
    "ldl":              (20,   400),
    "hdl":              (10,   150),
    "total_cholesterol":(80,   500),
    "triglycerides":    (20,   1000),
    "tsh":              (0.01, 100),
    "free_t4":          (0.1,  10),
    "free_t3":          (0.5,  20),
    "vitamin_d3":       (1,    200),
    "vitamin_b12":      (50,   3000),
    "blood_glucose":    (40,   600),
    "systolic_bp":      (70,   220),
    "diastolic_bp":     (40,   150),
}


def _plausible(key: str, value: float) -> bool:
    bounds = _PLAUSIBILITY.get(key)
    if bounds is None:
        return True
    lo, hi = bounds
    return lo <= value <= hi
