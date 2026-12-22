import json
import re
from html import unescape
from unittest.mock import Mock

import pandas as pd
import pytest

import llm_client
from llm_client import LLMCallError, llm_call as shared_mock_llm_call

from franchise_checkup.llm_tasks import (
    DISCLAIMER,
    FALLBACK_REPORT_HEADLINE,
    _analysis_prompt,
    _fallback_report,
    _json_safe,
    write_report,
    write_personalized_report,
    extract_related_party_deals,
    extract_unfavorable_clauses,
)


@pytest.fixture
def personal_inputs():
    diagnosis = {
        "year": 2024,
        "signals": [{"item": "부채비율", "level": "주의", "value": 250}],
        "review_flags": [],
    }
    simulation = {
        "ok": True,
        "payback_df": pd.DataFrame({
            "scenario": ["보수", "평균", "낙관"],
            "payback_months": [None, 75.5, 25.0],
            "status": ["unrecoverable", "long_term", "recoverable"],
        }),
        "avg_sales_info": {"value": 24000.0, "basis": "경기도"},
        "recovery_investment": 12000,
        "monthly_interest": 30.333333333333332,
        "errors": [],
    }
    conditions = {
        "brand": "테스트 브랜드",
        "region": "경기도",
        "monthly_rent": 300,
        "key_money": 2000,
        "loan_amount": 7000,
        "loan_rate": 5.2,
    }
    return diagnosis, simulation, conditions


@pytest.fixture
def personal_response():
    return {
        "summary": {"headline": "본사 공통 진단을 확인하세요.", "common_risks": ["부채비율 (주의)"]},
        "review_items": [{
            "category": "투자",
            "factor": "내 조건에서 투자금 회수를 어떻게 준비하나요?",
            "impact": "회수 기간에 맞춰 운영 자금을 계획하고 본사 재무 검토 사항이 출점 지원에 영향을 주는지 확인하세요.",
            "evidence": "경기도 선택, 부채비율 (주의), 평균 시나리오 75.5개월",
            "questions": ["회수 기간 동안 운영 자금은 어떻게 확보하나요?"],
        }],
        "disclaimer": DISCLAIMER,
    }


def test_personal_report_schema_validation_and_prompt(personal_inputs, personal_response):
    llm = Mock(return_value=json.dumps(personal_response))
    assert write_personalized_report(*personal_inputs, llm) == {
        "status": "success", "report": personal_response
    }
    llm.assert_called_once()
    prompt = llm.call_args.args[0]
    payload = prompt.split("<analysis_data>", 1)[1].removesuffix("</analysis_data>")
    data = json.loads(unescape(payload))
    assert data["user_input"] == {**personal_inputs[2], "user_type": "예비"}
    assert [row["payback_months"] for row in data["scenarios"]] == [None, 75.5, 25.0]
    assert [row["status"] for row in data["scenarios"]] == ["unrecoverable", "long_term", "recoverable"]
    for key in ("avg_sales_info", "recovery_investment", "monthly_interest"):
        assert data[key] == personal_inputs[1][key]
    assert data["display_values"]["monthly_interest"] == "30.33"
    assert data["display_values"]["recovery_investment"] == "12,000"
    assert data["uncertain_months"] == 60
    assert "unrecoverable은 회수 불가" in prompt
    assert "long_term은 uncertain_months 기준 초과" in prompt
    assert data["signals"] == personal_inputs[0]["signals"]
    assert "단순 파생 계산도 허용합니다" in prompt
    assert "어떤 제공값을 이용했는지" in prompt
    assert "질문형 제목" in prompt
    assert "category 허용값: 재무, 투자, 계약, 문서" in prompt
    assert "개인의 투자 조건이나 회수 시나리오와 연결" in prompt
    assert "항목 수를 임의로 줄이지 말고" in prompt
    assert "확인할 가치가 있는 내용은 누락하지 마세요" in prompt
    assert "summary.common_risks에는 입력의 common_risks 목록을 그대로" in prompt
    assert "대출 부담·월 이자·장기 회수 기간이 같은 자금 계획" in prompt
    assert "본사의 재무 건전성은 사용자의 대출을 대신 상환하거나" in prompt
    assert "각각 독립적으로 확인해야 할 위험과 의사결정 조건" in prompt
    assert "보수·평균·낙관 시나리오는 각각 별도 항목으로 만들지 말고" in prompt
    assert "계약 해지·종료율과 해지 사유·위약금·종료 조건" in prompt
    assert "확인 행동이 다른 계약 쟁점은 별도 항목으로 유지" in prompt
    assert "추출 성공·실패·제외 건수·오류 건수" in prompt
    assert "evidence_ids" in prompt
    assert "evidence 문자열을 직접 작성하지 마세요" in prompt
    assert "사용자용 문장에는 절대로 쓰지 마세요" in prompt
    assert data["evidence_facts"]


def test_personal_report_supplies_investment_composition_and_rate_guidance(
    personal_inputs, personal_response
):
    personal_inputs[1]["startup_cost"] = 10000
    llm = Mock(return_value=json.dumps(personal_response))
    result = write_personalized_report(*personal_inputs, llm)
    assert result["status"] == "success"
    prompt = llm.call_args.args[0]
    instructions, payload = prompt.split("<analysis_data>", 1)
    data = json.loads(unescape(payload.removesuffix("</analysis_data>")))
    assert data["startup_cost"] == 10000
    assert data["recovery_investment"] == 12000
    assert data["user_input"]["loan_amount"] == 7000
    facts = list(data["evidence_facts"].values())
    assert "공시 창업비용: 10,000만 원" in facts
    assert any(
        "계산된 회수 대상 투자비: 12,000만 원" in fact
        and "공시 창업비용 + 입력 권리금" in fact
        and "대출금은 자금 조달 수단이므로 별도 가산하지 않음" in fact
        for fact in facts
    )
    assert "대출금은 회수 대상 투자비의 조달 수단으로 별도 가산하지 않으며" in instructions
    assert "월 임대료와 대출금·금리에 따른 월 이자가 월 현금흐름에서 차감" in instructions
    assert "비교 기준이 제공되지 않으면 높거나 낮다고 평가하지 말고" in instructions
    assert "폐업률이나 창업 실패율로 해석하지 마세요" in instructions


def test_personal_report_materializes_selected_evidence_ids(
    personal_inputs, personal_response
):
    captured = {}

    def llm(prompt):
        payload = prompt.split("<analysis_data>", 1)[1].removesuffix("</analysis_data>")
        data = json.loads(unescape(payload))
        captured["data"] = data
        fact_id = next(iter(data["evidence_facts"]))
        response = {
            **personal_response,
            "summary": {
                **personal_response["summary"],
                "common_risks": data["common_risks"],
            },
            "review_items": [{
                key: value
                for key, value in personal_response["review_items"][0].items()
                if key != "evidence"
            } | {"evidence_ids": [fact_id]}],
        }
        return json.dumps(response, ensure_ascii=False)

    result = write_personalized_report(*personal_inputs, llm)

    fact_id = next(iter(captured["data"]["evidence_facts"]))
    assert result["status"] == "success"
    assert result["report"]["review_items"][0]["evidence"] == (
        captured["data"]["evidence_facts"][fact_id]
    )
    assert "evidence_ids" not in result["report"]["review_items"][0]


def test_personal_report_removes_evidence_ids_from_user_narrative(
    personal_inputs, personal_response
):
    def llm(prompt):
        payload = prompt.split("<analysis_data>", 1)[1].removesuffix("</analysis_data>")
        data = json.loads(unescape(payload))
        fact_ids = list(data["evidence_facts"])[:3]
        return json.dumps({
            "summary": {
                "headline": "투자 조건을 확인하세요 (F001, F002).",
                "common_risks": data["common_risks"],
            },
            "review_items": [{
                "category": "투자",
                "factor": "회수 계획을 어떻게 세울까요? [F001/F002]",
                "impact": "세 시나리오를 비교해야 합니다 (F001, F002, F003).",
                "evidence_ids": fact_ids,
                "questions": ["운영자금을 확보했나요? 근거 ID F003"],
            }],
            "disclaimer": DISCLAIMER,
        }, ensure_ascii=False)

    result = write_personalized_report(*personal_inputs, llm)

    assert result["status"] == "success"
    report = result["report"]
    assert not re.search(r"F\d{3}", report["summary"]["headline"])
    item = report["review_items"][0]
    assert not re.search(r"F\d{3}", item["factor"])
    assert not re.search(r"F\d{3}", item["impact"])
    assert not re.search(r"F\d{3}", " ".join(item["questions"]))
    assert item["evidence"]


def test_personal_report_formats_financial_values_and_explains_review_level(
    personal_inputs, personal_response
):
    personal_inputs[0]["signals"] = [
        {"item": "부채비율", "level": "낮음", "value": 22.82780832638173},
        {"item": "영업이익률", "level": "높음", "value": -7.56230396125144},
        {"item": "자본잠식", "level": "낮음", "value": "정상"},
    ]

    def llm(prompt):
        payload = prompt.split("<analysis_data>", 1)[1].removesuffix("</analysis_data>")
        data = json.loads(unescape(payload))
        signal_ids = [
            fact_id
            for fact_id, text in data["evidence_facts"].items()
            if "부채비율" in text or "영업이익률" in text or "자본 상태" in text
        ]
        return json.dumps({
            **personal_response,
            "summary": {
                **personal_response["summary"],
                "common_risks": data["common_risks"],
            },
            "review_items": [{
                "category": "재무",
                "factor": "본사 재무 상태에서 무엇을 확인해야 하나요?",
                "impact": (
                    "부채비율은 22.83%이고 영업이익률은 -7.56%로 영업손실입니다. "
                    "자본 상태는 정상이며 검토 필요도 높은 항목의 개선 계획을 확인하세요."
                ),
                "evidence_ids": signal_ids,
                "questions": ["최근 손실의 원인과 개선 계획을 확인했나요?"],
            }],
        }, ensure_ascii=False)

    result = write_personalized_report(*personal_inputs, llm)

    assert result["status"] == "success"
    report = result["report"]
    impact = report["review_items"][0]["impact"]
    evidence = report["review_items"][0]["evidence"]
    assert "부채비율은 22.83%" in impact
    assert "영업이익률은 -7.56%" in impact
    assert "부채비율: 22.83% · 검토 필요도 낮음" in evidence
    assert "영업이익률: -7.56% · 영업손실 · 검토 필요도 높음" in evidence
    assert "자본 상태: 정상 · 검토 필요도 낮음" in evidence
    assert "22.82780832638173" not in evidence
    assert report["summary"]["common_risks"] == [
        "영업이익률: -7.56% · 영업손실 · 검토 필요도 높음"
    ]


def test_personal_report_materializes_ids_returned_under_evidence_alias(
    personal_inputs, personal_response
):
    captured = {}

    def llm(prompt):
        payload = prompt.split("<analysis_data>", 1)[1].removesuffix("</analysis_data>")
        data = json.loads(unescape(payload))
        captured["facts"] = data["evidence_facts"]
        fact_ids = list(data["evidence_facts"])[:2]
        source = personal_response["review_items"][0]
        return json.dumps({
            **personal_response,
            "review_items": [{
                **source,
                "evidence": ", ".join(fact_ids),
            }],
        }, ensure_ascii=False)

    result = write_personalized_report(*personal_inputs, llm)

    item = result["report"]["review_items"][0]
    assert result["status"] == "success"
    assert not any(fact_id in item["evidence"] for fact_id in captured["facts"])
    assert item["evidence"].split("\n\n") == [
        captured["facts"][fact_id] for fact_id in list(captured["facts"])[:2]
    ]


def test_personal_report_preserves_all_titles_without_category_grouping(
    personal_inputs, personal_response
):
    expected_titles = [
        "손실이 이어질 때 운영자금은 얼마나 버틸 수 있나요?",
        "장기 회수 부담과 계약 종료 조건을 함께 확인했나요?",
        "대출 상환 중 본사 지원이 필요한 시점은 언제인가요?",
        "네 번째 후순위 항목인가요?",
    ]

    def llm(prompt):
        payload = prompt.split("<analysis_data>", 1)[1].removesuffix("</analysis_data>")
        data = json.loads(unescape(payload))
        fact_ids = list(data["evidence_facts"])[:2]
        factors = expected_titles
        return json.dumps({
            "summary": {"headline": "우선 확인 순서입니다.", "common_risks": []},
            "review_items": [
                {
                    "category": "투자" if index != 1 else "계약",
                    "factor": factor,
                    "impact": f"서로 다른 근거를 연결한 {index + 1}번째 해설입니다.",
                    "evidence_ids": fact_ids,
                    "questions": [f"{index + 1}번째 확인 질문인가요?"],
                }
                for index, factor in enumerate(factors)
            ],
            "disclaimer": DISCLAIMER,
        }, ensure_ascii=False)

    result = write_personalized_report(*personal_inputs, llm)

    assert result["status"] == "success"
    assert [item["factor"] for item in result["report"]["review_items"]] == expected_titles
    assert len(result["report"]["summary"]["common_risks"]) == 1
    assert "부채비율: 250%" in result["report"]["summary"]["common_risks"][0]


def test_personal_report_hides_internal_extraction_counts_and_process_items(
    personal_inputs, personal_response
):
    personal_inputs[0]["review_flags"] = [
        {
            "issue": "원문 근거가 확인되지 않아 제외된 추출 결과",
            "evidence": "제외 건수: 3",
        },
        {
            "issue": "점주 확인 조항: 계약 해지",
            "evidence": "계약 해지 사유와 비용을 원문에서 확인해야 합니다.",
        },
    ]
    captured = {}

    def llm(prompt):
        payload = prompt.split("<analysis_data>", 1)[1].removesuffix("</analysis_data>")
        data = json.loads(unescape(payload))
        captured["data"] = data
        fact_id = next(
            fact_id
            for fact_id, text in data["evidence_facts"].items()
            if "계약 해지" in text
        )
        return json.dumps({
            "summary": {"headline": "확인 사항입니다.", "common_risks": []},
            "review_items": [
                {
                    "category": "문서",
                    "factor": "제외된 추출 결과 3건은 무엇인가요?",
                    "impact": "자동 분석 결과를 확인하세요.",
                    "evidence_ids": [fact_id],
                    "questions": ["제외 건수는 몇 건인가요?"],
                },
                {
                    "category": "계약",
                    "factor": "계약 해지 전에 어떤 비용을 확인해야 하나요?",
                    "impact": "계약 해지 사유와 비용을 원문에서 확인하세요.",
                    "evidence_ids": [fact_id],
                    "questions": ["중도 해지 비용은 얼마인가요?"],
                },
            ],
            "disclaimer": DISCLAIMER,
        }, ensure_ascii=False)

    result = write_personalized_report(*personal_inputs, llm)

    serialized = json.dumps(captured["data"], ensure_ascii=False)
    assert "제외 건수" not in serialized
    assert "원문 근거가 확인되지 않아 제외된 추출 결과" not in serialized
    assert [item["factor"] for item in result["report"]["review_items"]] == [
        "계약 해지 전에 어떤 비용을 확인해야 하나요?"
    ]


def test_personal_report_preserves_verified_contract_rate(personal_inputs, personal_response):
    personal_inputs[0]["review_flags"] = [{
        "issue": "계약 종료율 확인",
        "evidence": (
            "2025년 계약 해지·종료 비율은 3.10%입니다. "
            "공인 비교 기준이 없어 검토 필요도에는 반영하지 않았습니다."
        ),
    }]

    def llm(prompt):
        payload = prompt.split("<analysis_data>", 1)[1].removesuffix("</analysis_data>")
        data = json.loads(unescape(payload))
        fact_id = next(
            fact_id
            for fact_id, text in data["evidence_facts"].items()
            if "계약 종료율" in text
        )
        return json.dumps({
            **personal_response,
            "summary": {
                **personal_response["summary"],
                "common_risks": data["common_risks"],
            },
            "review_items": [{
                "category": "계약",
                "factor": "계약 전에 어떤 조항을 확인해야 하나요?",
                "impact": (
                    "2025년 계약 해지·종료 비율은 3.10%입니다. "
                    "계약 종료와 비용 부담 조건을 원문에서 확인하세요."
                ),
                "evidence_ids": [fact_id],
                "questions": ["계약 종료 사유와 비용을 확인했나요?"],
            }],
        }, ensure_ascii=False)

    result = write_personalized_report(*personal_inputs, llm)

    assert result["status"] == "success"
    impact = result["report"]["review_items"][0]["impact"]
    assert "2025년 계약 해지·종료 비율은 3.10%" in impact


def test_personal_report_allows_derived_numbers_outside_python_evidence(
    personal_inputs, personal_response
):
    def llm(prompt):
        payload = prompt.split("<analysis_data>", 1)[1].removesuffix("</analysis_data>")
        data = json.loads(unescape(payload))
        fact_id = next(iter(data["evidence_facts"]))
        response = {
            **personal_response,
            "summary": {
                **personal_response["summary"],
                "common_risks": data["common_risks"],
            },
            "review_items": [{
                **{
                    key: value
                    for key, value in personal_response["review_items"][0].items()
                    if key != "evidence"
                },
                "impact": "대출 비중 9.57%와 2가지 부담을 확인해야 합니다.",
                "evidence_ids": [fact_id],
            }],
        }
        return json.dumps(response, ensure_ascii=False)

    result = write_personalized_report(*personal_inputs, llm)

    assert result["status"] == "success"
    impact = result["report"]["review_items"][0]["impact"]
    assert "9.57%" in impact
    assert "2가지" in impact


def test_personal_report_corrects_only_misquoted_source_values(
    personal_inputs, personal_response
):
    def llm(prompt):
        payload = prompt.split("<analysis_data>", 1)[1].removesuffix("</analysis_data>")
        data = json.loads(unescape(payload))
        fact_id = next(iter(data["evidence_facts"]))
        return json.dumps({
            **personal_response,
            "summary": {
                **personal_response["summary"],
                "common_risks": data["common_risks"],
            },
            "review_items": [{
                "category": "투자",
                "factor": "내 조건에서 투자금 회수를 어떻게 준비하나요?",
                "impact": (
                    "대출금은 9,000만 원이고 연 금리는 9.9%입니다. "
                    "대출 비중은 새로 계산한 46.67%입니다. "
                    "평균 시나리오 회수기간은 50개월입니다."
                ),
                "evidence_ids": [fact_id],
                "questions": ["상환 계획을 확인했나요?"],
            }],
        }, ensure_ascii=False)

    result = write_personalized_report(*personal_inputs, llm)

    assert result["status"] == "success"
    impact = result["report"]["review_items"][0]["impact"]
    assert "대출금은 7,000만 원" in impact
    assert "연 금리는 5.2%" in impact
    assert "대출 비중은 새로 계산한 46.67%" in impact
    assert "평균 시나리오 회수기간은 75.5개월" in impact


def test_personal_report_replaces_unknown_evidence_id(personal_inputs, personal_response):
    def llm(prompt):
        payload = prompt.split("<analysis_data>", 1)[1].removesuffix("</analysis_data>")
        data = json.loads(unescape(payload))
        response = {
            **personal_response,
            "summary": {
                **personal_response["summary"],
                "common_risks": data["common_risks"],
            },
            "review_items": [{
                key: value
                for key, value in personal_response["review_items"][0].items()
                if key != "evidence"
            } | {"evidence_ids": ["F999"]}],
        }
        return json.dumps(response, ensure_ascii=False)

    result = write_personalized_report(*personal_inputs, llm)

    assert result["status"] == "success"
    assert "F999" not in str(result["report"])
    assert result["report"]["review_items"][0]["evidence"]


def test_personal_report_normalizes_minor_evidence_id_shape_differences(
    personal_inputs, personal_response
):
    def llm(prompt):
        payload = prompt.split("<analysis_data>", 1)[1].removesuffix("</analysis_data>")
        data = json.loads(unescape(payload))
        fact_id = next(iter(data["evidence_facts"]))
        source = personal_response["review_items"][0]
        return json.dumps({
            **personal_response,
            "summary": {
                **personal_response["summary"],
                "common_risks": data["common_risks"],
            },
            "review_items": [{
                "category": source["category"],
                "impact": source["impact"],
                "evidence": "LLM이 직접 작성한 근거는 사용하지 않음",
                "evidence_ids": fact_id,
                "questions": [],
            }],
        }, ensure_ascii=False)

    result = write_personalized_report(*personal_inputs, llm)

    assert result["status"] == "success"
    item = result["report"]["review_items"][0]
    assert item["evidence"] != "LLM이 직접 작성한 근거는 사용하지 않음"
    assert item["questions"]
    assert item["factor"].endswith("?")


def test_personal_report_preserves_new_diagnosis_levels(personal_inputs, personal_response):
    diagnosis = personal_inputs[0]
    diagnosis.update(
        overall_level="높음",
        overall_reason="영업손실이 발생했습니다.",
        signals=[
            {"item": "부채비율", "level": "보통"},
            {"item": "영업이익률", "level": "높음"},
            {"item": "자본 상태", "level": "자료 확인 필요"},
            {"item": "정상 지표", "level": "낮음"},
            {"item": "비대상 지표", "level": "해당 없음"},
        ],
    )
    common_risks = ["부채비율 (보통)", "영업이익률 (높음)", "자본 상태 (자료 확인 필요)"]
    personal_response["summary"]["common_risks"] = common_risks
    personal_response["review_items"][0]["evidence"] = (
        "경기도 선택, 영업이익률 (높음), 평균 시나리오 75.5개월"
    )
    llm = Mock(return_value=json.dumps(personal_response))
    result = write_personalized_report(*personal_inputs, llm)
    assert result == {"status": "success", "report": personal_response}
    prompt = llm.call_args.args[0]
    payload = prompt.split("<analysis_data>", 1)[1].removesuffix("</analysis_data>")
    data = json.loads(unescape(payload))
    assert data["overall_level"] == diagnosis["overall_level"]
    assert data["overall_reason"] == diagnosis["overall_reason"]
    fallback = write_personalized_report(*personal_inputs, Mock(side_effect=TimeoutError()))
    assert fallback["report"]["summary"]["common_risks"] == [
        "부채비율: 수치 확인 필요 · 검토 필요도 보통",
        "영업이익률: 수치 확인 필요 · 검토 필요도 높음",
        "자본 상태: 수치 확인 필요 · 검토 필요도 자료 확인 필요",
    ]


def test_personal_report_logs_numbers_absent_from_source(
    personal_inputs, personal_response, caplog
):
    personal_response["review_items"][0]["evidence"] = "회수 기간 9999개월"
    llm = Mock(return_value=json.dumps(personal_response, ensure_ascii=False))

    with caplog.at_level("WARNING"):
        result = write_personalized_report(*personal_inputs, llm)

    assert result["status"] == "fallback"
    assert "Personalized report contains unsupported payback months" in caplog.text
    assert "9999" in caplog.text


def test_personal_report_accepts_equivalent_money_unit(personal_inputs, personal_response):
    personal_response["review_items"][0]["evidence"] = "입력 대출금 7,000만 원"

    result = write_personalized_report(
        *personal_inputs,
        Mock(return_value=json.dumps(personal_response, ensure_ascii=False)),
    )

    assert result == {"status": "success", "report": personal_response}


def test_personal_report_accepts_compound_eok_and_manwon(personal_inputs, personal_response):
    personal_response["review_items"][0]["evidence"] = "계산된 회수 대상 투자비 1억 2,000만 원"

    result = write_personalized_report(
        *personal_inputs,
        Mock(return_value=json.dumps(personal_response, ensure_ascii=False)),
    )

    assert result == {"status": "success", "report": personal_response}


def test_personal_report_accepts_supplied_average_sales(personal_inputs, personal_response):
    personal_response["review_items"][0]["evidence"] = "지역 연평균 매출 24,000만 원"

    result = write_personalized_report(
        *personal_inputs,
        Mock(return_value=json.dumps(personal_response, ensure_ascii=False)),
    )

    assert result == {"status": "success", "report": personal_response}


def test_personal_report_accepts_supplied_monthly_profit(personal_inputs, personal_response):
    personal_inputs[1]["payback_df"]["monthly_cash_flow"] = [100.0, 200.5, 300.0]
    personal_response["review_items"][0]["evidence"] = "평균 월 예상 현금흐름 200.5만 원"

    result = write_personalized_report(
        *personal_inputs,
        Mock(return_value=json.dumps(personal_response, ensure_ascii=False)),
    )

    assert result == {"status": "success", "report": personal_response}


def test_personal_report_preserves_supplied_percentage(personal_inputs, personal_response):
    personal_response["review_items"][0]["evidence"] = "입력한 연 금리 5.2%"

    result = write_personalized_report(
        *personal_inputs,
        Mock(return_value=json.dumps(personal_response, ensure_ascii=False)),
    )

    assert result == {"status": "success", "report": personal_response}


def test_personal_report_replaces_derived_percentage(
    personal_inputs, personal_response, caplog
):
    personal_response["review_items"][0]["impact"] = "대출 비중이 46.7%입니다."

    with caplog.at_level("WARNING"):
        result = write_personalized_report(
            *personal_inputs,
            Mock(return_value=json.dumps(personal_response, ensure_ascii=False)),
        )

    assert result["status"] == "success"
    assert result["report"]["review_items"][0]["impact"] == (
        "대출 비중이 별도 산출하지 않은 비율입니다."
    )
    assert "Personalized report replaced unsupported percentage" in caplog.text
    assert "46.7%" in caplog.text


def test_personal_report_rejects_changed_money_unit(personal_inputs, personal_response):
    personal_response["review_items"][0]["evidence"] = "입력 대출금 7,000원"

    result = write_personalized_report(
        *personal_inputs,
        Mock(return_value=json.dumps(personal_response, ensure_ascii=False)),
    )

    assert result["status"] == "fallback"


def test_personal_report_replaces_internal_field_names(personal_inputs, personal_response):
    personal_response["review_items"][0]["impact"] = "uncertain_months 기준을 넘었습니다."

    result = write_personalized_report(
        *personal_inputs,
        Mock(return_value=json.dumps(personal_response, ensure_ascii=False)),
    )

    assert result["status"] == "success"
    assert "uncertain_months" not in str(result["report"])
    assert "장기 회수 기준을 넘었습니다" in str(result["report"])


def test_fallback_report_groups_repeated_contract_flags(personal_inputs):
    personal_inputs[0]["review_flags"] = [
        {"issue": "점주 확인 조항: 위약금", "quote": "중도 해지 시 위약금"},
        {"issue": "점주 확인 조항: 구매 강제", "quote": "지정 업체에서 구매"},
    ]

    result = write_personalized_report(
        *personal_inputs,
        Mock(side_effect=TimeoutError("테스트 오류")),
    )

    contract_items = [
        item for item in result["report"]["review_items"] if item["category"] == "계약"
    ]
    assert len(contract_items) == 1
    assert contract_items[0]["factor"] == "계약 전에 어떤 조항을 확인해야 하나요?"
    assert len(contract_items[0]["questions"]) == 1
    assert "중도 해지 시 위약금" in contract_items[0]["evidence"]
    assert "지정 업체에서 구매" in contract_items[0]["evidence"]


@pytest.mark.parametrize(
    "failure", ["broken", "fenced", "new_number", "risk", "api", "timeout"]
)
def test_personal_report_fallback_has_same_schema(personal_inputs, personal_response, failure):
    if failure in {"api", "timeout"}:
        error = LLMCallError("내부 오류") if failure == "api" else TimeoutError("내부 오류")
        llm = Mock(side_effect=error)
    else:
        if failure == "missing":
            del personal_response["review_items"][0]["evidence"]
        elif failure == "category":
            personal_response["review_items"][0]["category"] = "기타"
        elif failure == "type":
            personal_response["review_items"][0]["questions"] = "잘못된 자료형"
        elif failure == "new_number":
            personal_response["review_items"][0]["evidence"] = "회수 기간 9999개월"
        elif failure == "risk":
            personal_response["summary"]["common_risks"] = ["부채비율 (위험)"]
        response = json.dumps(personal_response)
        if failure == "broken":
            response = "{내부 오류"
        elif failure == "fenced":
            response = f"```json\n{response}\n```"
        llm = Mock(return_value=response)
    result = write_personalized_report(*personal_inputs, llm)
    assert result["status"] == "fallback"
    report = result["report"]
    assert set(report) == {"summary", "review_items", "disclaimer"}
    assert report["summary"]["headline"] == FALLBACK_REPORT_HEADLINE
    assert "내부 오류" not in str(report)
    assert all(item["factor"].endswith("?") for item in report["review_items"])
    assert [item["category"] for item in report["review_items"]] == ["투자"]
    payback_item = next(item for item in report["review_items"] if "투자금 회수" in item["factor"])
    evidence = payback_item["evidence"]
    assert "경기도" in evidence
    assert "부채비율: 250% · 확인 수준 주의" in evidence
    assert "운영 자금" in payback_item["impact"]
    assert "본사 공통 진단" in payback_item["impact"]
    assert "보수 회수 불가" in evidence
    assert "평균 75.5개월 (60개월 초과)" in evidence
    assert "입력 대출금 7,000만 원, 연 금리 5.2%, 계산된 월 이자 약 30.33만 원" in report["review_items"][0]["evidence"]
    assert "계산된 회수 대상 투자비 12,000만 원" in evidence
    validated = write_personalized_report(*personal_inputs, Mock(return_value=json.dumps(report)))
    assert validated == {"status": "success", "report": report}


@pytest.mark.parametrize("difference", ["missing", "category", "type"])
def test_personal_report_normalizes_recoverable_shape_differences(
    personal_inputs, personal_response, difference
):
    if difference == "missing":
        del personal_response["review_items"][0]["evidence"]
    elif difference == "category":
        personal_response["review_items"][0]["category"] = "기타"
    else:
        personal_response["review_items"][0]["questions"] = "잘못된 자료형"

    result = write_personalized_report(
        *personal_inputs,
        Mock(return_value=json.dumps(personal_response, ensure_ascii=False)),
    )

    assert result["status"] == "success"
    assert result["report"]["review_items"]
    assert result["report"]["review_items"][0]["evidence"]


def test_personal_report_accepts_zero_and_skips_unrelated_loan(personal_inputs, monkeypatch):
    monkeypatch.setattr(llm_client, "USE_MOCK", True)
    personal_inputs[2].update(loan_amount=0, loan_rate=0)
    result = write_personalized_report(*personal_inputs, shared_mock_llm_call)
    assert result["status"] == "mock"
    report = result["report"]
    assert report["summary"]["headline"].startswith("[MOCK]")
    assert all("대출" not in item["factor"] for item in report["review_items"])
    assert [item["category"] for item in report["review_items"]] == ["투자"]


def test_personal_report_does_not_call_llm_with_missing_input(personal_inputs):
    del personal_inputs[2]["region"]
    llm = Mock()
    with pytest.raises(ValueError, match="region"):
        write_personalized_report(*personal_inputs, llm)
    llm.assert_not_called()


@pytest.mark.parametrize("empty", [False, True])
def test_personal_report_without_scenarios_uses_fallback_without_llm(personal_inputs, empty):
    diagnosis, simulation, conditions = personal_inputs
    simulation.update(
        ok=empty,
        payback_df=simulation["payback_df"].iloc[:0] if empty else None,
    )
    llm = Mock()
    result = write_personalized_report(diagnosis, simulation, conditions, llm)
    llm.assert_not_called()
    assert result["status"] == "fallback"
    report = result["report"]
    assert set(report) == {"summary", "review_items", "disclaimer"}
    assert "산출하지 못해" in report["summary"]["headline"]
    assert all("회수 불가" not in item["evidence"] for item in report["review_items"])


def _valid_response(summary="검토 결과입니다.", checklist=None):
    return json.dumps(
        {
            "summary": summary,
            "checklist": checklist if checklist is not None else ["계약서를 확인하세요."],
        },
        ensure_ascii=False,
    )


def test_write_report_returns_required_shape():
    result = write_report(
        [{"item": "부채비율", "level": "주의", "value": 250}],
        pd.DataFrame(
            [{"scenario": "평균", "payback_months": 75.0, "uncertain": True}]
        ),
        [{"issue": "기재 차이", "evidence": "자료 간 내용이 다름"}],
        "예비",
        lambda prompt: _valid_response(),
    )

    assert result == {
        "summary": f"검토 결과입니다. {DISCLAIMER}",
        "checklist": ["계약서를 확인하세요."],
    }
    assert isinstance(result["summary"], str)
    assert isinstance(result["checklist"], list)
    assert all(isinstance(item, str) for item in result["checklist"])


def test_prompt_focus_changes_by_user_type():
    prompts = {}
    for user_type in ("예비", "기존"):
        def capture_prompt(prompt, selected_type=user_type):
            prompts[selected_type] = prompt
            return _valid_response()

        write_report(
            [],
            pd.DataFrame(),
            [],
            user_type,
            capture_prompt,
        )

    assert "가맹 계약 전" in prompts["예비"]
    assert "현재 운영과 계약 갱신·추가 출점 전에 확인할 사항" in prompts["기존"]
    assert prompts["예비"] != prompts["기존"]


@pytest.mark.parametrize("user_type", ["invalid", "", None])
def test_unsupported_user_type_raises_value_error(user_type):
    with pytest.raises(ValueError):
        write_report([], pd.DataFrame(), [], user_type, lambda prompt: "{}")


def test_prompt_contains_supplied_financial_payback_and_document_results():
    captured = {}
    signals = [{"item": "영업이익률", "level": "주의", "value": -2.0}]
    payback = pd.DataFrame(
        [{"scenario": "보수", "payback_months": 187.5}]
    )
    flags = [{"issue": "문서 불일치", "evidence": "원문 근거"}]

    def llm_call(prompt):
        captured["prompt"] = prompt
        return _valid_response()

    write_report(signals, payback, flags, "예비", llm_call)

    assert '"level": "주의"' in captured["prompt"]
    assert "187.5" in captured["prompt"]
    assert "문서 불일치" in captured["prompt"]
    assert "원문 근거" in captured["prompt"]


def test_missing_values_are_distinguished_from_empty_results():
    captured = {}

    def llm_call(prompt):
        captured["prompt"] = prompt
        return _valid_response()

    write_report(None, [], None, "예비", llm_call)

    assert '"signals": null' in captured["prompt"]
    assert '"payback": []' in captured["prompt"]
    assert '"document_review": null' in captured["prompt"]


def test_empty_payback_dataframe_is_distinguished_from_nan_scenario():
    captured = {}

    def llm_call(prompt):
        captured["prompt"] = prompt
        return _valid_response()

    write_report(
        [],
        pd.DataFrame(
            [{"scenario": "평균", "payback_months": float("nan")}]
        ),
        [],
        "예비",
        llm_call,
    )

    assert '"empty": false' in captured["prompt"]
    assert '"payback_months": null' in captured["prompt"]
    assert "0개월" in captured["prompt"]


@pytest.mark.parametrize(
    ("llm_call", "safe_reason"),
    [
        (lambda prompt: (_ for _ in ()).throw(RuntimeError("연결 오류")), "LLM 호출에 실패"),
        (lambda prompt: '{"summary":', "LLM 응답을 처리하는 과정에서 오류"),
        (lambda prompt: {"summary": "응답"}, "올바른 형식의 응답을 받지 못했습니다"),
        (lambda prompt: '{"summary": "요약"}', "필요한 보고서 항목이 포함되지 않았습니다"),
        (lambda prompt: '{"summary": "요약", "checklist": "확인"}', "확인 항목이 올바르지 않습니다"),
    ],
)
def test_llm_failures_return_transparent_fallback(llm_call, safe_reason):
    result = write_report([], pd.DataFrame(), [], "기존", llm_call)

    assert safe_reason in result["summary"]
    assert "연결 오류" not in result["summary"]
    assert DISCLAIMER in result["summary"]
    assert "기존 파이썬 분석 결과의 실패를 의미하지 않습니다" in result["summary"]
    assert "화면에 표시된 기존 분석 결과를 직접 확인" in result["summary"]
    assert isinstance(result["checklist"], list)


def test_markdown_fenced_json_is_accepted():
    result = write_report(
        [],
        pd.DataFrame(),
        [],
        "예비",
        lambda prompt: '```json\n{"summary": "요약", "checklist": []}\n```',
    )

    assert result == {"summary": f"요약 {DISCLAIMER}", "checklist": []}


def test_json_safe_converts_nested_values_and_dataframe():
    result = _json_safe(
        {
            "missing": pd.NA,
            "values": (1, 2),
            "frame": pd.DataFrame([{"amount": 10}]),
        }
    )

    assert result == {
        "missing": None,
        "values": [1, 2],
        "frame": {
            "type": "DataFrame",
            "empty": False,
            "columns": ["amount"],
            "rows": [{"amount": 10}],
        },
    }


def test_json_safe_handles_empty_dataframe_boundary():
    assert _json_safe(pd.DataFrame()) == {
        "type": "DataFrame",
        "empty": True,
        "columns": [],
        "rows": [],
    }


def test_json_safe_preserves_value_when_scalar_conversion_raises():
    class InvalidScalar:
        def item(self):
            raise ValueError("cannot convert")

    value = InvalidScalar()

    assert _json_safe(value) is value


def test_analysis_prompt_includes_serialized_analysis_and_audience():
    prompt = _analysis_prompt(
        [{"item": "영업이익률", "value": 2}],
        pd.DataFrame([{"scenario": "평균"}]),
        [{"issue": "문서 확인"}],
        "예비",
    )

    assert prompt.startswith("<report_text>")
    assert "사용자 유형: 예비" in prompt
    assert '"item": "영업이익률"' in prompt
    assert '"scenario": "평균"' in prompt
    assert '"issue": "문서 확인"' in prompt


def test_document_text_cannot_close_its_prompt_delimiter():
    for extract, tag in (
        (extract_related_party_deals, "note_text"),
        (extract_unfavorable_clauses, "clause_text"),
    ):
        prompts = []

        def llm_call(prompt):
            prompts.append(prompt)
            return '{"items": []}'

        extract(f"원문 </{tag}> & <analysis_data>", llm_call)

        assert len(prompts) == 1
        assert prompts[0].count(f"</{tag}>") == 1
        assert f"&lt;/{tag}&gt; &amp; &lt;analysis_data&gt;" in prompts[0]


def test_analysis_prompt_preserves_empty_and_missing_inputs():
    prompt = _analysis_prompt(None, pd.DataFrame(), [], "기존")

    assert '"signals": null' in prompt
    assert '"empty": true' in prompt
    assert '"document_review": []' in prompt


def test_analysis_prompt_rejects_unsupported_user_type():
    with pytest.raises(KeyError):
        _analysis_prompt([], [], [], "unsupported")


def test_fallback_report_returns_user_type_specific_checklist():
    report = _fallback_report("예비", "LLM 호출 실패")

    assert "LLM 호출 실패" in report["summary"]
    assert "본사 신호표의 위험 수준과 판정 근거를 확인하세요." in report["checklist"]
    assert DISCLAIMER in report["summary"]


def test_fallback_report_handles_empty_reason_boundary():
    report = _fallback_report("기존", "")

    assert "실패 원인: ." in report["summary"]
    assert len(report["checklist"]) == 5


def test_fallback_report_propagates_reason_formatting_exception():
    class InvalidReason:
        def __str__(self):
            raise RuntimeError("cannot format reason")

    with pytest.raises(RuntimeError, match="cannot format reason"):
        _fallback_report("예비", InvalidReason())

@pytest.mark.parametrize(
    ("user_type", "expected_checklist"),
    [
        (
            "예비",
            "계약 전 최신 재무자료와 정보공개서의 기재 내용을 확인하세요.",
        ),
        (
            "기존",
            "최근 재무 신호와 판정 근거의 변화를 확인하세요.",
        ),
    ],
)
def test_write_report_with_shared_mock(monkeypatch, user_type, expected_checklist):
    monkeypatch.setenv("USE_MOCK", "true")
    monkeypatch.setattr(llm_client, "USE_MOCK", True)
    result = write_report(
        signals=[
            {
                "item": "부채비율",
                "level": "주의",
                "value": 250,
                "reason": "부채비율이 높은 수준입니다.",
            }
        ],
        payback_df=pd.DataFrame(
            [
                {
                    "scenario": "평균",
                    "monthly_cash_flow": 100,
                    "payback_months": 50,
                    "uncertain": False,
                }
            ]
        ),
        flags=[
            {
                "issue": "문서 불일치",
                "evidence": "자료 간 기재 내용이 다름",
            }
        ],
        user_type=user_type,
        llm_call=shared_mock_llm_call,
    )

    assert isinstance(result["summary"], str)
    assert "데모용 고정 응답" in result["summary"]
    assert DISCLAIMER in result["summary"]

    assert isinstance(result["checklist"], list)
    assert expected_checklist in result["checklist"]


def test_normal_valid_deal():
    """정상: 유효한 거래 항목의 모든 필드가 보존된다."""
    note_text = "당사는 종속회사인 가상유통에 상품 100만원을 매출하였다."
    expected_item = {
        "related_party": "가상유통",
        "relationship": "종속회사",
        "transaction_type": "매출",
        "amount": "100만원",
        "quote": note_text,
    }

    def mock_llm_call(prompt: str) -> str:
        return json.dumps({"items": [expected_item]}, ensure_ascii=False)

    result = extract_related_party_deals(note_text, mock_llm_call)

    assert result["status"] == "ok"
    assert len(result["items"]) == 1
    assert {field: result["items"][0][field] for field in expected_item} == expected_item
    assert result["items"][0]["amount_period"] == ""
    assert result["items"][0]["quote"] in note_text

def test_boundary_no_deals():
    """경계: 거래가 0건인 정상 응답을 오류와 구분한다."""
    note_text = "당기 중 특수관계자와의 거래는 없습니다."

    def mock_llm_call(prompt: str) -> str:
        return '{"items": []}'

    result = extract_related_party_deals(note_text, mock_llm_call)

    assert result == {"status": "ok", "items": []}

def test_exception_broken_json():
    """예외: 잘린 JSON 응답을 parse_error로 처리한다."""
    note_text = "당사는 종속회사인 가상유통에 상품 100만원을 매출하였다."

    def mock_llm_call(prompt: str) -> str:
        return '{"items": [{"related_party": "가상'

    result = extract_related_party_deals(note_text, mock_llm_call)

    assert result == {"status": "parse_error", "items": []}


def test_related_party_extraction_limits_result_count():
    note_text = "가상유통 종속회사 매출 100만원"
    item = {
        "related_party": "가상유통",
        "relationship": "종속회사",
        "transaction_type": "매출",
        "amount": "100만원",
        "quote": note_text,
    }

    result = extract_related_party_deals(
        note_text,
        lambda _prompt: json.dumps({"items": [item] * 9}, ensure_ascii=False),
    )

    assert result["status"] == "partial_error"
    assert len(result["items"]) == 8
    assert result["errors"][-1]["reason"] == "max_items_exceeded"


def test_related_party_prompt_requests_bounded_output():
    captured = {}

    extract_related_party_deals(
        "특수관계자 거래 없음",
        lambda prompt: captured.setdefault("prompt", prompt) and '{"items": []}',
    )

    assert "최대 8건" in captured["prompt"]
    assert "320자 이내" in captured["prompt"]


ALLOWED_TYPES = {
    "필수품목·구매 강제",
    "위약금·손해배상",
    "계약 해지·갱신",
    "영업지역",
    "광고·판촉비 분담",
    "기타",
}

def test_t11_purchase():
    """구매 강제: 정상 응답을 처리하는지 확인한다."""
    clause_text = (
        "가맹점사업자는 가맹본부가 지정한 업체로부터 "
        "원재료 전량을 구매하여야 한다."
    )

    def mock_llm_call(prompt: str) -> str:
        return json.dumps(
            {
                "items": [
                    {
                        "type": "필수품목·구매 강제",
                        "quote": clause_text,
                        "reason": "원재료 구매처 선택이 제한되기 때문이다.",
                    }
                ]
            },
            ensure_ascii=False,
        )

    result = extract_unfavorable_clauses(clause_text, mock_llm_call)

    assert result["status"] == "ok"
    assert len(result["items"]) >= 1
    assert result["dropped"] == 0

    for item in result["items"]:
        assert item["type"] in ALLOWED_TYPES
        assert item["quote"] in clause_text

def test_t12_penalty():
    """위약금: 정상 응답을 처리하는지 확인한다."""
    clause_text = (
        "계약 기간 중 해지 시 가맹점사업자는 "
        "위약금으로 가맹비의 3배를 지급한다."
    )

    def mock_llm_call(prompt: str) -> str:
        return json.dumps(
            {
                "items": [
                    {
                        "type": "위약금·손해배상",
                        "quote": clause_text,
                        "reason": "중도 해지 시 금전적 부담이 발생하기 때문이다.",
                    }
                ]
            },
            ensure_ascii=False,
        )

    result = extract_unfavorable_clauses(clause_text, mock_llm_call)

    assert result["status"] == "ok"
    assert len(result["items"]) >= 1
    assert result["dropped"] == 0

    for item in result["items"]:
        assert item["type"] in ALLOWED_TYPES
        assert item["quote"] in clause_text

def test_t13_no_items():
    """추출 결과가 없어도 정상 응답으로 처리한다."""
    clause_text = "가맹본부는 연 2회 위생 교육을 무상으로 제공한다."

    def mock_llm_call(prompt: str) -> str:
        return '{"items": []}'

    result = extract_unfavorable_clauses(clause_text, mock_llm_call)

    assert result == {
        "status": "ok",
        "items": [],
        "dropped": 0,
    }

def test_t14_empty_input():
    """빈 입력이면 LLM을 호출하지 않는다."""
    def mock_llm_call(prompt: str) -> str:
        raise AssertionError("빈 입력에서는 LLM을 호출하면 안 됩니다.")

    result = extract_unfavorable_clauses("", mock_llm_call)

    assert result == {
        "status": "empty",
        "items": [],
        "dropped": 0,
    }

def test_t15_broken_json():
    """잘린 JSON은 parse_error로 처리한다."""
    clause_text = "중도 해지 시 위약금을 지급한다."

    def mock_llm_call(prompt: str) -> str:
        return '{"items": [{"type": "위약'

    result = extract_unfavorable_clauses(clause_text, mock_llm_call)

    assert result == {
        "status": "parse_error",
        "items": [],
        "dropped": 0,
    }

def test_t16_nonexistent_quote():
    """원문에 없는 인용은 제외하고 횟수를 센다."""
    clause_text = "가맹본부는 연 2회 위생 교육을 무상으로 제공한다."

    def mock_llm_call(prompt: str) -> str:
        return json.dumps(
            {
                "items": [
                    {
                        "type": "위약금·손해배상",
                        "quote": "중도 해지 시 위약금 1억 원을 지급한다.",
                        "reason": "중도 해지에 따른 금전적 부담이 크기 때문이다.",
                    }
                ]
            },
            ensure_ascii=False,
        )

    result = extract_unfavorable_clauses(clause_text, mock_llm_call)

    assert result == {
        "status": "ok",
        "items": [],
        "dropped": 1,
    }


def test_clause_extraction_keeps_valid_item_when_later_item_is_invalid():
    clause_text = "중도 해지 시 위약금을 지급한다."
    valid = {
        "type": "위약금·손해배상",
        "quote": clause_text,
        "reason": "중도 해지 비용이 발생한다.",
    }

    result = extract_unfavorable_clauses(
        clause_text,
        lambda _prompt: json.dumps({"items": [valid, {"type": "기타"}]}, ensure_ascii=False),
    )

    assert result["status"] == "ok" and result["dropped"] == 1
    assert len(result["items"]) == 1
    assert {key: result["items"][0][key] for key in valid} == valid
    assert result["items"][0]["questions"]


@pytest.mark.parametrize(
    ("extractor", "expected"),
    [
        (extract_related_party_deals, {"status": "token_limit", "items": []}),
        (
            extract_unfavorable_clauses,
            {"status": "token_limit", "items": [], "dropped": 0},
        ),
    ],
)
def test_extractors_distinguish_output_token_limit(extractor, expected):
    def failing_call(_prompt):
        raise LLMCallError("Claude 응답이 출력 토큰 한도에 도달했습니다.")

    assert extractor("분석할 원문", failing_call) == expected


@pytest.mark.parametrize("error_type", [RuntimeError, TimeoutError, LLMCallError])
@pytest.mark.parametrize("extractor, expected", [
    (extract_related_party_deals, {"status": "llm_error", "items": []}),
    (extract_unfavorable_clauses, {"status": "llm_error", "items": [], "dropped": 0}),
])
def test_extractors_return_llm_error_on_call_failure(extractor, expected, error_type):
    def failing_call(prompt):
        raise error_type("테스트 호출 오류")

    assert extractor("분석할 원문", failing_call) == expected

@pytest.mark.parametrize(("quote", "reason"), [
    ("가맹점사업자가 가맹계약기간 내 가맹 계약을 해지할 경우",
     "위약벌 외에도 별도의 손해배상 책임이 발생할 수 있다."),
    ("가맹점사업자가 제6조 제5항의 의무위반으로 인하여",
     "계약 위반이나 불법행위가 없어도 손해배상 책임이 발생할 수 있다."),
    ("의무위반으로 발생한 손해를 손해배상한다.",
     "의무 위반 없이도 손해배상 책임이 발생한다."),
])
def test_clause_rejects_specific_claim_not_supported_by_quote(quote, reason):
    result = extract_unfavorable_clauses(
        quote, lambda _: json.dumps({"items": [
            {"type": "위약금·손해배상", "quote": quote, "reason": reason}
        ]}))
    assert result["items"] == []
    assert result["dropped"] == 1


def test_clause_sales_price_is_not_mandatory_purchase():
    quote = "가맹점은 가맹본부가 정한 판매가격을 준수하여야 한다."
    result = extract_unfavorable_clauses(
        quote, lambda _: json.dumps({"items": [
            {"type": "필수품목·구매 강제", "quote": quote,
             "reason": "판매가격 결정이 제한될 수 있다."}
        ]}))
    assert result["items"][0]["type"] == "기타"


def test_clause_prompt_requires_sufficient_evidence_and_stable_selection():
    prompts = []
    extract_unfavorable_clauses("원문", lambda prompt: prompts.append(prompt) or '{"items":[]}')
    assert "quote만 읽어도 reason을 뒷받침" in prompts[0]
    assert "480자 이내" in prompts[0]
    assert "짧게 만드는 것보다 근거의 충분성을 우선" in prompts[0]
    assert "사유 목록의 도입부만 인용하지 말고" in prompts[0]
    assert "완결된 문장이나 문단 형태의 원문을 우선 인용" in prompts[0]
    assert "표는 행과 열의 대응 관계가 명확하고" in prompts[0]
    assert "행·열의 구조가 유실된 표는 인용하거나 재구성하지 말고" in prompts[0]
    assert "서로 독립적인 의무나 제한은 한 항목에 묶지 말고" in prompts[0]
    assert "수치·기간·귀책사유·예외" in prompts[0]
    assert "해당 브랜드에서 실제로 확인되는 조건" in prompts[0]
    assert "실질적인 근거를 확보할 수 없다면 해당 항목을 선정하지" in prompts[0]
    assert "같은 유형이라도 적용 조건이나 부담이 다른 조항" in prompts[0]
    assert "여섯 유형을 폭넓게 검토" in prompts[0]
    assert "판매가격 제한만 있는 조항은 필수품목·구매 강제가 아닌 기타" in prompts[0]


def test_clause_restores_pdf_spacing_from_actual_gongcha_source():
    import csv
    from pathlib import Path

    path = Path(__file__).resolve().parents[1] / "data" / "disclosure_clauses.csv"
    with path.open(encoding="utf-8-sig", newline="") as f:
        source = next(row["clause_text"] for row in csv.DictReader(f)
                      if row["brand"] == "공차" and row["year"] == "2025")
    original = "당사 또는 당사가 지정하는 자와 거래하는 품목은 다음 과 같습니다."
    assert original in source
    quote = original.replace("다음 과", "다음과")
    result = extract_unfavorable_clauses(source, lambda _: json.dumps({"items": [{
        "type": "필수품목·구매 강제", "quote": quote,
        "reason": "지정 거래 품목의 적용 범위를 확인해야 합니다.",
    }]}))
    assert result["dropped"] == 0
    assert result["items"][0]["quote"] == original


@pytest.mark.parametrize(("source", "quote"), [
    ("가맹점은 지정 업\n체에서 구매한다.", "가맹점은 지정 업체에서 구매한다."),
    ("가맹점은\t지정 업체에서 구매한다.", "가맹점은 지정 업체에서 구매한다."),
    ("위약금 1,000만원을\n지급한다.", "위약금 1,000만원을 지급한다."),
])
def test_clause_restores_only_whitespace(source, quote):
    result = extract_unfavorable_clauses(source, lambda _: json.dumps({"items": [{
        "type": "기타", "quote": quote, "reason": "적용 조건을 확인해야 합니다.",
    }]}))
    assert result["dropped"] == 0
    assert result["items"][0]["quote"] == source


@pytest.mark.parametrize(("source", "quote"), [
    ("위약금 1,000만원을 지급한다.", "위약금 2,000만원을 지급한다."),
    ("위약금 12 34만원을 지급한다.", "위약금 1234만원을 지급한다."),
    ("위약금 1, 000만원을 지급한다.", "위약금 1,000만원을 지급한다."),
    ("Gong cha에 지급한다.", "Gongcha에 지급한다."),
    ("A 조건에 따른다. B 조건은 별도이다.", "A 조건에 따른다. 별도이다."),
    ("가맹점은 지정 업체에서 구매한다.", "가맹점은 지정 업체에서 판매한다."),
    ("지정 업\n체에서 구매한다. 지정 업 체에서 구매한다.", "지정 업체에서 구매한다."),
])
def test_clause_rejects_non_whitespace_or_ambiguous_changes(source, quote, caplog):
    result = extract_unfavorable_clauses(source, lambda _: json.dumps({"items": [{
        "type": "기타", "quote": quote, "reason": "적용 조건을 확인해야 합니다.",
    }]}))
    assert result == {"status": "ok", "items": [], "dropped": 1}
    assert "quote_not_in_source" in caplog.text


def test_clause_reason_allows_damage_paraphrase_and_no_grace_period():
    source = "의무 위반 시 유예기간 없이 계약을 해지하고 손해를 배상하여야 한다."
    result = extract_unfavorable_clauses(source, lambda _: json.dumps({"items": [{
        "type": "위약금·손해배상", "quote": source,
        "reason": "의무 위반 시 유예기간 없이 계약이 해지되고 손해배상 부담이 발생합니다.",
    }]}))
    assert result["dropped"] == 0
    assert len(result["items"]) == 1


def test_clause_exclusion_logs_counts_without_source_text(caplog):
    source = "중도 해지 시 위약금을 납부한다. " + "가" * 481
    result = extract_unfavorable_clauses(source, lambda _: json.dumps({"items": [
        {},
        {"type": "기타", "quote": "없는 인용", "reason": "확인 필요"},
        {"type": "기타", "quote": "가" * 481, "reason": "확인 필요"},
        {"type": "위약금·손해배상", "quote": "중도 해지 시 위약금을 납부한다.",
         "reason": "별도의 손해배상 책임이 발생합니다."},
    ]}))
    assert result == {"status": "ok", "items": [], "dropped": 4}
    for code in ("invalid_fields", "quote_not_in_source", "quote_too_long", "reason_not_supported"):
        assert code in caplog.text
    assert "중도 해지 시 위약금을 납부한다." not in caplog.text

def test_clause_keeps_verified_payment_obligation_without_unsupported_penalty_label():
    source = r"가맹계약을 위반하여 정당한 사유없이 계약 종료 후의 의무사항을 이행하지 않을 경우 가맹점사업자는 가맹본부에게 (지체일수 X \100,000)을 지급해야 한다."
    result = extract_unfavorable_clauses(source, lambda _: json.dumps({"items": [{
        "type": "위약금·손해배상", "quote": source,
        "reason": "위약금 및 손해배상 부담이 발생합니다.",
    }]}))
    assert result["dropped"] == 0
    assert result["items"][0]["quote"] == source
    assert "금액 지급 의무" in result["items"][0]["reason"]
    assert "손해배상" not in result["items"][0]["reason"]
