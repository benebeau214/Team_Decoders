import math
import re
from collections.abc import Mapping
from decimal import Decimal

from franchise_checkup.audit_table import AUDIT_CONTEXT_FIELDS, amount_display
from franchise_checkup.document_guidance import comparison_guidance, possible_scope_candidates


def _numeric_or_none(row: dict, key: str) -> int | float | None:
    """row[key]가 유효한 숫자면 그대로, 아니면(누락·문자열·NaN) None을 반환합니다."""
    value = row.get(key)
    if not isinstance(value, (int, float)) or value != value:
        return None
    return value


def calc_financial_ratios(fin_row: dict) -> dict:
    """
    재무 비율과 자본잠식 상태를 계산합니다.

    Args:
        fin_row: 재무 항목을 담은 딕셔너리.

    Returns:
        부채비율, 영업이익률, 자본잠식 상태를 담은 딕셔너리.

    Raises:
        ValueError: fin_row가 딕셔너리가 아닌 경우.
    """
    if not isinstance(fin_row, dict):
        raise ValueError("재무 행 형식 오류")

    total_liabilities = _numeric_or_none(fin_row, "total_liabilities")
    total_equity = _numeric_or_none(fin_row, "total_equity")
    capital_stock = _numeric_or_none(fin_row, "capital_stock")
    revenue = _numeric_or_none(fin_row, "revenue")
    operating_income = _numeric_or_none(fin_row, "operating_income")

    debt_ratio = None
    if (
        total_liabilities is not None
        and total_equity is not None
        and total_equity > 0
        and total_liabilities >= 0
    ):
        debt_ratio = total_liabilities / total_equity * 100

    op_margin = None
    if (
        revenue is not None
        and operating_income is not None
        and revenue > 0
    ):
        op_margin = operating_income / revenue * 100

    if total_equity is None:
        capital_status = "NA"
    elif total_equity <= 0:
        capital_status = "완전잠식"
    elif capital_stock is None or capital_stock < 0:
        capital_status = "NA"
    elif total_equity < capital_stock:
        capital_status = "부분잠식"
    else:
        capital_status = "정상"

    return {
        "debt_ratio": debt_ratio,
        "op_margin": op_margin,
        "capital_status": capital_status,
    }


def calc_termination_rate(disc_row: dict) -> float | None:
    """
    가맹점 계약 종료율을 계산합니다.

    Args:
        disc_row: 연초 가맹점 수 및 계약 종료 건수를 담은 딕셔너리.

    Returns:
        계약 종료율. 계산할 수 없는 경우 None.

    Raises:
        ValueError: disc_row가 딕셔너리가 아닌 경우.
    """
    if not isinstance(disc_row, dict):
        raise ValueError("정보공개서 행 형식 오류")

    stores_begin = _numeric_or_none(disc_row, "stores_begin")
    contract_terminated = _numeric_or_none(disc_row, "contract_terminated")
    contract_ended = _numeric_or_none(disc_row, "contract_ended")

    if (
        stores_begin is None
        or contract_terminated is None
        or contract_ended is None
        or stores_begin == 0
        or stores_begin < 0
        or contract_terminated < 0
        or contract_ended < 0
    ):
        return None

    return (
        (contract_terminated + contract_ended) / stores_begin * 100
    )

def judge_risk_signals(
    ratios: dict,
    termination_rate: float | None,
    thresholds: dict,
) -> list[dict]:
    """재무 지표와 계약 해지율의 위험 수준을 판정합니다.

    Args:
        ratios: 부채비율, 영업이익률, 자본잠식 상태를 포함한 지표입니다.
        termination_rate: 계약 해지율(%), 정보가 없으면 None입니다.
        thresholds: 부채비율 및 계약 해지율의 주의·위험 기준값입니다.

    Returns:
        부채비율, 자본잠식, 영업이익률, 계약 해지율 순서의 판정 결과입니다.

    Raises:
        ValueError: ratios가 딕셔너리가 아니거나 필수 지표 키가 없으면 발생합니다.
    """
    required_keys = {"debt_ratio", "op_margin", "capital_status"}
    if not isinstance(ratios, dict) or not required_keys.issubset(ratios):
        raise ValueError("필수 지표 누락")

    debt_ratio = ratios["debt_ratio"]
    op_margin = ratios["op_margin"]
    capital_status = ratios["capital_status"]

    if debt_ratio is None or math.isnan(debt_ratio):
        debt_level = "확인 필요"
        debt_reason = "부채비율 정보가 없어 위험 수준을 확인할 수 없습니다."
    elif debt_ratio >= thresholds["debt_danger"]:
        debt_level = "위험"
        debt_reason = f"부채비율({debt_ratio})이 위험 기준 이상입니다."
    elif debt_ratio >= thresholds["debt_warn"]:
        debt_level = "주의"
        debt_reason = f"부채비율({debt_ratio})이 주의 기준 이상입니다."
    else:
        debt_level = "정상"
        debt_reason = f"부채비율({debt_ratio})이 주의 기준보다 낮습니다."

    if capital_status == "완전잠식":
        capital_level = "위험"
        capital_reason = "자본 상태가 완전잠식입니다."
    elif capital_status == "부분잠식":
        capital_level = "주의"
        capital_reason = "자본 상태가 부분잠식입니다."
    elif capital_status == "정상":
        capital_level = "정상"
        capital_reason = "자본 상태가 정상입니다."
    else:
        capital_level = "확인 필요"
        capital_reason = "자본 상태를 확인할 수 없습니다."

    if op_margin is None or math.isnan(op_margin):
        margin_level = "확인 필요"
        margin_reason = "영업이익률 정보가 없어 위험 수준을 확인할 수 없습니다."
    elif op_margin < 0:
        margin_level = "주의"
        margin_reason = f"영업이익률({op_margin})이 0보다 낮습니다."
    else:
        margin_level = "정상"
        margin_reason = f"영업이익률({op_margin})이 0 이상입니다."

    if termination_rate is None or math.isnan(termination_rate):
        termination_level = "확인 필요"
        termination_reason = "계약 해지율 정보가 없어 위험 수준을 확인할 수 없습니다."
    elif termination_rate >= thresholds["term_danger"]:
        termination_level = "위험"
        termination_reason = f"계약 해지율({termination_rate}%)이 위험 기준 이상입니다."
    elif termination_rate >= thresholds["term_warn"]:
        termination_level = "주의"
        termination_reason = f"계약 해지율({termination_rate}%)이 주의 기준 이상입니다."
    else:
        termination_level = "정상"
        termination_reason = f"계약 해지율({termination_rate}%)이 주의 기준보다 낮습니다."

    return [
        {
            "item": "부채비율",
            "level": debt_level,
            "value": debt_ratio,
            "reason": debt_reason,
        },
        {
            "item": "자본잠식",
            "level": capital_level,
            "value": capital_status,
            "reason": capital_reason,
        },
        {
            "item": "영업이익률",
            "level": margin_level,
            "value": op_margin,
            "reason": margin_reason,
        },
        {
            "item": "계약 해지율",
            "level": termination_level,
            "value": termination_rate,
            "reason": termination_reason,
        },
    ]


REVIEW_LOW = "낮음"
REVIEW_MEDIUM = "보통"
REVIEW_HIGH = "높음"
REVIEW_DATA_CHECK = "자료 확인 필요"
REVIEW_NOT_APPLICABLE = "해당 없음"

REVIEW_PRIORITY_NOTICE = (
    "검토 필요도는 한국은행 업종 종합값을 참고해 확인 우선순위를 나타낸 프로젝트 내부 지표이며, "
    "기업의 공식 신용등급·재무 건전성 판정 또는 투자 적합성 평가가 아닙니다."
)

_BENCHMARK_KEYS = ("debt_ratio", "op_margin")


def _finite_or_none(value) -> float | None:
    """bool이 아닌 유한한 숫자면 float로, 아니면 None을 반환합니다."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(value):
        return None
    return float(value)


def _fmt_pct(value: float) -> str:
    return f"{value:.2f}%"


def _judge_debt_ratio(
    debt_ratio: float | None,
    aggregate: float | None,
    capital_status: str,
) -> tuple[str, str]:
    if debt_ratio is None:
        if capital_status == "완전잠식":
            return (
                REVIEW_NOT_APPLICABLE,
                "자본총계가 0 이하라 부채비율을 계산할 수 없습니다. 자본 상태 항목을 확인해 주세요.",
            )
        return REVIEW_DATA_CHECK, "부채비율 정보가 없어 업종 비교를 할 수 없습니다."
    if aggregate is None:
        return REVIEW_DATA_CHECK, "비교할 업종 종합값이 없어 부채비율을 비교하지 않았습니다."
    if debt_ratio <= aggregate:
        return (
            REVIEW_LOW,
            f"부채비율은 {_fmt_pct(debt_ratio)}로, 업종 종합값 {_fmt_pct(aggregate)} 이하입니다.",
        )
    # 상대 비교만으로는 '높음'을 부여하지 않는다.
    return (
        REVIEW_MEDIUM,
        f"부채비율은 {_fmt_pct(debt_ratio)}로, 업종 종합값 {_fmt_pct(aggregate)}보다 높습니다.",
    )


def _judge_op_margin(op_margin: float | None, aggregate: float | None) -> tuple[str, str]:
    if op_margin is None:
        return REVIEW_DATA_CHECK, "영업이익률 정보가 없어 판단할 수 없습니다."
    # 영업손실은 업종 기준이 없어도 확인되는 절대 사실이다.
    if op_margin < 0:
        return REVIEW_HIGH, f"영업이익률 {_fmt_pct(op_margin)}로 영업손실이 발생했습니다."
    if aggregate is None:
        return REVIEW_DATA_CHECK, "비교할 업종 종합값이 없어 영업이익률을 비교하지 않았습니다."
    if op_margin >= aggregate:
        return (
            REVIEW_LOW,
            f"영업이익률은 {_fmt_pct(op_margin)}로, 업종 종합값 {_fmt_pct(aggregate)} 이상입니다.",
        )
    return (
        REVIEW_MEDIUM,
        f"영업이익률은 {_fmt_pct(op_margin)}로, 업종 종합값 {_fmt_pct(aggregate)} 미만입니다.",
    )


def _judge_capital_status(capital_status: str) -> tuple[str, str]:
    if capital_status == "정상":
        return REVIEW_LOW, "자본잠식이 없습니다."
    if capital_status in {"부분잠식", "완전잠식"}:
        return REVIEW_HIGH, f"{capital_status} 상태입니다."
    return REVIEW_DATA_CHECK, "자본 상태를 확인할 수 없습니다."


def judge_review_priority(ratios: dict, benchmark: dict | None) -> dict:
    """한국은행 업종 종합값을 참고해 지표별·종합 검토 필요도를 판정합니다.

    규칙:
        1. 영업손실 또는 부분·완전자본잠식이 하나라도 있으면 '높음'.
        2. '높음'이 없고 부채비율·영업이익률 상대 비교 중 하나라도 '보통'이면 '보통'.
        3. 핵심 항목이 모두 '낮음'이면 '낮음'.
        4. 필수 데이터나 업종 기준이 없으면 등급과 별도로 data_check_needed=True.
           확인된 '높음'·'보통'은 유지하고, 결측이 있으면 '낮음'으로 추정하지 않는다(level=None).

    계약 종료율은 종합 판정에 포함하지 않는다.

    Args:
        ratios: calc_financial_ratios의 반환값(debt_ratio, op_margin, capital_status).
        benchmark: 같은 업종·연도의 업종 종합값. debt_ratio(%), op_margin(%) 키를 쓰며
            industry_code, industry_name, year, source는 결과에 그대로 전달한다.
            기준자료가 없으면 None.

    Returns:
        level: '낮음'·'보통'·'높음' 또는 None(판정 불가),
        data_check_needed: 자료 확인 필요 여부,
        items: 부채비율·영업이익률·자본 상태 순서의 지표별 판정 목록,
        benchmark: 적용한 업종 기준 메타데이터(없으면 None),
        notice: 내부 참고 지표임을 알리는 면책 문구.

    Raises:
        ValueError: ratios가 딕셔너리가 아니거나 필수 키가 없을 때,
            benchmark가 None도 딕셔너리도 아닐 때.
    """
    required_keys = {"debt_ratio", "op_margin", "capital_status"}
    if not isinstance(ratios, dict) or not required_keys.issubset(ratios):
        raise ValueError("필수 지표 누락")
    if benchmark is not None and not isinstance(benchmark, dict):
        raise ValueError("업종 기준 형식 오류")

    benchmark = benchmark or {}
    debt_aggregate = _finite_or_none(benchmark.get("debt_ratio"))
    margin_aggregate = _finite_or_none(benchmark.get("op_margin"))
    debt_ratio = _finite_or_none(ratios["debt_ratio"])
    op_margin = _finite_or_none(ratios["op_margin"])
    capital_status = ratios["capital_status"]

    debt_level, debt_reason = _judge_debt_ratio(debt_ratio, debt_aggregate, capital_status)
    margin_level, margin_reason = _judge_op_margin(op_margin, margin_aggregate)
    capital_level, capital_reason = _judge_capital_status(capital_status)

    items = [
        {"item": "부채비율", "level": debt_level, "value": debt_ratio,
         "benchmark": debt_aggregate, "reason": debt_reason},
        {"item": "영업이익률", "level": margin_level, "value": op_margin,
         "benchmark": margin_aggregate, "reason": margin_reason},
        {"item": "자본 상태", "level": capital_level, "value": capital_status,
         "benchmark": None, "reason": capital_reason},
    ]
    levels = [item["level"] for item in items]
    data_check_needed = REVIEW_DATA_CHECK in levels or not benchmark

    if REVIEW_HIGH in levels:
        level = REVIEW_HIGH
    elif REVIEW_MEDIUM in levels:
        level = REVIEW_MEDIUM
    elif data_check_needed:
        level = None
    else:
        level = REVIEW_LOW

    meta = None
    if benchmark:
        meta = {
            key: benchmark.get(key)
            for key in ("industry_code", "industry_name", "year", "source", *_BENCHMARK_KEYS)
        }

    return {
        "level": level,
        "data_check_needed": data_check_needed,
        "items": items,
        "benchmark": meta,
        "notice": REVIEW_PRIORITY_NOTICE,
    }


_COMPARISON_FIELDS = (
    ("relationship", "관계"),
    ("transaction_type", "거래 유형"),
    ("amount", "금액"),
)


def _normalized(value: str) -> str:
    return " ".join(value.split()).casefold()


_NOT_COMPARABLE_VALUES = {
    "비공개",
    "미기재",
    "공개되지 않음",
    "자료 없음",
    "확인 불가",
    "해당 없음",
    "-",
}


def _is_not_comparable(value: str) -> bool:
    return _normalized(value) in _NOT_COMPARABLE_VALUES


def _normalized_amount(value: str):
    compact = re.sub(r"\s+", "", value)
    match = re.fullmatch(r"([+-]?(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]+)?)(원|천원|만원|백만원|억원)", compact)
    if match:
        scales = {"원": 1, "천원": 1000, "만원": 10000, "백만원": 1000000, "억원": 100000000}
        return Decimal(match[1].replace(",", "")) * scales[match[2]]
    return _normalized(value)


_DEAL_FIELD_LABELS = {
    "related_party": "거래 상대방",
    "relationship": "관계",
    "transaction_type": "거래 유형",
    "amount": "금액(원문 표기)",
}


def _describe_deal(deal: Mapping[str, str]) -> str:
    """이전 문자열 소비자(맞춤 보고서 포함)를 위한 사람이 읽을 수 있는 근거."""
    return " · ".join(
        f"{label}: {amount_display(deal) if field == 'amount' else deal.get(field) or '미기재'}"
        for field, label in _DEAL_FIELD_LABELS.items()
    )


def _deal_snapshot(deal: Mapping[str, str]) -> dict:
    # 비교에 실제로 사용한 값과 원문만 반환한다. 다른 CSV 열은 복사하지 않는다.
    return {
        **{field: deal.get(field, "") for field in (*_DEAL_FIELD_LABELS, "quote")},
        **{field: deal[field] for field in AUDIT_CONTEXT_FIELDS if field in deal},
    }


def _comparison_flag(
    issue: str, evidence: str, comparison_type: str, *,
    audit_deals=(), disclosure_deal=None, field="related_party",
    audit_value=None, disclosure_value=None,
) -> dict:
    return {
        "kind": "document_comparison",
        "comparison_type": comparison_type,
        "issue": issue,
        "evidence": evidence,
        "field": field,
        "audit_deals": [_deal_snapshot(deal) for deal in audit_deals],
        "disclosure_deal": (
            _deal_snapshot(disclosure_deal) if disclosure_deal is not None else None
        ),
        "audit_value": audit_value,
        "disclosure_value": disclosure_value,
        **comparison_guidance(comparison_type, field, audit_deals, disclosure_deal,
                              audit_value, disclosure_value),
    }


def _cross_check_document_row(
    deals: list[dict[str, str]],
    disc_row: dict[str, str],
) -> list[dict]:
    """감사보고서 거래와 정보공개서 행의 거래처·관계·유형·금액을 비교한다."""
    if not isinstance(deals, list):
        raise TypeError("deals는 거래 항목의 list여야 합니다.")
    if not isinstance(disc_row, dict):
        raise TypeError("disc_row는 정보공개서 행 dict여야 합니다.")
    if any(not isinstance(deal, dict) for deal in deals):
        raise TypeError("deals의 각 항목은 dict여야 합니다.")

    disclosure_party = disc_row.get("related_party", "")
    if not isinstance(disclosure_party, str):
        raise TypeError("disc_row['related_party']는 문자열이어야 합니다.")

    for deal in deals:
        for field in ("related_party", "relationship", "transaction_type", "amount"):
            if field in deal and not isinstance(deal[field], str):
                raise TypeError(f"deals 항목의 {field!r}은 문자열이어야 합니다.")
    for field in ("relationship", "transaction_type", "amount"):
        if field in disc_row and not isinstance(disc_row[field], str):
            raise TypeError(f"disc_row의 {field!r}은 문자열이어야 합니다.")

    # Treat an absent or entirely blank disclosure transaction as no deal.
    # Run this after type validation and keep warnings for partial transactions.
    if not deals and not any(
        _normalized(disc_row.get(field, ""))
        for field in ("related_party", "relationship", "transaction_type", "amount")
    ):
        return []

    issues: list[dict] = []
    for field in ("related_party", "relationship", "transaction_type", "amount"):
        if not _normalized(disc_row.get(field, "")):
            issues.append(_comparison_flag(
                f"정보공개서의 {_DEAL_FIELD_LABELS[field]} 값이 누락되었습니다.",
                _describe_deal(disc_row), "missing_disclosure_field",
                disclosure_deal=disc_row, field=field,
                disclosure_value=disc_row.get(field, ""),
            ))
    if issues:
        return issues

    matching_deals = [
        deal
        for deal in deals
        if _normalized(deal.get("related_party", "")) == _normalized(disclosure_party)
        and _normalized(disclosure_party)
    ]

    if not matching_deals:
        if not deals:
            issue = "정보공개서에 기재된 특수관계자 거래가 감사보고서 주석에서 확인되지 않습니다."
            evidence = f"정보공개서: {_describe_deal(disc_row)}"
        else:
            audited_parties = ", ".join(
                repr(deal.get("related_party", "")) for deal in deals
            )
            issue = "정보공개서의 거래처가 감사보고서 주석의 거래처와 일치하지 않습니다."
            evidence = (
                f"정보공개서: {_describe_deal(disc_row)}; "
                f"감사보고서 거래처: {audited_parties}"
            )
        return [_comparison_flag(
            issue, evidence, "disclosure_only_party",
            disclosure_deal=disc_row, disclosure_value=disclosure_party,
        )]

    same_type = [deal for deal in matching_deals
                 if _normalized(deal.get("transaction_type", ""))
                 == _normalized(disc_row["transaction_type"])]
    matching_deals = same_type or possible_scope_candidates(matching_deals, disc_row)
    if len(matching_deals) > 1:
        return [_comparison_flag(
            "동일 거래처의 비교 후보가 여러 건이므로 거래 유형과 비교 범위를 확인해야 합니다.",
            "정보공개서: " + _describe_deal(disc_row)
            + "; 감사보고서 관련 가능성 있는 항목: " + "; ".join(_describe_deal(deal) for deal in matching_deals),
            "ambiguous_match", audit_deals=matching_deals, disclosure_deal=disc_row,
            field="transaction_type",
        )]

    # A common counterparty does not establish that the disclosed transaction
    # and the audit account describe the same economic activity.
    if not same_type:
        audit_evidence = ("; ".join(_describe_deal(deal) for deal in matching_deals)
                          or "같은 거래처는 확인했으나 대응 거래 항목 미확인")
        return [_comparison_flag(
            "거래 유형 또는 공시 범위가 달라 직접 비교할 수 없습니다.",
            f"정보공개서: {_describe_deal(disc_row)}; 감사보고서: {audit_evidence}. "
            "거래 유형이 동일한지 확인하기 전에는 금액 차이를 판정하지 않습니다.",
            "scope_difference", audit_deals=matching_deals, disclosure_deal=disc_row,
            field="transaction_type",
            audit_value=matching_deals[0].get("transaction_type", "") if matching_deals else "",
            disclosure_value=disc_row["transaction_type"],
        )]

    for deal in matching_deals:
        for field, label in _COMPARISON_FIELDS:
            audited_value = deal.get(field, "")
            disclosed_value = disc_row.get(field, "")
            if not _normalized(audited_value):
                issues.append(_comparison_flag(
                    f"감사보고서의 {label} 값이 누락되었습니다.",
                    _describe_deal(deal), "missing_audit_field",
                    audit_deals=[deal], disclosure_deal=disc_row, field=field,
                    audit_value=audited_value, disclosure_value=disclosed_value,
                ))
                continue
            if _is_not_comparable(disclosed_value) or _is_not_comparable(audited_value):
                issues.append(_comparison_flag(
                    f"{disclosure_party!r} 거래의 {label}은 두 문서에서 직접 비교할 수 없습니다.",
                    f"감사보고서 {label}: {amount_display(deal) if field == 'amount' else audited_value}; 정보공개서 {label}: {disclosed_value}. "
                    "비공개·미기재 값은 실제 불일치로 판정하지 않습니다.",
                    "not_comparable", audit_deals=[deal], disclosure_deal=disc_row,
                    field=field, audit_value=amount_display(deal) if field == "amount" else audited_value, disclosure_value=disclosed_value,
                ))
                continue
            if field == "amount" and "amount_period" in deal:
                # The current disclosure CSV does not specify a period basis
                # or transaction/balance classification. A matching year alone
                # cannot establish that the amounts cover the same scope.
                issues.append(_comparison_flag(
                    f"{disclosure_party!r} 거래의 금액 비교 기준을 확인해야 합니다.",
                    f"감사보고서: {amount_display(deal)}; 정보공개서: {disclosed_value}. "
                    "정보공개서의 금액 단위·기준 기간·집계 범위가 동일한지 확인해야 합니다.",
                    "not_comparable", audit_deals=[deal], disclosure_deal=disc_row,
                    field=field, audit_value=amount_display(deal),
                    disclosure_value=disclosed_value,
                ))
                continue
            normalize = _normalized_amount if field == "amount" else _normalized
            if normalize(audited_value) == normalize(disclosed_value):
                continue
            if field == "amount" and not all(
                isinstance(normalize(value), Decimal)
                for value in (audited_value, disclosed_value)
            ):
                issues.append(_comparison_flag(
                    f"{disclosure_party!r} 거래의 금액은 두 문서에서 직접 비교할 수 없습니다.",
                    f"감사보고서: {audited_value}; 정보공개서: {disclosed_value}. 금액 단위를 확인해야 합니다.",
                    "not_comparable", audit_deals=[deal], disclosure_deal=disc_row,
                    field=field, audit_value=audited_value, disclosure_value=disclosed_value,
                ))
                continue

            issues.append(_comparison_flag(
                f"{disclosure_party!r} 거래의 {label} 값이 감사보고서 주석과 정보공개서에서 다릅니다.",
                f"감사보고서 {label}: {audited_value}; 정보공개서 {label}: {disclosed_value}; "
                f"원문 인용: {deal.get('quote', '')}",
                "value_difference", audit_deals=[deal], disclosure_deal=disc_row,
                field=field, audit_value=audited_value, disclosure_value=disclosed_value,
            ))

    return issues


def cross_check_documents(
    deals: list[dict[str, str]],
    disc_row: dict[str, str] | list[dict[str, str]],
) -> list[dict]:
    """감사보고서와 정보공개서의 거래 내역을 양방향으로 비교한다.

    정보공개서의 거래 내역은 모두 함께 전달한다. 거래가 한 건이면
    딕셔너리 하나로 전달할 수 있다. 빈 딕셔너리나 거래 관련 필드가
    모두 비어 있는 딕셔너리는 정보공개서에 기재된 거래가 없음을 뜻한다.

    파이프라인 호출부는 추출 상태가 `ok`이거나, `partial_error`이면서
    추출된 거래가 있는 경우에만 `deals`를 전달한다.
    점검 결과는 전달받은 거래 내역의 범위에 한정된다.
    """
        
    if not isinstance(disc_row, (dict, list)):
        raise TypeError("disc_row must be a dict or a list of dicts")
    rows = disc_row if isinstance(disc_row, list) else [disc_row]
    issues = []
    # 행 단위 검사 함수에서 입력 자료형을 검증하고, 매칭된 거래의 필드 값을 비교한다.
    # 빈 거래 필드를 거래 없음으로 처리하기 전에 모든 행을 검증한다.
    for row in rows or [{}]:
        row_issues = _cross_check_document_row(deals, row)
        if any(_normalized(row.get(field, "")) for field in (
            "related_party", "relationship", "transaction_type", "amount"
        )):
            issues.extend(row_issues)

    disclosed_parties = set()
    for row in rows:
        party = _normalized(row.get("related_party", ""))
        if party:
            disclosed_parties.add(party)
    reported_parties = set()
    for deal in deals:
        party = _normalized(deal.get("related_party", ""))
        if not party or party in disclosed_parties or party in reported_parties:
            continue
        reported_parties.add(party)
        issues.append(_comparison_flag(
            f"감사보고서의 거래처 {deal['related_party']!r}가 제공된 정보공개서 거래에서 확인되지 않습니다.",
            f"감사보고서: {_describe_deal(deal)}; 원문 인용: {deal.get('quote', '')}",
            "audit_only_party", audit_deals=[deal],
            audit_value=deal.get("related_party", ""),
        ))
    return issues
