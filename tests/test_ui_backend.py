"""Adapter contract tests with synthetic modules, not a real merged backend."""
import sys
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from franchise_checkup import ui_backend as ui
import franchise_checkup


def fake_module(monkeypatch, name, **attrs):
    module = SimpleNamespace(**attrs)
    monkeypatch.setitem(sys.modules, f"franchise_checkup.{name}", module)
    monkeypatch.setattr(franchise_checkup, name, module, raising=False)
    return module


@pytest.mark.parametrize("directory", [None, "/private/simulation-data"])
def test_loader_contract_and_supported_brands(monkeypatch, directory):
    calls = []
    tables = {"hq_financials.csv": pd.DataFrame()}
    references = {"brand_industry_map.csv": pd.DataFrame()}
    if directory is None:
        monkeypatch.delenv("FRANCHISE_DATA_DIR", raising=False)
    else:
        monkeypatch.setenv("FRANCHISE_DATA_DIR", directory)
    def load(*args):
        calls.append(("base", args)); return tables
    def ref(*args):
        calls.append(("reference", args)); return references
    def brands(data):
        assert data is references
        return [f"브랜드 {c}" for c in "ABCDEFGHI"]
    fake_module(monkeypatch, "data_loader", load_default_tables=load,
                load_reference_tables=ref, supported_brands=brands)
    backend = ui.Backend()
    assert backend.load(Path(".")) is tables
    assert backend.benchmarks is references
    assert "브랜드 J" not in backend.brands(tables)
    assert len(backend.brands(tables)) == 9
    args = (directory,) if directory else ()
    assert calls == [("base", args), ("reference", args)]


def test_simulation_adapter_uses_prepared_data_and_team_constants(monkeypatch):
    tables = {}
    prepared = {"brand":"브랜드 A","year":2025,"disc_row":{"startup_cost":20000},"region_rows":pd.DataFrame(),"warnings":["자료 확인"]}
    scenarios = {"보수":{"sales_factor":0.8,"margin":0.05}}
    raw_result = {"ok":True,"payback_df":pd.DataFrame(),"errors":[]}
    calls=[]
    def prepare(data, brand):
        calls.append(("prepare",brand)); assert data is tables; return prepared
    def simulate(brand_data, conditions):
        assert brand_data is prepared
        calls.append(("calculate",conditions["loan_rate"])); return raw_result
    fake_module(monkeypatch,"pipeline",prepare_simulation_data=prepare,
                run_investment_simulation=simulate,PAYBACK_SCENARIOS=scenarios)
    backend=ui.Backend()
    result=backend.prepare_simulation(tables,"브랜드 A")
    for rate in (5,7):
        output=backend.simulation(result,{"loan_rate":rate})
        assert output["startup_cost"]==20000 and output["scenarios"] is scenarios
        assert output["payback_df"] is raw_result["payback_df"]
    assert calls==[("prepare","브랜드 A"),("calculate",5),("calculate",7)]


def test_reference_partial_missing_preserves_known_grade_and_source():
    diagnosis={"year":2025,"overall_level":"높음","signals":[{"item":"부채비율","level":"보통"},{"item":"영업이익률","level":"높음"}]}
    reference={"reference_year":2025,"available":False,"industry_code":"G46","industry_name":"도매 및 상품 중개업","mapping_status":"provisional","metrics":{"debt_ratio":104.5,"operating_margin":None},"medians":{"debt_ratio":112.5},"sources":[{"metric":"debt_ratio","source_file":"source.pdf","source_url":"https://example.org","source_note":"참고"}],"warnings":["영업이익률 기준 없음"]}
    result=ui.attach_benchmarks(diagnosis,reference)
    assert result["signals"][0]["benchmark"]["status"]=="available"
    assert result["signals"][0]["benchmark"]["source_file"]=="source.pdf"
    assert result["signals"][1]["benchmark"]["status"]=="unavailable"
    assert result["signals"][1]["level"]=="높음" and result["overall_level"]=="높음"
    assert result["warnings"]==["영업이익률 기준 없음"]
    assert "benchmark" not in diagnosis["signals"][0]


def test_reference_wrong_year_never_substitutes_other_year():
    result=ui.attach_benchmarks({"year":2024,"signals":[{"item":"부채비율","level":"자료 확인 필요"}]},{"reference_year":2025,"metrics":{"debt_ratio":100},"medians":{"debt_ratio":90}})
    assert result["signals"][0]["benchmark"]["aggregate"] is None
    assert result["signals"][0]["benchmark"]["status"]=="unavailable"


def test_report_adapter_preserves_original_backend_input(monkeypatch):
    diagnosis={"brand":"브랜드 A","year":2025,"signals":[]}
    simulation={"ok":True,"payback_df":pd.DataFrame()}
    conditions={"loan_rate":5.2}
    calls=[]
    envelope={"status":"success","report":{"summary":"예시","review_items":[],"disclaimer":"참고 정보"}}
    def generate(d,s,u,llm):
        assert d is diagnosis and s is simulation and u is conditions
        calls.append(1)
        return envelope
    fake_module(monkeypatch,"llm_tasks",write_personalized_report=generate)
    monkeypatch.setitem(sys.modules,"llm_client",SimpleNamespace(llm_call=lambda prompt: "", USE_MOCK=False))
    result=ui.Backend().report({**diagnosis,"_backend_result":diagnosis}, {**simulation,"_backend_result":simulation}, conditions)
    assert result is envelope and calls==[1]
