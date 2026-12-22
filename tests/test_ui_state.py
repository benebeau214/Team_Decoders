"""Pure state-machine tests; run before the team's analysis modules are complete."""
from copy import deepcopy

import pandas as pd
import pytest

from franchise_checkup import ui_state as u


@pytest.fixture
def state():
    s = {}
    u.initialize(s)
    s["tables"] = {"test": "tables"}
    return s


@pytest.fixture
def calls():
    return {"diagnosis": 0, "simulation": 0, "report": 0, "prepare": 0}


def conditions(brand="A", loan_rate=5.0):
    return dict(brand=brand, region="경기도", monthly_rent=300.0, key_money=2000.0,
                loan_amount=7000.0, loan_rate=loan_rate, user_type="예비")


def report_data():
    return {"summary": "해설", "review_items": [{"category": "투자", "factor": "금융비용", "impact": "의미", "evidence": ["근거"], "questions": ["질문?"]}], "disclaimer": "법률·투자 자문이 아닌 참고 정보"}


def result(brand="A", year=2025):
    return {"ok": True, "brand": brand, "year": year, "payback_df": pd.DataFrame({"scenario": ["보수", "평균", "낙관"], "monthly_cash_flow": [0, 100, 200], "payback_months": [float("nan"), 50, 25], "uncertain": [True, False, False], "status": ["unrecoverable", "recoverable", "recoverable"]})}


def prepare(s, calls):
    def diagnose(tables, brand):
        calls["diagnosis"] += 1
        return {"brand": brand, "year": 2025}
    def simulate(diagnosis, user_input):
        calls["simulation"] += 1
        return result(diagnosis["brand"], diagnosis["year"])
    def report(diagnosis, simulation, user_input):
        calls["report"] += 1
        return {"status": "success", "report": report_data()}
    u.select_brand(s, "A")
    def prepare_data(tables, brand):
        calls["prepare"] += 1
        return {"brand": brand, "year": 2025, "disc_row": {}, "region_rows": pd.DataFrame()}
    u.ensure_simulation_data(s, prepare_data)
    u.ensure_diagnosis(s, diagnose)
    return diagnose, simulate, report


def test_brand_only_no_investment(state, calls):
    diagnose, _, _ = prepare(state, calls)
    u.ensure_diagnosis(state, diagnose)
    assert calls == {"diagnosis": 1, "simulation": 0, "report": 0, "prepare": 1}
    assert state["simulation_result"] is None


def test_input_change_never_reanalyzes_brand_or_calls_report(state, calls):
    diagnose, simulate, report = prepare(state, calls)
    u.ensure_simulation(state, conditions(), simulate)
    u.ensure_diagnosis(state, diagnose)
    u.request_report(state, report)
    u.ensure_simulation(state, conditions(loan_rate=7.0), simulate)
    u.ensure_diagnosis(state, diagnose)
    assert calls == {"diagnosis": 1, "simulation": 2, "report": 1, "prepare": 1}
    assert state["report_result"] is None and state["report_key"] is None


def test_rerun_same_combination_reuses(state, calls):
    diagnose, simulate, report = prepare(state, calls)
    for _ in range(3):
        u.ensure_diagnosis(state, diagnose)
        u.ensure_simulation(state, conditions(), simulate)
        u.request_report(state, report)
    assert calls == {"diagnosis": 1, "simulation": 1, "report": 1, "prepare": 1}


def test_report_cache_reuses_previous_condition_after_switching(state, calls):
    _, simulate, _ = prepare(state, calls)
    generated = []

    def report(diagnosis, simulation, user_input):
        generated.append(user_input["loan_rate"])
        data = report_data()
        data["review_items"][0]["factor"] = f"금리 {user_input['loan_rate']}% 조건"
        return {"status": "success", "report": data}

    u.ensure_simulation(state, conditions(loan_rate=5.0), simulate)
    u.request_report(state, report)
    first_report = deepcopy(state["report_result"])
    u.ensure_simulation(state, conditions(loan_rate=7.0), simulate)
    u.request_report(state, report)
    u.ensure_simulation(state, conditions(loan_rate=5.0), simulate)
    u.request_report(state, report)

    assert generated == [5.0, 7.0]
    assert state["report_result"] == first_report
    assert state["report_result"]["review_items"][0]["factor"] == "금리 5.0% 조건"


def test_brand_change_discards_previous_combination(state, calls):
    diagnose, simulate, report = prepare(state, calls)
    u.ensure_simulation(state, conditions(), simulate)
    u.request_report(state, report)
    u.select_brand(state, "B")
    assert all(state[k] is None for k in ("brand_diagnosis", "user_input", "simulation_result", "report_result", "report_error"))
    u.ensure_diagnosis(state, diagnose)
    u.select_brand(state, "A")
    u.ensure_diagnosis(state, diagnose)
    assert calls == {"diagnosis": 2, "simulation": 1, "report": 1, "prepare": 1}
    assert state["brand_diagnosis"]["brand"] == "A"
    assert set(state["diagnosis_cache"]) == {"A", "B"}
    assert state["report_result"] is None
    u.ensure_simulation_data(state, lambda tables, brand: {
        "brand": brand, "year": 2025, "disc_row": {}, "region_rows": pd.DataFrame()
    })
    u.ensure_simulation(state, conditions(), simulate)
    u.request_report(state, report)
    assert calls["report"] == 1
    assert state["report_status"] == "success"


def test_navigation_preserves_current_results(state, calls):
    diagnose, simulate, report = prepare(state, calls)
    u.ensure_simulation(state, conditions(), simulate)
    u.request_report(state, report)
    state["current_view"] = "explore"
    u.select_brand(state, "A")
    u.ensure_diagnosis(state, diagnose)
    assert state["report_result"] is not None
    assert calls == {"diagnosis": 1, "simulation": 1, "report": 1, "prepare": 1}


def test_fallback_can_retry_and_keeps_calculation(state, calls):
    _, simulate, report = prepare(state, calls)
    u.ensure_simulation(state, conditions(), simulate)
    u.request_report(state, lambda *args: {"status": "fallback", "report": report_data()})
    assert state["report_error"] and state["report_status"] == "fallback"
    assert state["report_result"] and state["simulation_result"] is not None
    u.request_report(state, report)
    assert state["report_status"] == "success" and state["report_error"] is None
    assert calls["simulation"] == 1


def test_invalid_report_rejected_and_explicit_retry(state, calls):
    _, simulate, report = prepare(state, calls)
    u.ensure_simulation(state, conditions(), simulate)
    u.request_report(state, lambda *args: {"summary": "old schema", "checklist": []})
    assert state["report_status"] == "error" and state["report_result"] is None
    assert state["simulation_result"] is not None
    u.request_report(state, report)
    assert state["report_status"] == "success"


def test_no_report_without_valid_simulation(state, calls):
    _, _, report = prepare(state, calls)
    u.request_report(state, report)
    assert calls["report"] == 0


def test_failed_diagnosis_not_retried_automatically(state):
    attempts = []
    def fail(*args):
        attempts.append(1)
        raise RuntimeError("private internal detail")
    u.select_brand(state, "A")
    u.ensure_diagnosis(state, fail)
    u.ensure_diagnosis(state, fail)
    assert len(attempts) == 1
    assert "private" not in state["diagnosis_error"]
    u.ensure_diagnosis(state, fail, retry=True)
    assert len(attempts) == 2


def test_failed_simulation_does_not_retrigger_or_clear_diagnosis(state, calls):
    _, simulate, report = prepare(state, calls)
    attempts = []
    def fail(*args):
        attempts.append(1)
        raise ValueError("private internal detail")
    u.ensure_simulation(state, conditions(), fail)
    u.ensure_simulation(state, conditions(), fail)
    u.request_report(state, report)
    assert len(attempts) == 1 and calls["report"] == 0
    assert state["brand_diagnosis"] is not None
    u.ensure_simulation(state, conditions(), simulate, retry=True)
    assert state["simulation_result"] is not None


def test_wrong_brand_simulation_does_not_show(state, calls):
    prepare(state, calls)
    u.ensure_simulation(state, conditions(), lambda *args: result("B"))
    assert state["simulation_result"] is None


def test_key_includes_year_region_and_all_conditions():
    base = conditions()
    key = u.make_current_report_key("A", 2025, base)
    assert key != u.make_current_report_key("A", 2024, base)
    for field, value in [("region", "서울"), ("monthly_rent", 1.0), ("key_money", 1.0), ("loan_amount", 1.0), ("loan_rate", 1.0)]:
        assert key != u.make_current_report_key("A", 2025, {**base, field: value})
    with pytest.raises(ValueError):
        u.make_current_report_key("B", 2025, base)
    with pytest.raises(ValueError):
        u.make_current_report_key("A", 2025, {})


@pytest.mark.parametrize("field,value", [("category", "운영"), ("factor", ""), ("impact", None), ("evidence", "근거"), ("questions", []), ("questions", [5])])
def test_report_invalid_nested_field(field, value):
    data = deepcopy(report_data())
    data["review_items"][0][field] = value
    assert not u.valid_report(data)


def test_report_valid_and_empty_items_allowed():
    data = report_data()
    assert u.valid_report(data)
    data["review_items"] = []
    assert u.valid_report(data)


def test_investment_subview_preserves_results(state, calls):
    _, simulate, report = prepare(state, calls)
    u.ensure_simulation(state, conditions(), simulate)
    u.request_report(state, report)
    state['investment_view'] = 'report'
    state['investment_view'] = 'simulation'
    u.ensure_simulation(state, conditions(), simulate)
    state['investment_view'] = 'report'
    assert state['report_result'] is not None
    assert calls == {'diagnosis': 1, 'simulation': 1, 'report': 1, 'prepare': 1}
    u.select_brand(state, 'B')
    assert state['investment_view'] == 'simulation'
    assert state['report_result'] is None


def test_structured_simulation_failure(state, calls):
    _, _, report = prepare(state, calls)
    u.ensure_simulation(state, conditions(), lambda *a: {'ok': False, 'errors': [{'source':'data','field':'startup_cost','message':'자료 부족'}]})
    assert state['simulation_result'] is None
    assert state['simulation_errors'] == [{'source':'data','field':'startup_cost','message':'자료 부족'}]
    assert state['brand_diagnosis'] is not None
    u.request_report(state, report)
    assert calls['report'] == 0


def test_new_status_only_frame(state, calls):
    prepare(state, calls)
    r = result()
    r['payback_df'] = r['payback_df'].drop(columns=['uncertain']).assign(status=['unrecoverable','recoverable','recoverable'])
    u.ensure_simulation(state, conditions(), lambda *a: {'ok': True, **r})
    assert state['simulation_result'] is not None


def test_prepare_is_cached_across_changes_and_retried_only_explicitly(state, calls):
    diagnose, simulate, report = prepare(state, calls)
    def should_not_call(*args):
        pytest.fail("prepared data must be reused")
    u.ensure_simulation_data(state, should_not_call)
    u.ensure_simulation(state, conditions(), simulate)
    u.ensure_simulation(state, conditions(loan_rate=8), simulate)
    u.ensure_simulation_data(state, should_not_call)
    assert calls["prepare"] == 1
    u.select_brand(state, "B")
    assert state["simulation_brand_data"] is None
    def fail(*args):
        calls["prepare"] += 1
        raise RuntimeError("secret internal error")
    u.ensure_simulation_data(state, fail)
    u.ensure_simulation_data(state, should_not_call)
    assert state["simulation_prepare_error"] and "secret" not in state["simulation_prepare_error"]
    u.ensure_simulation_data(state, fail, retry=True)
    assert calls["prepare"] == 3


def test_invalid_two_fields_clears_previous_report(state, calls):
    _, simulate, report = prepare(state, calls)
    u.ensure_simulation(state, conditions(), simulate)
    u.request_report(state, report)
    errors = [dict(source="input",field="monthly_rent",message="월 임대료 오류"),
              dict(source="input",field="loan_rate",message="금리 오류")]
    u.ensure_simulation(state, {**conditions(), "monthly_rent": -100, "loan_rate":150},
                        lambda *a: {"ok":False,"errors":errors,"payback_df":None})
    assert state["simulation_errors"] == errors
    assert state["simulation_result"] is None and state["report_result"] is None
    assert state["brand_diagnosis"] is not None
    u.request_report(state, report)
    assert calls["report"] == 1


def test_year_mismatch_stops_calculation(state, calls):
    _, simulate, report = prepare(state, calls)
    state["simulation_brand_data"]["year"] = 2024
    u.ensure_simulation(state, conditions(), simulate)
    assert calls["simulation"] == 0
    assert "기준연도" in state["simulation_error"]
    assert state["brand_diagnosis"] is not None


def test_simulation_available_without_diagnosis_for_partial_integration(state, calls):
    _, simulate, report = prepare(state, calls)
    state["brand_diagnosis"] = None
    u.ensure_simulation(state, conditions(), simulate)
    assert state["simulation_result"] is not None
    u.request_report(state, report)
    assert calls["report"] == 0


def structured_report_data():
    return {"summary": {"headline": "개인 해설", "common_risks": ["공통 검토 사항"]},
            "review_items": [{"category": "재무", "factor": "대출 상환 부담", "impact": "운영자금 확인",
                              "evidence": "월 이자 비용을 확인하세요.", "questions": ["상환 일정은? "]}],
            "disclaimer": "법률·투자 자문이 아닙니다."}


@pytest.mark.parametrize(
    "category", ["재무", "투자", "계약", "문서"]
)
def test_current_report_schema_accepts_all_categories(category):
    data = structured_report_data()
    data["review_items"][0]["category"] = category
    assert u.valid_report(data)


def test_current_report_schema_keeps_headline_risks_and_whole_evidence():
    data = structured_report_data()
    assert u.valid_report(data)
    assert u.report_summary_parts(data) == ("개인 해설", ["공통 검토 사항"])
    assert u.report_evidence_lines(data["review_items"][0]) == ["월 이자 비용을 확인하세요."]
    data["summary"]["common_risks"] = []
    assert u.valid_report(data)
    assert u.report_summary_parts(report_data()) == ("해설", [])
    assert u.report_evidence_lines(report_data()["review_items"][0]) == ["근거"]


def test_report_evidence_lines_preserves_source_slashes_and_separates_paragraphs():
    evidence = "금액: 10 (당기) / 5 (전기)\n\n원문: A | B / C"
    assert u.report_evidence_lines({"evidence": evidence}) == [
        "금액: 10 (당기) / 5 (전기)", "원문: A | B / C",
    ]
    assert u.report_evidence_lines({"evidence": "기존 / 원문"}) == ["기존 / 원문"]


def test_report_toc_title_preserves_full_question():
    factor = "본사 부채비율이 개인 대출 부담과 결합될 때 본사 재무 건전성은 충분한가요?"
    assert u.report_toc_title(factor) == factor
    assert u.report_toc_title("계약  종료\n조건") == "계약 종료 조건"


@pytest.mark.parametrize("field,value", [("summary", {"headline":"설명", "common_risks":"문자열"}),
    ("summary", {"headline":"", "common_risks":[]}), ("evidence", ["근거"]),
    ("evidence", ""), ("category", "운영"), ("questions", [])])
def test_current_report_schema_rejects_invalid_or_mixed_types(field, value):
    report = structured_report_data()
    if field == "summary":
        report[field] = value
    else:
        report["review_items"][0][field] = value
    assert not u.valid_report(report)


def test_current_report_schema_is_reused_and_fallback_can_retry(state, calls):
    _, simulate, _ = prepare(state, calls)
    u.ensure_simulation(state, conditions(), simulate)
    attempts = []
    def generate(*args):
        attempts.append(1)
        return {"status": "fallback" if len(attempts) == 1 else "success", "report": structured_report_data()}
    u.request_report(state, generate)
    assert state["report_status"] == "fallback" and state["report_result"] == structured_report_data()
    u.request_report(state, generate)
    assert state["report_status"] == "success"
    u.request_report(state, generate)
    assert len(attempts) == 2 and calls["simulation"] == 1

def test_diagnosis_cache_is_session_local_and_copies_nested_results(state):
    u.select_brand(state, "A")
    original = {"brand": "A", "year": 2025, "review_flags": [{"issue": "원래 내용"}]}
    u.ensure_diagnosis(state, lambda *_: original)
    state["brand_diagnosis"]["review_flags"][0]["issue"] = "변경"
    u.select_brand(state, "B")
    u.select_brand(state, "A")
    u.ensure_diagnosis(state, lambda *_: pytest.fail("cache miss"))
    assert state["brand_diagnosis"]["review_flags"][0]["issue"] == "원래 내용"
    state["brand_diagnosis"]["review_flags"][0]["issue"] = "다시 변경"
    assert state["diagnosis_cache"]["A"]["review_flags"][0]["issue"] == "원래 내용"
    other = {}
    u.initialize(other)
    assert other["diagnosis_cache"] == {}


def test_failed_diagnosis_not_cached_across_brand_switch(state):
    u.select_brand(state, "A")
    u.ensure_diagnosis(state, lambda *_: {"brand": "wrong", "year": 2025})
    assert "A" not in state["diagnosis_cache"]
    u.select_brand(state, "B")
    u.select_brand(state, "A")
    u.ensure_diagnosis(state, lambda *_: {"brand": "A", "year": 2025})
    assert state["diagnosis_error"] is None
    assert "A" in state["diagnosis_cache"]


def test_retry_partial_diagnosis_invalidates_only_selected_brand_reports(state, calls):
    diagnose, simulate, report = prepare(state, calls)
    partial = {"brand": "A", "year": 2025, "review_flags": [
        {"kind": "document_notice", "status": "partial_error"}
    ]}
    u.ensure_diagnosis(state, lambda *_: partial, retry=True)
    assert u.diagnosis_needs_retry(state["brand_diagnosis"])
    u.ensure_simulation(state, conditions(), simulate)
    u.request_report(state, report)
    u.select_brand(state, "B")
    u.ensure_diagnosis(state, diagnose)
    u.ensure_simulation_data(state, lambda tables, brand: {
        "brand": brand, "year": 2025, "disc_row": {}, "region_rows": pd.DataFrame()
    })
    u.ensure_simulation(state, conditions("B"), simulate)
    u.request_report(state, report)
    u.select_brand(state, "A")
    u.ensure_diagnosis(state, lambda *_: pytest.fail("partial cache should be reused"))
    assert u.diagnosis_needs_retry(state["brand_diagnosis"])
    u.ensure_diagnosis(state, diagnose, retry=True)
    assert not u.diagnosis_needs_retry(state["brand_diagnosis"])
    assert set(state["diagnosis_cache"]) == {"A", "B"}
    assert {key[1][0] for key in state["report_cache"]} == {"B"}
    u.ensure_simulation_data(state, lambda tables, brand: {
        "brand": brand, "year": 2025, "disc_row": {}, "region_rows": pd.DataFrame()
    })
    u.ensure_simulation(state, conditions(), simulate)
    u.request_report(state, report)
    assert calls["report"] == 3


@pytest.mark.parametrize("status", ["missing", "empty", "no_items"])
def test_missing_or_empty_document_does_not_offer_retry(status):
    assert not u.diagnosis_needs_retry({"review_flags": [{"kind": "document_notice", "status": status}]})
