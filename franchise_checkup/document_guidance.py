"""Grounded guidance for reviewing document findings, not new risk judgments."""
import re


def _compact(text):
    return re.sub(r"[\s·ㆍ/]", "", str(text or "")).casefold()


# These categories identify possible topics, not equivalence of accounting entries.
_TOPIC_TERMS = {
    "supply": ("원부재료", "원재료", "부재료", "상품", "제품", "필수품목", "공급", "매입", "매출"),
    "royalty": ("로열티", "상표권", "브랜드판권", "사용료", "라이선스"),
    "required": ("강제거래", "구매강제"),
    "logistics": ("운반비", "물류", "배송", "운송"),
    "fees": ("수수료",),
    "finance": ("배당", "대여", "차입", "이자", "출자", "감자", "투자", "자금"),
}
_BALANCE_TERMS = ("채권", "채무", "미수", "미지급", "대여금", "차입금", "보증금", "잔액", "선급", "선수")


def _is_balance(deal):
    label = _compact(deal.get("transaction_type"))
    return deal.get("table_kind") == "balance" or any(term in label for term in _BALANCE_TERMS)


def _topics(label):
    text = _compact(label)
    return {topic for topic, terms in _TOPIC_TERMS.items() if any(term in text for term in terms)}


def possible_scope_candidates(deals, disclosed):
    """Select only plausible topic overlaps; never treat them as exact matches."""
    disclosed_topics = _topics(disclosed.get("transaction_type"))
    if not disclosed_topics:
        return []
    result = []
    for deal in deals:
        # Flows and balances must not be conflated.
        if _is_balance(deal) != _is_balance(disclosed):
            continue
        topics = _topics(deal.get("transaction_type"))
        # The broad finance topic is useful for impact guidance only; dividends
        # and loans are not substitutes for each other in document comparisons.
        if (topics & disclosed_topics) - {"finance", "required"}:
            result.append(deal)
        elif "finance" in topics & disclosed_topics:
            left, right = _compact(deal.get("transaction_type")), _compact(disclosed.get("transaction_type"))
            if any(term in left and term in right for term in _TOPIC_TERMS["finance"] if term != "자금"):
                result.append(deal)
    return result


_TOPIC_GUIDANCE = {
    "supply": (
        "이 거래가 가맹점에 공급되는 상품이나 필수품목과 연결된다면 구매처와 공급가격에 영향을 줄 수 있습니다. 원문만으로 실제 가맹점 적용 여부나 가격 차이는 확인되지 않습니다.",
        ("해당 거래가 가맹점의 필수 구매품목 공급과 관련되나요?",
         "가맹점에 적용되는 상품·원재료 공급가격은 어떤 기준으로 결정되나요?"),
    ),
    "royalty": (
        "상표 사용이나 로열티 관련 거래가 가맹점에 전가되는 구조라면 점주의 운영비용에 영향을 줄 수 있습니다. 실제 비용 반영 여부는 확인되지 않습니다.",
        ("해당 거래의 로열티·상표 사용료가 가맹점의 로열티나 공급가격에 반영되나요?",),
    ),
    "required": (
        "가맹점이 특정 거래를 의무적으로 해야 하는 조건이라면 구매처 선택과 운영비용에 영향을 줄 수 있습니다. 구체적인 품목·서비스와 적용 조건은 추가 확인이 필요합니다.",
        ("가맹점이 의무적으로 거래해야 하는 품목 또는 서비스와 대체 선택 허용 조건은 무엇인가요?",),
    ),
    "logistics": (
        "물류 관련 거래가 가맹점 배송 조건과 연결되는 경우 운송비 부담에 영향을 줄 수 있습니다. 실제 가맹점 부담은 확인되지 않습니다.",
        ("해당 거래의 물류비가 가맹점에 청구되나요? 청구 기준은 무엇인가요?",),
    ),
    "fees": (
        "수수료 거래가 가맹점 제공 서비스와 관련된다면 추가 운영비용으로 연결될 수 있습니다. 실제 점주 부담은 확인되지 않습니다.",
        ("이 수수료가 어떤 서비스의 대가이며 가맹점에 별도로 청구되나요?",),
    ),
    "finance": (
        "배당·자금거래는 본사의 자금 운용과 관련됩니다. 거래 사실만으로 가맹점 비용 증가나 본사의 재무 위험을 판단할 수 없습니다.",
        ("이 자금거래가 가맹점에 제공하는 상품 공급 또는 운영 지원에 영향을 주는 조건이 있나요?",),
    ),
}
_GENERIC_GUIDANCE = (
    "공개된 거래 정보만으로 가맹점 비용이나 운영 조건에 미치는 영향을 확인할 수 없습니다.",
    ("이 거래가 가맹점의 공급가격이나 운영 조건과 직접 관련되는지 설명해 주실 수 있나요?",),
)
_BALANCE_GUIDANCE = (
    "채권·채무 잔액은 특정 시점에 남아 있는 금액이며 기간 중 거래액과 다릅니다. 잔액만으로 가맹점 비용이나 공급 조건의 변화를 판단할 수 없습니다.",
    ("해당 잔액의 발생 원인과 정산 조건이 가맹점의 공급·운영 조건과 관련되나요?",),
)


def transaction_guidance(deal, *, include_party=True):
    label = str(deal.get("transaction_type") or "거래 내용")
    party = str(deal.get("related_party") or "").strip()
    selection = [_BALANCE_GUIDANCE] if _is_balance(deal) else [
        _TOPIC_GUIDANCE[topic] for topic in _TOPIC_GUIDANCE if topic in _topics(label)
    ]
    if not selection:
        selection = [_GENERIC_GUIDANCE]
    impact = " ".join(dict.fromkeys(item[0] for item in selection))
    questions = list(dict.fromkeys(q for item in selection for q in item[1]))
    if include_party and party:
        questions = [f"{party}와의 '{label}' 거래: {q}" for q in questions]
    return {"impact": impact, "questions": questions}


def comparison_guidance(code, field, audit_deals, disclosed, audit_value, disclosure_value):
    """Separate observations, comparison limitations and possible franchise impact."""
    disclosed = disclosed or {}
    reference = disclosed if disclosed.get("related_party") or disclosed.get("transaction_type") else (audit_deals[0] if audit_deals else {})
    party = reference.get("related_party") or "해당 거래처"
    label = reference.get("transaction_type") or "거래 내용"
    guidance = transaction_guidance(reference)
    field_label = {"related_party": "거래 상대방", "relationship": "특수관계 유형",
                   "transaction_type": "거래 유형", "amount": "거래 금액"}.get(field, "거래 정보")
    amount_status = _compact(disclosed.get("amount"))
    hidden = amount_status in {
        "비공개", "공개되지않음", "미기재", "자료없음", "확인불가", "해당없음", "-", ""
    }
    hidden_description = "비공개" if amount_status in {"비공개", "공개되지않음"} else (
        "미기재" if amount_status in {"미기재", ""} else "확인 불가"
    )
    qs = []
    reasons = []
    if code in {"ambiguous_match", "scope_difference"}:
        explanation = f"정보공개서에 {party}와의 '{label}' 거래가 기재되어 있고 감사보고서 추출 결과에도 동일 거래처가 확인됩니다."
        if code == "ambiguous_match":
            explanation += " 다만 관련 가능성이 있는 감사보고서 항목이 여러 건이어서 어느 항목이 해당 거래와 대응하는지 특정할 수 없습니다."
            reasons.append("multiple_candidates")
        else:
            explanation += " 다만 감사보고서에서 거래 유형과 범위가 동일한 항목을 특정하지 못했습니다."
            reasons.append("scope_unconfirmed")
        if audit_deals:
            explanation += " 표시된 후보는 관련 가능성을 나타낼 뿐 동일 거래로 확인된 것은 아닙니다."
        qs.append(f"{party}와의 '{label}' 거래는 감사보고서의 어떤 계정에 포함되어 있으며 집계 범위는 무엇인가요?")
        if hidden:
            explanation += f" 정보공개서의 거래 금액도 {hidden_description} 상태이므로 금액의 일치 여부는 확인할 수 없습니다."
            reasons.append("disclosure_amount_unavailable")
    elif code == "not_comparable":
        if field == "amount" and hidden:
            explanation = f"{party}와의 '{label}' 거래는 정보공개서의 금액이 {hidden_description} 상태여서 비교할 수 없습니다."
            reasons.append("disclosure_amount_unavailable")
            qs.append(f"{party}와의 '{label}' 거래 금액 및 산정 범위를 확인할 수 있나요?")
        elif field == "amount":
            explanation = f"{party}와의 '{label}' 거래는 금액 단위·기준 기간·집계 범위 또는 감사보고서 금액이 확인되지 않아 동일 기준으로 비교할 수 없습니다."
            reasons.append("amount_basis_unconfirmed")
            qs.append("두 문서의 금액 단위, 기준 기간과 집계 범위는 동일한가요?")
        else:
            explanation = f"한쪽 문서의 {field_label} 정보가 공개되지 않았거나 확인되지 않아 직접 비교할 수 없습니다."
            reasons.append("field_unavailable")
            qs.append("두 문서에서 확인되지 않는 정보의 기재 범위를 설명해 주실 수 있나요?")
    elif code in {"audit_only_party", "disclosure_only_party"}:
        source = "감사보고서 추출 결과" if code == "disclosure_only_party" else "제공된 정보공개서 자료"
        explanation = f"{party}와의 거래를 {source}에서 확인하지 못했습니다. 문서의 공개 범위·표기 방식이나 추출 범위 차이일 수 있으며 실제 거래가 없다는 뜻은 아닙니다."
        reasons.append("party_not_found_in_available_data")
        qs.append(f"{party}와의 거래가 두 문서에서 어떻게 기재되는지 확인할 수 있나요?")
    elif code in {"missing_audit_field", "missing_disclosure_field"}:
        source = "감사보고서 추출 결과" if code == "missing_audit_field" else "정보공개서 자료"
        explanation = f"{source}에서 비교에 필요한 {field_label} 정보가 확인되지 않았습니다. 해당 값을 확인하기 전에는 불일치를 판단하지 않습니다."
        reasons.append("field_missing")
        if field == "amount" and code == "missing_audit_field" and hidden:
            explanation += f" 정보공개서의 금액도 {hidden_description} 상태입니다."
            reasons.append("disclosure_amount_unavailable")
        qs.append(f"{party} 거래의 누락된 {field_label} 정보를 확인할 수 있나요?")
    else:
        explanation = f"{party}와의 '{label}' 거래에서 두 문서의 {field_label} 표기가 다릅니다. 기준과 범위를 확인하기 전에는 실제 거래의 차이로 확정하지 않습니다."
        reasons.append("reported_value_difference")
        qs.append("두 문서의 서로 다른 표기가 동일 거래를 뜻하는지 설명해 주실 수 있나요?")
    return {
        "explanation": explanation,
        "impact": guidance["impact"],
        "questions": list(dict.fromkeys(qs + guidance["questions"])),
        "comparison_reasons": reasons,
    }


# Optional LLM questions must come with a short, exact excerpt from the accepted quote.
# This verifies the cited text and output shape, not the semantic truth of a question.
def grounded_clause_questions(quote, proposed=None):
    accepted = []
    if isinstance(proposed, list):
        for item in proposed[:2]:
            if not isinstance(item, dict):
                continue
            basis, question = item.get("basis"), item.get("question")
            if not isinstance(basis, str) or not isinstance(question, str):
                continue
            basis, question = basis.strip(), question.strip()
            if not (2 <= len(basis) <= 100 and basis in quote and
                    8 <= len(question) <= 150 and question.endswith("?") and
                    "\n" not in question and basis in question):
                continue
            # Reject newly introduced numeric literals, even in questions.
            if any(n not in re.findall(r"\d[\d,.]*", quote)
                   for n in re.findall(r"\d[\d,.]*", question)):
                continue
            if question not in accepted:
                accepted.append(question)
    if accepted:
        return accepted

    # Fallback questions refer to words that actually occur in the quotation.
    rules = (
        (("위약금", "손해배상"), " 관련 비용은 어떤 경우에 발생하며, 산정 기준과 감면 조건은 무엇인가요?"),
        (("지정한 업체", "지정업체", "필수품목", "원재료", "구매"), " 조건의 적용 품목과 대체 구매가 가능한 기준은 무엇인가요?"),
        (("갱신", "해지"), "의 적용 요건과 사전 통지·시정 절차는 어떻게 되나요?"),
        (("영업지역", "영업구역", "상권"), "의 범위와 변경 조건은 무엇인가요?"),
        (("광고", "판촉"), " 비용은 누가 어떤 기준으로 부담하나요?"),
        (("보증금", "교육비", "가맹금"), "의 지급 및 반환 조건은 무엇인가요?"),
    )
    for terms, suffix in rules:
        term = next((term for term in terms if term in quote), None)
        if term:
            accepted.append(f"원문에 나온 '{term}'{suffix}")
        if len(accepted) == 2:
            break
    if not accepted:
        # Quote retained separately; no new facts are added.
        accepted.append("인용된 조건은 어떤 경우에 적용되며 예외나 추가 부담이 있는지 구체적으로 설명해 주실 수 있나요?")
    return accepted
