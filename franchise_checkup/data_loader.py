import pandas as pd
import math
from pandas.errors import EmptyDataError, ParserError
import csv
import math
import os
from io import StringIO
from collections.abc import Iterable
from pathlib import Path
from typing import Any

CSV_NAMES = (
    "hq_financials.csv",
    "franchise_disclosure.csv",
    "region_sales.csv",
    "audit_notes.csv",
    "disclosure_clauses.csv",
)

REQUIRED_COLUMNS = {
    "hq_financials.csv": [
        "brand", "year", "total_liabilities", "total_equity", "capital_stock",
        "revenue", "operating_income",
    ],
    "franchise_disclosure.csv": [
        "brand", "year", "startup_cost", "avg_annual_sales", "stores_begin",
        "contract_terminated", "contract_ended", "related_party", "relationship",
        "transaction_type", "amount",
    ],
    "region_sales.csv": ["brand", "year", "region", "avg_annual_sales"],
    "audit_notes.csv": ["brand", "year", "note_text"],
    "disclosure_clauses.csv": ["brand", "year", "clause_text"],
}

REFERENCE_CSV_NAMES = (
    "brand_industry_map.csv",
    "bok_benchmarks.csv",
)

REFERENCE_REQUIRED_COLUMNS = {
    "brand_industry_map.csv": [
        "brand", "corporate_name", "analysis_year", "industry_code",
        "industry_name", "mapping_status", "benchmark_status",
        "use_i56_benchmark", "revenue_model", "dominant_revenue_share",
        "evidence_type", "evidence_url", "evidence_note",
        "official_industry_code", "official_industry_name",
        "official_data_period",
    ],
    "bok_benchmarks.csv": [
        "reference_year", "industry_code", "industry_name", "company_size",
        "metric", "statistic", "value", "unit", "available", "source_file",
        "pdf_page", "printed_page", "source_url", "source_note",
    ],
}

DEFAULT_DATA_DIR = Path(__file__).resolve().parents[1] / "data"
DEFAULT_DATA_ENV_VAR = "FRANCHISE_DATA_DIR"


class DataLoadError(Exception):
    """업로드 또는 기본 CSV를 읽거나 검증할 수 없을 때 발생하는 예외."""


class UnsupportedBrandError(DataLoadError):
    """내부 기준자료에서 서비스 지원 대상이 아닌 브랜드를 요청한 경우."""


def load_default_tables(
    data_dir: str | Path | None = None,
) -> dict[str, pd.DataFrame]:
    """저장소의 기본 CSV 5종을 읽어 파일명별 데이터프레임으로 반환한다.

    경로는 명시적인 ``data_dir``, ``FRANCHISE_DATA_DIR`` 환경변수,
    프로젝트의 ``data/`` 디렉터리 순으로 선택한다. 따라서 배포 환경에서는
    코드를 변경하지 않고 환경변수로 별도 데이터 디렉터리를 지정할 수 있다.

    Args:
        data_dir: CSV 5종이 있는 디렉터리. 생략하면 환경변수를 확인한 뒤
            값이 없을 때 ``DEFAULT_DATA_DIR``을 사용한다.

    Raises:
        DataLoadError: 데이터 디렉터리·필수 파일·필수 열 또는 CSV 형식에
            문제가 있는 경우.
    """
    try:
        configured_dir = data_dir
        if configured_dir is None:
            configured_dir = os.getenv(DEFAULT_DATA_ENV_VAR) or DEFAULT_DATA_DIR
        root = Path(configured_dir).expanduser()
    except TypeError as error:
        raise DataLoadError("기본 데이터 경로 형식을 확인할 수 없습니다.") from error

    if not root.is_dir():
        raise DataLoadError(f"기본 데이터 디렉터리를 찾을 수 없습니다: {root}")

    missing_files = [name for name in CSV_NAMES if not (root / name).is_file()]
    if missing_files:
        raise DataLoadError(
            f"기본 데이터 필수 파일이 누락되었습니다: {', '.join(missing_files)}"
        )

    tables: dict[str, pd.DataFrame] = {}
    for name in CSV_NAMES:
        try:
            tables[name] = load_csv_table(
                str(root / name),
                REQUIRED_COLUMNS[name],
            )
        except (OSError, ValueError) as error:
            raise DataLoadError(
                f"기본 데이터 {name}을(를) 불러올 수 없습니다: {error}"
            ) from error
    return tables


def _normalize_boolean_column(
    table: pd.DataFrame,
    column: str,
    filename: str,
) -> None:
    """CSV의 true/false 값을 실제 bool로 정규화한다."""
    normalized = table[column].map(
        lambda value: str(value).strip().casefold()
        if not isinstance(value, bool)
        else str(value).casefold()
    )
    invalid = ~normalized.isin({"true", "false"})
    if invalid.any():
        raise DataLoadError(
            f"{filename}의 {column} 열에는 true 또는 false만 사용할 수 있습니다."
        )
    table[column] = normalized.eq("true")


def _normalize_integer_column(
    table: pd.DataFrame,
    column: str,
    filename: str,
) -> None:
    """연도 열을 결측 없는 정수로 정규화한다."""
    numeric = pd.to_numeric(table[column], errors="coerce")
    invalid = numeric.isna() | ((numeric % 1) != 0)
    if invalid.any():
        raise DataLoadError(f"{filename}의 {column} 열에 올바르지 않은 연도가 있습니다.")
    table[column] = numeric.astype(int)


def _normalize_reference_tables(
    tables: dict[str, pd.DataFrame],
) -> dict[str, pd.DataFrame]:
    """내부 기준자료의 타입, 중복 키와 사용 가능한 값을 검증한다."""
    mapping = tables["brand_industry_map.csv"].copy()
    benchmarks = tables["bok_benchmarks.csv"].copy()

    _normalize_integer_column(
        mapping, "analysis_year", "brand_industry_map.csv"
    )
    _normalize_boolean_column(
        mapping, "use_i56_benchmark", "brand_industry_map.csv"
    )
    _normalize_integer_column(
        benchmarks, "reference_year", "bok_benchmarks.csv"
    )
    _normalize_boolean_column(
        benchmarks, "available", "bok_benchmarks.csv"
    )

    for column in ("brand", "industry_code", "mapping_status", "benchmark_status"):
        mapping[column] = mapping[column].fillna("").astype(str).str.strip()
    for column in ("industry_code", "metric", "statistic", "company_size"):
        benchmarks[column] = benchmarks[column].fillna("").astype(str).str.strip()

    if (mapping["brand"] == "").any():
        raise DataLoadError("brand_industry_map.csv의 brand 값은 비어 있을 수 없습니다.")
    if mapping["brand"].duplicated().any():
        duplicates = sorted(mapping.loc[mapping["brand"].duplicated(False), "brand"].unique())
        raise DataLoadError(
            "brand_industry_map.csv에 브랜드가 중복되어 있습니다: "
            + ", ".join(duplicates)
        )

    benchmark_key = [
        "reference_year", "industry_code", "company_size", "metric", "statistic"
    ]
    if benchmarks.duplicated(benchmark_key).any():
        raise DataLoadError("bok_benchmarks.csv에 동일한 업종·연도·지표가 중복되어 있습니다.")

    raw_values = benchmarks["value"]
    numeric_values = pd.to_numeric(raw_values, errors="coerce")
    invalid_numeric = raw_values.notna() & raw_values.astype(str).str.strip().ne("") & numeric_values.isna()
    if invalid_numeric.any():
        raise DataLoadError("bok_benchmarks.csv의 value 열에 숫자가 아닌 값이 있습니다.")
    if (benchmarks["available"] & numeric_values.isna()).any():
        raise DataLoadError(
            "bok_benchmarks.csv에서 available=true인 행에는 value가 필요합니다."
        )
    benchmarks["value"] = numeric_values

    return {
        "brand_industry_map.csv": mapping,
        "bok_benchmarks.csv": benchmarks,
    }


def load_reference_tables(
    data_dir: str | Path | None = None,
) -> dict[str, pd.DataFrame]:
    """한국은행 기준자료와 브랜드 업종 매핑을 별도 내부 자료로 읽는다.

    사용자 업로드 대상인 기본 CSV 5종과 섞지 않으며, 파일·스키마·타입 및
    중복 키를 검증한 복사본을 반환한다.
    """
    try:
        root = DEFAULT_DATA_DIR if data_dir is None else Path(data_dir).expanduser()
    except TypeError as error:
        raise DataLoadError("내부 기준자료 경로 형식을 확인할 수 없습니다.") from error

    if not root.is_dir():
        raise DataLoadError(f"내부 기준자료 디렉터리를 찾을 수 없습니다: {root}")

    missing_files = [
        name for name in REFERENCE_CSV_NAMES if not (root / name).is_file()
    ]
    if missing_files:
        raise DataLoadError(
            "내부 기준자료 필수 파일이 누락되었습니다: " + ", ".join(missing_files)
        )

    tables: dict[str, pd.DataFrame] = {}
    for name in REFERENCE_CSV_NAMES:
        try:
            tables[name] = load_csv_table(
                str(root / name), REFERENCE_REQUIRED_COLUMNS[name]
            )
        except (OSError, ValueError) as error:
            raise DataLoadError(f"내부 기준자료 {name}을 불러올 수 없습니다: {error}") from error
    return _normalize_reference_tables(tables)


def supported_brands(reference_tables: dict[str, pd.DataFrame]) -> list[str]:
    """확정·잠정 업종 매핑과 기준자료가 모두 있는 지원 브랜드를 반환한다."""
    try:
        mapping = reference_tables["brand_industry_map.csv"]
    except (KeyError, TypeError) as error:
        raise DataLoadError("브랜드 업종 매핑 자료가 없습니다.") from error
    if not isinstance(mapping, pd.DataFrame):
        raise DataLoadError("브랜드 업종 매핑 자료 형식이 올바르지 않습니다.")

    mask = (
        mapping["mapping_status"].isin({"confirmed", "provisional"})
        & mapping["benchmark_status"].eq("available")
        & mapping["industry_code"].ne("UNMAPPED")
    )
    return sorted(mapping.loc[mask, "brand"].astype(str).str.strip().tolist())


def get_brand_benchmark(
    brand: str,
    reference_year: int,
    reference_tables: dict[str, pd.DataFrame],
) -> dict[str, Any]:
    """브랜드를 같은 연도의 한국은행 업종 종합값과 연결한다.

    기준연도가 매핑의 분석연도와 다르거나 필수 종합값이 없으면 값을 임의로
    대체하지 않고 ``available=False``와 경고를 반환한다.
    """
    if not isinstance(brand, str) or not brand.strip():
        raise ValueError("brand must be a non-empty string")
    if isinstance(reference_year, bool) or not isinstance(reference_year, int):
        raise ValueError("reference_year must be an integer")

    mapping = reference_tables.get("brand_industry_map.csv")
    benchmarks = reference_tables.get("bok_benchmarks.csv")
    if not isinstance(mapping, pd.DataFrame) or not isinstance(benchmarks, pd.DataFrame):
        raise DataLoadError("브랜드 매핑 또는 한국은행 기준자료가 없습니다.")

    brand_name = brand.strip()
    rows = mapping.loc[mapping["brand"] == brand_name]
    if rows.empty:
        raise UnsupportedBrandError(f"지원하지 않는 브랜드입니다: {brand_name}")
    if len(rows) != 1:
        raise DataLoadError(f"브랜드 업종 매핑이 중복되어 있습니다: {brand_name}")
    row = rows.iloc[0]

    if (
        row["mapping_status"] not in {"confirmed", "provisional"}
        or row["benchmark_status"] != "available"
        or row["industry_code"] == "UNMAPPED"
    ):
        raise UnsupportedBrandError(
            f"{brand_name}은 비교 업종을 확정하기 어려워 현재 분석 지원 대상이 아닙니다."
        )

    warnings: list[str] = []
    if row["mapping_status"] == "provisional":
        warnings.append(f"{brand_name}의 비교 업종 매핑은 잠정값입니다.")

    mapping_year = int(row["analysis_year"])
    metrics = {"debt_ratio": None, "operating_margin": None}
    medians = {"debt_ratio": None, "operating_margin": None}
    sources: list[dict[str, Any]] = []
    if mapping_year != reference_year:
        warnings.append(
            f"{brand_name}의 업종 매핑 기준연도({mapping_year})와 분석 기준연도"
            f"({reference_year})가 일치하지 않습니다."
        )
    else:
        selected = benchmarks.loc[
            (benchmarks["reference_year"] == reference_year)
            & (benchmarks["industry_code"] == row["industry_code"])
            & (benchmarks["company_size"] == "전체 기업")
        ]
        for metric in metrics:
            aggregate = selected.loc[
                (selected["metric"] == metric)
                & (selected["statistic"] == "aggregate")
            ]
            if len(aggregate) == 1 and bool(aggregate.iloc[0]["available"]):
                metrics[metric] = float(aggregate.iloc[0]["value"])
                source = aggregate.iloc[0]
                sources.append({
                    "metric": metric,
                    "source_file": source["source_file"],
                    "source_url": source["source_url"],
                    "source_note": source["source_note"],
                })
            else:
                warnings.append(
                    f"{reference_year}년 {row['industry_code']} 업종의 {metric} 종합값을 "
                    "확인할 수 없습니다."
                )

            median = selected.loc[
                (selected["metric"] == metric)
                & (selected["statistic"] == "median")
            ]
            if len(median) == 1 and bool(median.iloc[0]["available"]):
                medians[metric] = float(median.iloc[0]["value"])

    return {
        "brand": brand_name,
        "reference_year": reference_year,
        "industry_code": row["industry_code"],
        "industry_name": row["industry_name"],
        "mapping_status": row["mapping_status"],
        "available": all(value is not None for value in metrics.values()),
        "metrics": metrics,
        "medians": medians,
        "sources": sources,
        "warnings": warnings,
    }


def load_tables_from_uploads(
    uploaded_files: Iterable[Any],
) -> dict[str, pd.DataFrame]:
    """Load and validate the required CSV tables from uploaded file objects."""
    try:
        files = list(uploaded_files)
    except TypeError as error:
        raise DataLoadError("업로드 파일 목록을 읽을 수 없습니다.") from error

    files_by_name: dict[str, Any] = {}
    duplicate_names: set[str] = set()
    for uploaded_file in files:
        name = getattr(uploaded_file, "name", None)
        if not isinstance(name, str) or not name.strip():
            raise DataLoadError("업로드 파일 이름을 확인할 수 없습니다.")
        if name in files_by_name:
            duplicate_names.add(name)
            continue
        files_by_name[name] = uploaded_file

    if duplicate_names:
        names = ", ".join(sorted(duplicate_names))
        raise DataLoadError(f"{names} 파일이 중복 업로드되었습니다.")

    missing_files = [name for name in CSV_NAMES if name not in files_by_name]
    if missing_files:
        raise DataLoadError(
            f"필수 파일이 누락되었습니다: {', '.join(missing_files)}"
        )

    tables: dict[str, pd.DataFrame] = {}
    for name in CSV_NAMES:
        tables[name] = _load_uploaded_csv(
            files_by_name[name],
            name,
            REQUIRED_COLUMNS[name],
        )
    return tables


def _load_uploaded_csv(
    uploaded_file: Any,
    filename: str,
    required_columns: list[str],
) -> pd.DataFrame:
    """Read one uploaded CSV with UTF-8 and CP949 fallback."""
    try:
        uploaded_file.seek(0)
        raw_data = uploaded_file.read()
    except (AttributeError, OSError, TypeError) as error:
        raise DataLoadError(f"{filename} 파일을 읽을 수 없습니다.") from error

    if not raw_data:
        raise DataLoadError(f"{filename} 파일이 비어 있습니다.")
    if isinstance(raw_data, str):
        decoded = raw_data
    elif isinstance(raw_data, bytes):
        try:
            decoded = raw_data.decode("utf-8")
        except UnicodeDecodeError:
            try:
                uploaded_file.seek(0)
                raw_data = uploaded_file.read()
                decoded = raw_data.decode("cp949")
            except (AttributeError, OSError, TypeError, UnicodeDecodeError) as error:
                raise DataLoadError(
                    f"{filename} 파일을 UTF-8 또는 CP949로 읽을 수 없습니다."
                ) from error
    else:
        raise DataLoadError(f"{filename} 파일 형식을 처리할 수 없습니다.")

    if not decoded.strip():
        raise DataLoadError(f"{filename} 파일이 비어 있습니다.")

    try:
        try:
            dialect = csv.Sniffer().sniff(decoded[:4096], delimiters=",;")
            delimiter = dialect.delimiter
        except csv.Error:
            delimiter = ","
        table = pd.read_csv(StringIO(decoded), sep=delimiter)
    except (EmptyDataError, ParserError, UnicodeDecodeError, csv.Error) as error:
        raise DataLoadError(f"{filename} CSV 형식이 올바르지 않습니다.") from error

    missing_columns = [
        column for column in required_columns if column not in table.columns
    ]
    if missing_columns:
        missing = "', '".join(missing_columns)
        raise DataLoadError(
            f"{filename}에 필수 열 '{missing}'가 없습니다."
        )
    return table


def load_csv_table(filepath: str, required_cols: list[str]) -> pd.DataFrame:
    """Load a comma- or semicolon-delimited CSV and validate required columns."""

    # 수정 1: required_cols 자료형 검증
    if not isinstance(required_cols, list) or not all(
        isinstance(col, str) and col.strip() for col in required_cols
    ):
        raise ValueError("required_cols must be a list of non-empty strings")

    # 수정 2: 지원 구분자 확인
    try:
        try:
            with open(filepath, "r", encoding="utf-8", newline="") as f:
                sample = f.read(4096)
            encoding = "utf-8"
        except UnicodeDecodeError:
            with open(filepath, "r", encoding="cp949", newline="") as f:
                sample = f.read(4096)
            encoding = "cp949"

        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;")
            delimiter = dialect.delimiter
        except csv.Error:
            # 단일 열 CSV도 허용
            delimiter = ","

        data = pd.read_csv(
            filepath,
            encoding=encoding,
            sep=delimiter,
        )

    except EmptyDataError as error:
        raise ValueError(
            f"CSV file has no header row: {filepath}"
        ) from error
    except ParserError as error:
        raise ValueError(
            f"CSV file could not be parsed: {filepath}"
        ) from error
    except UnicodeDecodeError as error:
        raise ValueError(
            f"CSV file could not be decoded as UTF-8 or CP949: {filepath}"
        ) from error

    missing_cols = [
        col for col in required_cols
        if col not in data.columns
    ]

    if missing_cols:
        raise ValueError(
            f"Missing required columns: {', '.join(missing_cols)}"
        )

    return data


def validate_user_input(raw: dict) -> dict:
    """Validate and normalize franchise financial health-check user input."""
    required_keys = (
        "brand",
        "region",
        "deposit",
        "key_money",
        "loan_amount",
        "loan_rate",
        "user_type",
    )

    if not isinstance(raw, dict):
        raise ValueError("raw must be a dict")

    missing_keys = [key for key in required_keys if key not in raw]
    if missing_keys:
        raise ValueError(f"Missing required keys: {', '.join(missing_keys)}")

    normalized_brand = raw["brand"]
    normalized_region = raw["region"]
    if not isinstance(normalized_brand, str) or not normalized_brand.strip():
        raise ValueError("brand must be a non-empty string")
    if not isinstance(normalized_region, str) or not normalized_region.strip():
        raise ValueError("region must be a non-empty string")

    normalized_values = {}
    for key in ("deposit", "key_money", "loan_amount", "loan_rate"):
        value = raw[key]
        if isinstance(value, bool):
            raise ValueError(f"{key} must be a finite number")
        try:
            numeric_value = float(value)
        except (TypeError, ValueError) as error:
            raise ValueError(f"{key} must be a finite number") from error
        if not math.isfinite(numeric_value):
            raise ValueError(f"{key} must be a finite number")
        normalized_values[key] = numeric_value

    for key in ("deposit", "key_money", "loan_amount"):
        if normalized_values[key] < 0:
            raise ValueError(f"{key} must be at least 0")
    if not 0 <= normalized_values["loan_rate"] <= 100:
        raise ValueError("loan_rate must be between 0 and 100")

    # 수정 1: 사용자 유형 자료형 검증
    if not isinstance(raw["user_type"], str):
        raise ValueError("user_type must be a string")

    # 수정 2: 사용자 유형의 앞뒤 공백 제거
    normalized_user_type = raw["user_type"].strip()

    if normalized_user_type not in ("예비", "기존"):
        raise ValueError("user_type must be '예비' or '기존'")

    return {
        "brand": normalized_brand.strip(),
        "region": normalized_region.strip(),
        **normalized_values,
        "user_type": normalized_user_type,
    }


def select_avg_sales(
    disc_row: dict,
    region_rows: pd.DataFrame,
    region: str
) -> dict:
    """Select a valid regional average sale or fall back to the national value."""
    if not isinstance(region, str) or not region.strip():
        raise ValueError("region must be a non-empty string")
    if not isinstance(disc_row, dict):
        raise ValueError("disc_row must be a dict")
    if not isinstance(region_rows, pd.DataFrame):
        raise ValueError("region_rows must be a pandas DataFrame")
    if not {"region", "avg_annual_sales"}.issubset(region_rows.columns):
        raise ValueError(
            "region_rows must contain region and avg_annual_sales columns"
        )

    # 수정 1: 지역명 앞뒤 공백 제거
    region = region.strip()

    matching_rows = region_rows.loc[region_rows["region"] == region]
    if len(matching_rows) > 1:
        raise ValueError(f"Duplicate regional data found for region: {region}")

    if len(matching_rows) == 1:
        regional_value = matching_rows.iloc[0]["avg_annual_sales"]
        if not isinstance(regional_value, bool):
            try:
                regional_value = float(regional_value)
            except (TypeError, ValueError):
                regional_value = None
            if regional_value is not None and math.isfinite(regional_value):
                if regional_value > 0:
                    return {"value": regional_value, "basis": region}

    # 수정 2: 전국 평균매출이 실제로 필요할 때 검증
    if "avg_annual_sales" not in disc_row:
        raise ValueError("disc_row must contain avg_annual_sales")

    national_value = disc_row["avg_annual_sales"]
    if isinstance(national_value, bool):
        raise ValueError("National average sales must be a positive finite number")
    try:
        national_value = float(national_value)
    except (TypeError, ValueError) as error:
        raise ValueError(
            "National average sales must be a positive finite number"
        ) from error
    if not math.isfinite(national_value) or national_value <= 0:
        raise ValueError("National average sales must be a positive finite number")

    return {"value": national_value, "basis": "전국"}
