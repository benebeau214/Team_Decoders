"""검토 필요도(judge_review_priority)와 브랜드 공통 진단(run_brand_diagnosis) 테스트.

최종 설계 문서 3.2 '검토 필요도 최종 규칙'과 5.1 매핑표 기준.
"""
import json

import pandas as pd
import pytest

from franchise_checkup.data_loader import (
    DEFAULT_DATA_DIR,
    load_default_tables,
    load_reference_tables,
)
from franchise_checkup.pipeline import PipelineError, run_brand_diagnosis
from franchise_checkup.signals import calc_financial_ratios, judge_review_priority


# 2025년 한국은행 업종 종합값 (설계 문서 3.2)
I56 = {"industry_code": "I56", "industry_name": "음식점 및 주점업", "year": 2025,
       "debt_ratio": 186.63, "op_margin": 3.30, "source": "한국은행 기업경영분석"}
G46 = {"industry_code": "G46", "industry_name": "도매 및 상품중개업", "year": 2025,
       "debt_ratio": 104.50, "op_margin": 3.04, "source": "한국은행 기업경영분석"}


def ratios(debt=100.0, margin=5.0, capital="정상"):
    return {"debt_ratio": debt, "op_margin": margin, "capital_status": capital}


def item_levels(result):
    return {item["item"]: item["level"] for item in result["items"]}


# ── 정상 ──────────────────────────────────────────────

def test_all_better_than_aggregate_is_low():
    result = judge_review_priority(ratios(100.0, 5.0), I56)
    assert result["level"] == "낮음"
    assert result["data_check_needed"] is False
    assert item_levels(result) == {"부채비율": "낮음", "영업이익률": "낮음", "자본 상태": "낮음"}
    assert result["benchmark"]["industry_code"] == "I56"
    assert "공식 신용등급" in result["notice"]


def test_debt_above_aggregate_is_medium():
    """부채비율만 업종 종합값 초과 → 보통."""
    result = judge_review_priority(ratios(250.0, 10.0), I56)
    assert result["level"] == "보통"
    assert item_levels(result)["부채비율"] == "보통"


def test_positive_margin_below_aggregate_is_medium():
    """영업이익률이 0 이상이지만 업종 종합값 미만 → 보통."""
    result = judge_review_priority(ratios(50.0, 2.0), G46)
    assert result["level"] == "보통"
    assert item_levels(result)["영업이익률"] == "보통"


def test_operating_loss_is_high():
    result = judge_review_priority(ratios(100.0, -1.5), I56)
    assert result["level"] == "높음"
    assert item_levels(result)["영업이익률"] == "높음"


def test_full_impairment_and_loss_is_high():
    """완전자본잠식 + 영업손실 → 높음, 부채비율은 계산 불가로 해당 없음."""
    fin = {"total_liabilities": 500, "total_equity": -100, "capital_stock": 200,
           "revenue": 1000, "operating_income": -50}
    result = judge_review_priority(calc_financial_ratios(fin), I56)
    assert result["level"] == "높음"
    assert item_levels(result) == {"부채비율": "해당 없음", "영업이익률": "높음", "자본 상태": "높음"}
    assert result["data_check_needed"] is False


# ── 경계 ──────────────────────────────────────────────

def test_debt_equal_to_aggregate_is_low():
    result = judge_review_priority(ratios(186.63, 5.0), I56)
    assert item_levels(result)["부채비율"] == "낮음"
    assert result["level"] == "낮음"


def test_margin_equal_to_aggregate_is_low():
    result = judge_review_priority(ratios(100.0, 3.30), I56)
    assert item_levels(result)["영업이익률"] == "낮음"


def test_margin_zero_is_medium_not_high():
    result = judge_review_priority(ratios(100.0, 0.0), I56)
    assert item_levels(result)["영업이익률"] == "보통"
    assert result["level"] == "보통"


def test_very_high_debt_ratio_is_capped_at_medium():
    """상대 비교 상한: 부채비율이 업종 종합값의 10배여도 높음이 되지 않는다."""
    result = judge_review_priority(ratios(1866.3, 10.0), I56)
    assert item_levels(result)["부채비율"] == "보통"
    assert result["level"] == "보통"


def test_partial_impairment_is_high_even_with_good_ratios():
    result = judge_review_priority(ratios(50.0, 10.0, "부분잠식"), I56)
    assert item_levels(result)["자본 상태"] == "높음"
    assert result["level"] == "높음"


# ── 결측·예외 ────────────────────────────────────────

def test_missing_benchmark_flags_data_check_without_guessing_low():
    result = judge_review_priority(ratios(100.0, 5.0), None)
    assert result["level"] is None
    assert result["data_check_needed"] is True
    assert result["benchmark"] is None
    assert item_levels(result)["부채비율"] == "자료 확인 필요"


def test_missing_benchmark_keeps_absolute_high():
    """결측 안내가 확인된 높음(영업손실)을 덮어쓰지 않는다."""
    result = judge_review_priority(ratios(100.0, -3.0), None)
    assert result["level"] == "높음"
    assert result["data_check_needed"] is True


def test_missing_ratio_keeps_confirmed_medium():
    result = judge_review_priority(ratios(None, 1.0), I56)
    assert result["level"] == "보통"
    assert result["data_check_needed"] is True


def test_missing_ratio_with_other_items_low_is_not_low():
    result = judge_review_priority(ratios(None, 5.0), I56)
    assert result["level"] is None
    assert result["data_check_needed"] is True


def test_nan_and_infinite_values_are_data_check():
    result = judge_review_priority(ratios(float("nan"), float("inf"), "NA"), I56)
    assert set(item_levels(result).values()) == {"자료 확인 필요"}
    assert result["level"] is None


def test_termination_rate_is_not_part_of_review_priority():
    """계약 종료율은 판정 입력이 아니다: 추가 키가 있어도 결과가 같다."""
    base = judge_review_priority(ratios(100.0, 5.0), I56)
    extra = judge_review_priority({**ratios(100.0, 5.0), "termination_rate": 90.0}, I56)
    assert base == extra
    assert [item["item"] for item in base["items"]] == ["부채비율", "영업이익률", "자본 상태"]


@pytest.mark.parametrize("bad", [None, [], {}, {"debt_ratio": 1.0}])
def test_invalid_ratios_raise(bad):
    with pytest.raises(ValueError):
        judge_review_priority(bad, I56)


def test_invalid_benchmark_type_raises():
    with pytest.raises(ValueError):
        judge_review_priority(ratios(), ["I56"])


# ── run_brand_diagnosis (가상 재무값 + 저장소 기준자료) ──────────

BRAND = "메가MGC커피"  # 기준자료상 G46·2025 매핑
YEAR = 2025


@pytest.fixture(scope="module")
def references():
    return load_reference_tables(DEFAULT_DATA_DIR)


def _tables(brand=BRAND, operating_income=100.0, year=YEAR):
    return {
        "hq_financials.csv": pd.DataFrame([{
            "brand": brand, "year": year, "total_liabilities": 300.0, "total_equity": 100.0,
            "capital_stock": 50.0, "revenue": 1000.0, "operating_income": operating_income,
        }]),
        "franchise_disclosure.csv": pd.DataFrame([{
            "brand": brand, "year": year, "startup_cost": 10000.0, "avg_annual_sales": 24000.0,
            "stores_begin": 100.0, "contract_terminated": 3.0, "contract_ended": 2.0,
            "related_party": "", "relationship": "", "transaction_type": "", "amount": "",
        }]),
        "region_sales.csv": pd.DataFrame([{
            "brand": brand, "year": year, "region": "서울", "avg_annual_sales": 24000.0,
        }]),
        "audit_notes.csv": pd.DataFrame([{"brand": brand, "year": year, "note_text": "주석 원문"}]),
        "disclosure_clauses.csv": pd.DataFrame([{"brand": brand, "year": year, "clause_text": "조항 원문"}]),
    }


class CountingLLM:
    def __init__(self):
        self.calls = 0

    def __call__(self, prompt):
        self.calls += 1
        return json.dumps({"items": []}, ensure_ascii=False)


def test_run_brand_diagnosis_returns_priority_without_user_input(references):
    llm = CountingLLM()
    result = run_brand_diagnosis(_tables(), references, BRAND, llm)
    assert result["year"] == YEAR
    priority = result["review_priority"]
    assert priority["level"] == "보통"  # 부채비율 300% > G46 104.50%, 영업이익률 10% ≥ 3.04%
    assert priority["benchmark"]["industry_code"] == "G46"
    assert priority["benchmark"]["debt_ratio"] == pytest.approx(104.50)
    assert result["termination_rate"] == pytest.approx(5.0)
    assert result["review_flags"][0]["issue"] == "계약 종료율 확인"
    assert "payback_df" not in result and "report" not in result
    assert llm.calls == 2  # 감사 주석 1회 + 계약 조항 1회, 맞춤 보고서 호출 없음


def test_run_brand_diagnosis_returns_ui_keys(references):
    """UI(app.py)가 읽는 overall_level·overall_reason·signals·benchmark 원본을 함께 준다."""
    result = run_brand_diagnosis(_tables(), references, BRAND, CountingLLM())
    assert result["overall_level"] == result["review_priority"]["level"] == "보통"
    assert "부채비율" in result["overall_reason"]
    signals = {signal["item"]: signal for signal in result["signals"]}
    assert list(signals) == ["부채비율", "영업이익률", "자본잠식"]
    assert signals["부채비율"]["level"] == "보통"
    assert signals["부채비율"]["value"] == pytest.approx(300.0)
    assert signals["영업이익률"]["level"] == "낮음"
    assert signals["자본잠식"]["value"] == "정상"
    # benchmark는 get_brand_benchmark 원본이라 UI가 항목별 기준값·출처를 붙일 수 있다.
    benchmark = result["benchmark"]
    assert benchmark["reference_year"] == YEAR
    assert benchmark["metrics"]["debt_ratio"] == pytest.approx(104.50)
    assert {source["metric"] for source in benchmark["sources"]} >= {"debt_ratio", "operating_margin"}


# 기준자료(bok_benchmarks.csv)는 2024·2025년만 있다. 2023년은 업종 기준값이 없는 경우로 쓴다.
NO_BENCHMARK_YEAR = 2023


def test_run_brand_diagnosis_unjudged_shows_data_check_for_ui(references):
    result = run_brand_diagnosis(_tables(year=NO_BENCHMARK_YEAR), references, BRAND, CountingLLM())
    assert result["review_priority"]["level"] is None
    assert result["overall_level"] == "자료 확인 필요"
    assert "자료를 확인" in result["overall_reason"]


def test_run_brand_diagnosis_mapping_year_mismatch_uses_analysis_year_with_warning(references):
    """업종 매핑 근거연도(2025)와 분석연도(2024)가 다르면 2024년 기준값을 쓰고 경고한다."""
    result = run_brand_diagnosis(_tables(year=2024), references, BRAND, CountingLLM())
    priority = result["review_priority"]
    assert priority["benchmark"]["year"] == 2024
    assert priority["benchmark"]["industry_code"] == "G46"
    assert priority["level"] == "보통"  # 부채비율 300%가 2024년 G46 종합값 초과
    assert priority["data_check_needed"] is False
    assert any("일치하지 않습니다" in warning for warning in result["warnings"])
    assert any(flag["issue"] == "업종 기준자료 확인" for flag in result["review_flags"])


def test_run_brand_diagnosis_missing_benchmark_flags_data_check(references):
    """분석연도의 업종 기준값이 없으면 다른 연도 값을 빌려 쓰지 않고 판정하지 않는다."""
    result = run_brand_diagnosis(_tables(year=NO_BENCHMARK_YEAR), references, BRAND, CountingLLM())
    priority = result["review_priority"]
    assert priority["benchmark"] is None
    assert priority["data_check_needed"] is True
    assert priority["level"] is None
    assert any(flag["issue"] == "업종 기준자료 확인" for flag in result["review_flags"])


def test_run_brand_diagnosis_missing_benchmark_keeps_operating_loss_high(references):
    result = run_brand_diagnosis(
        _tables(year=NO_BENCHMARK_YEAR, operating_income=-10.0), references, BRAND, CountingLLM(),
    )
    assert result["review_priority"]["level"] == "높음"
    assert result["review_priority"]["data_check_needed"] is True


def test_run_brand_diagnosis_rejects_the_liter(references):
    llm = CountingLLM()
    with pytest.raises(PipelineError):
        run_brand_diagnosis(_tables("더리터"), references, "더리터", llm)
    assert llm.calls == 0


def test_run_brand_diagnosis_missing_brand_data_raises(references):
    with pytest.raises(PipelineError):
        run_brand_diagnosis(_tables("공차"), references, BRAND, CountingLLM())


def test_run_brand_diagnosis_missing_reference_tables_raises():
    with pytest.raises(PipelineError):
        run_brand_diagnosis(_tables(), {}, BRAND, CountingLLM())


# ── 실제 데이터 9개 브랜드 기대 결과 (설계 문서 3.2) ──────

EXPECTED = {
    "컴포즈커피": "낮음", "도미노피자": "낮음", "투썸플레이스": "낮음",
    "공차": "보통", "이디야커피": "보통", "메가MGC커피": "보통", "명륜진사갈비": "보통",
    "빽다방": "높음", "카페베네": "높음",
}


@pytest.fixture(scope="module")
def real_tables():
    return load_default_tables(DEFAULT_DATA_DIR)


@pytest.mark.parametrize("brand,expected", sorted(EXPECTED.items()))
def test_real_data_expected_review_priority(real_tables, references, brand, expected):
    result = run_brand_diagnosis(real_tables, references, brand, CountingLLM())
    assert result["review_priority"]["level"] == expected


@pytest.mark.parametrize("brand,industry_code", [("도미노피자", "I56"), ("투썸플레이스", "G46")])
def test_real_data_mapping_year_mismatch_applies_2024_benchmark(real_tables, references, brand, industry_code):
    """정보공개서가 2024년까지인 두 브랜드는 2024년 업종 기준값으로 판정하고 연도 차이를 경고한다."""
    result = run_brand_diagnosis(real_tables, references, brand, CountingLLM())
    assert result["year"] == 2024
    assert result["benchmark"]["reference_year"] == 2024
    assert result["benchmark"]["industry_code"] == industry_code
    assert any("일치하지 않습니다" in warning for warning in result["warnings"])
