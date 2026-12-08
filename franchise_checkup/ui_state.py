"""UI-only state transitions. No Streamlit or backend dependency."""
from __future__ import annotations

import logging
from collections.abc import Callable, MutableMapping
from typing import Any

logger = logging.getLogger(__name__)
INPUT_FIELDS = ("brand", "region", "deposit", "key_money", "loan_amount", "loan_rate", "user_type")
DEFAULTS = {
    "tables": None, "load_error": None, "current_view": "explore",
    "benchmark_tables": None, "investment_view": "simulation", "simulation_errors": None,
    "selected_brand": None, "diagnosis_brand": None, "brand_diagnosis": None,
    "diagnosis_error": None, "user_input": None, "simulation_key": None,
    "simulation_result": None, "simulation_error": None, "report_key": None,
    "report_result": None, "report_status": None, "report_error": None,
}


def initialize(state: MutableMapping) -> None:
    for key, value in DEFAULTS.items():
        if key not in state:
            state[key] = value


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
        state["selected_brand"] = brand
        state["investment_view"] = "simulation"
    state["current_view"] = "diagnosis"


def make_current_report_key(brand: str, year: int, user_input: dict) -> tuple:
    """Current combination only; caller supplies validated, normalized input."""
    if any(key not in user_input for key in INPUT_FIELDS):
        raise ValueError("투자 조건 필수 키 누락")
    if user_input["brand"] != brand:
        raise ValueError("브랜드 불일치")
    return (brand, year, *(user_input[key] for key in INPUT_FIELDS[1:]))


def ensure_diagnosis(state: MutableMapping, fetch: Callable, *, retry=False) -> None:
    brand = state["selected_brand"]
    if not brand:
        return
    if state["diagnosis_brand"] == brand and not retry:
        return  # cache both success and failed attempt until explicit retry
    clear_diagnosis(state)
    state["diagnosis_brand"] = brand
    try:
        result = fetch(state["tables"], brand)
        if (not isinstance(result, dict) or result.get("brand") != brand or result.get("year") is None
                or any(not isinstance(result.get(k, []), list) for k in ("signals", "review_flags", "warnings", "freshness"))
                or any(not isinstance(item, dict) for k in ("signals", "review_flags") for item in result.get(k, []))):
            raise ValueError("진단 반환 계약 불일치")
        state["brand_diagnosis"] = result
    except Exception:
        logger.exception("Brand diagnosis failed")
        state["diagnosis_error"] = "브랜드 진단을 완료하지 못했습니다. 자료 또는 연결 상태를 확인한 뒤 다시 시도해 주세요."


def ensure_simulation(state: MutableMapping, user_input: dict, calculate: Callable, *, retry=False) -> None:
    diagnosis = state["brand_diagnosis"]
    if diagnosis is None:
        return
    key = make_current_report_key(diagnosis["brand"], diagnosis["year"], user_input)
    if state["simulation_key"] == key and not retry:
        return
    clear_simulation(state)
    state["user_input"] = dict(user_input)
    state["simulation_key"] = key
    try:
        result = calculate(diagnosis, user_input)
        if isinstance(result, dict) and result.get("ok") is False:
            state["simulation_errors"] = result.get("errors")
            state["simulation_error"] = "투자 조건 또는 계산 자료를 확인해 주세요."
            return
        required = {"scenario", "monthly_net_profit", "payback_months"}
        frame = result.get("payback_df") if isinstance(result, dict) else None
        if (not isinstance(result, dict) or result.get("brand") != diagnosis["brand"]
                or result.get("year") != diagnosis["year"] or frame is None
                or not required.issubset(getattr(frame, "columns", ()))
                or getattr(frame, "empty", True) or len(frame) != 3):
            raise ValueError("시뮬레이션 반환 계약 불일치")
        state["simulation_result"] = result
    except Exception:
        logger.exception("Investment simulation failed")
        state["simulation_error"] = "투자 회수 기간을 계산하지 못했습니다. 투자 조건과 매출 자료를 확인해 주세요."


def valid_report(report: Any) -> bool:
    if not isinstance(report, dict) or set(report) != {"summary", "review_items", "disclaimer"}:
        return False
    def nonempty(x):
        return isinstance(x, str) and bool(x.strip())
    if not nonempty(report["summary"]) or not nonempty(report["disclaimer"]):
        return False
    if not isinstance(report["review_items"], list):
        return False
    for item in report["review_items"]:
        if not isinstance(item, dict) or set(item) != {"category", "factor", "impact", "evidence", "questions"}:
            return False
        if item["category"] not in ("재무", "투자", "계약", "문서"):
            return False
        if not all(nonempty(item[k]) for k in ("factor", "impact")):
            return False
        if any(not isinstance(item[k], list) or not item[k] or not all(nonempty(v) for v in item[k]) for k in ("evidence", "questions")):
            return False
    return True


def request_report(state: MutableMapping, generate: Callable) -> None:
    """Call only from a native button event. Never call on ordinary rerun."""
    if state["brand_diagnosis"] is None or state["simulation_result"] is None:
        return
    key = state["simulation_key"]
    if state["report_key"] == key and state["report_status"] in ("success", "mock"):
        return
    clear_report(state)
    state["report_key"] = key
    try:
        envelope = generate(state["brand_diagnosis"], state["simulation_result"], state["user_input"])
        if not isinstance(envelope, dict) or envelope.get("status") not in ("success", "fallback", "mock") or not valid_report(envelope.get("report")):
            raise ValueError("보고서 반환 계약 불일치")
        state["report_result"] = envelope["report"]
        state["report_status"] = envelope["status"]
        if envelope["status"] == "fallback":
            state["report_error"] = "AI 생성에 실패하여 규칙 기반 대체 보고서를 표시합니다. 다시 시도할 수 있습니다."
    except Exception:
        logger.exception("Personalized report failed")
        state["report_status"] = "error"
        state["report_error"] = "맞춤 보고서를 가져오지 못했습니다. 계산 결과는 유지됩니다. 다시 시도해 주세요."
