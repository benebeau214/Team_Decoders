import math

import pytest

from franchise_checkup.payback import (
    calc_monthly_interest,
    calc_payback_months,
    calc_recovery_investment,
    simulate_payback,
)

DISC = {"startup_cost": 10000, "avg_annual_sales": 24000}
USER = {"monthly_rent": 0, "key_money": 3000, "loan_amount": 0, "loan_rate": 0}
SCEN = {
    "보수": {"sales_factor": 0.8, "margin": 0.05},
    "평균": {"sales_factor": 1.0, "margin": 0.10},
    "낙관": {"sales_factor": 1.2, "margin": 0.15},
}


# 1. simulate_payback

def test_simulate_payback_normal():
    # 대출 없음
    df = simulate_payback(DISC, USER, SCEN)
    assert list(df.columns) == [
        "scenario", "monthly_cash_flow", "payback_months", "uncertain"
    ]
    assert df["monthly_cash_flow"].tolist() == [80.0, 200.0, 360.0]
    assert df["payback_months"].tolist() == [162.5, 65.0, 36.1]
    assert df["uncertain"].tolist() == [True, True, False]

    # 대출 이자(월 50) 반영
    user = {**USER, "loan_amount": 12000, "loan_rate": 5.0}
    df = simulate_payback(DISC, user, SCEN)
    assert df["monthly_cash_flow"].tolist() == [30.0, 150.0, 310.0]
    assert df["payback_months"].tolist() == [433.3, 86.7, 41.9]


def test_monthly_rent_is_deducted_from_cash_flow():
    df = simulate_payback(DISC, {**USER, "monthly_rent": 50}, SCEN)
    assert df["monthly_cash_flow"].tolist() == [30.0, 150.0, 310.0]
    assert df["payback_months"].tolist() == [433.3, 86.7, 41.9]


def test_simulate_payback_boundary():
    # 월 이자 200: 보수는 음수, 평균은 정확히 0 -> 회수 불가(NaN)
    user = {**USER, "loan_amount": 40000, "loan_rate": 6.0}
    df = simulate_payback(DISC, user, SCEN)
    assert math.isnan(df.loc[0, "payback_months"])
    assert math.isnan(df.loc[1, "payback_months"])
    assert df.loc[2, "payback_months"] == 81.2
    assert df["uncertain"].tolist() == [True, True, True]


def test_simulate_payback_exception():
    with pytest.raises(ValueError, match="평균매출 없음"):
        simulate_payback({**DISC, "avg_annual_sales": None}, USER, SCEN)

    with pytest.raises(ValueError, match="음수 입력"):
        simulate_payback(DISC, {**USER, "monthly_rent": -1000}, SCEN)


# 2. calc_payback_months

def test_calc_payback_months_normal():
    assert calc_payback_months(15000, 200) == 75.0


def test_calc_payback_months_boundary():
    # 월 현금흐름 0 -> ZeroDivisionError 없이 NaN
    assert math.isnan(calc_payback_months(15000, 0))


def test_calc_payback_months_exception():
    # 월 현금흐름 음수 -> 회수 불가(NaN)
    assert math.isnan(calc_payback_months(15000, -5))

# 3. 코드 리딩에서 발견한 결함 회귀 테스트

def test_simulate_payback_missing_user_input_key():
    user = {k: v for k, v in USER.items() if k != "loan_rate"}
    with pytest.raises(ValueError, match="입력 누락"):
        simulate_payback(DISC, user, SCEN)

# 4. 15주차: 창업비용 결측 방어와 공용 계산 함수

def test_simulate_payback_startup_cost_nan_raises():
    # CSV 빈칸(NaN)이 "회수 불가"로 잘못 표시되지 않고 오류로 걸러져야 한다.
    with pytest.raises(ValueError, match="창업비용 없음"):
        simulate_payback({**DISC, "startup_cost": float("nan")}, USER, SCEN)


def test_calc_recovery_investment_normal():
    assert calc_recovery_investment(10000, 3000) == 13000


def test_calc_monthly_interest_normal_and_zero_rate():
    assert calc_monthly_interest(12000, 0) == 0
    assert calc_monthly_interest(12000, 5.0) == 50
