"""Boundary to the team's analysis functions; explicit isolated UI preview fixtures.

No real financial judgment or production fallback is implemented here.
"""
from __future__ import annotations

import os
from pathlib import Path
import math
import pandas as pd


class PendingIntegration(RuntimeError):
    pass


class Backend:
    def __init__(self, preview: bool = False):
        self.preview = preview
        self.benchmarks = None
        self.tables = None

    @classmethod
    def from_env(cls):
        return cls(os.getenv("UI_PREVIEW", "false").strip().lower() in {"1", "true", "yes"})

    def load(self, root: Path) -> dict:
        if self.preview:
            return {
                "hq_financials.csv": pd.DataFrame({"brand": ["데모 카페", "데모 피자", "데모 미매핑"], "year": [2025]*3}),
                "franchise_disclosure.csv": pd.DataFrame({"brand": ["데모 카페", "데모 피자", "데모 미매핑"], "year": [2025]*3}),
                "region_sales.csv": pd.DataFrame({"region": ["서울특별시", "경기도", "전국"]}),
            }
        from franchise_checkup import data_loader
        # Both base and reference data must use the same directory. No implicit
        # fallback to demo data if a production path fails.
        directory = os.getenv("FRANCHISE_DATA_DIR", "").strip()
        if directory:
            self.tables = data_loader.load_default_tables(directory)
            self.benchmarks = data_loader.load_reference_tables(directory)
        else:
            self.tables = data_loader.load_default_tables()
            self.benchmarks = data_loader.load_reference_tables()
        return self.tables

    def brands(self, tables: dict) -> list[str]:
        if self.preview:
            return tables["hq_financials.csv"]["brand"].tolist()
        from franchise_checkup.data_loader import supported_brands
        from franchise_checkup.pipeline import common_brands
        # Intersect the two core datasets with the backend support policy.
        # No brand names or year exclusions are hard-coded in the UI.
        return common_brands(
            tables["hq_financials.csv"], tables["franchise_disclosure.csv"],
            allowed_brands=supported_brands(self.benchmarks),
        )

    def regions(self, tables: dict) -> list[str]:
        if self.preview:
            return tables["region_sales.csv"]["region"].tolist()
        from franchise_checkup.pipeline import list_regions
        return list_regions(tables["region_sales.csv"])

    def available(self) -> dict[str, bool]:
        if self.preview:
            return dict.fromkeys(("diagnosis", "simulation", "report"), True)
        from franchise_checkup import pipeline, llm_tasks
        return {
            "diagnosis": callable(getattr(pipeline, "run_brand_diagnosis", None)),
            "simulation": callable(getattr(pipeline, "run_investment_simulation", None)) and callable(getattr(pipeline, "prepare_simulation_data", None)),
            "report": callable(getattr(llm_tasks, "write_personalized_report", None)),
        }

    def diagnosis(self, tables: dict, brand: str) -> dict:
        if self.preview:
            return _preview_diagnosis(brand)
        from franchise_checkup import pipeline
        from llm_client import llm_call
        fn = getattr(pipeline, "run_brand_diagnosis", None)
        if not callable(fn):
            raise PendingIntegration("run_brand_diagnosis 미연결")
        result = fn(tables, self.benchmarks, brand, llm_call)
        # Only normalize the already implemented reference-data contract.
        # The diagnosis grade and its reason remain backend-owned.
        if not isinstance(result, dict) or result.get("year") is None:
            return result
        from franchise_checkup.data_loader import get_brand_benchmark
        benchmark = result.get("benchmark")
        if not isinstance(benchmark, dict):
            benchmark = get_brand_benchmark(brand, int(result["year"]), self.benchmarks)
        view = attach_benchmarks(result, benchmark)
        # The mapping file identifies a legal entity; it does not establish
        # the financial statement's consolidation scope.
        mapping = self.benchmarks.get("brand_industry_map.csv") if isinstance(self.benchmarks, dict) else None
        if isinstance(mapping, pd.DataFrame) and {"brand", "corporate_name"}.issubset(mapping.columns):
            rows = mapping.loc[mapping["brand"].astype(str).str.strip() == brand]
            if len(rows) == 1:
                name = rows.iloc[0]["corporate_name"]
                if isinstance(name, str) and name.strip():
                    view["mapping_corporate_name"] = name.strip()
                mapping_year = rows.iloc[0].get("analysis_year")
                try:
                    if mapping_year is not None and math.isfinite(float(mapping_year)) and float(mapping_year).is_integer():
                        view["mapping_basis_year"] = int(mapping_year)
                except (TypeError, ValueError, OverflowError):
                    pass
                # Only presentation metadata; the analysis year stays unchanged.
                if "mapping_basis_year" in view:
                    view["signals"] = [
                        {**signal, "benchmark": {**signal["benchmark"], "mapping_basis_year": view["mapping_basis_year"]}}
                        if isinstance(signal.get("benchmark"), dict) else signal
                        for signal in view["signals"]
                    ]
        return view

    def prepare_simulation(self, tables: dict, brand: str) -> dict:
        if self.preview:
            diagnosis = _preview_diagnosis(brand)
            return {"brand": brand, "year": diagnosis["year"],
                    "disc_row": diagnosis["disc_row"], "region_rows": tables["region_sales.csv"], "warnings": []}
        from franchise_checkup.pipeline import prepare_simulation_data
        return prepare_simulation_data(tables, brand)

    def simulation(self, brand_data: dict, user_input: dict) -> dict:
        if self.preview:
            errors = preview_input_errors(user_input)
            if errors:
                return {"ok": False, "errors": errors, "payback_df": None}
            return _preview_simulation(brand_data, user_input)
        from franchise_checkup.pipeline import run_investment_simulation, PAYBACK_SCENARIOS
        result = run_investment_simulation(brand_data, user_input)
        if isinstance(result, dict):
            return {**result, "_backend_result": result, "brand": brand_data["brand"], "year": brand_data["year"],
                    "startup_cost": brand_data["disc_row"].get("startup_cost"),
                    "scenarios": PAYBACK_SCENARIOS,
                    "warnings": brand_data.get("warnings", [])}
        return result

    def report(self, diagnosis: dict, simulation: dict, user_input: dict) -> dict:
        if self.preview:
            return _preview_report(diagnosis, simulation, user_input)
        from franchise_checkup import llm_tasks
        from llm_client import llm_call
        fn = getattr(llm_tasks, "write_personalized_report", None)
        if not callable(fn):
            raise PendingIntegration("write_personalized_report 미연결")
        # The report module now supplies success/fallback/mock itself.
        # Pass original backend results, not presentation-only additions.
        return fn(diagnosis.get("_backend_result", diagnosis),
                  simulation.get("_backend_result", simulation), user_input, llm_call)


def attach_benchmarks(diagnosis: dict, benchmark: dict) -> dict:
    """Adapt reference metadata without changing the backend's judgment."""
    keys = {"부채비율": "debt_ratio", "영업이익률": "operating_margin"}
    sources = {row.get("metric"): row for row in benchmark.get("sources", [])}
    signals = []
    for signal in diagnosis.get("signals", []):
        metric = keys.get(signal.get("item"))
        if metric is None:
            signals.append(signal)
            continue
        aggregate = benchmark.get("metrics", {}).get(metric)
        median = benchmark.get("medians", {}).get(metric)
        source = sources.get(metric, {})
        # Overall available=False can mean just one of two metrics is missing.
        same_year = str(benchmark.get("reference_year")) == str(diagnosis.get("year"))
        def usable(value):
            try:
                return value is not None and math.isfinite(float(value))
            except (TypeError, ValueError, OverflowError):
                return False
        bench = {"status": "available" if same_year and usable(aggregate) else "unavailable",
                 "aggregate": aggregate if same_year else None,
                 "median": median if same_year else None,
                 **{k: benchmark.get(k) for k in ("industry_code", "industry_name", "mapping_status", "reference_year")},
                 **{k: source.get(k) for k in ("source_file", "source_url", "source_note")}}
        signals.append({**signal, "benchmark": bench})
    warnings = list(dict.fromkeys([*diagnosis.get("warnings", []), *benchmark.get("warnings", [])]))
    return {**diagnosis, "_backend_result": diagnosis, "benchmark": benchmark, "signals": signals, "warnings": warnings}


def preview_input_errors(raw):
    """Preview-only validation; production uses the simulation backend."""
    import math
    errors = []
    for field, label in (("monthly_rent", "월 임대료"), ("key_money", "권리금"),
                         ("loan_amount", "대출금"), ("loan_rate", "대출 금리")):
        value = raw.get(field)
        if not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0 or (field == "loan_rate" and value > 100):
            message = "대출 금리는 0% 이상 100% 이하로 입력해 주세요." if field == "loan_rate" else f"{label} 값은 0 이상의 숫자로 입력해 주세요."
            errors.append({"source": "input", "field": field, "message": message})
    return errors


def _preview_diagnosis(brand: str) -> dict:
    mapped = brand != "데모 미매핑"
    industry = "음식점 및 주점업" if brand == "데모 피자" else "도매 및 상품중개업"
    def benchmark(value, median):
        return {"status": "available" if mapped else "unmapped", "industry_code": "I56" if brand == "데모 피자" else "G46" if mapped else "UNMAPPED",
                "industry_name": industry if mapped else None, "mapping_status": "provisional" if mapped else "unmapped",
                "reference_year": 2025 if mapped else None, "statistic": "aggregate", "value": value if mapped else None, "aggregate": value if mapped else None, "median": median if mapped else None,
                "source_name": "가상 비교자료 (UI 확인용)", "source_url": None,
                "note": "실제 한국은행 통계나 확정된 판정 규칙이 아닙니다."}
    return {"brand": brand, "year": 2025, "overall_level": "높음", "category": "피자" if brand == "데모 피자" else "커피·음료",
            "signals": [
                {"item": "부채비율", "value": 320.0, "level": "보통" if mapped else "판정 불가", "reason": "[MOCK] 업종 종합값 초과" if mapped else "[MOCK] 비교 기준 미확인", "benchmark": benchmark(104.5 if brand != "데모 피자" else 186.63, 112.5 if brand != "데모 피자" else 426.1)},
                {"item": "영업이익률", "value": -3.0, "level": "높음", "reason": "[MOCK] 영업손실 발생", "benchmark": benchmark(3.04 if brand != "데모 피자" else 3.30, 1.8 if brand != "데모 피자" else 0.7)},
                {"item": "자본잠식", "value": "정상", "level": "낮음", "reason": "[MOCK] 자본잠식 미발생 예시입니다."},
                {"item": "계약 해지율", "value": 12.0, "level": "판정 불가", "reason": "별도 판정 기준 미확정 예시입니다."},
            ], "review_flags": [{"issue": "필수품목 구매 조건", "evidence": "[MOCK] 원문과 확인 내용을 표시하는 예시입니다.", "quote": "가상 계약 문구", "priority": 1, "priority_label": "우선 확인"}],
            "freshness": [], "warnings": [] if mapped else ["[MOCK] 비교 업종 자료 확인 필요"], "disc_row": {"startup_cost": 15000.0, "avg_annual_sales": 36000.0, "stores_begin": 100, "contract_terminated": 4, "contract_ended": 8}}


def _preview_simulation(diagnosis: dict, user_input: dict) -> dict:
    # Existing team calculation functions, with explicitly synthetic inputs.
    from franchise_checkup.payback import simulate_payback
    from franchise_checkup.pipeline import PAYBACK_SCENARIOS
    disc = diagnosis["disc_row"]
    frame = simulate_payback(disc, user_input, PAYBACK_SCENARIOS)
    frame["status"] = ["unrecoverable" if pd.isna(m) else "long_term" if u else "recoverable" for m, u in zip(frame["payback_months"], frame["uncertain"])]
    return {"brand": diagnosis["brand"], "year": diagnosis["year"],
            "payback_df": frame,
            "avg_sales_info": {"value": disc["avg_annual_sales"], "basis": "가상 전국 매출"},
            "scenarios": PAYBACK_SCENARIOS, "startup_cost": disc["startup_cost"],
            "recovery_investment": disc["startup_cost"] + user_input["key_money"],
            "monthly_interest": user_input["loan_amount"] * user_input["loan_rate"] / 1200,
            "warnings": [], "ok": True}


def _preview_report(diagnosis, simulation, user_input):
    """Synthetic report examples only; no production fallback or real LLM."""
    items = []
    def add(category, factor, impact, evidence, questions):
        items.append(dict(category=category, factor=factor, impact=impact, evidence=evidence, questions=questions))
    if user_input["loan_amount"] > 0:
        add("투자", "매출이 줄어도 금융비용에 대응할 수 있을까요?",
            "대출 잔액과 금리가 같다면 매출이 줄어도 이자는 계속 발생합니다. 현재 시뮬레이션에는 원금 상환 일정이 포함되지 않습니다. 실제 원리금 상환액과 별도의 운영자금 확보 여부를 확인해야 합니다.",
            [f"월 이자 비용 {simulation['monthly_interest']:,.1f}만원"], ["월 원리금 상환액은 얼마인가요?", "매출이 줄어드는 기간에도 운영자금을 확보할 수 있나요?"])
    add("재무", "본사의 영업손실과 장기간 영업 유지 조건을 함께 확인할까요?",
        "가상 진단에서는 본사의 영업손실이 확인되었습니다. 초기 투자금을 회수하려면 일정 기간 매장을 운영해야 하므로 계약 유지 조건과 본사의 지원 체계를 확인할 필요가 있습니다. 영업손실만으로 지원 축소나 계약 중단을 단정할 수는 없습니다.",
        ["가상 브랜드 진단: 영업이익률 -3.0%", "현재 투자 시뮬레이션 결과"], ["가맹점 지원의 구체적인 내용과 유지 조건은 무엇인가요?", "계약 기간과 갱신 조건은 어떻게 되나요?"])
    add("계약", "지정 구매 조건이 운영비에 어떤 영향을 줄 수 있을까요?",
        "가상 문서에서는 필수품목 구매 조건이 확인되었습니다. 공급가격이 상승하면 같은 매출에서도 남는 이익이 줄어들 수 있습니다. 실제 인상 여부나 인상 폭은 현재 자료로 확인할 수 없습니다.", ["가상 필수품목 구매 조건", "현재 시뮬레이션의 이익률 가정"], ["지정 품목과 공급가격 변경 기준은 무엇인가요?", "가격 변경 시 협의 절차가 있나요?"])
    if user_input["monthly_rent"] or user_input["key_money"]:
        add("투자", "월 고정비와 권리금이 회수 계획에 어떤 영향을 줄까요?", "월 임대료는 매달 현금흐름에서 차감되고 권리금은 회수 대상 투자비에 포함됩니다. 매출이 줄어드는 기간에도 이 비용을 감당할 수 있는지 확인해야 합니다.", ["사용자가 입력한 월 임대료·권리금"], ["월 임대료 외에 관리비와 추가 고정비는 얼마인가요?", "권리금 회수 가능성에 영향을 주는 계약 조건은 무엇인가요?"])
    if user_input["region"] != "전국":
        add("투자", "전국 평균매출을 창업 예정 지역에 적용해도 될까요?", "이 개발 모드에서는 가상 전국 매출을 사용합니다. 지역별 실제 매출 및 임차료가 다를 수 있으므로 지역 자료를 확인해 주세요.", ["가상 전국 평균매출"], ["창업 예정 지역의 평균매출과 임차료 자료를 확인할 수 있나요?"])
    return {"status":"mock", "report":{"summary":"[MOCK] 현재 투자 조건과 가상 브랜드 진단을 함께 살펴본 예시입니다. 초기 투자 부담, 본사의 영업손실 및 계약 조건이 실제 영업에 어떤 의미를 갖는지 확인하세요. 계산은 가정에 기반하며 실제 창업 결과를 예측하지 않습니다.", "review_items":items, "disclaimer":"법률·투자 자문이 아닌 참고 정보"}}
