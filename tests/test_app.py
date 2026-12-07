"""Native widget tests using explicit UI preview; no actual API calls."""
from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest
from franchise_checkup import app
from franchise_checkup.ui_backend import Backend

APP_PATH = Path(app.__file__).resolve()


def key(brand, prefix):
    digest = hashlib.sha256(brand.encode()).hexdigest()
    return prefix + digest[:20 if prefix == "ui_brand_" else 12]


def visible_text(at):
    return "\n".join(str(e.value) for kind in ("title", "header", "subheader", "markdown", "caption", "text", "info", "warning", "error", "success") for e in getattr(at, kind))


def check(at):
    assert not at.exception
    return at


@pytest.fixture
def ui(monkeypatch):
    monkeypatch.setenv("UI_PREVIEW", "true")
    return check(AppTest.from_file(str(APP_PATH), default_timeout=20).run())


@pytest.mark.parametrize("value,expected", [(12.345, "12.3%"), (0, "0.0%"), (None, "확인 필요"), ("bad", "확인 필요"), (float("nan"), "확인 필요"), (float("inf"), "확인 필요")])
def test_format_percent(value, expected):
    assert app.format_percent(value) == expected


def test_initial_screen_brand_search_no_upload(ui):
    assert "브랜드 탐색" in visible_text(ui)
    assert "UI PREVIEW" in visible_text(ui)
    assert ui.session_state["brand_diagnosis"] is None
    check(ui.text_input(key="ui_brand_query").set_value("피자").run())
    assert "검색 결과 1개" in visible_text(ui)


def test_native_ui_flow_and_call_counts(ui, monkeypatch):
    calls = {"diagnosis": 0, "simulation": 0, "report": 0}
    for name in calls:
        original = getattr(Backend, name)
        def wrapped(self, *args, _name=name, _fn=original, **kwargs):
            calls[_name] += 1
            return _fn(self, *args, **kwargs)
        monkeypatch.setattr(Backend, name, wrapped)
    check(ui.button(key=key("데모 카페", "ui_brand_")).click().run())
    assert calls == {"diagnosis": 1, "simulation": 0, "report": 0}
    check(ui.button(key="ui_next_simulation").click().run())
    assert calls == {"diagnosis": 1, "simulation": 1, "report": 0}
    check(ui.button(key="ui_generate_report").click().run())
    assert calls["report"] == 1 and ui.session_state["report_status"] == "mock"
    check(ui.button(key="ui_generate_report").click().run())
    assert calls["report"] == 1
    check(ui.number_input(key=key("데모 카페", "ui_invest_") + "_loan_rate").set_value(7.0).run())
    assert calls == {"diagnosis": 1, "simulation": 2, "report": 1}
    assert ui.session_state["report_result"] is None
    check(ui.button(key="ui_go_diagnosis").click().run())
    check(ui.button(key="ui_next_simulation").click().run())
    assert calls == {"diagnosis": 1, "simulation": 2, "report": 1}
    assert ui.number_input(key=key("데모 카페", "ui_invest_") + "_loan_rate").value == 7.0
    check(ui.button(key="ui_go_explore").click().run())
    check(ui.button(key=key("데모 미매핑", "ui_brand_")).click().run())
    assert calls == {"diagnosis": 2, "simulation": 2, "report": 1}
    assert "판정 불가" in visible_text(ui)
    assert ui.session_state["simulation_result"] is None


def test_data_load_failure_recoverable(monkeypatch):
    monkeypatch.setenv("UI_PREVIEW", "true")
    def fail(self, root):
        raise FileNotFoundError("private internal detail")
    monkeypatch.setattr(Backend, "load", fail)
    at = check(AppTest.from_file(str(APP_PATH), default_timeout=20).run())
    assert "분석 자료를 불러오지 못했습니다" in visible_text(at)
    assert "private internal detail" not in visible_text(at)


def test_missing_or_wrong_year_benchmark_suppresses_grade():
    signal = {"item": "부채비율", "level": "높음", "benchmark": {"status": "available", "reference_year": 2024, "value": 100, "industry_code": "G46", "mapping_status": "confirmed"}}
    assert app.benchmark_view(signal, 2025)[1] == "판정 불가"
    signal["benchmark"]["reference_year"] = 2025
    assert app.benchmark_view(signal, 2025)[1] == "높음"
    assert app.benchmark_view({"item": "부채비율", "level": "위험"}, 2025)[1] == "판정 불가"


def test_payback_missing_and_rounded_boundary():
    assert app.describe_payback(float("nan"), True, -10).startswith("회수 불가")
    assert app.describe_payback(float("nan"), True, None) == "회수 기간 확인 필요"
    assert app.describe_payback(60.0, True, 100).startswith("회수 불확실")
