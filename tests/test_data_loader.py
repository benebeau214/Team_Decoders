
from io import BytesIO

import pandas as pd
import pytest

import franchise_checkup.data_loader as data_loader
from franchise_checkup.data_loader import (
    CSV_NAMES,
    REQUIRED_COLUMNS,
    DataLoadError,
    load_csv_table,
    load_default_tables,
    load_tables_from_uploads,
    validate_user_input,
    select_avg_sales,
)


# 1. load_csv_table

def test_load_csv_normal(tmp_path):
    path = tmp_path / "sample.csv"
    path.write_text(
        "brand,year,revenue\nA,2025,150000\n",
        encoding="utf-8",
    )

    result = load_csv_table(
        str(path), ["brand", "year", "revenue"]
    )

    assert isinstance(result, pd.DataFrame)
    assert len(result) == 1
    assert list(result.columns) == [
        "brand", "year", "revenue"
    ]


def test_load_csv_boundary(tmp_path):
    path = tmp_path / "empty.csv"
    path.write_text(
        "brand,year,revenue\n",
        encoding="utf-8",
    )

    result = load_csv_table(
        str(path), ["brand", "year", "revenue"]
    )

    assert result.empty
    assert list(result.columns) == [
        "brand", "year", "revenue"
    ]


def test_load_csv_exception(tmp_path):
    path = tmp_path / "missing.csv"
    path.write_text(
        "brand,year\nA,2025\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError):
        load_csv_table(
            str(path), ["brand", "year", "revenue"]
        )

# 2. validate_user_input

def test_validate_normal():
    raw = {
        "brand": "A브랜드",
        "region": "서울",
        "deposit": 2000,
        "key_money": 3000,
        "loan_amount": 1000,
        "loan_rate": 5.0,
        "user_type": "예비",
    }

    result = validate_user_input(raw)

    assert result["deposit"] == 2000.0
    assert result["loan_rate"] == 5.0
    assert result["user_type"] == "예비"


def test_validate_boundary():
    raw = {
        "brand": "A브랜드",
        "region": "서울",
        "deposit": 0,
        "key_money": 0,
        "loan_amount": 0,
        "loan_rate": 0,
        "user_type": "예비",
    }

    result = validate_user_input(raw)

    assert result["deposit"] == 0.0
    assert result["key_money"] == 0.0
    assert result["loan_amount"] == 0.0
    assert result["loan_rate"] == 0.0


def test_validate_exception():
    raw = {
        "brand": "A브랜드",
        "region": "서울",
        "deposit": -1000,
        "key_money": 3000,
        "loan_amount": 1000,
        "loan_rate": 5.0,
        "user_type": "예비",
    }

    with pytest.raises(ValueError):
        validate_user_input(raw)

# 3. select_avg_sales

def test_select_sales_normal():
    disc_row = {"avg_annual_sales": 24000}

    region_rows = pd.DataFrame([
        {"region": "서울", "avg_annual_sales": 30000},
        {"region": "경기", "avg_annual_sales": 26000},
    ])

    result = select_avg_sales(
        disc_row, region_rows, "서울"
    )

    assert result["value"] == 30000
    assert result["basis"] == "서울"


def test_select_sales_boundary():
    disc_row = {"avg_annual_sales": 24000}

    region_rows = pd.DataFrame([
        {"region": "경기", "avg_annual_sales": 26000},
    ])

    result = select_avg_sales(
        disc_row, region_rows, "서울"
    )

    assert result["value"] == 24000
    assert result["basis"] == "전국"


def test_select_sales_exception():
    disc_row = {"avg_annual_sales": None}

    region_rows = pd.DataFrame([
        {"region": "경기", "avg_annual_sales": 26000},
    ])

    with pytest.raises(ValueError):
        select_avg_sales(
            disc_row, region_rows, "서울"
        )


# 4. load_tables_from_uploads

def _uploaded_csv(name, encoding="utf-8", columns=None):
    columns = columns or REQUIRED_COLUMNS[name]
    content = ",".join(columns) + "\n"
    content += ",".join("값" for _ in columns) + "\n"
    uploaded_file = BytesIO(content.encode(encoding))
    uploaded_file.name = name
    return uploaded_file


def _complete_uploads(encoding="utf-8"):
    return [_uploaded_csv(name, encoding) for name in CSV_NAMES]


def test_load_tables_from_uploads_utf8_returns_expected_tables():
    result = load_tables_from_uploads(_complete_uploads())

    assert list(result) == list(CSV_NAMES)
    assert all(isinstance(table, pd.DataFrame) for table in result.values())
    for name in CSV_NAMES:
        assert set(REQUIRED_COLUMNS[name]).issubset(result[name].columns)


def test_load_tables_from_uploads_cp949_retries_after_utf8_failure():
    result = load_tables_from_uploads(_complete_uploads(encoding="cp949"))

    assert list(result) == list(CSV_NAMES)
    assert result["audit_notes.csv"].iloc[0]["note_text"] == "값"


def test_load_tables_from_uploads_missing_file_raises_data_load_error():
    files = _complete_uploads()[:-1]

    with pytest.raises(DataLoadError, match="disclosure_clauses.csv"):
        load_tables_from_uploads(files)


def test_load_tables_from_uploads_duplicate_file_raises_data_load_error():
    files = _complete_uploads()
    files.append(_uploaded_csv(CSV_NAMES[0]))

    with pytest.raises(DataLoadError, match="중복"):
        load_tables_from_uploads(files)


def test_load_tables_from_uploads_reports_all_duplicate_names_once():
    files = _complete_uploads()
    for name in ("region_sales.csv", "audit_notes.csv", "region_sales.csv"):
        files.append(_uploaded_csv(name))

    with pytest.raises(DataLoadError) as error:
        load_tables_from_uploads(files)

    message = str(error.value)
    assert message.count("audit_notes.csv") == 1
    assert message.count("region_sales.csv") == 1


def test_load_tables_from_uploads_missing_column_names_file_and_column():
    missing_column = REQUIRED_COLUMNS["hq_financials.csv"][0]
    files = [
        _uploaded_csv(
            name,
            columns=(
                [column for column in REQUIRED_COLUMNS[name] if column != missing_column]
                if name == "hq_financials.csv"
                else None
            ),
        )
        for name in CSV_NAMES
    ]

    with pytest.raises(
        DataLoadError,
        match=rf"hq_financials\.csv에 필수 열 '{missing_column}'",
    ):
        load_tables_from_uploads(files)


def test_load_tables_from_uploads_empty_file_raises_data_load_error():
    empty_file = BytesIO()
    empty_file.name = CSV_NAMES[0]
    files = [empty_file, *_complete_uploads()[1:]]

    with pytest.raises(DataLoadError, match="hq_financials.csv"):
        load_tables_from_uploads(files)


def test_load_tables_from_uploads_malformed_csv_raises_data_load_error():
    malformed_file = BytesIO(b'"unterminated\n')
    malformed_file.name = CSV_NAMES[0]
    files = [malformed_file, *_complete_uploads()[1:]]

    with pytest.raises(DataLoadError, match="hq_financials.csv"):
        load_tables_from_uploads(files)


# 5. load_default_tables

def _write_default_csv_set(data_dir):
    data_dir.mkdir(parents=True, exist_ok=True)
    for name, columns in REQUIRED_COLUMNS.items():
        values = ["값" for _ in columns]
        (data_dir / name).write_text(
            ",".join(columns) + "\n" + ",".join(values) + "\n",
            encoding="utf-8",
        )


def test_load_default_tables_uses_project_default_directory(tmp_path, monkeypatch):
    default_dir = tmp_path / "data"
    _write_default_csv_set(default_dir)
    monkeypatch.setattr(data_loader, "DEFAULT_DATA_DIR", default_dir)
    monkeypatch.delenv("FRANCHISE_DATA_DIR", raising=False)

    result = load_default_tables()

    assert list(result) == list(CSV_NAMES)
    assert all(isinstance(table, pd.DataFrame) for table in result.values())


def test_load_default_tables_accepts_explicit_data_directory(tmp_path, monkeypatch):
    data_dir = tmp_path / "private-real-data"
    environment_dir = tmp_path / "environment-data"
    _write_default_csv_set(data_dir)
    _write_default_csv_set(environment_dir)
    monkeypatch.setenv("FRANCHISE_DATA_DIR", str(environment_dir))

    result = load_default_tables(data_dir)

    assert list(result) == list(CSV_NAMES)
    assert result["audit_notes.csv"].iloc[0]["note_text"] == "값"


def test_load_default_tables_uses_environment_data_directory(tmp_path, monkeypatch):
    environment_dir = tmp_path / "environment-data"
    _write_default_csv_set(environment_dir)
    monkeypatch.setenv("FRANCHISE_DATA_DIR", str(environment_dir))

    result = load_default_tables()

    assert list(result) == list(CSV_NAMES)
    assert result["audit_notes.csv"].iloc[0]["note_text"] == "값"


def test_load_default_tables_rejects_missing_environment_directory(
    tmp_path, monkeypatch
):
    missing_dir = tmp_path / "missing-environment-data"
    monkeypatch.setenv("FRANCHISE_DATA_DIR", str(missing_dir))

    with pytest.raises(DataLoadError, match="기본 데이터 디렉터리"):
        load_default_tables()


def test_load_default_tables_rejects_missing_data_directory(tmp_path):
    missing_dir = tmp_path / "missing-data"

    with pytest.raises(DataLoadError, match="기본 데이터 디렉터리"):
        load_default_tables(missing_dir)


def test_load_default_tables_reports_all_missing_files(tmp_path):
    data_dir = tmp_path / "data"
    _write_default_csv_set(data_dir)
    (data_dir / "audit_notes.csv").unlink()
    (data_dir / "region_sales.csv").unlink()

    with pytest.raises(DataLoadError) as error:
        load_default_tables(data_dir)

    message = str(error.value)
    assert "audit_notes.csv" in message
    assert "region_sales.csv" in message


def test_load_default_tables_names_file_and_missing_column(tmp_path):
    data_dir = tmp_path / "data"
    _write_default_csv_set(data_dir)
    missing_column = "total_liabilities"
    columns = [
        column
        for column in REQUIRED_COLUMNS["hq_financials.csv"]
        if column != missing_column
    ]
    (data_dir / "hq_financials.csv").write_text(
        ",".join(columns) + "\n" + ",".join("값" for _ in columns) + "\n",
        encoding="utf-8",
    )

    with pytest.raises(DataLoadError) as error:
        load_default_tables(data_dir)

    message = str(error.value)
    assert "hq_financials.csv" in message
    assert missing_column in message










