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
    assert len(at.session_state["simulation_errors"]) == 2
    assert at.session_state["simulation_result"] is None
    assert at.session_state["report_result"] is None
    assert at.session_state["brand_diagnosis"] is not None
    assert any("보증금" in e.value for e in at.error)
    assert any("금리" in e.value for e in at.error)
