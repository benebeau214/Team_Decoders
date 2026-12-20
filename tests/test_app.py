"""Run in the team repo with Streamlit installed; real APIs are never called."""
import hashlib
from pathlib import Path
import pytest
from streamlit.testing.v1 import AppTest
from franchise_checkup import app
from franchise_checkup.ui_backend import Backend

@pytest.mark.parametrize('value,expected', [(20000,'2억원'),(15000,'1억 5,000만원'),(30.3,'30.3만원'),(-89.7,'−89.7만원'),(0,'0만원'),(None,'확인 필요')])
def test_money(value,expected):
    assert app.format_money(value)==expected

def test_preview_navigation(monkeypatch):
    monkeypatch.setenv('UI_PREVIEW','true')
    calls = dict(diagnosis=0, simulation=0, report=0, prepare_simulation=0)
    for name in calls:
        original = getattr(Backend,name)
        def wrap(self,*a,_name=name,_fn=original,**kw):
            calls[_name]+=1
            return _fn(self,*a,**kw)
        monkeypatch.setattr(Backend,name,wrap)
    at=AppTest.from_file(str(Path(app.__file__)),default_timeout=30).run()
    assert not at.exception
    digest=hashlib.sha256('데모 카페'.encode()).hexdigest()
    def click(key):
        at.button(key=key).click().run()
        assert not at.exception
    click('ui_brand_'+digest[:20])
    click('ui_next_simulation')
    click('ui_generate_report')
    assert at.session_state['investment_view']=='report'
    assert at.session_state['report_status']=='mock'
    click('ui_edit_conditions')
    click('ui_invest_view_report')
    assert calls==dict(diagnosis=1,simulation=1,report=1,prepare_simulation=1)
    click('ui_edit_conditions')
    at.number_input(key='ui_invest_'+digest[:12]+'_loan_rate').set_value(7.0).run()
    assert not at.exception
    assert calls==dict(diagnosis=1,simulation=2,report=1,prepare_simulation=1)
    assert at.session_state['report_result'] is None

def test_absolute_grade_kept_without_benchmark():
    assert app.benchmark_view({'item':'영업이익률','value':-3,'level':'높음'},2025)[1]=='높음'


def test_two_invalid_fields_and_no_stale_report(monkeypatch):
    monkeypatch.setenv("UI_PREVIEW", "true")
    at = AppTest.from_file(str(Path(app.__file__)), default_timeout=30).run()
    digest = hashlib.sha256("데모 카페".encode()).hexdigest()
    at.button(key="ui_brand_"+digest[:20]).click().run()
    at.button(key="ui_next_simulation").click().run()
    at.button(key="ui_generate_report").click().run()
    at.button(key="ui_edit_conditions").click().run()
    at.number_input(key="ui_invest_"+digest[:12]+"_deposit").set_value(-100.0)
    at.number_input(key="ui_invest_"+digest[:12]+"_loan_rate").set_value(150.0)
    at.run()
    assert not at.exception
    assert at.number_input(key="ui_invest_"+digest[:12]+"_deposit").value == 0.0
    assert len(at.session_state["simulation_errors"]) == 1
    assert at.session_state["simulation_result"] is None
    assert at.session_state["report_result"] is None
    assert at.session_state["brand_diagnosis"] is not None
    assert not any("보증금" in e.value for e in at.error)
    assert any("금리" in e.value for e in at.error)


def test_investment_number_inputs_stop_at_zero(monkeypatch):
    monkeypatch.setenv("UI_PREVIEW", "true")
    at = AppTest.from_file(str(Path(app.__file__)), default_timeout=30).run()
    digest = hashlib.sha256("데모 카페".encode()).hexdigest()
    at.button(key="ui_brand_"+digest[:20]).click().run()
    at.button(key="ui_next_simulation").click().run()

    for field in ("deposit", "key_money", "loan_amount", "loan_rate"):
        widget = at.number_input(key="ui_invest_"+digest[:12]+"_"+field)
        assert widget.min == 0.0
        widget.set_value(-1.0)

    at.run()
    assert not at.exception
    for field in ("deposit", "key_money", "loan_amount", "loan_rate"):
        assert at.number_input(key="ui_invest_"+digest[:12]+"_"+field).value == 0.0


def test_not_applicable_is_not_missing_data():
    signal = {"item": "부채비율", "value": None, "level": "해당 없음", "reason": "자본총계가 0 이하입니다."}
    assert app.benchmark_view(signal, 2024)[1] == "해당 없음"
    assert "판정용 비교 기준 확인 필요" not in app.signal_html(signal, 2024)


def test_structured_report_rendering(monkeypatch):
    monkeypatch.setenv("UI_PREVIEW", "true")
    def report(self, *args):
        return {"status": "mock", "report": {"summary": {"headline": "개인별 요약", "common_risks": ["공통 확인 사항"]},
                "review_items": [{"category": "투자", "factor": "대출 상환 부담", "impact": "상환 일정을 확인하세요.",
                                  "evidence": "문자열 근거 전체", "questions": ["상환 기간은?"]}],
                "disclaimer": "법률·투자 자문이 아닙니다."}}
    monkeypatch.setattr(Backend, "report", report)
    at = AppTest.from_file(str(Path(app.__file__)), default_timeout=30).run()
    digest = hashlib.sha256("데모 카페".encode()).hexdigest()
    at.button(key="ui_brand_" + digest[:20]).click().run()
    at.button(key="ui_next_simulation").click().run()
    at.button(key="ui_generate_report").click().run()
    assert not at.exception
    assert at.session_state["report_status"] == "mock"
    rendered = "\n".join(x.value for x in at.markdown)
    assert "개인별 요약" in rendered and "공통 확인 사항" in rendered
    assert "<li>문자열 근거 전체</li>" in rendered
    assert '<span class="fc-personal-category">투자</span>' in rendered


def test_source_year_and_financial_comparison_precision():
    table = app.default_source_table(2024, {"audit_text": "2024년 감사 주석", "clause_text": None})
    assert table.iloc[3, 2] == "2024년"
    assert table.iloc[4, 2] == "개별 자료 확인 필요"
    assert app.format_signal_value("영업이익률", 3.04) == "3.04%"
    assert app.format_percent(5.2) == "5.2%"


def test_preview_revisits_brand_without_reanalysis_and_resets_on_data_change(monkeypatch):
    monkeypatch.setenv("UI_PREVIEW", "true")
    calls = []
    original = Backend.diagnosis

    def diagnose(self, tables, brand):
        calls.append(brand)
        return original(self, tables, brand)

    monkeypatch.setattr(Backend, "diagnosis", diagnose)
    at = AppTest.from_file(str(Path(app.__file__)), default_timeout=30).run()

    def click(key):
        at.button(key=key).click().run()
        assert not at.exception

    def select(brand):
        click("ui_brand_" + hashlib.sha256(brand.encode()).hexdigest()[:20])

    select("데모 카페")
    click("ui_next_simulation")
    click("ui_generate_report")
    click("ui_go_explore")
    select("데모 피자")
    click("ui_go_explore")
    select("데모 카페")
    assert calls == ["데모 카페", "데모 피자"]
    assert at.session_state["brand_diagnosis"]["brand"] == "데모 카페"
    assert set(at.session_state["diagnosis_cache"]) == {"데모 카페", "데모 피자"}
    assert len(at.session_state["report_cache"]) == 1

    monkeypatch.setenv("FRANCHISE_DATA_DIR", "changed-preview-context")
    at.run()
    assert not at.exception
    assert at.session_state["diagnosis_cache"] == {}
    assert at.session_state["report_cache"] == {}
    assert at.session_state["current_view"] == "explore"
    select("데모 카페")
    assert calls == ["데모 카페", "데모 피자", "데모 카페"]


def test_retry_document_analysis_from_diagnosis_page(monkeypatch):
    monkeypatch.setenv("UI_PREVIEW", "true")
    original = Backend.diagnosis
    calls = []

    def diagnose(self, tables, brand):
        calls.append(brand)
        result = original(self, tables, brand)
        if len(calls) == 1:
            result["review_flags"].append({
                "kind": "document_notice", "status": "partial_error",
                "issue": "일부 문서 분석 실패", "evidence": "일부 원문 확인 필요",
            })
        return result

    monkeypatch.setattr(Backend, "diagnosis", diagnose)
    at = AppTest.from_file(str(Path(app.__file__)), default_timeout=30).run()
    at.button(key="ui_brand_" + hashlib.sha256("데모 카페".encode()).hexdigest()[:20]).click().run()
    assert not at.exception
    rendered = "\n".join(m.value for m in at.markdown)
    assert rendered.index("공통 확인 질문") < rendered.index("문서 분석의 한계")
    assert any(exp.label == "문서 분석 다시 시도" for exp in at.expander)
    at.button(key="ui_retry_document_analysis").click().run()
    assert not at.exception
    assert calls == ["데모 카페", "데모 카페"]
    assert not any(button.key == "ui_retry_document_analysis" for button in at.button)
