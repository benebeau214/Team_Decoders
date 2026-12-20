import csv
import json
from contextlib import nullcontext
from pathlib import Path

from franchise_checkup import app
from franchise_checkup.audit_table import table_records
from franchise_checkup.document_guidance import grounded_clause_questions, transaction_guidance
from franchise_checkup.llm_tasks import extract_unfavorable_clauses, _personal_report_review_flags
from franchise_checkup.pipeline import _clause_review_flags
from franchise_checkup.signals import cross_check_documents

DATA_DIR = Path(__file__).resolve().parents[1] / "data"


def read_gongcha(filename):
    with (DATA_DIR / filename).open(encoding="utf-8-sig", newline="") as file:
        return next(row for row in csv.DictReader(file)
                    if row["brand"] == "공차" and row["year"] == "2025")


def gongcha_deals():
    records = list(table_records(read_gongcha("audit_notes.csv")["note_text"]))
    selected = {"매출 등", "매입 등", "배당지급", "자금대여", "매출채권"}
    return [{**r, "amount": r["current_amount"], "quote": r["row_quote"]} for r in records
            if r["related_party"] == "Gongcha Global Limited" and r["transaction_type"] in selected]


def test_gongcha_excludes_unrelated_comparison_candidates_and_explains_both_reasons():
    deals = gongcha_deals()
    disc = read_gongcha("franchise_disclosure.csv")
    result = cross_check_documents(deals, disc)
    assert len(result) == 1
    flag = result[0]
    assert flag["comparison_type"] == "ambiguous_match"
    assert {d["transaction_type"] for d in flag["audit_deals"]} == {"매출 등", "매입 등"}
    assert {d["transaction_type"] for d in deals} == {"매출 등", "매입 등", "배당지급", "자금대여", "매출채권"}
    assert "비공개" in flag["explanation"] and "특정할 수 없습니다" in flag["explanation"]
    assert "여러 건" in flag["explanation"]
    assert "disclosure_amount_unavailable" in flag["comparison_reasons"]
    assert "로열티" in flag["impact"] and "실제" in flag["impact"]
    assert any("공급가격" in q for q in flag["questions"])
    assert any("로열티" in q for q in flag["questions"])
    public = _personal_report_review_flags([flag])[0]
    assert "comparison_reasons" not in public
    assert public["impact"] == flag["impact"]


def test_same_party_with_no_plausible_candidates_is_not_missing_party():
    disc = read_gongcha("franchise_disclosure.csv")
    deal = next(r for r in gongcha_deals() if r["transaction_type"] == "배당지급")
    flag = cross_check_documents([deal], disc)[0]
    assert flag["comparison_type"] == "scope_difference"
    assert flag["audit_deals"] == []
    assert "동일 거래처가 확인" in flag["explanation"]
    assert "비공개" in flag["explanation"]
    assert "같은 거래처는 확인됨" in app._comparison_detail(flag)["audit"]
    assert "배당지급" not in flag["evidence"]


def test_same_type_but_hidden_amount_reports_specific_reason():
    deal = {"related_party": "A", "relationship": "지배기업", "transaction_type": "로열티", "amount": "100만원"}
    disclosed = {**deal, "amount": "비공개"}
    flag = cross_check_documents([deal], disclosed)[0]
    assert flag["comparison_type"] == "not_comparable"
    assert "비공개 상태" in flag["explanation"]
    assert "disclosure_amount_unavailable" in flag["comparison_reasons"]


def test_financing_and_balance_guidance_do_not_assume_franchise_cost():
    funding = transaction_guidance({"transaction_type": "배당지급"})
    balance = transaction_guidance({"transaction_type": "매출채권", "table_kind": "balance"})
    assert "재무 위험을 판단할 수 없습니다" in funding["impact"]
    assert "기간 중 거래액과 다릅니다" in balance["impact"]
    assert funding["questions"] != balance["questions"]


def test_llm_clause_question_uses_exact_excerpt_and_remains_optional():
    quote = "계약 기간 중 해지 시 위약금으로 가맹비의 3배를 지급한다."
    valid = {"basis": "가맹비의 3배", "question": "위약금으로 '가맹비의 3배'를 산정할 때 가맹비의 범위는 무엇인가요?"}
    invalid = {"basis": "가맹비의 3배", "question": "가맹비의 3배 외에 500만원을 내야 하나요?"}
    calls = []

    def llm(prompt):
        calls.append(prompt)
        return json.dumps({"items": [{"type": "위약금·손해배상", "quote": quote,
                                      "reason": "중도 해지 비용이 발생할 수 있다.",
                                      "questions": [valid, invalid]}]})

    flags = _clause_review_flags(quote, extract_unfavorable_clauses, llm)
    assert len(calls) == 1
    assert flags[0]["questions"] == [valid["question"]]
    assert flags[0]["quote"] == quote
    assert flags[0]["kind"] == "contract_clause"
    fallback = grounded_clause_questions(quote, [invalid])
    assert len(fallback) >= 1 and "위약금" in fallback[0] and "500" not in fallback[0]


def test_different_clauses_of_same_category_get_content_specific_fallback():
    purchase = grounded_clause_questions("가맹점사업자는 지정한 업체로부터 원재료 전량을 구매한다.")
    penalty = grounded_clause_questions("가맹점사업자는 계약 해지 시 위약금을 지급한다.")
    assert purchase != penalty
    assert "지정한 업체" in purchase[0]
    assert "위약금" in penalty[0]


def test_comparison_renders_backend_description_impact_and_questions(monkeypatch):
    flag = cross_check_documents(gongcha_deals(), read_gongcha("franchise_disclosure.csv"))[0]
    group = app.group_document_findings([flag])[0]
    rendered = []
    monkeypatch.setattr(app.st, "container", lambda **_: nullcontext())
    monkeypatch.setattr(app.st, "expander", lambda *_: nullcontext())
    monkeypatch.setattr(app.st, "markdown", lambda html, **_: rendered.append(html))
    monkeypatch.setattr(app.st, "caption", lambda value: rendered.append(value))
    app.show_document_comparison(group, 1)
    html = "\n".join(rendered)
    assert "비공개 상태" in html and "특정할 수 없습니다" in html
    assert "공급가격" in html
    assert "배당지급" not in html and "자금대여" not in html
    assert "comparison_reasons" not in html


def test_clause_group_renders_question_for_actual_quote(monkeypatch):
    quote = "계약 기간 중 해지 시 위약금을 지급한다."
    proposed = {"basis": "위약금", "question": "위약금 산정 기준과 감면 조건은 무엇인가요?"}
    flag = _clause_review_flags(
        quote, extract_unfavorable_clauses,
        lambda _: json.dumps({"items": [{"type": "위약금·손해배상", "quote": quote,
                                        "reason": "중도 해지 비용이 발생할 수 있다.",
                                        "questions": [proposed]}]}),
    )[0]
    group = app.group_document_findings([flag])[0]
    rendered = []
    monkeypatch.setattr(app.st, "container", lambda **_: nullcontext())
    monkeypatch.setattr(app.st, "markdown", lambda html, **_: rendered.append(html))
    monkeypatch.setattr(app.st, "caption", lambda value: rendered.append(value))
    app.show_contract_clause_group(group, 1)
    html = "\n".join(rendered)
    assert proposed["question"] in html and quote in html
    assert "본사에 확인해 보세요" in html
    assert html.count("fc-question-box") == 1
    assert html.index("원문 인용") < html.index("fc-question-box")
    assert "본사 확인 질문</span>" not in html


def test_audit_evidence_groups_shared_table_without_losing_raw_rows():
    deals = gongcha_deals()
    entries = app._audit_evidence_entries(deals)
    text = "\n".join(body for _, body in entries)
    for deal in deals:
        assert deal["row_quote"] in text
        for line in deal["context_quote"].splitlines():
            assert line in text
    transaction_entries = [body for title, body in entries if "기간 중 거래" in title]
    assert len(transaction_entries) == 1
    assert transaction_entries[0].count("구 분 | 회사명 | 거래내역 | 당기 | 전기") == 1
    assert transaction_entries[0].count("지배기업 | Gongcha Global Limited | 매출 등 | 880,843 | 113,174") == 1


def test_transaction_overview_omits_repeated_questions_but_keeps_source(monkeypatch):
    rendered = []
    monkeypatch.setattr(app.st, "expander", lambda *_: nullcontext())
    monkeypatch.setattr(app.st, "markdown", lambda html, **_: rendered.append(html))
    monkeypatch.setattr(app.st, "caption", lambda value: rendered.append(value))
    deal = {**gongcha_deals()[0], "kind": "related_party_transaction",
            "questions": ["중복 거래별 질문"], "impact": "거래가 공급가격과 관련될 수 있습니다."}
    app.show_related_party_transactions([deal])
    html = "\n".join(rendered)
    assert "중복 거래별 질문" not in html
    assert "거래별 본사 확인 질문" not in html
    assert "거래가 공급가격과 관련될 수 있습니다." in html
    assert deal["row_quote"] in html
    assert "배당수취" in html


def test_document_reading_order_preserves_groups_and_links(monkeypatch):
    comparison = {"kind": "document_comparison", "title": "거래 범위 확인"}
    contract = {"kind": "contract_clause_group", "category": "광고·판촉비 분담"}
    other = {"issue": "추가 자료 확인"}
    groups = app.order_document_findings([comparison, other, contract])
    assert groups == [contract, comparison, other]
    rendered = []
    monkeypatch.setattr(app.st, "markdown", lambda html, **_: rendered.append(html))
    app.show_document_priority(groups)
    html = rendered[0]
    assert 'href="#finding-1">광고·판촉비 분담' in html
    assert 'href="#finding-2">거래 범위 확인' in html
    assert "위험 등급" in html


def test_all_clause_questions_share_one_box_after_their_source_quotes(monkeypatch):
    group = {"category": "위약금·손해배상", "items": [
        {"kind": "contract_clause", "clause_type": "위약금·손해배상",
         "explanation": "확인할 첫 번째 조건", "quote": "첫 번째 원문",
         "questions": ["공통 질문?", "첫 번째 질문?"]},
        {"kind": "contract_clause", "clause_type": "위약금·손해배상",
         "explanation": "확인할 두 번째 조건", "quote": "두 번째 원문",
         "questions": ["공통 질문?", "두 번째 질문?"]},
    ]}
    rendered = []
    monkeypatch.setattr(app.st, "container", lambda **_: nullcontext())
    monkeypatch.setattr(app.st, "markdown", lambda html, **_: rendered.append(html))
    monkeypatch.setattr(app.st, "caption", lambda value: rendered.append(value))
    app.show_contract_clause_group(group, 1)
    html = "\n".join(rendered)
    assert html.count("fc-question-box") == 1
    assert html.index("첫 번째 원문") < html.index("<h4>확인 포인트 2</h4>")
    assert html.index("두 번째 원문") < html.index("fc-question-box")
    assert html.count("공통 질문?") == 1
    assert "첫 번째 질문?" in html and "두 번째 질문?" in html
