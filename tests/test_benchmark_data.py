import pytest

from franchise_checkup.data_loader import (
    UnsupportedBrandError,
    get_brand_benchmark,
    load_reference_tables,
    supported_brands,
)


def test_reference_tables_load_and_support_exactly_nine_brands():
    tables = load_reference_tables()

    brands = supported_brands(tables)

    assert len(brands) == 9
    assert "더리터" not in brands
    assert "카페베네" in brands


def test_brand_is_connected_to_exact_year_aggregate_and_median():
    tables = load_reference_tables()

    result = get_brand_benchmark("공차", 2025, tables)

    assert result["available"] is True
    assert result["industry_code"] == "G46"
    assert result["mapping_status"] == "confirmed"
    assert result["metrics"] == {
        "debt_ratio": pytest.approx(104.5),
        "operating_margin": pytest.approx(3.04),
    }
    assert result["medians"] == {
        "debt_ratio": pytest.approx(112.5),
        "operating_margin": pytest.approx(1.8),
    }
    assert {source["metric"] for source in result["sources"]} == {
        "debt_ratio",
        "operating_margin",
    }


def test_unmapped_brand_is_not_silently_assigned_an_industry():
    tables = load_reference_tables()

    with pytest.raises(UnsupportedBrandError, match="지원 대상이 아닙니다"):
        get_brand_benchmark("더리터", 2025, tables)


def test_year_mismatch_uses_requested_year_benchmark_with_warning():
    tables = load_reference_tables()

    result = get_brand_benchmark("공차", 2024, tables)

    assert result["available"] is True
    assert result["metrics"] == {
        "debt_ratio": pytest.approx(106.0),
        "operating_margin": pytest.approx(3.08),
    }
    assert result["medians"] == {
        "debt_ratio": pytest.approx(116.3),
        "operating_margin": pytest.approx(1.9),
    }
    assert any("일치하지 않습니다" in warning for warning in result["warnings"])
    assert any("2024년 업종 기준값을 적용" in warning for warning in result["warnings"])


@pytest.mark.parametrize(
    ("brand", "industry_code", "expected_metrics"),
    [
        (
            "도미노피자",
            "I56",
            {"debt_ratio": 205.18, "operating_margin": 3.15},
        ),
        (
            "투썸플레이스",
            "G46",
            {"debt_ratio": 106.0, "operating_margin": 3.08},
        ),
    ],
)
def test_2024_brands_use_2024_benchmark_and_report_mapping_year_mismatch(
    brand,
    industry_code,
    expected_metrics,
):
    tables = load_reference_tables()

    result = get_brand_benchmark(brand, 2024, tables)

    assert result["available"] is True
    assert result["reference_year"] == 2024
    assert result["industry_code"] == industry_code
    assert result["metrics"] == {
        metric: pytest.approx(value)
        for metric, value in expected_metrics.items()
    }
    assert any("기준연도(2025)" in warning for warning in result["warnings"])
    assert any("분석 기준연도(2024)" in warning for warning in result["warnings"])

