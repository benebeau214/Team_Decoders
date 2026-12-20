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
    factor = "총투자금 중 자기자본과 대출금의 비중에 따라 장기 회수 기간과 상환 부담을 어떻게 확인해야 할까요?"
    def report(self, *args):
        return {"status": "mock", "report": {"summary": {"headline": "개인별 요약", "common_risks": ["공통 확인 사항"]},
                "review_items": [{"category": "투자", "factor": factor, "impact": "상환 일정을 확인하세요.",
                                  "evidence": "문자열 근거 전체\n\n거래 금액: 10 천원 (당기) / 5 천원 (전기); 원문: <거래> | 10 | 5", "questions": ["상환 기간은?"]}],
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
    assert '<li>거래 금액: 10 천원 (당기) / 5 천원 (전기)' in rendered
    assert '<span class="fc-personal-evidence-quote">원문: &lt;거래&gt; | 10 | 5</span></li>' in rendered
    assert '<span class="fc-personal-category">투자</span>' in rendered
    assert f'<a href="#personal-item-0"><span>01</span><b>{factor}</b><span>↓</span></a>' in rendered
    assert f"<h2>{factor}</h2>" in rendered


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


def test_document_glossary_precedes_sorted_cards_without_shortcuts(monkeypatch):
    monkeypatch.setenv("UI_PREVIEW", "true")
    original = Backend.diagnosis

    def diagnose(self, tables, brand):
        result = original(self, tables, brand)
        result["review_flags"] = [
            {"kind": "contract_clause", "clause_type": "광고·판촉비 분담",
             "issue": "점주 확인 조항: 광고·판촉비 분담", "explanation": "검토할 조항",
             "priority": 2, "priority_label": "확인 권장", "quote": "광고 비용 분담"},
            {"kind": "contract_clause", "clause_type": "계약 해지·갱신",
             "issue": "점주 확인 조항: 계약 해지·갱신", "explanation": "먼저 검토할 조항",
             "priority": 1, "priority_label": "우선 확인", "quote": "계약 해지 조건"},
            {"kind": "related_party_transaction", "related_party": "테스트 거래처",
             "relationship": "지배기업", "transaction_type": "매출", "amount": "100",
             "evidence": "매출 100", "priority": 2, "priority_label": "확인 권장"},
        ]
        return result

    monkeypatch.setattr(Backend, "diagnosis", diagnose)
    at = AppTest.from_file(str(Path(app.__file__)), default_timeout=30).run()
    at.button(key="ui_brand_" + hashlib.sha256("데모 카페".encode()).hexdigest()[:20]).click().run()
    assert not at.exception
    rendered = "\n".join(m.value for m in at.markdown)
    assert 'fc-document-priority' not in rendered
    assert 'href="#finding-' not in rendered
    assert rendered.index("당기 / 전기") < rendered.index('id="finding-1"')
    assert '<span class="fc-finding-index">3.1</span> 계약 해지·갱신' in rendered
    assert '<span class="fc-finding-index">3.2</span> 광고·판촉비 분담' in rendered
    assert [exp.label for exp in at.expander].count("문서·거래 용어 알아보기") == 1
    assert not any(exp.label == "거래 용어 알아보기" for exp in at.expander)
    assert rendered.count("당기 / 전기") == 1


def test_simulation_chart_distinguishes_long_term_and_unrecoverable(monkeypatch):
    from contextlib import nullcontext
    import pandas as pd

    charts, captions, rendered, messages = [], [], [], []
    monkeypatch.setattr(app.st, "container", lambda **_: nullcontext())
    monkeypatch.setattr(app.st, "markdown", lambda text, **_: rendered.append(text))
    monkeypatch.setattr(app.st, "caption", lambda text: captions.append(text))
    monkeypatch.setattr(app.st, "altair_chart", lambda chart, **_: charts.append(chart))
    monkeypatch.setattr(app.st, "info", lambda text: messages.append(text))

    # The rounded display may be 60.0 even though the original period was
    # just over 60 months. The chart must use the supplied backend status.
    frame = pd.DataFrame([
        {"scenario": "보수", "monthly_net_profit": 66.3, "payback_months": 245.8, "status": "long_term"},
        {"scenario": "평균", "monthly_net_profit": 100, "payback_months": 60.0, "status": "long_term"},
        {"scenario": "낙관", "monthly_net_profit": 200, "payback_months": 54.6, "status": "recoverable"},
        {"scenario": "손실", "monthly_net_profit": -1, "payback_months": float("nan"), "status": "unrecoverable"},
    ])
    app.show_simulation({"payback_df": frame})
    assert len(charts) == 1
    data = charts[0].data
    assert data["시나리오"].tolist() == ["보수", "평균", "낙관"]
    assert data["회수 기간"].tolist() == [245.8, 60.0, 54.6]
    assert data["회수 판단"].tolist() == [
        app.STATUS_LABELS["long_term"], app.STATUS_LABELS["long_term"], app.STATUS_LABELS["recoverable"]
    ]
    color = charts[0].to_dict()["layer"][0]["encoding"]["color"]
    assert color["condition"]["test"]["equal"] == app.STATUS_LABELS["long_term"]
    assert color["condition"]["value"] == "#a07840"
    assert color["value"] == "#315c88"
    assert any("60개월 초과" in caption and "0 이하" in caption for caption in captions)
    assert any("회수 불가" in value for value in rendered)
    assert not messages

    charts.clear()
    app.show_simulation({"payback_df": frame[frame["status"] == "unrecoverable"]})
    assert not charts
    assert messages and "표시 가능한 회수 기간이 없습니다" in messages[-1]
