from __future__ import annotations

import argparse
import logging
import math
from collections.abc import Callable
from pathlib import Path
import re
from typing import Any

import pandas as pd
from franchise_checkup.audit_table import AUDIT_CONTEXT_FIELDS, amount_display
from franchise_checkup.document_guidance import transaction_guidance, grounded_clause_questions
from franchise_checkup.data_loader import (
    CSV_NAMES,
    REQUIRED_COLUMNS,
    DataLoadError,
    UnsupportedBrandError,
    get_brand_benchmark,
    load_reference_tables,
    load_csv_table,
    select_avg_sales,
    supported_brands,
)
from franchise_checkup.llm_tasks import write_report
from llm_client import llm_call

logger = logging.getLogger(__name__)

try:
    from franchise_checkup.llm_tasks import (
        extract_related_party_deals,
        extract_unfavorable_clauses,
    )
    _LLM_EXTRACT_IMPORT_ERROR: ImportError | None = None
except ImportError as error:
    extract_related_party_deals = None
    extract_unfavorable_clauses = None
    _LLM_EXTRACT_IMPORT_ERROR = error

try:
    from franchise_checkup.signals import (
        calc_financial_ratios,
        calc_termination_rate,
        judge_review_priority,
        judge_risk_signals,
        cross_check_documents,
    )
    from franchise_checkup.payback import (
        calc_monthly_interest,
        calc_total_investment,
        simulate_payback,
    )
    _ANALYSIS_IMPORT_ERROR: ImportError | None = None
except ImportError as error:
    # Some working branches do not yet contain these modules. Keep the app
    # importable so it can show a useful message instead of crashing at import.
    simulate_payback = None
    calc_total_investment = None
    calc_monthly_interest = None
    calc_financial_ratios = None
    calc_termination_rate = None
    judge_review_priority = None
    judge_risk_signals = None
    cross_check_documents = None
    _ANALYSIS_IMPORT_ERROR = error


PROJECT_ROOT = Path(__file__).resolve().parents[1]

# V1 판정값은 signals.py 담당자가 새 검토 필요도 규칙으로 교체하기 전까지
# 기존 동작을 유지한다. 한국은행 기준자료는 별도 ``benchmark``로 전달한다.
RISK_THRESHOLDS = {
    "debt_warn": 200,
    "debt_danger": 400,
    "term_warn": 10,
    "term_danger": 20,
}
PAYBACK_SCENARIOS = {
    "보수": {"sales_factor": 0.8, "margin": 0.05},
    "평균": {"sales_factor": 1.0, "margin": 0.10},
    "낙관": {"sales_factor": 1.2, "margin": 0.15},
}

USER_INPUT_KEYS = (
    "brand", "region", "deposit", "key_money", "loan_amount", "loan_rate", "user_type",
)


class PipelineError(Exception):
    """분석을 계속할 수 없을 때 발생한다 (자료 누락, 공통 기준연도 없음 등).

    Attributes:
        warnings: 오류가 나기 전까지 모인 자료 경고 목록.
    """

    def __init__(self, message: str, warnings: list[str] | None = None) -> None:
        super().__init__(message)
        self.warnings: list[str] = list(warnings or [])


def _find_csv(root: Path, name: str) -> Path:
    candidates = (
        root / "data" / name,
        root / "franchise_checkup" / "data" / name,
        root / name,
        root / "franchise_checkup" / name,
    )
    matches = list(dict.fromkeys(path.resolve() for path in candidates if path.is_file()))
    if not matches:
        raise FileNotFoundError(f"프로젝트의 표준 데이터 위치에서 {name} 파일을 찾을 수 없습니다.")
    if len(matches) > 1:
        raise ValueError(f"{name} 파일이 여러 허용 위치에 있습니다. 하나만 남겨 주세요: {matches}")
    return matches[0]


def load_tables(root: str) -> dict[str, pd.DataFrame]:
    """필수 CSV 5종을 읽어 파일명 → DataFrame dict로 반환한다.

    Args:
        root: 프로젝트 루트 경로.

    Returns:
        {"hq_financials.csv": DataFrame, ...} (REQUIRED_COLUMNS의 파일 전부).

    Raises:
        FileNotFoundError: 파일을 찾을 수 없음.
        ValueError: 파일이 중복되거나 형식·컬럼이 올바르지 않음.
    """
    project_root = Path(root).resolve()
    tables: dict[str, pd.DataFrame] = {}
    for name, columns in REQUIRED_COLUMNS.items():
        path = _find_csv(project_root, name)
        tables[name] = load_csv_table(str(path), columns)
    return tables


def _check_tables(tables: dict[str, pd.DataFrame]) -> None:
    """Fail early when a table is absent or lacks a required column."""
    for name, columns in REQUIRED_COLUMNS.items():
        table = tables.get(name) if isinstance(tables, dict) else None
        if not isinstance(table, pd.DataFrame):
            raise PipelineError(f"{name} 데이터가 없습니다.")
        missing = [column for column in columns if column not in table.columns]
        if missing:
            raise PipelineError(f"{name}에 필수 컬럼이 없습니다: {', '.join(missing)}")


def _year_value(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    text = str(value)
    match = re.fullmatch(r"\s*(\d{4})(?:\.0+)?\s*년?\s*", text)
    return int(match.group(1)) if match else None


def _latest_year(table: pd.DataFrame) -> int | None:
    years = [year for year in table["year"].map(_year_value) if year is not None]
    return max(years) if years else None


def _common_year_summary(financial: pd.DataFrame, disclosure: pd.DataFrame) -> dict[str, int | None]:
    financial_years = {year for year in financial["year"].map(_year_value) if year is not None}
    disclosure_years = {year for year in disclosure["year"].map(_year_value) if year is not None}
    common = financial_years & disclosure_years
    return {
        "financial_latest": max(financial_years) if financial_years else None,
        "disclosure_latest": max(disclosure_years) if disclosure_years else None,
        "selected": max(common) if common else None,
    }


def _freshness_warnings(
    selected_year: int,
    financial_latest: int | None,
    disclosure_latest: int | None,
    audit_latest: int | None = None,
    clauses_latest: int | None = None,
) -> list[str]:
    warnings = []
    if financial_latest != selected_year:
        warnings.append(
            f"선택된 공통 기준연도는 {selected_year}년입니다. 본사 재무자료의 최신 연도는 "
            f"{financial_latest if financial_latest is not None else '확인 불가'}년이므로 일부 최신 정보가 분석에 반영되지 않았을 수 있습니다. 자료 누락 여부와 최신 공시 자료를 확인해 주세요."
        )
    if disclosure_latest != selected_year:
        warnings.append(
            f"선택된 공통 기준연도는 {selected_year}년입니다. 정보공개서의 최신 연도는 "
            f"{disclosure_latest if disclosure_latest is not None else '확인 불가'}년이므로 최신 자료 여부를 확인해 주세요."
        )
    for label, latest in (("감사보고서 주석", audit_latest), ("계약 조항", clauses_latest)):
        if latest is not None and latest != selected_year:
            warnings.append(
                f"분석 기준연도는 {selected_year}년이지만 {label}의 최신 자료는 {latest}년입니다. "
                "연도가 다른 자료는 혼합하지 않았으며, 해당 문서의 기준연도를 확인해 주세요."
            )
    return warnings


def _brand_rows(table: pd.DataFrame, brand: str) -> pd.DataFrame:
    return table.loc[table["brand"].astype(str).str.strip() == brand].copy()


def _one_row(
    table: pd.DataFrame, brand: str, year: int, label: str, warnings: list[str],
) -> dict[str, Any] | None:
    """Return the single row for brand/year, or None (reason appended to ``warnings``)."""
    rows = _brand_rows(table, brand)
    rows = rows.loc[rows["year"].map(_year_value) == year]
    if rows.empty:
        warnings.append(f"{label}: {year}년 자료가 없어 해당 분석은 확인 필요입니다.")
        return None
    if len(rows) > 1:
        warnings.append(f"{label}: {year}년 자료가 여러 행입니다. 중복 자료로 분석을 중단합니다.")
        return None
    return rows.iloc[0].to_dict()


def common_brands(
    financial: pd.DataFrame,
    disclosure: pd.DataFrame,
    allowed_brands: list[str] | None = None,
) -> list[str]:
    """두 핵심 표에 있고 내부 기준자료도 지원하는 브랜드만 반환한다."""
    financial_brands = set(financial["brand"].dropna().astype(str).str.strip())
    disclosure_brands = set(disclosure["brand"].dropna().astype(str).str.strip())
    if allowed_brands is None:
        allowed_brands = supported_brands(load_reference_tables())
    allowed = set(allowed_brands)
    return sorted(
        brand for brand in financial_brands & disclosure_brands & allowed if brand
    )


def list_regions(region_table: pd.DataFrame) -> list[str]:
    """지역별 매출 표에서 중복 없이 정렬한 지역명 목록을 반환한다."""
    return sorted({v.strip() for v in region_table["region"].dropna().astype(str) if v.strip()})


def _regional_rows(table: pd.DataFrame, brand: str, year: int) -> pd.DataFrame:
    rows = _brand_rows(table, brand)
    rows = rows.loc[rows["year"].map(_year_value) == year].copy()
    rows["region"] = rows["region"].astype("string").str.strip()
    return rows


_EXTRACTION_STATUS_MESSAGES = {
    "token_limit": "문서가 길어 자동 추출 결과를 완료하지 못했습니다. 원문을 직접 확인해 주세요.",
    "llm_error": "문서 자동 분석 연결을 완료하지 못했습니다. 원문을 직접 확인해 주세요.",
    "parse_error": "문서 자동 분석 응답을 처리하지 못했습니다. 원문을 직접 확인해 주세요.",
    "validation_error": "자동 추출 결과의 근거를 원문에서 확인하지 못했습니다. 원문을 직접 확인해 주세요.",
}

_EXTRACTION_ERROR_LABELS = {
    "invalid_fields": "필수 형식 오류",
    "missing_required_fields": "필수 정보 누락",
    "quote_not_in_source": "원문 인용 확인 실패",
    "quote_too_long": "인용 길이 제한 초과",
    "fields_not_in_quote": "인용과 추출값 불일치",
    "table_cell_mismatch": "표의 행·열과 추출값 불일치",
    "max_items_exceeded": "최대 추출 건수 초과",
    "supplemental_extraction_failed": "추가 거래 자동 분석 실패",
}


def _safe_extraction_error_summary(errors: Any) -> str:
    """개발자용 오류 객체를 사용자에게 노출하지 않고 유형별 건수만 요약한다."""
    counts: dict[str, int] = {}
    if isinstance(errors, list):
        for error in errors:
            reason = error.get("reason") if isinstance(error, dict) else None
            label = _EXTRACTION_ERROR_LABELS.get(reason, "기타 검증 오류")
            counts[label] = counts.get(label, 0) + 1
    if not counts:
        return "일부 항목의 원문 근거를 확인하지 못했습니다."
    return ", ".join(f"{label} {count}건" for label, count in counts.items())


def _document_notice(issue, evidence, source, status, **details):
    return {
        "kind": "document_notice", "issue": issue, "evidence": evidence,
        "source": source, "status": status, **details,
    }


def _audit_review_flags(
    note_text: Any,
    disc_row: dict[str, Any],
    extractor,
    cross_checker,
    call_llm,
) -> list[dict[str, Any]]:
    flags: list[dict[str, Any]] = []
    result = extractor(note_text if isinstance(note_text, str) else "", call_llm)
    status = result.get("status")
    deals = result.get("items", [])
    if status in {"ok", "partial_error"}:
        if status == "ok" and not deals:
            flags.append(_document_notice("특수관계자 거래 추출 결과 없음", "자동 추출 결과에 포함된 거래가 없습니다. 실제 거래가 없다는 뜻은 아닙니다.", "audit", "no_items"))
        for deal in deals:
            flags.append({
                "kind": "related_party_transaction",
                "source": "audit",
                "related_party": deal.get("related_party", ""),
                "relationship": deal.get("relationship", ""),
                "transaction_type": deal.get("transaction_type", ""),
                "amount": deal.get("amount", ""),
                "quote": deal.get("quote", ""),
                **{field: deal[field] for field in AUDIT_CONTEXT_FIELDS if field in deal},
                **transaction_guidance(deal),
                "issue": f"특수관계자 거래 확인: {deal.get('related_party', '거래처 미상')}",
                "evidence": f"{deal.get('relationship', '')} · {deal.get('transaction_type', '')} · {amount_display(deal)}; 원문: {deal.get('quote', '')}",
            })
        if status == "partial_error":
            errors = result.get("errors", [])
            flags.append({
                "kind": "document_notice", "source": "audit", "status": "partial_error",
                "accepted_count": len(deals), "rejected_count": len(errors),
                "issue": "특수관계자 거래 추출 부분 실패 — 일부 결과만 확인됨",
                "evidence": (
                    f"정상 추출 {len(deals)}건, 확인하지 못한 항목 {len(errors)}건. "
                    f"{_safe_extraction_error_summary(errors)} 전체 원문 검토가 완료된 것으로 볼 수 없습니다."
                ),
            })
        if status == "ok" or deals:
            cross_disc_row = dict(disc_row)
            for field in ("related_party", "relationship", "transaction_type", "amount"):
                value = cross_disc_row.get(field)
                cross_disc_row[field] = "" if value is None or pd.isna(value) else str(value)
            try:
                flags.extend(cross_checker(deals, cross_disc_row))
            except Exception as error:
                logger.exception("Document cross-check failed")
                flags.append(_document_notice("문서 교차 점검 실패", "관련 자료를 확인해 주세요.", "comparison", "error"))
    elif status == "empty":
        flags.append(_document_notice("감사보고서 주석 원문 없음", "특수관계자 거래 추출을 수행하지 않았습니다.", "audit", "empty"))
    else:
        evidence = _EXTRACTION_STATUS_MESSAGES.get(
            status, "문서 자동 분석을 완료하지 못했습니다. 원문을 직접 확인해 주세요."
        )
        errors = result.get("errors", [])
        if isinstance(errors, list) and errors:
            evidence += " " + _safe_extraction_error_summary(errors)
        flags.append(_document_notice(
            "특수관계자 거래 자동 분석 확인 필요", evidence, "audit", status or "error",
        ))
    return flags


def _clause_review_flags(clause_text: Any, extractor, call_llm) -> list[dict[str, Any]]:
    text = clause_text if isinstance(clause_text, str) else ""
    result = extractor(text, call_llm)
    status = result.get("status")
    flags: list[dict[str, Any]] = []
    if status == "ok":
        items = result.get("items", [])
        if not items and not result.get("dropped", 0):
            flags.append(_document_notice("불리한 조항 추출 결과 없음", "원문에서 추출된 항목이 없습니다. 문서 전체가 안전하다는 뜻은 아닙니다.", "clause", "no_items"))
        for item in items:
            flags.append({
                "kind": "contract_clause", "source": "clause",
                "clause_type": item.get("type", "기타"),
                "explanation": item.get("reason", ""),
                "issue": f"점주 확인 조항: {item.get('type', '유형 미상')} — {item.get('reason', '')}",
                "evidence": f"원문 인용: {item.get('quote', '')}",
                "quote": item.get("quote", ""),
                "questions": item.get("questions") or grounded_clause_questions(item.get("quote", "")),
            })
        if result.get("dropped", 0):
            flags.append(_document_notice("원문 근거가 확인되지 않아 제외된 추출 결과", f"정상 추출 {len(items)}건, 제외 건수: {result['dropped']}건. 전체 원문 검토가 완료된 것으로 볼 수 없습니다.", "clause", "partial_error" if items else "validation_error", accepted_count=len(items), rejected_count=result["dropped"]))
    elif status == "empty":
        flags.append(_document_notice("정보공개서 계약 조항 원문 없음", "불리한 조항 추출을 수행하지 않았습니다.", "clause", "empty"))
    else:
        flags.append(_document_notice(
            "불리한 계약 조항 자동 분석 확인 필요",
            _EXTRACTION_STATUS_MESSAGES.get(
                status, "문서 자동 분석을 완료하지 못했습니다. 원문을 직접 확인해 주세요."
            ), "clause", status or "error",
        ))
    return flags


def _safe_audit_review_flags(note_text, disc_row, extractor, cross_checker, call_llm):
    try:
        return _audit_review_flags(note_text, disc_row, extractor, cross_checker, call_llm)
    except Exception:
        logger.exception("Related-party extraction failed")
        return [_document_notice("특수관계자 거래 추출 실패", "원문을 확인해 주세요.", "audit", "error")]


def _safe_clause_review_flags(clause_text, extractor, call_llm):
    try:
        return _clause_review_flags(clause_text, extractor, call_llm)
    except Exception:
        logger.exception("Unfavorable-clause extraction failed")
        return [_document_notice("불리한 계약 조항 추출 실패", "원문을 확인해 주세요.", "clause", "error")]


def _document_review(
    tables: dict[str, pd.DataFrame],
    brand: str,
    year: int,
    year_summary: dict[str, int | None],
    disc_row: dict[str, Any],
    warnings: list[str],
    call_llm: Callable[[str], str],
) -> tuple[list[str], list[dict[str, Any]], dict[str, Any] | None, dict[str, Any] | None]:
    """기준연도 최신성 경고와 감사 주석·계약 조항 확인 목록을 만든다."""
    freshness = _freshness_warnings(
        year,
        year_summary["financial_latest"],
        year_summary["disclosure_latest"],
        _latest_year(_brand_rows(tables["audit_notes.csv"], brand)),
        _latest_year(_brand_rows(tables["disclosure_clauses.csv"], brand)),
    )
    review_flags: list[dict[str, Any]] = [
        {"issue": "기준연도 최신성 확인", "evidence": warning}
        for warning in freshness
    ]
    audit = _one_row(tables["audit_notes.csv"], brand, year, "감사보고서 주석", warnings)
    clauses = _one_row(tables["disclosure_clauses.csv"], brand, year, "계약 조항", warnings)
    if audit is None:
        review_flags.append(_document_notice(
            "감사보고서 주석 자료 누락",
            f"{year}년 자료가 없어 특수관계자 거래 추출과 교차 확인을 수행하지 못했습니다.",
            "audit", "missing",
        ))
    else:
        review_flags.extend(_safe_audit_review_flags(
            audit.get("note_text"), disc_row, extract_related_party_deals,
            cross_check_documents, call_llm,
        ))
    if clauses is None:
        review_flags.append(_document_notice(
            "정보공개서 계약 조항 자료 누락",
            f"{year}년 자료가 없어 불리한 조항 추출을 수행하지 못했습니다.",
            "clause", "missing",
        ))
    else:
        review_flags.extend(_safe_clause_review_flags(
            clauses.get("clause_text"), extract_unfavorable_clauses, call_llm,
        ))
    return freshness, review_flags, audit, clauses


# "03 가맹점주가 확인해야 할 사항"의 확인 순서(이슈 #92).
# 1 우선 확인: 두 문서의 실제 불일치, 금전 부담·계약 유지와 직결되는 계약 조항
# 2 확인 권장: 그 밖의 계약 조항, 특수관계자 거래, 비교할 수 없는 값, 계약 종료율
# 3 참고: 기준연도·기준자료 안내, 문서 누락·자동 분석 상태 안내
REVIEW_FLAG_PRIORITY_LABELS = {1: "우선 확인", 2: "확인 권장", 3: "참고"}
_URGENT_CLAUSE_TYPES = ("위약금·손해배상", "계약 해지·갱신", "필수품목·구매 강제")
_DOCUMENT_MISMATCH_MARKERS = ("다릅니다", "일치하지 않습니다")
_REFERENCE_FLAG_MARKERS = (
    "기준연도 최신성 확인", "업종 기준자료 확인", "자료 누락", "원문 없음",
    "추출 결과 없음", "추출 실패", "추출 부분 실패", "자동 분석 확인 필요",
    "교차 점검 실패", "원문 근거가 확인되지 않아",
)


def _review_flag_priority(flag: dict[str, Any]) -> int:
    """문서 확인 항목 하나의 확인 순서(1~3)를 정한다."""
    # Prefer structured results; missing or differently scoped disclosure
    # is not evidence of a discrepancy between comparable values.
    kind = flag.get("kind")
    if kind == "contract_clause":
        return 1 if flag.get("clause_type") in _URGENT_CLAUSE_TYPES else 2
    if kind == "document_comparison":
        return 1 if flag.get("comparison_type") == "value_difference" else 2
    if kind == "document_notice":
        return 3
    if kind == "related_party_transaction":
        return 2

    # Compatibility with older unstructured results.
    issue = str(flag.get("issue") or "")
    if issue.startswith("점주 확인 조항:"):
        clause_type = issue.removeprefix("점주 확인 조항:").split("—", 1)[0].strip()
        return 1 if clause_type in _URGENT_CLAUSE_TYPES else 2
    if any(marker in issue for marker in _REFERENCE_FLAG_MARKERS):
        return 3
    if "직접 비교할 수 없습니다" in issue or "확인되지 않습니다" in issue:
        return 2
    if any(marker in issue for marker in _DOCUMENT_MISMATCH_MARKERS):
        return 1
    return 2


def _prioritize_review_flags(flags: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """확인 항목에 priority·priority_label을 붙이고 우선순위 순으로 정렬한다.

    같은 순위 안에서는 기존 순서를 유지한다(안정 정렬).
    """
    ranked = []
    for flag in flags:
        priority = _review_flag_priority(flag)
        ranked.append({
            **flag,
            "priority": priority,
            "priority_label": REVIEW_FLAG_PRIORITY_LABELS[priority],
        })
    return sorted(ranked, key=lambda flag: flag["priority"])


def _priority_benchmark(benchmark: dict[str, Any]) -> dict[str, Any] | None:
    """get_brand_benchmark 결과를 judge_review_priority 입력 형식으로 바꾼다."""
    metrics = benchmark.get("metrics") or {}
    if all(value is None for value in metrics.values()):
        return None
    sources = sorted({
        str(source.get("source_file")) for source in benchmark.get("sources", [])
        if source.get("source_file")
    })
    return {
        "industry_code": benchmark.get("industry_code"),
        "industry_name": benchmark.get("industry_name"),
        "year": benchmark.get("reference_year"),
        "source": ", ".join(sources) or None,
        "debt_ratio": metrics.get("debt_ratio"),
        "op_margin": metrics.get("operating_margin"),
    }


# judge_review_priority의 항목 이름 중 UI(app.py) 표시 이름과 다른 것.
_UI_SIGNAL_NAMES = {"자본 상태": "자본잠식"}


def _diagnosis_signals(review_priority: dict[str, Any]) -> list[dict[str, Any]]:
    """검토 필요도 항목을 UI가 읽는 signals 목록으로 바꾼다.

    항목별 업종 기준값·출처는 UI의 attach_benchmarks가 benchmark 원본에서 붙이므로
    여기서는 이름·판정·값·사유만 담는다.
    """
    return [
        {
            "item": _UI_SIGNAL_NAMES.get(item["item"], item["item"]),
            "level": item["level"],
            "value": item["value"],
            "reason": item["reason"],
        }
        for item in review_priority["items"]
    ]


def _overall_reason(review_priority: dict[str, Any]) -> str:
    """종합 검토 필요도의 근거 문장을 만든다."""
    level = review_priority["level"]
    if level is None:
        return "일부 재무 지표나 업종 기준자료가 없어 종합 검토 필요도를 판정하지 않았습니다. 자료를 확인해 주세요."
    if level == "낮음":
        return "부채비율·영업이익률이 업종 종합값 기준을 충족하고 자본잠식이 없습니다."
    return " ".join(item["reason"] for item in review_priority["items"] if item["level"] == level)


def run_brand_diagnosis(
    tables: dict[str, pd.DataFrame],
    reference_tables: dict[str, pd.DataFrame] | None,
    brand: str,
    call_llm: Callable[[str], str] | None = None,
) -> dict[str, Any]:
    """개인 투자 조건 없이 브랜드 공통 진단만 실행한다.

    투자 조건이 바뀌어도 다시 실행할 필요가 없도록 사용자 입력을 받지 않는다.
    기준연도는 run_checkup·prepare_simulation_data와 같은 _common_year_summary로 고른다.

    Args:
        tables: 정제 데이터 5종.
        reference_tables: 브랜드 업종 매핑과 한국은행 기준자료.
            None이면 load_reference_tables()로 저장소 기준자료를 불러온다.
        brand: 지원 브랜드명.
        call_llm: 문서 분석에 쓸 LLM 함수. None이면 llm_client.llm_call.

    Returns:
        brand, year, year_summary, fin_row, disc_row, ratios, review_priority,
        termination_rate, overall_level, overall_reason, signals, benchmark,
        freshness, review_flags, audit_text, clause_text, warnings 키를 가진 dict.
        review_priority는 judge_review_priority의 반환값이다.
        overall_level·overall_reason·signals는 UI 표시용으로 같은 판정을 옮긴 것이며,
        판정 불가면 overall_level은 "자료 확인 필요"다. benchmark는
        get_brand_benchmark 반환값 원본이다. review_flags의 각 항목에는
        priority(1~3)·priority_label(우선 확인·확인 권장·참고)이 붙고 그 순서로 정렬된다.

    Raises:
        PipelineError: 지원 대상 외 브랜드, 분석 모듈 import 실패,
            데이터 표·필수 컬럼·기준자료 누락, 브랜드 자료 없음,
            공통 기준연도 없음, 기준연도 행 누락·중복.
    """
    call_llm = call_llm or llm_call
    warnings: list[str] = []

    if _ANALYSIS_IMPORT_ERROR is not None:
        raise PipelineError(
            "분석 모듈을 불러오지 못했습니다. 누락된 모듈 또는 의존성을 확인해 주세요: "
            f"{_ANALYSIS_IMPORT_ERROR}"
        )
    if not isinstance(brand, str) or not brand.strip():
        raise PipelineError("브랜드를 선택해 주세요.")
    brand = brand.strip()
    _check_tables(tables)
    try:
        references = reference_tables if reference_tables is not None else load_reference_tables()
        if brand not in supported_brands(references):
            raise PipelineError(f"{brand}은(는) 현재 서비스 지원 대상 브랜드가 아닙니다.")
    except DataLoadError as error:
        raise PipelineError(f"업종 기준자료를 불러오지 못했습니다: {error}") from error

    financial = _brand_rows(tables["hq_financials.csv"], brand)
    disclosure = _brand_rows(tables["franchise_disclosure.csv"], brand)
    if financial.empty or disclosure.empty:
        raise PipelineError("선택한 브랜드의 본사 재무 또는 정보공개서 자료가 없습니다.")

    year_summary = _common_year_summary(financial, disclosure)
    year = year_summary["selected"]
    if year is None:
        raise PipelineError("본사 재무와 정보공개서에서 일치하는 기준연도를 찾지 못했습니다.")

    try:
        benchmark = get_brand_benchmark(brand, year, references)
    except UnsupportedBrandError as error:
        raise PipelineError(str(error)) from error
    except (DataLoadError, ValueError) as error:
        raise PipelineError(f"업종 기준자료를 연결하지 못했습니다: {error}") from error

    fin_row = _one_row(tables["hq_financials.csv"], brand, year, "본사 재무", warnings)
    disc_row = _one_row(tables["franchise_disclosure.csv"], brand, year, "정보공개서", warnings)
    if fin_row is None or disc_row is None:
        raise PipelineError("기준연도 자료가 불완전해 분석을 진행하지 못했습니다.", warnings)

    ratios = calc_financial_ratios(fin_row)
    review_priority = judge_review_priority(ratios, _priority_benchmark(benchmark))
    termination_rate = calc_termination_rate(disc_row)
    warnings.extend(benchmark["warnings"])

    freshness, review_flags, audit, clauses = _document_review(
        tables, brand, year, year_summary, disc_row, warnings, call_llm,
    )
    # 계약 종료율은 종합 검토 필요도에 넣지 않고 사실값과 계약 확인 항목으로만 보여준다.
    review_flags[0:0] = [
        {
            "issue": "계약 종료율 확인",
            "evidence": (
                f"{year}년 계약 해지·종료 비율은 {termination_rate:.2f}%입니다. "
                "공인 비교 기준이 없어 검토 필요도에는 반영하지 않았습니다. 해지·종료 사유를 확인해 주세요."
                if termination_rate is not None
                else f"{year}년 계약 종료율을 계산할 자료가 없습니다. 정보공개서의 가맹점 변동 현황을 확인해 주세요."
            ),
        },
        *(
            {"issue": "업종 기준자료 확인", "evidence": warning}
            for warning in benchmark["warnings"]
        ),
    ]
    review_flags = _prioritize_review_flags(review_flags)

    return {
        "brand": brand, "year": year, "year_summary": year_summary,
        "fin_row": fin_row, "disc_row": disc_row, "ratios": ratios,
        "review_priority": review_priority, "termination_rate": termination_rate,
        # UI(app.py) 표시용 키. 판정 내용은 review_priority와 같다.
        "overall_level": review_priority["level"] or "자료 확인 필요",
        "overall_reason": _overall_reason(review_priority),
        "signals": _diagnosis_signals(review_priority),
        "benchmark": benchmark, "freshness": freshness, "review_flags": review_flags,
        "audit_text": audit.get("note_text") if audit is not None else None,
        "clause_text": clauses.get("clause_text") if clauses is not None else None,
        "warnings": warnings,
    }


def run_checkup(
    user_input: dict[str, Any],
    tables: dict[str, pd.DataFrame],
    call_llm: Callable[[str], str] | None = None,
    reference_tables: dict[str, pd.DataFrame] | None = None,
    *,
    include_report: bool = True,
    include_simulation: bool = True,
) -> dict[str, Any]:
    """재무·계약 분석부터 보고서 작성까지 전체 워크플로우를 실행한다.

    Args:
        user_input: validate_user_input을 통과한 사용자 입력.
        tables: load_tables의 반환값.
        call_llm: 프롬프트(str)를 받아 JSON 문자열을 반환하는 함수.
            None이면 llm_client.llm_call을 사용한다.
        reference_tables: 브랜드 업종 매핑과 한국은행 기준자료. None이면
            저장소의 data 디렉터리에서 내부 기준자료를 불러온다.
        include_report: 기존 종합 보고서 생성 여부. 앱의 맞춤 보고서는 버튼으로 생성한다.
        include_simulation: 기존 종합 흐름에서 회수 기간을 계산할지 여부.

    Returns:
        화면이 필요로 하는 모든 결과를 담은 dict. 키는 user_input, year,
        year_summary, fin_row, disc_row, ratios, termination_rate, signals,
        benchmark, freshness, review_flags, audit_text, clause_text,
        avg_sales_info,
        payback_df, report, warnings (자세한 구조는 docs/schema.md).
        회수 기간 계산이나 보고서 작성이 실패하면 payback_df, report는 None이고
        나머지 결과는 그대로 반환한다.

    Raises:
        PipelineError: 분석 모듈 import 실패, 입력·필수 컬럼 누락,
            브랜드 자료 없음, 공통 기준연도 없음, 기준연도 행 누락·중복.
    """
    call_llm = call_llm or llm_call
    warnings: list[str] = []

    if _ANALYSIS_IMPORT_ERROR is not None:
        raise PipelineError(
            "분석 모듈을 불러오지 못했습니다. 누락된 모듈 또는 의존성을 확인해 주세요: "
            f"{_ANALYSIS_IMPORT_ERROR}"
        )
    if not isinstance(user_input, dict):
        raise PipelineError("입력값이 올바르지 않습니다.")
    missing_keys = [key for key in USER_INPUT_KEYS if key not in user_input]
    if missing_keys:
        raise PipelineError(f"입력값이 누락되었습니다: {', '.join(missing_keys)}")
    _check_tables(tables)

    brand = user_input["brand"]
    financial = _brand_rows(tables["hq_financials.csv"], brand)
    disclosure = _brand_rows(tables["franchise_disclosure.csv"], brand)
    if financial.empty or disclosure.empty:
        raise PipelineError("선택한 브랜드의 본사 재무 또는 정보공개서 자료가 없습니다.")

    year_summary = _common_year_summary(financial, disclosure)
    year = year_summary["selected"]
    if year is None:
        raise PipelineError("본사 재무와 정보공개서에서 일치하는 기준연도를 찾지 못했습니다.")

    try:
        references = reference_tables or load_reference_tables()
        benchmark = get_brand_benchmark(brand, year, references)
    except UnsupportedBrandError as error:
        raise PipelineError(str(error)) from error
    except (DataLoadError, ValueError) as error:
        raise PipelineError(f"업종 기준자료를 연결하지 못했습니다: {error}") from error

    fin_row = _one_row(tables["hq_financials.csv"], brand, year, "본사 재무", warnings)
    disc_row = _one_row(tables["franchise_disclosure.csv"], brand, year, "정보공개서", warnings)
    if fin_row is None or disc_row is None:
        raise PipelineError("기준연도 자료가 불완전해 분석을 진행하지 못했습니다.", warnings)

    ratios = calc_financial_ratios(fin_row)
    termination_rate = calc_termination_rate(disc_row)
    signals = judge_risk_signals(ratios, termination_rate, RISK_THRESHOLDS)
    warnings.extend(benchmark["warnings"])

    freshness = _freshness_warnings(
        year,
        year_summary["financial_latest"],
        year_summary["disclosure_latest"],
        _latest_year(_brand_rows(tables["audit_notes.csv"], brand)),
        _latest_year(_brand_rows(tables["disclosure_clauses.csv"], brand)),
    )

    review_flags: list[dict[str, Any]] = [
        {"issue": "기준연도 최신성 확인", "evidence": warning}
        for warning in freshness
    ]
    review_flags.extend(
        {"issue": "업종 기준자료 확인", "evidence": warning}
        for warning in benchmark["warnings"]
    )
    audit = _one_row(tables["audit_notes.csv"], brand, year, "감사보고서 주석", warnings)
    clauses = _one_row(tables["disclosure_clauses.csv"], brand, year, "계약 조항", warnings)
    if audit is None:
        review_flags.append(_document_notice(
            "감사보고서 주석 자료 누락",
            f"{year}년 자료가 없어 특수관계자 거래 추출과 교차 확인을 수행하지 못했습니다.",
            "audit", "missing",
        ))
    else:
        review_flags.extend(_safe_audit_review_flags(
            audit.get("note_text"), disc_row, extract_related_party_deals,
            cross_check_documents, call_llm,
        ))
    if clauses is None:
        review_flags.append(_document_notice(
            "정보공개서 계약 조항 자료 누락",
            f"{year}년 자료가 없어 불리한 조항 추출을 수행하지 못했습니다.",
            "clause", "missing",
        ))
    else:
        review_flags.extend(_safe_clause_review_flags(
            clauses.get("clause_text"), extract_unfavorable_clauses, call_llm,
        ))

    avg_sales_info: dict[str, Any] | None = None
    payback_df: pd.DataFrame | None = None
    if include_simulation:
        try:
            region_rows = _regional_rows(tables["region_sales.csv"], brand, year)
            avg_sales_info = select_avg_sales(
                disc_row, region_rows, user_input["region"].strip()
            )
            payback_input = {
                key: user_input[key]
                for key in ("deposit", "key_money", "loan_amount", "loan_rate")
            }
            payback_disc = {
                **disc_row,
                "avg_annual_sales": avg_sales_info["value"],
            }
            payback_df = simulate_payback(
                payback_disc, payback_input, PAYBACK_SCENARIOS
            )
        except Exception:
            logger.exception("Payback calculation failed")
            review_flags.append({
                "issue": "투자 회수 기간 계산 확인 필요",
                "evidence": "입력값과 기준연도 매출 자료를 확인해 주세요.",
            })

    report = None
    if include_report:
        try:
            report = write_report(signals, payback_df, review_flags, user_input["user_type"], call_llm)
        except Exception:
            logger.exception("Report generation failed")
    return {
        "user_input": dict(user_input), "year": year, "year_summary": year_summary,
        "fin_row": fin_row, "disc_row": disc_row, "ratios": ratios,
        "termination_rate": termination_rate, "signals": signals,
        "benchmark": benchmark,
        "freshness": freshness, "review_flags": review_flags,
        "audit_text": audit.get("note_text") if audit is not None else None,
        "clause_text": clauses.get("clause_text") if clauses is not None else None,
        "avg_sales_info": avg_sales_info, "payback_df": payback_df, "report": report,
        "warnings": warnings,
    }


# --- 투자 시뮬레이션 독립 실행 (15주차 Must 2) ---------------------------------

SIMULATION_INPUT_LABELS = {
    "deposit": "임차 보증금",
    "key_money": "영업 권리금",
    "loan_amount": "창업 대출금",
    "loan_rate": "대출 금리",
}
_BRAND_DATA_KEYS = ("year", "disc_row", "region_rows")


def _finite_number(value: Any) -> float | None:
    """bool이 아닌 유한한 숫자면 float로, 그 외(None·NaN·무한대·문자 등)는 None."""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _simulation_error(source: str, field: str, message: str) -> dict[str, str]:
    return {"source": source, "field": field, "message": message}


def _payback_status(payback_months: float, uncertain: bool) -> str:
    """회수 기간을 회수 가능·장기 회수·회수 불가 코드로 바꾼다.

    60개월 경계는 simulate_payback이 반올림 전 값으로 계산한 uncertain을 따른다.
    반올림된 payback_months로 다시 비교하면 60.04개월이 60.0으로 보여
    uncertain과 status가 어긋날 수 있기 때문이다.
    """
    if math.isnan(payback_months):
        return "unrecoverable"
    if uncertain:
        return "long_term"
    return "recoverable"


def prepare_simulation_data(
    tables: dict[str, pd.DataFrame],
    brand: str,
) -> dict[str, Any]:
    """투자 시뮬레이션에 필요한 브랜드 자료를 꺼낸다.

    run_checkup()과 같은 기준연도 로직(_common_year_summary)을 사용하므로
    브랜드 진단과 시뮬레이션이 같은 연도 자료를 쓴다. LLM은 호출하지 않는다.

    Args:
        tables: load_tables 또는 load_tables_from_uploads의 반환값.
        brand: 선택한 브랜드명.

    Returns:
        brand(공백 제거), year, disc_row(기준연도 정보공개서 1행),
        region_rows(해당 브랜드·연도의 지역 매출 행), warnings를 담은 dict.

    Raises:
        PipelineError: 테이블·필수 컬럼 누락, 브랜드명 오류, 브랜드 자료 없음,
            공통 기준연도 없음, 기준연도 정보공개서 행 누락·중복.
    """
    _check_tables(tables)
    if not isinstance(brand, str) or not brand.strip():
        raise PipelineError("브랜드를 선택해 주세요.")
    brand = brand.strip()

    financial = _brand_rows(tables["hq_financials.csv"], brand)
    disclosure = _brand_rows(tables["franchise_disclosure.csv"], brand)
    if financial.empty or disclosure.empty:
        raise PipelineError("선택한 브랜드의 본사 재무 또는 정보공개서 자료가 없습니다.")

    year = _common_year_summary(financial, disclosure)["selected"]
    if year is None:
        raise PipelineError("본사 재무와 정보공개서에서 일치하는 기준연도를 찾지 못했습니다.")

    warnings: list[str] = []
    disc_row = _one_row(tables["franchise_disclosure.csv"], brand, year, "정보공개서", warnings)
    if disc_row is None:
        raise PipelineError(
            "기준연도 정보공개서 자료가 불완전해 투자 시뮬레이션을 진행하지 못했습니다.",
            warnings,
        )

    return {
        "brand": brand,
        "year": year,
        "disc_row": disc_row,
        "region_rows": _regional_rows(tables["region_sales.csv"], brand, year),
        "warnings": warnings,
    }


def run_investment_simulation(
    brand_data: dict[str, Any],
    user_input: dict[str, Any],
) -> dict[str, Any]:
    """투자 조건으로 보수·평균·낙관 3개 시나리오의 회수 기간을 계산한다.

    브랜드 진단과 LLM을 다시 실행하지 않으므로, 투자 조건이 바뀔 때마다
    이 함수만 다시 호출하면 된다. 입력·데이터 문제는 예외 대신 errors로 반환한다.

    Args:
        brand_data: prepare_simulation_data()의 반환값. year, disc_row,
            region_rows가 필요하다.
        user_input: region, deposit, key_money, loan_amount, loan_rate가 필요하다.
            brand, user_type은 있어도 사용하지 않는다.

    Returns:
        ok(bool), payback_df(simulate_payback의 4개 열 + status 열, 실패 시 None),
        avg_sales_info({value, basis} 또는 None), total_investment,
        monthly_interest(계산 불가 시 None), errors(list of {source, field,
        message}; source는 "input" 또는 "data")를 담은 dict.
        status는 "recoverable" | "long_term" | "unrecoverable"이다.

    Raises:
        PipelineError: 분석 모듈 import 실패.
        ValueError: brand_data·user_input이 dict가 아니거나, brand_data에
            year·disc_row·region_rows가 없거나 형식이 잘못된 경우(호출 코드 오류).
    """
    if _ANALYSIS_IMPORT_ERROR is not None:
        raise PipelineError(
            "분석 모듈을 불러오지 못했습니다. 누락된 모듈 또는 의존성을 확인해 주세요: "
            f"{_ANALYSIS_IMPORT_ERROR}"
        )
    if not isinstance(brand_data, dict):
        raise ValueError("brand_data는 dict여야 합니다.")
    missing = [key for key in _BRAND_DATA_KEYS if key not in brand_data]
    if missing:
        raise ValueError(f"brand_data에 필요한 키가 없습니다: {', '.join(missing)}")
    disc_row = brand_data["disc_row"]
    region_rows = brand_data["region_rows"]
    if not isinstance(disc_row, dict) or not isinstance(region_rows, pd.DataFrame):
        raise ValueError("brand_data의 disc_row는 dict, region_rows는 DataFrame이어야 합니다.")
    if not isinstance(user_input, dict):
        raise ValueError("user_input은 dict여야 합니다.")

    errors: list[dict[str, str]] = []

    # 1) 사용자 입력: 첫 오류에서 멈추지 않고 필드별로 모두 모은다.
    region = user_input.get("region")
    region = region.strip() if isinstance(region, str) else ""
    if not region:
        errors.append(_simulation_error("input", "region", "창업 예정 지역을 선택해 주세요."))

    values: dict[str, float] = {}
    for field, label in SIMULATION_INPUT_LABELS.items():
        raw = user_input.get(field)
        number = _finite_number(raw)
        if raw is None:
            message = f"{label} 값을 입력해 주세요."
        elif number is None:
            message = f"{label} 값은 숫자로 입력해 주세요."
        elif number < 0:
            message = f"{label} 값은 0 이상이어야 합니다."
        elif field == "loan_rate" and number > 100:
            message = "대출 금리는 0% 이상 100% 이하로 입력해 주세요."
        else:
            values[field] = number
            continue
        errors.append(_simulation_error("input", field, message))

    # 2) 브랜드 자료: 결측을 0으로 바꾸지 않고 계산 불가로 알린다.
    startup_cost = _finite_number(disc_row.get("startup_cost"))
    if startup_cost is None or startup_cost < 0:
        startup_cost = None
        errors.append(_simulation_error(
            "data", "startup_cost",
            "이 브랜드는 창업비용 자료가 없거나 올바르지 않아 회수 기간을 계산할 수 없습니다.",
        ))

    avg_sales_info: dict[str, Any] | None = None
    if region:
        try:
            avg_sales_info = select_avg_sales(disc_row, region_rows, region)
        except ValueError:
            errors.append(_simulation_error(
                "data", "avg_annual_sales",
                "이 브랜드는 평균매출 자료가 없거나 올바르지 않아 회수 기간을 계산할 수 없습니다.",
            ))

    # 3) 계산 가능한 값은 오류가 있어도 채운다.
    total_investment = None
    if startup_cost is not None and "deposit" in values and "key_money" in values:
        total_investment = calc_total_investment(
            startup_cost, values["deposit"], values["key_money"]
        )
    monthly_interest = None
    if "loan_amount" in values and "loan_rate" in values:
        monthly_interest = calc_monthly_interest(values["loan_amount"], values["loan_rate"])

    result: dict[str, Any] = {
        "ok": False,
        "payback_df": None,
        "avg_sales_info": avg_sales_info,
        "total_investment": total_investment,
        "monthly_interest": monthly_interest,
        "errors": errors,
    }
    if errors:
        return result

    # 4) 시나리오 계산. 원본 disc_row는 바꾸지 않고 복사본을 넘긴다.
    payback_disc = {
        **disc_row,
        "startup_cost": startup_cost,
        "avg_annual_sales": avg_sales_info["value"],
    }
    try:
        payback_df = simulate_payback(payback_disc, values, PAYBACK_SCENARIOS)
    except ValueError:
        logger.exception("Investment simulation failed")
        errors.append(_simulation_error(
            "data", "simulation",
            "회수 기간 계산 중 자료 문제가 발견되었습니다. 입력값과 브랜드 자료를 확인해 주세요.",
        ))
        return result

    payback_df["status"] = [
        _payback_status(months, uncertain)
        for months, uncertain in zip(payback_df["payback_months"], payback_df["uncertain"])
    ]
    result["ok"] = True
    result["payback_df"] = payback_df
    return result


def main(argv: list[str] | None = None) -> int:
    """명령행에서 파이프라인을 한 번 실행하고 요약을 출력한다.

    Returns:
        성공이면 0, 실패이면 1.
    """
    parser = argparse.ArgumentParser(description="프랜차이즈 재무 건강검진 파이프라인")
    parser.add_argument("--brand", help="브랜드명 (기본: 공통 브랜드 중 첫 번째)")
    parser.add_argument("--region", help="지역명 (기본: 첫 번째 지역)")
    parser.add_argument("--deposit", type=float, default=2000)
    parser.add_argument("--key-money", type=float, default=3000)
    parser.add_argument("--loan-amount", type=float, default=5000)
    parser.add_argument("--loan-rate", type=float, default=5.2)
    parser.add_argument("--user-type", choices=("예비", "기존"), default="예비")
    args = parser.parse_args(argv)

    try:
        tables = load_tables(str(PROJECT_ROOT))
        brands = common_brands(tables["hq_financials.csv"], tables["franchise_disclosure.csv"])
        regions = list_regions(tables["region_sales.csv"])
        if not brands or not regions:
            raise PipelineError("브랜드 또는 지역 자료가 없습니다.")
        result = run_checkup({
            "brand": args.brand or brands[0],
            "region": args.region or regions[0],
            "deposit": args.deposit,
            "key_money": args.key_money,
            "loan_amount": args.loan_amount,
            "loan_rate": args.loan_rate,
            "user_type": args.user_type,
        }, tables)
    except (PipelineError, FileNotFoundError, OSError, ValueError, ImportError) as error:
        print(f"[실패] {error}")
        return 1

    print(f"브랜드: {result['user_input']['brand']} / 기준연도: {result['year']}")
    print("\n[위험 신호]")
    for item in result["signals"]:
        print(f"- {item.get('item')}: {item.get('value')} ({item.get('level')})")
    print("\n[회수 기간]")
    print(result["payback_df"] if result["payback_df"] is not None else "계산 불가")
    print(f"\n[문서 검토] 확인 필요 {len(result['review_flags'])}건")
    report = result["report"] or {}
    print("\n[리포트]", report.get("summary", "생성 실패"))
    for item in report.get("checklist", []):
        print(f"  - {item}")
    for warning in result["warnings"]:
        print(f"[경고] {warning}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
