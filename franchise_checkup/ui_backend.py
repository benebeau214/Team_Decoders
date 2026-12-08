"""Boundary to the team's planned functions; explicit isolated UI preview fixtures.

No real financial judgment or production fallback is implemented here.
"""
from __future__ import annotations

import os
from pathlib import Path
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
        from franchise_checkup import pipeline, data_loader
        loader = getattr(data_loader, "load_default_tables", None) or getattr(pipeline, "load_default_tables", None)
        benchmark_loader = getattr(data_loader, "load_benchmark_tables", None) or getattr(pipeline, "load_benchmark_tables", None)
        if not callable(loader) or not callable(benchmark_loader):
            raise PendingIntegration("최신 기본 데이터/기준자료 로더 연결 필요")
        self.tables = loader(root / "data")
        self.benchmarks = benchmark_loader(root / "data")
        return self.tables

    def brands(self, tables: dict) -> list[str]:
        if self.preview:
            return tables["hq_financials.csv"]["brand"].tolist()
        from franchise_checkup.pipeline import supported_brands
        # Proposed loader contract: mapping of CSV filename to DataFrame.
        if not isinstance(self.benchmarks, dict):
            raise PendingIntegration("기준자료 반환 계약 확인 필요")
        industry = self.benchmarks.get("brand_industry_map.csv")
        if industry is None:
            industry = self.benchmarks.get("industry_map")
        if industry is None:
            raise PendingIntegration("업종 매핑 테이블 확인 필요")
        return supported_brands(tables, industry)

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
        return result

    def validate(self, raw: dict) -> dict:
        if self.preview:
            import math
            values = dict(raw)
            for key in ("deposit", "key_money", "loan_amount", "loan_rate"):
                value = float(raw[key])
                if not math.isfinite(value) or value < 0 or (key == "loan_rate" and value > 100):
                    raise ValueError("잘못된 투자 조건")
                values[key] = value
            return values
        from franchise_checkup.data_loader import validate_user_input
        return validate_user_input(raw)

    def simulation(self, diagnosis: dict, user_input: dict) -> dict:
        if self.preview:
            return _preview_simulation(diagnosis, user_input)
        from franchise_checkup import pipeline
        fn = getattr(pipeline, "run_investment_simulation", None)
        if not callable(fn):
            raise PendingIntegration("run_investment_simulation 미연결")
        prepare = getattr(pipeline, "prepare_simulation_data", None)
        if not callable(prepare):
            raise PendingIntegration("prepare_simulation_data 미연결")
        brand_data = prepare(self.tables, diagnosis["brand"])
        if brand_data.get("year") != diagnosis["year"]:
            raise ValueError("진단과 시뮬레이션 기준연도 불일치")
        result = fn(brand_data, user_input)
        if isinstance(result, dict):
            return {"brand": diagnosis["brand"], "year": brand_data["year"], "startup_cost": (brand_data.get("disc_row") or {}).get("startup_cost"), **result}
        return result

    def report(self, diagnosis: dict, simulation: dict, user_input: dict) -> dict:
        if self.preview:
            return _preview_report(diagnosis, simulation, user_input)
        from franchise_checkup import llm_tasks
        from llm_client import llm_call, USE_MOCK
        fn = getattr(llm_tasks, "write_personalized_report", None)
        if not callable(fn):
            raise PendingIntegration("write_personalized_report 미연결")
        result = fn(diagnosis, simulation, user_input, llm_call)
        # No guessing success from report text. Status is a proposed Python contract.
        if isinstance(result, dict) and result.get("status") == "success" and USE_MOCK:
            result = {**result, "status": "mock"}
        return result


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
            ], "review_flags": [{"issue": "필수품목 구매 조건", "evidence": "[MOCK] 원문과 확인 내용을 표시하는 예시입니다.", "quote": "가상 계약 문구"}],
            "freshness": [], "warnings": [] if mapped else ["[MOCK] 비교 업종 자료 확인 필요"], "disc_row": {"startup_cost": 15000.0, "avg_annual_sales": 36000.0, "stores_begin": 100, "contract_terminated": 4, "contract_ended": 8}}


def _preview_simulation(diagnosis: dict, user_input: dict) -> dict:
    # Existing team calculation functions, with explicitly synthetic inputs.
    from franchise_checkup.payback import simulate_payback
    PAYBACK_SCENARIOS = {"보수": {"sales_factor": .8, "margin": .05}, "평균": {"sales_factor": 1., "margin": .10}, "낙관": {"sales_factor": 1.2, "margin": .15}}
    disc = diagnosis["disc_row"]
    return {"brand": diagnosis["brand"], "year": diagnosis["year"],
            "payback_df": simulate_payback(disc, user_input, PAYBACK_SCENARIOS),
            "avg_sales_info": {"value": disc["avg_annual_sales"], "basis": "가상 전국 매출"},
            "scenarios": PAYBACK_SCENARIOS, "startup_cost": disc["startup_cost"],
            "total_investment": disc["startup_cost"] + user_input["deposit"] + user_input["key_money"],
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
    if user_input["deposit"] or user_input["key_money"]:
        add("투자", "보증금과 권리금은 영업 종료 시 어떻게 회수할까요?", "보증금과 권리금은 초기 투자금에 포함됩니다. 보증금 반환이나 권리금 회수는 실제 임대차·양도 조건에 따라 달라지므로 계산된 회수 기간과 별도로 확인해야 합니다.", ["사용자가 입력한 보증금·권리금"], ["보증금 반환 조건은 무엇인가요?", "권리금 회수에 영향을 주는 계약 조건은 무엇인가요?"])
    if user_input["region"] != "전국":
        add("투자", "전국 평균매출을 창업 예정 지역에 적용해도 될까요?", "이 개발 모드에서는 가상 전국 매출을 사용합니다. 지역별 실제 매출 및 임차료가 다를 수 있으므로 지역 자료를 확인해 주세요.", ["가상 전국 평균매출"], ["창업 예정 지역의 평균매출과 임차료 자료를 확인할 수 있나요?"])
    return {"status":"mock", "report":{"summary":"[MOCK] 현재 투자 조건과 가상 브랜드 진단을 함께 살펴본 예시입니다. 초기 투자 부담, 본사의 영업손실 및 계약 조건이 실제 영업에 어떤 의미를 갖는지 확인하세요. 계산은 가정에 기반하며 실제 창업 결과를 예측하지 않습니다.", "review_items":items, "disclaimer":"법률·투자 자문이 아닌 참고 정보"}}
