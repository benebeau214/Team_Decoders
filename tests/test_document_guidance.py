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
    assert "fc-evidence-table" in html
    assert "".join(f"<td>{app.escape(cell.strip())}</td>" for cell in deal["row_quote"].split("|")) in html
    assert "당기=해당 회계기간" not in html
    assert "거래 용어 알아보기" not in html


def test_document_reading_order_preserves_groups():
    comparison = {"kind": "document_comparison", "title": "거래 금액 표기 차이",
                  "items": [{"priority": 1, "priority_label": "우선 확인"}]}
    contract = {"kind": "contract_clause_group", "category": "광고·판촉비 분담",
                "items": [{"priority": 2, "priority_label": "확인 권장"}]}
    other = {"issue": "추가 자료 확인", "priority": 3, "priority_label": "참고"}
    urgent = {"kind": "contract_clause_group", "category": "위약금·손해배상",
              "items": [{"priority": 2}, {"priority": 1, "priority_label": "우선 확인"}]}
    legacy = {"issue": "이전 분석 결과"}
    groups = app.order_document_findings([comparison, other, legacy, contract, urgent])
    assert groups == [comparison, urgent, contract, other, legacy]
    assert not app._priority_badge(legacy)


def test_document_heading_displays_backend_priority(monkeypatch):
    rendered = []
    monkeypatch.setattr(app.st, "markdown", lambda html, **_: rendered.append(html))
    for priority, label in [(1, "우선 확인"), (2, "확인 권장"), (3, "참고")]:
        app._finding_heading(priority, "문서 확인", "확인 대상",
                             {"priority": priority, "priority_label": label})
        assert f'fc-priority-{priority}">{label}' in rendered[-1]
        assert f'id="finding-{priority}"' in rendered[-1]
    app._finding_heading(4, "문서 확인", "이전 결과", {})
    assert "fc-priority-badge" not in rendered[-1]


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


def test_comparison_questions_group_shared_context_and_keep_each_question():
    flag = cross_check_documents(gongcha_deals(), read_gongcha("franchise_disclosure.csv"))[0]
    groups = app._comparison_question_groups([flag])
    assert len(groups) == 1
    heading, questions = groups[0]
    assert "Gongcha Global Limited" in heading and "로열티" in heading
    assert len(questions) == len(flag["questions"])
    assert all("Gongcha Global Limited" not in q for q in questions)
    assert any("어떤 계정" in q for q in questions)
    assert any("공급가격" in q for q in questions)
    assert any("로열티" in q for q in questions)
    assert flag["questions"][0].startswith("Gongcha Global Limited")


def test_missing_party_group_does_not_repeat_shared_explanation(monkeypatch):
    deals = list(table_records(read_gongcha("audit_notes.csv")["note_text"]))
    chosen = []
    for party in ("Gongcha Japan Co., Ltd.", "Gongcha International Co., Ltd."):
        deal = next(d for d in deals if d["related_party"] == party)
        chosen.append({**deal, "amount": deal["current_amount"], "quote": deal["row_quote"]})
    flags = cross_check_documents(chosen, read_gongcha("franchise_disclosure.csv"))
    group = next(g for g in app.group_document_findings(flags)
                 if g.get("group_key") == ("audit_only_party", "related_party"))
    rendered = []
    monkeypatch.setattr(app.st, "container", lambda **_: nullcontext())
    monkeypatch.setattr(app.st, "expander", lambda *_: nullcontext())
    monkeypatch.setattr(app.st, "markdown", lambda html, **_: rendered.append(html))
    monkeypatch.setattr(app.st, "caption", lambda value: rendered.append(value))
    app.show_document_comparison(group, 1)
    html = "\n".join(rendered)
    assert html.count("실제 거래가 없다는 뜻은 아닙니다") == 1
    assert html.index("fc-comparison-impact") < html.index("fc-comparison-table") < html.index("fc-comparison-questions")
    table = next(block for block in rendered if "fc-comparison-table" in block)
    assert "Gongcha Japan Co., Ltd." in table
    assert "Gongcha International Co., Ltd." in table
    assert "확인 사항</th>" not in table
    questions = next(block for block in rendered if "fc-comparison-questions" in block)
    assert questions.count("Gongcha Japan Co., Ltd.") == 1
    assert questions.count("Gongcha International Co., Ltd.") == 1
    evidence = next(block for block in rendered if "fc-evidence-list" in block)
    assert evidence.count("fc-evidence-table") == 2
    assert "<td></td><td>Gongcha International Co., Ltd.</td><td>배당수취</td><td>3,326,442</td><td>972,348</td>" in evidence


def test_verified_evidence_table_preserves_columns_and_continuation():
    body = next(body for title, body in app._audit_evidence_entries(gongcha_deals())
                if "기간 중 거래" in title)
    html = app._evidence_table_html(body)
    assert html and "단위: 천원" in html
    assert '<th scope="col">당기</th><th scope="col">전기</th>' in html
    assert "<td></td><td></td><td>매입 등</td><td>30,941,674</td><td>43,621,338</td>" in html
    assert "빈칸으로 표시" in html


def test_unverified_evidence_is_not_guessed_and_is_escaped(monkeypatch):
    body = "(단위: 천원)\n회사명 | 당기 | 전기\n매출 | 매입 | 이자수익\nA | 100 | 200 | 300 <script>"
    assert app._evidence_table_html(body) is None
    rendered = []
    monkeypatch.setattr(app.st, "markdown", lambda html, **_: rendered.append(html))
    app._document_evidence([("원문", body)])
    assert app.escape(body) in rendered[0]
    assert "<script>" not in rendered[0]


def test_isolated_short_evidence_row_requires_matching_structured_metadata():
    deal = next(d for d in table_records(read_gongcha("audit_notes.csv")["note_text"])
                if d["related_party"] == "Gongcha International Co., Ltd."
                and d["transaction_type"] == "배당수취")
    _, body = app._audit_evidence_entries([deal])[0]
    assert app._evidence_table_html(body) is None
    html = app._evidence_table_html(body, [deal])
    assert html and "fc-evidence-table" in html
    assert "<td></td><td>Gongcha International Co., Ltd.</td><td>배당수취</td><td>3,326,442</td><td>972,348</td>" in html
    assert "빈칸으로 표시" in html
    assert app._evidence_table_html(body, [{**deal, "current_amount": "999"}]) is None
    assert app._evidence_table_html(body, [{**deal, "related_party": "다른 회사"}]) is None
    assert app._evidence_table_html(body, [{**deal, "context_quote": ""}]) is None
