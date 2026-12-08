from __future__ import annotations

from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

import franchise_checkup.app as app_module
import franchise_checkup.pipeline as pipeline
import llm_client
from franchise_checkup.app import format_percent, get_upload_signature
from franchise_checkup.data_loader import CSV_NAMES
from franchise_checkup.llm_tasks import DISCLAIMER, FALLBACK_REPORT_HEADLINE


APP_PATH = Path(app_module.__file__).resolve()


def visible_text(at: AppTest) -> str:
    """AppTest 화면에 표시된 주요 텍스트를 하나의 문자열로 모은다."""
    element_names = (
        "title",
        "header",
        "subheader",
        "markdown",
        "caption",
        "text",
        "info",
        "warning",
        "error",
        "success",
    )
    values: list[str] = []

    for element_name in element_names:
        for element in getattr(at, element_name):
            values.append(str(element.value))

    return "\n".join(values)


def test_initial_screen_requests_csv_upload() -> None:
    """업로드 전에는 필수 CSV 안내를 표시하고 앱 오류가 발생하지 않는다."""
    at = AppTest.from_file(str(APP_PATH), default_timeout=10).run()

    assert not at.exception
    assert "필수 CSV 파일 5종" in visible_text(at)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (12.345, "12.3%"),
        (0, "0.0%"),
        (None, "확인 필요"),
        ("not-a-number", "확인 필요"),
        (float("nan"), "확인 필요"),
        (float("inf"), "확인 필요"),
    ],
)
def test_format_percent(value: object, expected: str) -> None:
    """백분율 표시 함수가 정상 숫자와 잘못된 값을 구분한다."""
    assert format_percent(value) == expected


def test_upload_signature_is_order_independent_and_content_sensitive() -> None:
    """파일 순서에는 영향받지 않고 파일 내용 변경은 감지한다."""
    file_a = SimpleNamespace(name="a.csv", getvalue=lambda: b"a,1")
    file_b = SimpleNamespace(name="b.csv", getvalue=lambda: b"b,2")
    changed_a = SimpleNamespace(name="a.csv", getvalue=lambda: b"a,changed")

    assert get_upload_signature([file_a, file_b]) == get_upload_signature(
        [file_b, file_a]
    )
    assert get_upload_signature([file_a, file_b]) != get_upload_signature(
        [changed_a, file_b]
    )


def test_personal_report_button_fallback_retry_and_reuse(monkeypatch) -> None:
    uploads = []
    for name in CSV_NAMES:
        file = BytesIO((APP_PATH.parents[1] / "data" / name).read_bytes())
        file.name = name
        uploads.append(file)
    monkeypatch.setattr(st.sidebar, "file_uploader", lambda *args, **kwargs: uploads)
    report_calls = []
    diagnosis_calls = []

    def call(prompt):
        if prompt.startswith("<personalized_report>"):
            report_calls.append(prompt)
            if len(report_calls) == 1:
                raise llm_client.LLMCallError("API 장애")
        else:
            diagnosis_calls.append(prompt)
        return llm_client._mock_llm_call(prompt)

    monkeypatch.setattr(llm_client, "llm_call", call)
    monkeypatch.setattr(pipeline, "llm_call", call)
    at = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    assert not at.exception
    assert not report_calls
    initial_diagnosis_calls = len(diagnosis_calls)
    assert initial_diagnosis_calls > 0
    assert at.session_state["simulation_result"]["ok"]
    at.button(key="generate_personal_report").click().run()
    assert not at.exception
    assert FALLBACK_REPORT_HEADLINE in visible_text(at)
    assert at.session_state["personal_report_result"]["status"] == "fallback"
    assert DISCLAIMER in visible_text(at)
    assert len(report_calls) == 1

    at.button(key="generate_personal_report").click().run()
    assert not at.exception
    assert "[MOCK] 입력 조건" in visible_text(at)
    assert "입력 대출금 5,000만 원, 연 금리 5%, 계산된 월 이자 약 20.83만 원" in visible_text(at)
    report = at.session_state["personal_report_result"]["report"]
    assert visible_text(at).count("**본사에 확인할 질문**") == len(report["review_items"])
    assert at.session_state["personal_report_result"]["status"] == "mock"
    assert DISCLAIMER in visible_text(at)
    assert len(report_calls) == 2
    assert '"monthly_interest":' in report_calls[-1]
    assert '"total_investment":' in report_calls[-1]
    assert '"status":' in report_calls[-1]

    at.run()
    assert at.button(key="generate_personal_report").disabled
    assert len(report_calls) == 2

    loan_rate = next(widget for widget in at.number_input if "대출 금리" in widget.label)
    loan_rate.set_value(7.0).run()
    assert not at.exception
    assert "[MOCK] 입력 조건" not in visible_text(at)
    assert len(report_calls) == 2
    assert len(diagnosis_calls) == initial_diagnosis_calls

    def fail_simulation(*args, **kwargs):
        raise ValueError("시뮬레이션 입력 오류")

    monkeypatch.setattr(pipeline, "simulate_payback", fail_simulation)
    loan_rate = next(widget for widget in at.number_input if "대출 금리" in widget.label)
    loan_rate.set_value(8.0).run()
    assert not at.session_state["simulation_result"]["ok"]
    at.button(key="generate_personal_report").click().run()
    assert not at.exception
    assert "투자 회수 기간을 산출하지 못해" in visible_text(at)
    assert at.session_state["personal_report_result"]["status"] == "fallback"
    assert len(report_calls) == 2
