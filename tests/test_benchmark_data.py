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
    assert "브랜드 J" not in brands
    assert "브랜드 H" in brands


def test_brand_is_connected_to_exact_year_aggregate_and_median():
    tables = load_reference_tables()

    result = get_brand_benchmark("브랜드 A", 2025, tables)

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
        get_brand_benchmark("브랜드 J", 2025, tables)


def test_year_mismatch_is_reported_without_falling_back():
    tables = load_reference_tables()

    result = get_brand_benchmark("브랜드 A", 2024, tables)

    assert result["available"] is False
    assert result["metrics"] == {
        "debt_ratio": None,
        "operating_margin": None,
    }
    assert any("일치하지 않습니다" in warning for warning in result["warnings"])
