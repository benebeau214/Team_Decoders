import copy
import json

import pandas as pd
import pytest

import franchise_checkup.pipeline as pipeline
from franchise_checkup.pipeline import (
    PipelineError,
    prepare_simulation_data,
    run_checkup,
    run_investment_simulation,
)


BRAND = "테스트브랜드"
YEAR = 2024
BASE_COLUMNS = ["scenario", "monthly_cash_flow", "payback_months", "uncertain"]


def _tables(
    startup_cost: float = 10000.0,
    national_sales: float = 24000.0,
    seoul_sales: float = 24000.0,
) -> dict[str, pd.DataFrame]:
    """tests/test_pipeline.py의 테이블 구성을 따른 1개 브랜드·1개 연도 자료."""
    return {
        "hq_financials.csv": pd.DataFrame(
            [
                {
                    "brand": BRAND,
                    "year": YEAR,
                    "total_liabilities": 100.0,
                    "total_equity": 100.0,
                    "capital_stock": 100.0,
                    "revenue": 1000.0,
                    "operating_income": 100.0,
                }
            ]
        ),
        "franchise_disclosure.csv": pd.DataFrame(
            [
                {
                    "brand": BRAND,
                    "year": YEAR,
                    "startup_cost": startup_cost,
                    "avg_annual_sales": national_sales,
                    "stores_begin": 100.0,
                    "contract_terminated": 1.0,
                    "contract_ended": 1.0,
                    "related_party": "관계사",
                    "relationship": "계열사",
                    "transaction_type": "상품 매입",
                    "amount": "1000만원",
                }
            ]
        ),
        "region_sales.csv": pd.DataFrame(
            [
                {
                    "brand": BRAND,
                    "year": YEAR,
                    "region": "서울",
                    "avg_annual_sales": seoul_sales,
                }
            ]
        ),
        "audit_notes.csv": pd.DataFrame(
            [{"brand": BRAND, "year": YEAR, "note_text": "특수관계자 거래 없음"}]
        ),
        "disclosure_clauses.csv": pd.DataFrame(
            [{"brand": BRAND, "year": YEAR, "clause_text": "계약 조항 원문"}]
        ),
    }


def _user_input(**overrides) -> dict[str, object]:
    user = {
        "brand": BRAND,
        "region": "서울",
        "monthly_rent": 0.0,
        "key_money": 3000.0,
        "loan_amount": 0.0,
        "loan_rate": 0.0,
        "user_type": "예비",
    }
    user.update(overrides)
    return user


def _mock_llm(prompt: str) -> str:
    if prompt.startswith("<report_text>"):
        return json.dumps(
            {"summary": "테스트 보고서입니다.", "checklist": ["계약서를 확인하세요."]},
            ensure_ascii=False,
        )
    return json.dumps({"items": []}, ensure_ascii=False)


def _statuses(result: dict) -> list[str]:
    return result["payback_df"]["status"].tolist()


# 1. 정상

def test_prepare_simulation_data_returns_year_disc_row_region_rows():
    data = prepare_simulation_data(_tables(), f"  {BRAND}  ")

    assert set(data) == {"brand", "year", "disc_row", "region_rows", "warnings"}
    assert data["brand"] == BRAND
    assert data["year"] == YEAR
    assert data["disc_row"]["startup_cost"] == 10000.0
    assert data["region_rows"]["region"].tolist() == ["서울"]
    assert data["warnings"] == []


def test_prepare_simulation_data_selects_same_year_as_run_checkup():
    # 재무는 2023·2024, 정보공개서는 2023·2024·2025 -> 공통 최신 연도는 2024
    tables = _tables()
    fin = tables["hq_financials.csv"]
    disc = tables["franchise_disclosure.csv"]
    tables["hq_financials.csv"] = pd.concat(
        [fin, fin.assign(year=2023)], ignore_index=True
    )
    tables["franchise_disclosure.csv"] = pd.concat(
        [disc, disc.assign(year=2023), disc.assign(year=2025)], ignore_index=True
    )

    data = prepare_simulation_data(tables, BRAND)
    reference_tables = {
        "brand_industry_map.csv": pd.DataFrame([{
            "brand": BRAND,
            "analysis_year": YEAR,
            "industry_code": "G46",
            "industry_name": "도매 및 상품중개업",
            "mapping_status": "confirmed",
            "benchmark_status": "available",
        }]),
        "bok_benchmarks.csv": pd.DataFrame(columns=[
            "reference_year", "industry_code", "company_size", "metric", "statistic",
        ]),
    }
    checkup = run_checkup(_user_input(), tables, _mock_llm, reference_tables=reference_tables)

    assert data["year"] == checkup["year"] == 2024


def test_run_investment_simulation_normal_returns_three_scenarios_with_status():
    result = run_investment_simulation(
        prepare_simulation_data(_tables(), BRAND), _user_input()
    )

    assert set(result) == {
        "ok", "payback_df", "avg_sales_info", "recovery_investment",
        "monthly_interest", "errors",
    }
    assert result["ok"] is True
    assert result["errors"] == []
    df = result["payback_df"]
    assert list(df.columns) == BASE_COLUMNS + ["status"]
    assert df["scenario"].tolist() == ["보수", "평균", "낙관"]
    assert df["payback_months"].tolist() == [162.5, 65.0, 36.1]
    assert _statuses(result) == ["long_term", "long_term", "recoverable"]
    assert result["recovery_investment"] == 13000.0
    assert result["monthly_interest"] == 0.0


def test_run_investment_simulation_uses_regional_sales_basis():
    data = prepare_simulation_data(_tables(seoul_sales=30000.0), BRAND)

    result = run_investment_simulation(data, _user_input(region="서울"))

    assert result["avg_sales_info"] == {"value": 30000.0, "basis": "서울"}


def test_run_investment_simulation_falls_back_to_national_sales():
    data = prepare_simulation_data(_tables(seoul_sales=30000.0), BRAND)

    result = run_investment_simulation(data, _user_input(region="부산"))

    assert result["ok"] is True
    assert result["avg_sales_info"] == {"value": 24000.0, "basis": "전국"}


# 2. 핵심: 조건 변경 시 LLM 미호출

def test_condition_change_recalculates_without_llm(monkeypatch):
    def fail_if_called(*args, **kwargs):
        raise AssertionError("투자 시뮬레이션에서 LLM 관련 함수가 호출되었습니다.")

    for name in (
        "llm_call",
        "write_report",
        "extract_related_party_deals",
        "extract_unfavorable_clauses",
    ):
        monkeypatch.setattr(pipeline, name, fail_if_called)

    data = prepare_simulation_data(_tables(), BRAND)
    before = run_investment_simulation(
        data, _user_input(loan_amount=7000.0, loan_rate=5.2)
    )
    after = run_investment_simulation(
        data, _user_input(loan_amount=7000.0, loan_rate=7.0)
    )

    assert before["ok"] is True and after["ok"] is True
    assert after["monthly_interest"] > before["monthly_interest"]
    assert (
        after["payback_df"]["monthly_cash_flow"].tolist()
        != before["payback_df"]["monthly_cash_flow"].tolist()
    )


# 3. 경계

def test_zero_loan_and_zero_rate_gives_zero_interest():
    result = run_investment_simulation(
        prepare_simulation_data(_tables(), BRAND),
        _user_input(loan_amount=0.0, loan_rate=0.0),
    )

    assert result["ok"] is True
    assert result["monthly_interest"] == 0.0


def test_exactly_60_months_is_recoverable():
    # 월매출 2500, 평균 마진 10% -> 월 현금흐름 250, 회수 대상 투자비 15000 -> 정확히 60개월
    data = prepare_simulation_data(_tables(seoul_sales=30000.0), BRAND)

    result = run_investment_simulation(data, _user_input(key_money=5000.0))

    assert result["payback_df"].loc[1, "payback_months"] == 60.0
    assert _statuses(result)[1] == "recoverable"


def test_over_60_months_is_long_term():
    # 위와 같은 조건에서 보수 시나리오: 월 현금흐름 100 -> 130개월
    data = prepare_simulation_data(_tables(seoul_sales=30000.0), BRAND)

    result = run_investment_simulation(data, _user_input())

    assert result["payback_df"].loc[0, "payback_months"] == 130.0
    assert _statuses(result)[0] == "long_term"


def test_non_positive_profit_is_unrecoverable_and_other_scenarios_kept():
    # 월 이자 200: 보수는 음수, 평균은 정확히 0 -> 회수 불가, 낙관은 81.2개월
    result = run_investment_simulation(
        prepare_simulation_data(_tables(), BRAND),
        _user_input(loan_amount=40000.0, loan_rate=6.0),
    )

    assert result["ok"] is True
    assert _statuses(result) == ["unrecoverable", "unrecoverable", "long_term"]
    assert result["payback_df"].loc[2, "payback_months"] == 81.2


# 4. 예외·방어

def test_prepare_simulation_data_missing_brand_raises_pipeline_error():
    with pytest.raises(PipelineError, match="자료가 없습니다"):
        prepare_simulation_data(_tables(), "없는브랜드")


def test_prepare_simulation_data_no_common_year_raises_pipeline_error():
    tables = _tables()
    tables["hq_financials.csv"] = tables["hq_financials.csv"].assign(year=2023)

    with pytest.raises(PipelineError, match="기준연도"):
        prepare_simulation_data(tables, BRAND)


def test_startup_cost_nan_returns_data_error_not_unrecoverable():
    data = prepare_simulation_data(_tables(startup_cost=float("nan")), BRAND)

    result = run_investment_simulation(data, _user_input())

    assert result["ok"] is False
    assert result["payback_df"] is None
    assert result["recovery_investment"] is None
    assert [(e["source"], e["field"]) for e in result["errors"]] == [
        ("data", "startup_cost")
    ]


def test_missing_regional_and_national_sales_returns_data_error():
    # 지역 매출도 전국 매출도 비어 있으면(NaN) 대체할 값이 없어 계산 불가
    data = prepare_simulation_data(
        _tables(national_sales=float("nan"), seoul_sales=float("nan")), BRAND
    )

    result = run_investment_simulation(data, _user_input())

    assert result["ok"] is False
    assert result["payback_df"] is None
    assert result["avg_sales_info"] is None
    assert [(e["source"], e["field"]) for e in result["errors"]] == [
        ("data", "avg_annual_sales")
    ]
    # 매출과 무관한 회수 대상 투자비는 계산된다.
    assert result["recovery_investment"] == 13000.0


def test_empty_region_returns_input_error():
    result = run_investment_simulation(
        prepare_simulation_data(_tables(), BRAND), _user_input(region="   ")
    )

    assert result["ok"] is False
    assert result["payback_df"] is None
    # 지역이 없으면 매출 기준을 고를 수 없으므로 매출 조회도 하지 않는다.
    assert result["avg_sales_info"] is None
    assert [(e["source"], e["field"]) for e in result["errors"]] == [
        ("input", "region")
    ]


def test_multiple_input_errors_are_collected_at_once():
    result = run_investment_simulation(
        prepare_simulation_data(_tables(), BRAND),
        _user_input(monthly_rent=-1.0, loan_rate=150.0),
    )

    assert result["ok"] is False
    assert result["payback_df"] is None
    assert {(e["source"], e["field"]) for e in result["errors"]} == {
        ("input", "monthly_rent"),
        ("input", "loan_rate"),
    }
    # 입력 오류가 있어도 계산 가능한 값은 채운다.
    assert result["avg_sales_info"] == {"value": 24000.0, "basis": "서울"}


def test_invalid_brand_data_raises_value_error():
    with pytest.raises(ValueError):
        run_investment_simulation("not a dict", _user_input())

    data = prepare_simulation_data(_tables(), BRAND)
    del data["region_rows"]
    with pytest.raises(ValueError, match="region_rows"):
        run_investment_simulation(data, _user_input())


def test_inputs_are_not_mutated():
    data = prepare_simulation_data(_tables(), BRAND)
    user = _user_input(loan_amount=7000.0, loan_rate=5.2)
    disc_before = copy.deepcopy(data["disc_row"])
    region_before = data["region_rows"].copy()
    user_before = copy.deepcopy(user)

    run_investment_simulation(data, user)

    assert data["disc_row"] == disc_before
    assert data["region_rows"].equals(region_before)
    assert user == user_before
