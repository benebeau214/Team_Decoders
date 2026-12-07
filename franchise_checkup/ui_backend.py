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
        from franchise_checkup.pipeline import load_tables
        return load_tables(str(root))

    def brands(self, tables: dict) -> list[str]:
        if self.preview:
            return tables["hq_financials.csv"]["brand"].tolist()
        from franchise_checkup.pipeline import common_brands
        return common_brands(tables["hq_financials.csv"], tables["franchise_disclosure.csv"])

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
            "simulation": callable(getattr(pipeline, "run_investment_simulation", None)),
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
        return fn(tables, brand, llm_call)

    def validate(self, raw: dict) -> dict:
        from franchise_checkup.data_loader import validate_user_input
        return validate_user_input(raw)

    def simulation(self, diagnosis: dict, user_input: dict) -> dict:
        if self.preview:
            return _preview_simulation(diagnosis, user_input)
        from franchise_checkup import pipeline
        fn = getattr(pipeline, "run_investment_simulation", None)
        if not callable(fn):
            raise PendingIntegration("run_investment_simulation 미연결")
        return fn(diagnosis, user_input)

    def report(self, diagnosis: dict, simulation: dict, user_input: dict) -> dict:
        if self.preview:
            return {"status": "mock", "report": {
                "summary": "[MOCK] 화면 구성 확인을 위한 예시입니다. 실제 AI 분석이 아닙니다.",
                "review_items": [{"category": "투자", "factor": "금융비용과 투자 조건 확인",
                                  "impact": "예상 회수 기간과 실제 계약 조건을 함께 확인하는 영역입니다.",
                                  "evidence": [f"입력 대출금 {user_input['loan_amount']:,.0f}만원", f"입력 금리 {user_input['loan_rate']:.1f}%"],
                                  "questions": ["실제 원리금 상환 조건은 어떻게 되는가?"]}],
                "disclaimer": "법률·투자 자문이 아닌 참고 정보"}}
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
    def benchmark(value):
        return {"status": "available" if mapped else "unmapped", "industry_code": "I56" if brand == "데모 피자" else "G46" if mapped else "UNMAPPED",
                "industry_name": industry if mapped else None, "mapping_status": "provisional" if mapped else "unmapped",
                "reference_year": 2025 if mapped else None, "statistic": "median", "value": value if mapped else None,
                "source_name": "가상 비교자료 (UI 확인용)", "source_url": None,
                "note": "실제 한국은행 통계나 확정된 판정 규칙이 아닙니다."}
    return {"brand": brand, "year": 2025,
            "signals": [
                {"item": "부채비율", "value": 320.0, "level": "보통" if mapped else "판정 불가", "reason": "[MOCK] 비교 기준과 함께 표시하는 예시입니다.", "benchmark": benchmark(120.0)},
                {"item": "영업이익률", "value": -3.0, "level": "높음" if mapped else "판정 불가", "reason": "[MOCK] 영업손실 사실과 비교 정보를 구분합니다.", "benchmark": benchmark(2.0)},
                {"item": "자본잠식", "value": "정상", "level": "낮음", "reason": "[MOCK] 자본잠식 미발생 예시입니다."},
                {"item": "계약 해지율", "value": 12.0, "level": "판정 불가", "reason": "별도 판정 기준 미확정 예시입니다."},
            ], "review_flags": [{"issue": "필수품목 구매 조건", "evidence": "[MOCK] 원문과 확인 내용을 표시하는 예시입니다.", "quote": "가상 계약 문구"}],
            "freshness": [], "warnings": [], "disc_row": {"startup_cost": 15000.0, "avg_annual_sales": 36000.0}}


def _preview_simulation(diagnosis: dict, user_input: dict) -> dict:
    # Existing team calculation functions, with explicitly synthetic inputs.
    from franchise_checkup.payback import simulate_payback
    from franchise_checkup.pipeline import PAYBACK_SCENARIOS
    disc = diagnosis["disc_row"]
    return {"brand": diagnosis["brand"], "year": diagnosis["year"],
            "payback_df": simulate_payback(disc, user_input, PAYBACK_SCENARIOS),
            "avg_sales_info": {"value": disc["avg_annual_sales"], "basis": "가상 전국 매출"},
            "scenarios": PAYBACK_SCENARIOS, "startup_cost": disc["startup_cost"],
            "total_investment": disc["startup_cost"] + user_input["deposit"] + user_input["key_money"],
            "monthly_interest": user_input["loan_amount"] * user_input["loan_rate"] / 1200,
            "warnings": []}
