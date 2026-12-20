"""UI-only state transitions. No Streamlit or backend dependency."""
from __future__ import annotations

import logging
from copy import deepcopy
from collections.abc import Callable, MutableMapping
from typing import Any

logger = logging.getLogger(__name__)
INPUT_FIELDS = ("brand", "region", "deposit", "key_money", "loan_amount", "loan_rate", "user_type")
REPORT_CACHE_VERSION = 4
REPORT_TOC_TITLE_LIMIT = 38
DEFAULTS = {
    "tables": None, "load_error": None, "current_view": "explore",
    "benchmark_tables": None, "investment_view": "simulation", "simulation_errors": None,
    "selected_brand": None, "diagnosis_brand": None, "brand_diagnosis": None,
    "simulation_brand_data": None, "simulation_prepared_brand": None, "simulation_prepare_error": None,
    "diagnosis_error": None, "user_input": None, "simulation_key": None,
    "simulation_result": None, "simulation_error": None, "report_key": None,
    "report_result": None, "report_status": None, "report_error": None,
    "report_cache": None, "diagnosis_cache": None,
}


def initialize(state: MutableMapping) -> None:
    for key, value in DEFAULTS.items():
        if key not in state:
            state[key] = value
    for key in ("report_cache", "diagnosis_cache"):
        if not isinstance(state.get(key), dict):
            state[key] = {}


def clear_report(state: MutableMapping) -> None:
    for key in ("report_key", "report_result", "report_status", "report_error"):
        state[key] = None


def clear_simulation(state: MutableMapping) -> None:
    for key in ("simulation_key", "simulation_result", "simulation_error", "simulation_errors"):
        state[key] = None
    clear_report(state)


def clear_diagnosis(state: MutableMapping) -> None:
    for key in ("diagnosis_brand", "brand_diagnosis", "diagnosis_error", "user_input"):
        state[key] = None
    clear_simulation(state)


def select_brand(state: MutableMapping, brand: str) -> None:
    if state["selected_brand"] != brand:
        clear_diagnosis(state)
        for key in ("simulation_brand_data", "simulation_prepared_brand", "simulation_prepare_error"):
            state[key] = None
        state["selected_brand"] = brand
        state["investment_view"] = "simulation"
    state["current_view"] = "diagnosis"


def make_current_report_key(brand: str, year: int, user_input: dict) -> tuple:
    """Current combination only; native widgets supply typed input; backend validates values."""
    if any(key not in user_input for key in INPUT_FIELDS):
        raise ValueError("투자 조건 필수 키 누락")
    if user_input["brand"] != brand:
        raise ValueError("브랜드 불일치")
    return (brand, year, *(user_input[key] for key in INPUT_FIELDS[1:]))


def _valid_diagnosis(result: Any, brand: str) -> bool:
    return (
        isinstance(result, dict) and result.get("brand") == brand
        and result.get("year") is not None
        and all(isinstance(result.get(k, []), list) for k in ("signals", "review_flags", "warnings", "freshness"))
        and all(isinstance(item, dict) for k in ("signals", "review_flags") for item in result.get(k, []))
    )


def diagnosis_needs_retry(diagnosis: dict) -> bool:
    """Distinguish failed extraction from missing source or an empty result."""
    return any(
        flag.get("kind") == "document_notice"
        and flag.get("status") not in {"missing", "empty", "no_items", "ok"}
        for flag in diagnosis.get("review_flags", [])
    )


def invalidate_diagnosis(state: MutableMapping) -> None:
    """Discard only the selected brand's diagnosis and dependent reports."""
    brand = state["selected_brand"]
    state["diagnosis_cache"].pop(brand, None)
    reports = state["report_cache"]
    for key in list(reports):
        if isinstance(key, tuple) and len(key) == 2 and isinstance(key[1], tuple) and key[1] and key[1][0] == brand:
            del reports[key]
    clear_diagnosis(state)


def restore_cached_diagnosis(state: MutableMapping) -> bool:
    brand = state["selected_brand"]
    if not brand:
        return False
    cached = state["diagnosis_cache"].get(brand)
    if not _valid_diagnosis(cached, brand):
        return False
    clear_diagnosis(state)
    state["diagnosis_brand"] = brand
    state["brand_diagnosis"] = deepcopy(cached)
    return True


def ensure_diagnosis(state: MutableMapping, fetch: Callable, *, retry=False) -> None:
    brand = state["selected_brand"]
    if not brand:
        return
    if state["diagnosis_brand"] == brand and not retry:
        return  # Do not repeat a failed attempt on ordinary reruns.
    if not retry and restore_cached_diagnosis(state):
        return
    invalidate_diagnosis(state)
    state["diagnosis_brand"] = brand
    try:
        result = fetch(state["tables"], brand)
        if not _valid_diagnosis(result, brand):
            raise ValueError("진단 반환 계약 불일치")
        state["diagnosis_cache"][brand] = deepcopy(result)
        state["brand_diagnosis"] = result
    except Exception:
        logger.exception("Brand diagnosis failed")
        state["diagnosis_error"] = "브랜드 진단을 완료하지 못했습니다. 자료 또는 연결 상태를 확인한 뒤 다시 시도해 주세요."


def ensure_simulation_data(state: MutableMapping, prepare: Callable, *, retry=False) -> None:
    brand = state["selected_brand"]
    if not brand or (state["simulation_prepared_brand"] == brand and not retry):
        return
    clear_simulation(state)
    state["simulation_prepared_brand"] = brand
    state["simulation_brand_data"] = None
    state["simulation_prepare_error"] = None
    try:
        result = prepare(state["tables"], brand)
        if not isinstance(result, dict) or result.get("brand") != brand or result.get("year") is None or not {"disc_row", "region_rows"}.issubset(result):
            raise ValueError("시뮬레이션 자료 계약 불일치")
        state["simulation_brand_data"] = result
    except Exception as error:
        logger.exception("Simulation data preparation failed")
        # Whitelist only known, user-facing PipelineError messages. Never expose
        # arbitrary exception strings, paths or underlying SDK failures.
        known_messages = {
            "브랜드를 선택해 주세요.",
            "선택한 브랜드의 본사 재무 또는 정보공개서 자료가 없습니다.",
            "본사 재무와 정보공개서에서 일치하는 기준연도를 찾지 못했습니다.",
            "기준연도 정보공개서 자료가 불완전해 투자 시뮬레이션을 진행하지 못했습니다.",
        }
        state["simulation_prepare_error"] = (str(error) if str(error) in known_messages else
            "선택한 브랜드의 공통 기준연도 또는 투자 자료를 확인할 수 없습니다.") + " 자료가 부족해 계산할 수 없어요."


def ensure_simulation(state: MutableMapping, user_input: dict, calculate: Callable, *, retry=False) -> None:
    brand_data = state["simulation_brand_data"]
    if brand_data is None:
        clear_simulation(state)
        return
    diagnosis = state["brand_diagnosis"]
    if diagnosis is not None and diagnosis["year"] != brand_data["year"]:
        clear_simulation(state)
        state["simulation_error"] = "브랜드 진단과 투자 계산의 기준연도가 달라 계산을 중단했습니다."
        return
    key = make_current_report_key(brand_data["brand"], brand_data["year"], user_input)
    if state["simulation_key"] == key and not retry:
        return
    clear_simulation(state)
    state["user_input"] = dict(user_input)
    state["simulation_key"] = key
    try:
        result = calculate(brand_data, user_input)
        if isinstance(result, dict) and result.get("ok") is False:
            state["simulation_errors"] = result.get("errors")
            state["simulation_error"] = "투자 조건 또는 계산 자료를 확인해 주세요."
            return
        required = {"scenario", "monthly_net_profit", "payback_months", "status"}
        frame = result.get("payback_df") if isinstance(result, dict) else None
        if (not isinstance(result, dict) or result.get("ok") is not True
                or result.get("brand") != brand_data["brand"] or result.get("year") != brand_data["year"]
                or frame is None or not required.issubset(getattr(frame, "columns", ()))
                or len(frame) != 3 or set(frame["scenario"]) != {"보수", "평균", "낙관"}
                or not set(frame["status"]).issubset({"recoverable", "long_term", "unrecoverable"})):
            raise ValueError("시뮬레이션 반환 계약 불일치")
        state["simulation_result"] = result
    except Exception:
        logger.exception("Investment simulation failed")
        state["simulation_error"] = "투자 회수 기간을 계산하지 못했습니다. 투자 조건과 매출 자료를 확인해 주세요."


def valid_report(report: Any) -> bool:
    """Accept the documented V17 schema or the current report branch schema.

    The two forms are validated separately, not by accepting arbitrary mixed
    field types. The raw report is retained until the team settles the schema.
    """
    if not isinstance(report, dict) or set(report) != {"summary", "review_items", "disclaimer"}:
        return False

    def nonempty(value):
        return isinstance(value, str) and bool(value.strip())

    def text_list(value, *, allow_empty=False):
        return (isinstance(value, list) and (allow_empty or bool(value))
                and all(nonempty(item) for item in value))

    summary = report["summary"]
    structured = isinstance(summary, dict)
    if structured:
        if (set(summary) != {"headline", "common_risks"}
                or not nonempty(summary["headline"])
                or not text_list(summary["common_risks"], allow_empty=True)):
            return False
    else:
        if not nonempty(summary):
            return False
    
    categories = ("재무", "투자", "계약", "문서")
    if not nonempty(report["disclaimer"]) or not isinstance(report["review_items"], list):
        return False
    for item in report["review_items"]:
        if not isinstance(item, dict) or set(item) != {"category", "factor", "impact", "evidence", "questions"}:
            return False
        if item["category"] not in categories or not all(nonempty(item[k]) for k in ("factor", "impact")):
            return False
        evidence_ok = nonempty(item["evidence"]) if structured else text_list(item["evidence"])
        if not evidence_ok or not text_list(item["questions"]):
            return False
    return True


def report_summary_parts(report: dict) -> tuple[str, list[str]]:
    """Read both validated report shapes without altering their meaning."""
    summary = report["summary"]
    if isinstance(summary, dict):
        return summary["headline"], summary["common_risks"]
    return summary, []


def report_evidence_lines(item: dict) -> list[str]:
    evidence = item["evidence"]
    return [evidence] if isinstance(evidence, str) else evidence


def report_toc_title(factor: str, limit: int = REPORT_TOC_TITLE_LIMIT) -> str:
    """본문 소제목은 보존하고 목차에 표시할 때만 짧게 줄인다."""
    title = " ".join(str(factor).split())
    if len(title) <= limit:
        return title
    prefix = title[:limit].rstrip()
    if " " in prefix:
        candidate = prefix.rsplit(" ", 1)[0].rstrip(" ,·:-")
        if len(candidate) >= limit // 2:
            prefix = candidate
    return prefix.rstrip(" ,·:-") + "…"


def request_report(state: MutableMapping, generate: Callable) -> None:
    """Call only from a native button event. Never call on ordinary rerun."""
    if state["brand_diagnosis"] is None or state["simulation_result"] is None:
        return
    key = state["simulation_key"]
    if state["report_key"] == key and state["report_status"] in ("success", "mock"):
        return
    clear_report(state)
    state["report_key"] = key
    cache = state.setdefault("report_cache", {})
    cache_key = (REPORT_CACHE_VERSION, key)
    cached = cache.get(cache_key)
    if (isinstance(cached, dict)
            and cached.get("status") in ("success", "mock")
            and valid_report(cached.get("report"))):
        state["report_result"] = deepcopy(cached["report"])
        state["report_status"] = cached["status"]
        return
    try:
        envelope = generate(state["brand_diagnosis"], state["simulation_result"], state["user_input"])
        if not isinstance(envelope, dict) or envelope.get("status") not in ("success", "fallback", "mock") or not valid_report(envelope.get("report")):
            raise ValueError("보고서 반환 계약 불일치")
        state["report_result"] = envelope["report"]
        state["report_status"] = envelope["status"]
        if envelope["status"] in ("success", "mock"):
            cache[cache_key] = deepcopy(envelope)
        if envelope["status"] == "fallback":
            state["report_error"] = "AI 생성에 실패하여 규칙 기반 대체 보고서를 표시합니다. 다시 시도할 수 있습니다."
    except Exception:
        logger.exception("Personalized report failed")
        state["report_status"] = "error"
        state["report_error"] = "맞춤 보고서를 가져오지 못했습니다. 계산 결과는 유지됩니다. 다시 시도해 주세요."
