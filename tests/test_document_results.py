"""Regression coverage for typed document flags (#90); no live LLM."""
import copy
import json

from franchise_checkup import app
from franchise_checkup.llm_tasks import _personal_report_review_flags
from franchise_checkup.pipeline import _audit_review_flags, _clause_review_flags
from franchise_checkup.signals import cross_check_documents


AUDIT = [
    {"related_party": "Gongcha Global Limited", "relationship": "지배기업",
     "transaction_type": "매출 등", "amount": "880,843", "quote": "당기 매출 등 880,843"},
    {"related_party": "Gongcha Global Limited", "relationship": "지배기업",
     "transaction_type": "매출채권", "amount": "843,607", "quote": "당기말 매출채권 843,607"},
]
DISCLOSURE = {"related_party": "Gongcha Global Limited", "relationship": "지배기업",
              "transaction_type": "원·부재료 공급 및 로열티", "amount": "비공개"}


def test_scope_comparison_uses_relevant_structured_evidence_and_keeps_values_separate():
    before = copy.deepcopy(AUDIT)
    flags = cross_check_documents(AUDIT, DISCLOSURE)
    assert len(flags) == 1
    item = flags[0]
    assert item["kind"] == "document_comparison"
    assert item["comparison_type"] == "scope_difference"
    assert item["audit_deals"] == AUDIT[:1]
    assert item["disclosure_deal"]["amount"] == "비공개"
    assert AUDIT == before
    assert "related_party=" not in item["evidence"]
    # UI grouping and display do not require the legacy text.
    item = {**item, "issue": "다른 문장", "evidence": "내부 표현"}
    group = app.group_document_findings([item])[0]
    assert group["title"] == "거래 유형·공시 범위 비교 불가"
    row = app._comparison_detail(item)
    assert "880,843" in row["audit"] and "843,607" not in row["audit"]
    assert "비공개" in row["disclosure"]
    assert "원·부재료 공급 및 로열티" in row["disclosure"]
    assert "related_party=" not in json.dumps(row, ensure_ascii=False)


def test_non_public_value_is_structured_as_not_comparable():
    disclosed = {**AUDIT[0], "amount": "비공개"}
    flag = cross_check_documents([AUDIT[0]], disclosed)[0]
    assert flag["comparison_type"] == "not_comparable"
    assert flag["field"] == "amount"
    assert flag["audit_value"] == "880,843"
    assert flag["disclosure_value"] == "비공개"
    assert app._comparison_detail(flag)["disclosure"] == "비공개"


def test_transaction_and_validation_failure_classified_by_kind():
    result = {"status": "partial_error", "items": AUDIT,
              "errors": [{"index": 2, "reason": "quote_not_in_source"}]}
    flags = _audit_review_flags("원문", DISCLOSURE, lambda *_: result,
                                cross_check_documents, lambda _: "{}")
    transactions, findings, notices = app.classify_document_flags(flags)
    assert len(transactions) == 2
    assert transactions[0]["related_party"] == AUDIT[0]["related_party"]
    assert transactions[0]["quote"] == AUDIT[0]["quote"]
    assert findings[0]["comparison_type"] == "scope_difference"
    assert notices[0]["status"] == "partial_error"
    assert notices[0]["rejected_count"] == 1
    failed = _audit_review_flags(
        "원문", DISCLOSURE, lambda *_: {"status": "validation_error", "items": [],
                                     "errors": [{"reason": "fields_not_in_quote"}]},
        lambda *_: (_ for _ in ()).throw(AssertionError("must not compare")),
        lambda _: "{}",
    )
    assert app.classify_document_flags(failed) == ([], [], failed)
    assert failed[0]["status"] == "validation_error"
    assert "인용과 추출값 불일치" in failed[0]["evidence"]
    assert "fields_not_in_quote" not in failed[0]["evidence"]


def test_clause_kind_and_explanation_preserved_and_all_dropped_is_not_no_items():
    flags = _clause_review_flags("원문", lambda *_: {"status": "ok", "items": [
        {"type": "영업지역", "quote": "원문", "reason": "영업 범위 확인 필요"}
    ], "dropped": 1}, lambda _: "{}")
    clause, notice = flags
    assert clause["kind"] == "contract_clause"
    assert app._clause_parts({**clause, "issue": "표시 문장이 바뀌어도"}) == ("영업지역", "영업 범위 확인 필요")
    assert notice["status"] == "partial_error"
    failed = _clause_review_flags("원문", lambda *_: {"status": "ok", "items": [],
                                                      "dropped": 3}, lambda _: "{}")
    assert len(failed) == 1 and failed[0]["status"] == "validation_error"
    assert app.classify_document_flags(failed) == ([], [], failed)
    public = _personal_report_review_flags(failed)
    assert len(public) == 1 and "계약 조항 원문 추가 확인 필요" == public[0]["issue"]


def test_structured_codes_do_not_enter_personal_report_input():
    flag = cross_check_documents(AUDIT, DISCLOSURE)[0]
    public = _personal_report_review_flags([flag])[0]
    assert set(public) == {"issue", "evidence", "explanation", "impact", "questions"}
    assert "related_party=" not in public["evidence"]
    assert "비공개" in public["evidence"]


def test_legacy_notice_still_classified_as_notice():
    legacy = {"issue": "특수관계자 거래 자동 분석 확인 필요", "evidence": "확인"}
    assert app.classify_document_flags([legacy]) == ([], [], [legacy])


def test_structured_document_comparison_renders_no_machine_fields(monkeypatch):
    from contextlib import nullcontext

    item = cross_check_documents(AUDIT, DISCLOSURE)[0]
    group = app.group_document_findings([item])[0]
    rendered = []
    monkeypatch.setattr(app.st, "container", lambda **_: nullcontext())
    monkeypatch.setattr(app.st, "expander", lambda *_: nullcontext())
    monkeypatch.setattr(app.st, "markdown", lambda html, **_: rendered.append(html))
    monkeypatch.setattr(app.st, "caption", lambda value: rendered.append(value))
    app.show_document_comparison(group, 1)
    html = "\n".join(rendered)
    assert "880,843" in html and "843,607" not in html and "비공개" in html
    assert "related_party=" not in html and "transaction_type=" not in html
    assert "ambiguous_match" not in html
    assert AUDIT[0]["quote"] in html
