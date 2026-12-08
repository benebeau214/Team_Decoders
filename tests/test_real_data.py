"""익명화된 실제 데이터 5종의 품질 계약 테스트.

기본 저장소 데이터 또는 별도 검증본이 있는 디렉터리를 ``REAL_DATA_DIR``로
지정해 스키마·브랜드·알려진 결측과 경계값을 검사한다.
"""

from __future__ import annotations

import math
import os
from pathlib import Path

import pandas as pd
import pytest

from franchise_checkup.data_loader import REQUIRED_COLUMNS, load_csv_table


EXPECTED_BRANDS = {
    "브랜드 A",
    "브랜드 B",
    "브랜드 C",
    "브랜드 D",
    "브랜드 E",
    "브랜드 F",
    "브랜드 G",
    "브랜드 H",
    "브랜드 I",
    "브랜드 J",
}

EXPECTED_ROWS = {
    "hq_financials.csv": 32,
    "franchise_disclosure.csv": 30,
    "region_sales.csv": 155,
    "audit_notes.csv": 38,
    "disclosure_clauses.csv": 10,
}

KEY_COLUMNS = {
    "hq_financials.csv": ["brand", "year"],
    "franchise_disclosure.csv": ["brand", "year"],
    "region_sales.csv": ["brand", "year", "region"],
    "audit_notes.csv": ["brand", "year"],
    "disclosure_clauses.csv": ["brand", "year"],
}

EXPECTED_ANALYSIS_YEARS = {
    "브랜드 A": 2025,
    "브랜드 B": 2025,
    "브랜드 C": 2024,
    "브랜드 D": 2024,
    "브랜드 E": 2025,
    "브랜드 F": 2025,
    "브랜드 G": 2025,
    "브랜드 H": 2025,
    "브랜드 I": 2025,
    "브랜드 J": 2025,
}

OFFICIAL_REGIONS = {
    "강원특별자치도",
    "경기도",
    "경상남도",
    "경상북도",
    "광주광역시",
    "대구광역시",
    "대전광역시",
    "부산광역시",
    "서울특별시",
    "세종특별자치시",
    "울산광역시",
    "인천광역시",
    "전라남도",
    "전북특별자치도",
    "제주특별자치도",
    "충청남도",
    "충청북도",
}


@pytest.fixture(scope="session")
def real_data_dir() -> Path:
    raw_path = os.getenv("REAL_DATA_DIR")
    if not raw_path:
        pytest.skip("REAL_DATA_DIR이 없어 비공개 실제 데이터 검사를 건너뜁니다.")
    data_dir = Path(raw_path)
    assert data_dir.is_dir(), f"REAL_DATA_DIR 디렉터리가 없습니다: {data_dir}"
    return data_dir


@pytest.fixture(scope="session")
def real_tables(real_data_dir: Path) -> dict[str, pd.DataFrame]:
    return {
        name: load_csv_table(str(real_data_dir / name), columns)
        for name, columns in REQUIRED_COLUMNS.items()
    }


def _brand_year_pairs(table: pd.DataFrame) -> set[tuple[str, int]]:
    return {
        (str(row.brand).strip(), int(row.year))
        for row in table[["brand", "year"]].itertuples(index=False)
    }


def test_real_data_loads_five_files_with_expected_schema_and_rows(real_tables):
    assert set(real_tables) == set(REQUIRED_COLUMNS)
    for name, table in real_tables.items():
        assert list(table.columns) == REQUIRED_COLUMNS[name]
        assert len(table) == EXPECTED_ROWS[name]


def test_real_data_has_same_ten_standardized_brands_in_every_file(real_tables):
    for name, table in real_tables.items():
        brands = set(table["brand"].dropna().astype(str))
        assert brands == EXPECTED_BRANDS, name
        assert all(brand == brand.strip() for brand in brands), name


def test_real_data_has_no_duplicate_composite_keys(real_tables):
    for name, key_columns in KEY_COLUMNS.items():
        duplicates = real_tables[name].loc[
            real_tables[name].duplicated(key_columns, keep=False), key_columns
        ]
        assert duplicates.empty, f"{name} 중복 키:\n{duplicates}"


def test_each_brand_has_expected_common_analysis_year(real_tables):
    financial = real_tables["hq_financials.csv"]
    disclosure = real_tables["franchise_disclosure.csv"]

    for brand, expected_year in EXPECTED_ANALYSIS_YEARS.items():
        financial_years = set(financial.loc[financial["brand"] == brand, "year"])
        disclosure_years = set(disclosure.loc[disclosure["brand"] == brand, "year"])
        common_years = financial_years & disclosure_years
        assert common_years, brand
        assert int(max(common_years)) == expected_year, brand


def test_selected_year_has_investment_inputs_and_region_sales(real_tables):
    disclosure = real_tables["franchise_disclosure.csv"]
    region_sales = real_tables["region_sales.csv"]

    for brand, year in EXPECTED_ANALYSIS_YEARS.items():
        selected = disclosure.loc[
            (disclosure["brand"] == brand) & (disclosure["year"] == year)
        ]
        assert len(selected) == 1, (brand, year)
        assert float(selected.iloc[0]["startup_cost"]) > 0
        assert float(selected.iloc[0]["avg_annual_sales"]) > 0

        regions = region_sales.loc[
            (region_sales["brand"] == brand) & (region_sales["year"] == year)
        ]
        assert not regions.empty, (brand, year)


def test_numeric_columns_are_finite_and_respect_allowed_ranges(real_tables):
    financial = real_tables["hq_financials.csv"]
    disclosure = real_tables["franchise_disclosure.csv"]
    region_sales = real_tables["region_sales.csv"]

    for column in ("total_liabilities", "total_equity", "revenue", "operating_income"):
        values = pd.to_numeric(financial[column], errors="coerce")
        assert values.notna().all(), column
        assert values.map(math.isfinite).all(), column

    assert (financial["total_liabilities"] >= 0).all()
    assert (financial["revenue"] >= 0).all()
    non_missing_capital = financial["capital_stock"].dropna()
    assert non_missing_capital.map(math.isfinite).all()
    assert (non_missing_capital >= 0).all()

    for column in ("stores_begin", "contract_terminated", "contract_ended"):
        values = pd.to_numeric(disclosure[column], errors="coerce")
        assert values.notna().all(), column
        assert values.map(math.isfinite).all(), column
        assert (values >= 0).all(), column

    regional_values = pd.to_numeric(region_sales["avg_annual_sales"], errors="coerce")
    assert regional_values.notna().all()
    assert regional_values.map(math.isfinite).all()
    assert (regional_values >= 0).all()


def test_known_missing_and_non_numeric_values_are_preserved(real_tables):
    financial = real_tables["hq_financials.csv"]
    disclosure = real_tables["franchise_disclosure.csv"]

    missing_capital = financial.loc[
        financial["capital_stock"].isna(), ["brand", "year"]
    ]
    assert set(map(tuple, missing_capital.to_records(index=False))) == {
        ("브랜드 H", 2025)
    }

    assert disclosure["startup_cost"].isna().sum() == 20
    assert disclosure["avg_annual_sales"].isna().sum() == 20

    disclosed_amounts = set(disclosure["amount"].dropna().astype(str))
    assert disclosed_amounts == {"비공개"}


def test_regions_use_official_names_and_known_zero_values(real_tables):
    region_sales = real_tables["region_sales.csv"]
    assert set(region_sales["region"]) <= OFFICIAL_REGIONS

    region_counts = region_sales.groupby("brand")["region"].nunique().to_dict()
    assert region_counts["브랜드 H"] == 7
    assert region_counts["브랜드 J"] == 13
    assert region_counts["브랜드 I"] == 16
    assert all(
        count == 17
        for brand, count in region_counts.items()
        if brand not in {"브랜드 H", "브랜드 J", "브랜드 I"}
    )

    zero_rows = region_sales.loc[
        region_sales["avg_annual_sales"] == 0, ["brand", "year", "region"]
    ]
    assert set(map(tuple, zero_rows.to_records(index=False))) == {
        ("브랜드 C", 2024, "세종특별자치시"),
        ("브랜드 C", 2024, "제주특별자치도"),
    }


def test_selected_year_document_coverage_matches_known_limitations(real_tables):
    audit_pairs = _brand_year_pairs(real_tables["audit_notes.csv"])
    clause_pairs = _brand_year_pairs(real_tables["disclosure_clauses.csv"])

    for brand, year in EXPECTED_ANALYSIS_YEARS.items():
        if brand == "브랜드 H":
            assert (brand, year) not in audit_pairs
        else:
            assert (brand, year) in audit_pairs
        assert (brand, year) in clause_pairs
