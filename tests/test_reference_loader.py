from pathlib import Path

import pandas as pd
import pytest

from franchise_checkup.data_loader import DataLoadError, load_reference_tables


DATA_DIR = Path(__file__).resolve().parents[1] / "data"


def _copy_reference_csvs(destination: Path) -> None:
    for name in ("brand_industry_map.csv", "bok_benchmarks.csv"):
        table = pd.read_csv(DATA_DIR / name)
        table.to_csv(destination / name, index=False, encoding="utf-8")


def test_reference_loader_reports_all_missing_files(tmp_path):
    with pytest.raises(DataLoadError, match="brand_industry_map.csv") as error:
        load_reference_tables(tmp_path)

    assert "bok_benchmarks.csv" in str(error.value)


def test_reference_loader_rejects_missing_required_column(tmp_path):
    _copy_reference_csvs(tmp_path)
    mapping_path = tmp_path / "brand_industry_map.csv"
    mapping = pd.read_csv(mapping_path).drop(columns=["industry_code"])
    mapping.to_csv(mapping_path, index=False, encoding="utf-8")

    with pytest.raises(DataLoadError, match="industry_code"):
        load_reference_tables(tmp_path)


def test_available_benchmark_cannot_have_missing_value(tmp_path):
    _copy_reference_csvs(tmp_path)
    benchmark_path = tmp_path / "bok_benchmarks.csv"
    benchmarks = pd.read_csv(benchmark_path)
    available_index = benchmarks.index[
        benchmarks["available"].astype(str).str.lower() == "true"
    ][0]
    benchmarks.loc[available_index, "value"] = None
    benchmarks.to_csv(benchmark_path, index=False, encoding="utf-8")

    with pytest.raises(DataLoadError, match="available=true"):
        load_reference_tables(tmp_path)
