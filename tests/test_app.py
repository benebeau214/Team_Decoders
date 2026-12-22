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


def test_supported_brand_logos_are_bundled():
    expected = {
        "공차", "컴포즈커피", "도미노피자", "투썸플레이스", "이디야커피",
        "메가MGC커피", "빽다방", "카페베네", "명륜진사갈비",
    }
    assert set(app.BRAND_LOGOS) == expected
    for brand in expected:
        path = app.brand_logo_path(brand)
        assert path is not None
        assert path.is_file()


def test_unknown_brand_uses_logo_fallback():
    assert app.brand_logo_path("데모 카페") is None


def test_diagnosis_summary_turns_comparison_into_follow_up_action():
    signals = {
        "부채비율": {
            "item": "부채비율", "level": "보통", "value": 248.49,
            "reason": "부채비율은 248.49%로, 업종 종합값 104.50%보다 높습니다.",
        }
    }
    rendered = app.diagnosis_summary_html(signals, {})
    assert "다음 확인:" in rendered
    assert "최근 3개년 부채비율 추이" in rendered
    assert "단기차입금" in rendered
    assert "영업현금흐름" in rendered


def test_operating_loss_summary_asks_for_loss_cause_and_plan():
    guidance = app.signal_summary_guidance({"item": "영업이익률", "level": "높음", "value": -3.2})
    assert "영업손실" in guidance
    assert "적자 원인" in guidance
    assert "수익성 개선 계획" in guidance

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
    at.text_input(key="ui_invest_"+digest[:12]+"_monthly_rent_text").set_value("-100")
    at.number_input(key="ui_invest_"+digest[:12]+"_loan_rate").set_value(150.0)
    at.run()
    assert not at.exception
    assert at.text_input(key="ui_invest_"+digest[:12]+"_monthly_rent_text").value == "0"
    assert len(at.session_state["simulation_errors"]) == 1
    assert at.session_state["simulation_result"] is None
    assert at.session_state["report_result"] is None
    assert at.session_state["brand_diagnosis"] is not None
    assert not any("월 임대료" in e.value for e in at.error)
    assert any("금리" in e.value for e in at.error)


def test_investment_number_inputs_stop_at_zero(monkeypatch):
    monkeypatch.setenv("UI_PREVIEW", "true")
    at = AppTest.from_file(str(Path(app.__file__)), default_timeout=30).run()
    digest = hashlib.sha256("데모 카페".encode()).hexdigest()
    at.button(key="ui_brand_"+digest[:20]).click().run()
    at.button(key="ui_next_simulation").click().run()

    for field in ("monthly_rent", "key_money", "loan_amount"):
        widget = at.text_input(key="ui_invest_"+digest[:12]+"_"+field+"_text")
        widget.set_value("-1")
    rate = at.number_input(key="ui_invest_"+digest[:12]+"_loan_rate")
    assert rate.min == 0.0
    rate.set_value(-1.0)

    at.run()
    assert not at.exception
    for field in ("monthly_rent", "key_money", "loan_amount"):
        assert at.text_input(key="ui_invest_"+digest[:12]+"_"+field+"_text").value == "0"
    assert at.number_input(key="ui_invest_"+digest[:12]+"_loan_rate").value == 0.0


@pytest.mark.parametrize("raw,expected", [
    ("3000", 3000), ("3,000", 3000), ("0", 0), ("-100", 0),
    ("", None), ("3.5", None), ("30,00", None), ("abc", None),
])
def test_parse_whole_amount(raw, expected):
    assert app.parse_amount_input(raw) == expected


def test_amount_format_and_logo_navigation(monkeypatch):
    monkeypatch.setenv("UI_PREVIEW", "true")
    monkeypatch.setattr(Backend, "regions", lambda self, tables: ["경기도", "서울특별시"])
    at = AppTest.from_file(str(Path(app.__file__)), default_timeout=30).run()
    digest = hashlib.sha256("데모 카페".encode()).hexdigest()
    at.button(key="ui_brand_"+digest[:20]).click().run()
    at.button(key="ui_next_simulation").click().run()
    at.text_input(key="ui_invest_"+digest[:12]+"_monthly_rent_text").set_value("300").run()
    assert not at.exception
    assert at.text_input(key="ui_invest_"+digest[:12]+"_monthly_rent_text").value == "300"
    assert at.session_state["user_input"]["monthly_rent"] == 300
    assert at.session_state["user_input"]["region"] == "서울특별시"
    at.text_input(key="ui_invest_"+digest[:12]+"_monthly_rent_text").set_value("3.5").run()
    assert not at.exception
    assert at.session_state["simulation_result"] is None
    assert any("정수 금액" in error.value for error in at.error)
    at.button(key="ui_logo_home").click().run()
    assert not at.exception and at.session_state["current_view"] == "explore"


def test_report_retry_button_is_available_once_on_fallback(monkeypatch):
    monkeypatch.setenv("UI_PREVIEW", "true")
    original = Backend.report
    calls = []
    def fallback_once(self, *args):
        result = original(self, *args)
        calls.append(1)
        return {**result, "status": "fallback"} if len(calls) == 1 else result
    monkeypatch.setattr(Backend, "report", fallback_once)
    at = AppTest.from_file(str(Path(app.__file__)), default_timeout=30).run()
    digest = hashlib.sha256("데모 카페".encode()).hexdigest()
    at.button(key="ui_brand_"+digest[:20]).click().run()
    at.button(key="ui_next_simulation").click().run()
    at.button(key="ui_generate_report").click().run()
    assert not at.exception
    assert at.session_state["report_status"] == "fallback"
    assert len([b for b in at.button if b.key == "ui_generate_report"]) == 1
    at.button(key="ui_generate_report").click().run()
    assert not at.exception and at.session_state["report_status"] == "mock"
    assert len(calls) == 2


def test_contract_history_keeps_missing_and_duplicate_years_unknown():
    import pandas as pd
    source = pd.DataFrame([
        {"brand": "A", "year": 2023, "stores_begin": 100, "contract_terminated": 3, "contract_ended": 2},
        {"brand": "A", "year": 2025, "stores_begin": 120, "contract_terminated": 1, "contract_ended": 2},
        {"brand": "A", "year": 2025, "stores_begin": 130, "contract_terminated": 2, "contract_ended": 3},
        {"brand": "B", "year": 2024, "stores_begin": 999, "contract_terminated": 1, "contract_ended": 1},
        {"brand": "A", "year": 2026, "stores_begin": 999, "contract_terminated": 1, "contract_ended": 1},
    ])
    result = app.contract_history(source, "A", 2025)
    assert result["연도"].tolist() == ["2023", "2024", "2025"]
    assert result["연초 가맹점 수"].iloc[0] == 100
    assert result["해지·종료 비율"].iloc[0] == 5
    assert result.iloc[1:][["연초 가맹점 수", "해지·종료 비율"]].isna().all().all()


def test_not_applicable_is_not_missing_data():
    signal = {"item": "부채비율", "value": None, "level": "해당 없음", "reason": "자본총계가 0 이하입니다."}
    assert app.benchmark_view(signal, 2024)[1] == "해당 없음"
    assert "판정용 비교 기준 확인 필요" not in app.signal_html(signal, 2024)


def test_structured_report_rendering(monkeypatch):
    monkeypatch.setenv("UI_PREVIEW", "true")
    factor = "회수 대상 투자비와 대출금의 비중에 따라 장기 회수 기간과 상환 부담을 어떻게 확인해야 할까요?"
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
    monkeypatch.setattr(app.st, "radio", lambda *args, **kwargs: args[1][0])

    # The rounded display may be 60.0 even though the original period was
    # just over 60 months. The chart must use the supplied backend status.
    frame = pd.DataFrame([
        {"scenario": "보수", "monthly_cash_flow": 66.3, "payback_months": 1108.0, "status": "long_term"},
        {"scenario": "평균", "monthly_cash_flow": 100, "payback_months": 60.0, "status": "long_term"},
        {"scenario": "낙관", "monthly_cash_flow": 200, "payback_months": 54.6, "status": "recoverable"},
        {"scenario": "손실", "monthly_cash_flow": -1, "payback_months": float("nan"), "status": "unrecoverable"},
    ])
    app.show_simulation({"payback_df": frame})
    assert len(charts) == 1
    data = charts[0].data
    assert data["시나리오"].tolist() == ["보수", "평균", "낙관", "손실"]
    assert data["회수 기간"].iloc[:3].tolist() == [1108.0, 60.0, 54.6]
    assert data["막대 길이"].iloc[:3].tolist() == [60.0, 60.0, 54.6]
    assert pd.isna(data["막대 길이"].iloc[3])
    assert data["표시 위치"].tolist() == [60.0, 60.0, 54.6, 0.0]
    assert data["표시"].tolist() == ["1,108.0개월 · 초과", "60.0개월 · 초과", "54.6개월", "회수 불가"]
    assert data["회수 판단"].tolist() == [
        app.STATUS_LABELS["long_term"], app.STATUS_LABELS["long_term"],
        app.STATUS_LABELS["recoverable"], app.STATUS_LABELS["unrecoverable"]
    ]
    spec = charts[0].to_dict()
    bars, threshold, overflow, labels = spec["layer"]
    assert bars["encoding"]["x"]["field"] == "막대 길이"
    assert bars["encoding"]["x"]["scale"]["domain"] == [0, 99.0]
    assert "isValid" in bars["transform"][0]["filter"]
    assert threshold["mark"]["type"] == "rule"
    assert threshold["encoding"]["x"]["field"] == "기준선"
    assert overflow["mark"]["shape"] == "triangle-right"
    assert labels["encoding"]["x"]["field"] == "표시 위치"
    color = bars["encoding"]["color"]
    assert color["condition"]["test"]["equal"] == app.STATUS_LABELS["long_term"]
    assert color["condition"]["value"] == "#a07840"
    assert color["value"] == "#315c88"
    assert any("60개월 기준" in caption and "기준 초과" in caption for caption in captions)
    assert any("회수 불가" in value for value in rendered)
    assert not messages
    html = "\n".join(rendered)
    assert html.count('fc-sim-card is-long-term') == 2
    assert 'fc-sim-card is-within' in html
    assert 'fc-sim-card is-unrecoverable' in html

    # The full-period view preserves actual relative lengths, the benchmark
    # and missing values; only the cap and overflow marker are removed.
    charts.clear()
    monkeypatch.setattr(app.st, "radio", lambda *args, **kwargs: "전체 기간")
    app.show_simulation({"payback_df": frame})
    assert len(charts) == 1
    data = charts[0].data
    assert data["막대 길이"].iloc[:3].tolist() == [1108.0, 60.0, 54.6]
    assert pd.isna(data["막대 길이"].iloc[3])
    assert data["표시 위치"].tolist() == [1108.0, 60.0, 54.6, 0.0]
    spec = charts[0].to_dict()
    bars, threshold, labels = spec["layer"]
    assert bars["encoding"]["x"]["scale"]["domain"][1] > 1108
    assert threshold["mark"]["type"] == "rule"
    assert data["기준선"].tolist() == [60, 60, 60, 60]
    assert labels["encoding"]["x"]["field"] == "표시 위치"

    charts.clear()
    app.show_simulation({"payback_df": frame[frame["status"] == "unrecoverable"]})
    assert not charts
    assert messages and "표시 가능한 회수 기간이 없습니다" in messages[-1]
