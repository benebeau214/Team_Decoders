"""Native Streamlit UI: brand exploration, common diagnosis and investment review."""
from __future__ import annotations

import hashlib
import html
import logging
import math
import sys
from pathlib import Path
from typing import SupportsFloat

import pandas as pd
import streamlit as st

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from franchise_checkup import ui_state as state_ops
from franchise_checkup.payback import UNCERTAIN_MONTHS
from franchise_checkup.ui_backend import Backend

logger = logging.getLogger(__name__)
DISCLAIMER = "이 서비스는 공개 자료와 가정에 기반한 참고 정보를 제공하며, 기업의 건전성·부실 가능성 또는 투자 적합성을 보증하지 않습니다."
LEVELS = {"낮음": ("low", "낮음"), "보통": ("medium", "보통"), "높음": ("high", "높음"), "판정 불가": ("unknown", "판정 불가"), "확인 필요": ("unknown", "판정 불가")}
METRICS = ("부채비율", "영업이익률", "자본잠식", "계약 해지율")


def escape(value) -> str:
    return html.escape(str(value), quote=True)


def finite(value) -> float | None:
    try:
        number = float(value)
        return number if math.isfinite(number) else None
    except (TypeError, ValueError, OverflowError):
        return None


def format_percent(value: SupportsFloat | str | None) -> str:
    number = finite(value)
    return "확인 필요" if number is None else f"{number:,.1f}%"


def format_money(value) -> str:
    number = finite(value)
    return "확인 필요" if number is None else f"{number:,.1f}만원"


def format_signal_value(item, value) -> str:
    if item == "자본잠식":
        return {"정상": "미발생", "미발생": "미발생", "부분잠식": "부분잠식", "완전잠식": "완전잠식"}.get(str(value), "확인 필요")
    return format_percent(value)


def describe_payback(months, uncertain=None, profit=None) -> str:
    value = finite(months)
    if value is None:
        net_profit = finite(profit)
        return "회수 불가 (월 순이익 0 이하)" if net_profit is not None and net_profit <= 0 else "회수 기간 확인 필요"
    # Respect the backend's unrounded classification when available.
    if uncertain is not None and not pd.isna(uncertain):
        is_uncertain = bool(uncertain)
    else:
        is_uncertain = value > UNCERTAIN_MONTHS
    return f"회수 불확실 ({UNCERTAIN_MONTHS}개월 초과)" if is_uncertain else f"{UNCERTAIN_MONTHS}개월 이내"


def section(number: str, title: str, description: str = "") -> None:
    st.markdown(f'<div class="fc-section"><span class="fc-number">{escape(number)}</span><div><h2>{escape(title)}</h2><p>{escape(description)}</p></div></div>', unsafe_allow_html=True)


def plain(value) -> None:
    # Treat backend/document/LLM text as data, never raw Markdown or HTML.
    st.markdown(f'<p class="fc-text">{escape(value)}</p>', unsafe_allow_html=True)


def go(view: str) -> None:
    st.session_state["current_view"] = view


def reset_data() -> None:
    for key, default in state_ops.DEFAULTS.items():
        st.session_state[key] = default
    for key in list(st.session_state):
        if key.startswith("ui_"):
            del st.session_state[key]


def load_data(backend: Backend) -> dict | None:
    ss = st.session_state
    if ss["tables"] is None and ss["load_error"] is None:
        try:
            with st.spinner("저장소의 분석 자료를 불러오는 중입니다."):
                ss["tables"] = backend.load(PROJECT_ROOT)
        except Exception:
            logger.exception("Data loading failed")
            ss["load_error"] = "분석 자료를 불러오지 못했습니다. 필수 CSV의 위치와 형식을 확인해 주세요."
    if ss["load_error"]:
        st.error(ss["load_error"])
        st.button("다시 불러오기", on_click=reset_data, key="ui_retry_load")
        st.caption("개발자는 저장소 data/ 및 서버 로그를 확인해 주세요. 화면에는 내부 오류를 노출하지 않습니다.")
    return ss["tables"]


def show_explore(backend: Backend, tables: dict, available: dict) -> None:
    """브랜드 검색과 선택에 집중한 첫 화면 (native Streamlit)."""
    with st.container(key="home_page"):
        st.markdown(
            '<div class="fc-home-hero">'
            '<p class="fc-home-eyebrow">가맹 계약 전, 충분히 알아보고 결정하세요.</p>'
            '<h1>어떤 브랜드를 살펴볼까요?</h1>'
            '<p class="fc-home-description">공개된 재무자료와 정보공개서를 바탕으로 가맹본부를 분석합니다.</p>'
            '</div>', unsafe_allow_html=True,
        )
        brands = backend.brands(tables)
        # A centered native widget; no iframe, custom component or JavaScript.
        with st.container(key="home_search"):
            query = st.text_input(
                "브랜드 검색", placeholder="브랜드명 검색",
                key="ui_brand_query", label_visibility="collapsed",
            )
        filtered = [brand for brand in brands if query.strip().casefold() in str(brand).casefold()]
        with st.container(key="home_catalog"):
            label = f"검색 결과 {len(filtered)}개" if query.strip() else f"전체 브랜드 {len(brands)}개"
            mode = "UI PREVIEW · 가상 브랜드 데이터" if backend.preview else "저장소 수록 브랜드"
            st.markdown(
                f'<div class="fc-home-list-heading"><strong>{escape(label)}</strong>'
                f'<span>{escape(mode)}</span></div>', unsafe_allow_html=True,
            )
            if not available["diagnosis"]:
                st.info("브랜드 진단 기능은 현재 연결 준비 중입니다.")
            if not brands:
                st.warning("현재 분석 가능한 브랜드가 없습니다.")
            elif not filtered:
                st.markdown('<p class="fc-home-empty">검색 조건에 맞는 브랜드가 없습니다.</p>', unsafe_allow_html=True)
                st.button("검색 조건 초기화", key="ui_clear_search", on_click=clear_brand_query)
            for start in range(0, len(filtered), 3):
                cols = st.columns(3, gap="small")
                for col, brand in zip(cols, filtered[start:start+3]):
                    with col:
                        key = hashlib.sha256(str(brand).encode()).hexdigest()[:20]
                        # Button label supports limited Markdown; escape its control characters.
                        label = "".join("\\" + ch if ch in "\\`*_[]!<>~" else ch for ch in str(brand))
                        if st.button(label, key=f"ui_brand_{key}", use_container_width=True,
                                     disabled=not available["diagnosis"], help=f"{brand} 브랜드 진단 보기"):
                            state_ops.select_brand(st.session_state, brand)
                            st.rerun()
        # Figma-style feature guide; only features in the current MVP are advertised.
        st.markdown(
            '<section class="fc-home-guide" aria-label="서비스 이용 안내">'
            '<h2>브랜드를 선택하면 다음 정보를 확인할 수 있습니다.</h2>'
            '<div class="fc-home-features">'
            '<div class="fc-home-feature">'
            '<svg aria-hidden="true" viewBox="0 0 24 24"><path d="M6 2h8l4 4v16H6z"/><path d="M14 2v5h5M9 13h6M9 17h5"/></svg>'
            '<h3>브랜드 진단</h3><p>본사의 재무 상태와 계약 관련 확인 사항</p>'
            '<span>예비·기존 가맹점주</span></div>'
            '<div class="fc-home-feature">'
            '<svg aria-hidden="true" viewBox="0 0 24 24"><path d="M4 6h15v13H4a2 2 0 0 1-2-2V6a3 3 0 0 1 3-3h12v3"/><path d="M15 11h6v4h-6z"/></svg>'
            '<h3>투자 시뮬레이션</h3><p>개인 투자 조건에 따른 예상 회수 기간</p>'
            '<span>예비 가맹점주</span></div>'
            '<div class="fc-home-feature">'
            '<svg aria-hidden="true" viewBox="0 0 24 24"><path d="M4 4h16v12H9l-5 4zM8 8h8M8 12h5"/></svg>'
            '<h3>AI 맞춤 해설</h3><p>개인별 투자 부담 요인과 확인 질문</p>'
            '<span>예비 가맹점주</span></div>'
            '</div></section>', unsafe_allow_html=True,
        )
        st.markdown(
            '<div class="fc-home-footer">'
            f'<p class="fc-home-disclaimer">{escape(DISCLAIMER)}</p></div>',
            unsafe_allow_html=True,
        )
        with st.container(key="home_tools"):
            st.button("데이터 다시 불러오기", key="ui_reload_data", on_click=reset_data)


def clear_brand_query() -> None:
    st.session_state["ui_brand_query"] = ""


def show_result_navigation(diagnosis: dict | None, available: dict) -> None:
    ss = st.session_state
    st.button("← 브랜드 목록", key="ui_go_explore", on_click=go, args=("explore",))
    st.caption("브랜드 공통 진단 · 신규 창업 투자 분석")
    st.title(str(ss["selected_brand"]))
    if diagnosis:
        st.caption(f"재무·정보공개서 공통 기준연도 {diagnosis['year']}년")
    cols = st.columns(2, gap="small")
    for col, view, label in ((cols[0], "diagnosis", "브랜드 진단"), (cols[1], "simulation", "투자 시뮬레이션 · AI 해설")):
        with col:
            st.button(label, key=f"ui_go_{view}", type="primary" if ss["current_view"] == view else "secondary", use_container_width=True,
                      disabled=view == "simulation" and (diagnosis is None or not available["simulation"]), on_click=go, args=(view,))
    st.divider()


def benchmark_view(signal: dict, year) -> tuple[str, str, dict]:
    """Presentation guard only. Never calculate a risk grade or an industry mapping."""
    bench = signal.get("benchmark")
    bench = bench if isinstance(bench, dict) else {}
    level = signal.get("level")
    level = level if isinstance(level, str) else "판정 불가"
    if signal.get("item") in ("부채비율", "영업이익률"):
        if (bench.get("status") != "available" or str(bench.get("reference_year")) != str(year)
                or finite(bench.get("value")) is None or not bench.get("industry_code")
                or bench.get("mapping_status") not in ("confirmed", "provisional")):
            level = "판정 불가"
    tone, label = LEVELS.get(level, LEVELS["판정 불가"])
    return tone, label, bench


def show_signal(signal: dict, year) -> None:
    item = str(signal.get("item", "지표"))
    title = "계약 해지·종료 비율" if item == "계약 해지율" else item
    tone, label, bench = benchmark_view(signal, year)
    value = format_signal_value(item, signal.get("value"))
    fact = signal.get("fact")
    if not fact and item == "영업이익률" and finite(signal.get("value")) is not None and float(signal["value"]) < 0:
        fact = "해당 연도 영업손실 발생"
    fact_html = f'<p class="fc-fact">{escape(fact)}</p>' if fact else ""
    st.markdown(f'<div class="fc-metric"><div class="fc-metric-head"><span>{escape(title)}</span><span class="fc-level {tone}">검토 필요도 {escape(label)}</span></div><div class="fc-value">{escape(value)}</div>{fact_html}</div>', unsafe_allow_html=True)
    if item in ("부채비율", "영업이익률"):
        if bench.get("status") == "available" and str(bench.get("reference_year")) == str(year) and finite(bench.get("value")) is not None and bench.get("mapping_status") in ("confirmed", "provisional") and bench.get("industry_code"):
            statistic = {"aggregate": "업종 전체 지표", "median": "업종 중위수", "q1": "제1사분위수", "q3": "제3사분위수"}.get(bench.get("statistic"), "비교 기준")
            st.caption(f"{statistic}: {format_percent(bench['value'])} · {bench.get('reference_year')}년")
            st.caption(f"{bench.get('industry_name') or bench['industry_code']} ({bench['industry_code']}) · {'잠정 매핑' if bench.get('mapping_status') == 'provisional' else '프로젝트 비교 업종'}")
        else:
            st.caption("비교 불가 · 동일 연도 비교 자료 또는 업종 매핑 확인 필요")
    plain(signal.get("reason") or "판정 근거가 제공되지 않았습니다.")
    if bench:
        with st.expander("비교 기준 및 출처"):
            for field, name in [("source_name", "자료명"), ("source_url", "원자료 주소"), ("reference_year", "기준연도"), ("industry_code", "업종 코드"), ("mapping_status", "매핑 상태"), ("note", "유의사항")]:
                if bench.get(field) not in (None, ""):
                    plain(f"{name}: {bench[field]}")


def show_diagnosis(diagnosis: dict, available: dict) -> None:
    section("01", "재무·계약 지표", "사실값과 프로젝트 내부 검토 필요도를 구분하여 제공합니다.")
    for warning in dict.fromkeys([*diagnosis.get("warnings", []), *diagnosis.get("freshness", [])]):
        st.warning(str(warning))
    signals = {s.get("item"): s for s in diagnosis.get("signals", []) if isinstance(s, dict)}
    if "계약 해지·종료 비율" in signals and "계약 해지율" not in signals:
        signals["계약 해지율"] = {**signals["계약 해지·종료 비율"], "item": "계약 해지율"}
    for start in range(0, len(METRICS), 2):
        cols = st.columns(2, gap="medium")
        for col, item in zip(cols, METRICS[start:start+2]):
            with col:
                with st.container(border=True):
                    show_signal(signals.get(item, {"item": item, "level": "판정 불가"}), diagnosis["year"])
    st.info("검토 필요도는 지표별 내부 참고 규칙으로 산정한 확인 수준입니다. 한국은행의 공식 위험 등급이 아니며, 낮음은 안전함을 의미하지 않습니다. 비교 업종도 프로젝트에서 수익구조 등을 근거로 매핑한 업종입니다.")
    section("02", "문서 기반 확인 사항", "감사보고서 주석과 계약 문서의 확인 내용입니다.")
    flags = diagnosis.get("review_flags", [])
    if not flags:
        st.info("반환된 문서 확인 항목이 없습니다. 문서에 문제가 없다는 의미는 아닙니다.")
    for i, flag in enumerate(flags, 1):
        with st.container(border=True):
            st.markdown(f'<div class="fc-kicker">CHECK {i:02}</div><h3 class="fc-h3">{escape(flag.get("issue", "확인 필요"))}</h3>', unsafe_allow_html=True)
            plain(flag.get("evidence") or "근거 자료 확인 필요")
            if flag.get("quote"):
                with st.expander("원문 인용 확인"):
                    plain(flag["quote"])
    section("03", "분석 근거와 유의사항")
    st.caption(f"공통 분석 기준연도: {diagnosis['year']}년")
    plain(DISCLAIMER)
    st.caption("기존 가맹점의 실제 매출 및 운영비, 잔여 투자금에 대한 개별 분석은 제공하지 않습니다.")
    with st.container(border=True):
        st.markdown('<h3 class="fc-h3">신규 창업을 검토하고 있나요?</h3>', unsafe_allow_html=True)
        plain("지역과 보증금, 권리금, 대출 조건을 입력하고 예상 회수 기간과 개인별 확인 사항을 확인할 수 있습니다.")
        st.button("투자 시뮬레이션으로 이동 →", key="ui_next_simulation", type="primary", use_container_width=True, on_click=go, args=("simulation",), disabled=not available["simulation"])


def investment_inputs(backend: Backend, tables: dict, brand: str) -> dict | None:
    ss = st.session_state
    regions = backend.regions(tables)
    if not regions:
        st.warning("지역 선택에 필요한 자료가 없어 투자 분석을 진행할 수 없습니다. 브랜드 진단은 계속 이용할 수 있습니다.")
        return None
    previous = ss.get("user_input") or {}
    if previous.get("brand") != brand:
        previous = {}
    # Keep model state separate from temporary Streamlit widget keys (widget cleanup on navigation).
    defaults = {"region": previous.get("region", regions[0]), "deposit": previous.get("deposit", 0.0), "key_money": previous.get("key_money", 0.0), "loan_amount": previous.get("loan_amount", 0.0), "loan_rate": previous.get("loan_rate", 0.0)}
    brand_key = hashlib.sha256(brand.encode()).hexdigest()[:12]
    def key(field):
        return f"ui_invest_{brand_key}_{field}"
    if defaults["region"] not in regions:
        defaults["region"] = regions[0]
    if key("region") not in ss or ss[key("region")] not in regions:
        ss[key("region")] = defaults["region"]
    for field in ("deposit", "key_money", "loan_amount", "loan_rate"):
        if key(field) not in ss:
            ss[key(field)] = float(defaults[field])
    with st.container(border=True):
        st.caption("금액 단위: 만원 · 금리: 연 % · 신규 창업 가정")
        region = st.selectbox("창업 예정 지역 (시도)", regions, key=key("region"))
        cols = st.columns(2, gap="medium")
        values = {}
        for col, field, label in [(cols[0], "deposit", "임차 보증금 (만원)"), (cols[1], "key_money", "영업 권리금 (만원)"), (cols[0], "loan_amount", "창업 대출금 (만원)"), (cols[1], "loan_rate", "대출 금리 (연 %)")]:
            kwargs = {"max_value": 100.0} if field == "loan_rate" else {}
            with col:
                values[field] = st.number_input(label, min_value=0.0, step=0.1 if field == "loan_rate" else 100.0, key=key(field), **kwargs)
        st.caption("조건 변경 시 Python 계산만 자동으로 갱신됩니다. AI 보고서는 자동으로 생성하지 않습니다.")
    try:
        return backend.validate({"brand": brand, "region": region, **values, "user_type": "예비"})
    except ValueError:
        state_ops.clear_simulation(ss)
        ss["user_input"] = None
        st.error("입력 조건을 확인해 주세요. 금액은 0 이상, 금리는 0~100%여야 합니다.")
        return None


def show_simulation(result: dict) -> None:
    section("02", "시나리오별 예상 결과", "현재 투자 조건에 대한 가정 기반 참고값입니다.")
    cols = st.columns(3, gap="medium")
    for col, title, value in [(cols[0], "총 투자금", result.get("total_investment")), (cols[1], "월 이자 비용", result.get("monthly_interest")), (cols[2], "연평균 기준 매출", (result.get("avg_sales_info") or {}).get("value"))]:
        with col:
            with st.container(border=True):
                st.metric(title, format_money(value))
    sales = result.get("avg_sales_info") or {}
    if sales.get("basis"):
        st.caption(f"적용 매출 기준: {sales['basis']} · 개별 점포의 실제 매출 예측이 아닙니다.")
    for warning in result.get("warnings", []):
        st.warning(str(warning))
    frame = result.get("payback_df")
    required = {"scenario", "monthly_net_profit", "payback_months", "uncertain"}
    if not isinstance(frame, pd.DataFrame) or frame.empty or not required.issubset(frame.columns):
        st.warning("유효한 시나리오 결과가 없습니다.")
        return
    rows = frame.to_dict("records")
    cols = st.columns(3, gap="medium")
    for col, row in zip(cols, rows):
        with col:
            with st.container(border=True):
                scenario = {"보수": "보수적", "평균": "기준", "낙관": "낙관적"}.get(row["scenario"], row["scenario"])
                months = finite(row["payback_months"])
                st.markdown(f'<div class="fc-kicker">{escape(scenario)} 시나리오</div><div class="fc-value">{escape(f"{months:,.1f}개월" if months is not None else "산출 불가")}</div>', unsafe_allow_html=True)
                st.caption(f"월 예상 순이익: {format_money(row['monthly_net_profit'])}")
                plain(describe_payback(row["payback_months"], row["uncertain"], row["monthly_net_profit"]))
    chart = frame.assign(payback_months=frame["payback_months"].map(finite)).dropna(subset=["payback_months"])
    if not chart.empty:
        st.bar_chart(chart, x="scenario", y="payback_months", x_label="시나리오", y_label="예상 회수 기간 (개월)", sort=False, color="#315c88")
    else:
        st.info("표시 가능한 회수 기간이 없습니다. 회수 불가 결과는 0개월로 표시하지 않습니다.")
    with st.expander("계산 가정 및 유의사항"):
        scenarios = result.get("scenarios") or {}
        if scenarios:
            table = [{"시나리오": name, "기준 매출 배율": values.get("sales_factor"), "이익률 가정 (%)": format_percent(100 * float(values["margin"])) if finite(values.get("margin")) is not None else "확인 필요"} for name, values in scenarios.items()]
            st.dataframe(table, hide_index=True, use_container_width=True)
        plain("총 투자금은 기본 창업비용, 보증금, 권리금의 합이며, 현재 팀 계산은 대출 원금 상환을 반영하지 않고 월 이자를 비용으로 반영합니다. 세금 등 실제 영업 조건과 다를 수 있습니다.")
        st.caption(f"{UNCERTAIN_MONTHS}개월 초과 기준은 프로젝트 내부 참고 규칙이며 투자 성공 가능성을 의미하지 않습니다.")


def show_report(backend: Backend, available: dict) -> None:
    ss = st.session_state
    section("03", "AI 맞춤형 투자 해설", "현재 시뮬레이션 결과를 바탕으로 주요 부담 요인과 확인 질문을 제공합니다.")
    if not available["report"]:
        st.info("맞춤 보고서 함수는 팀 구현 후 연결될 예정입니다.")
        return
    label = "AI 맞춤 보고서 다시 시도" if ss["report_status"] in ("fallback", "error") else "AI 맞춤 보고서 생성"
    if st.button(label, key="ui_generate_report", type="primary", use_container_width=True, disabled=ss["simulation_result"] is None):
        with st.spinner("맞춤 해설을 생성하는 중입니다."):
            state_ops.request_report(ss, backend.report)
    if ss["report_error"]:
        st.warning(ss["report_error"])
    if ss["report_status"] == "mock":
        st.warning("[MOCK] 데모용 결과입니다. 실제 AI 분석이 아닙니다.")
    report = ss["report_result"]
    if report is None:
        st.caption("생성 버튼을 눌러 현재 투자 조건에 대한 해설을 확인하세요. 입력 조건을 변경하면 기존 보고서는 초기화됩니다.")
        return
    with st.container(border=True):
        st.markdown('<div class="fc-kicker">SUMMARY</div><h3 class="fc-h3">핵심 해설</h3>', unsafe_allow_html=True)
        plain(report["summary"])
    if not report["review_items"]:
        st.info("보고서가 반환한 개별 검토 사항은 없습니다. 투자 안전성을 의미하지 않습니다.")
    for i, item in enumerate(report["review_items"], 1):
        with st.container(border=True):
            st.markdown(f'<div class="fc-kicker">{i:02} · {escape(item["category"])}</div><h3 class="fc-h3">{escape(item["factor"])}</h3>', unsafe_allow_html=True)
            plain(item["impact"])
            with st.expander("분석 근거"):
                for evidence in item["evidence"]:
                    plain(evidence)
            st.markdown("**확인할 질문**")
            for question in item["questions"]:
                plain("• " + question)
    plain(report["disclaimer"])


def main() -> None:
    st.set_page_config(page_title="프랜차이즈 건강검진", layout="wide", initial_sidebar_state="collapsed")
    css = Path(__file__).with_name("app.css").read_text(encoding="utf-8")
    st.markdown(f"<style>{css}</style>", unsafe_allow_html=True)
    state_ops.initialize(st.session_state)
    ss = st.session_state
    backend = Backend.from_env()
    # Prevent reuse across a developer switching preview/real mode.
    if ss.get("backend_preview") != backend.preview:
        reset_data()
        ss["backend_preview"] = backend.preview
    st.markdown(
        '<div class="fc-header"><span class="fc-logo">'
        '<svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" '
        'stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/></svg></span>'
        '<strong>프랜차이즈 건강검진</strong></div>', unsafe_allow_html=True,
    )
    is_home = ss["current_view"] == "explore" or not ss["selected_brand"]
    if not is_home:
        if backend.preview:
            st.warning("[UI PREVIEW] 가상 브랜드 및 가상 비교 기준으로 화면을 검증하는 개발 모드입니다.")
        else:
            from llm_client import USE_MOCK
            if USE_MOCK:
                st.warning("[MOCK] LLM 문서 분석 및 AI 해설은 데모 모드입니다. 실제 분석 결과로 해석하지 마세요.")
    tables = load_data(backend)
    if tables is None:
        return
    available = backend.available()
    if ss["current_view"] == "explore" or not ss["selected_brand"]:
        show_explore(backend, tables, available)
    else:
        if not available["diagnosis"]:
            st.info("브랜드 진단 함수가 아직 연결되지 않았습니다.")
            st.button("브랜드 목록", on_click=go, args=("explore",))
            return
        if ss["diagnosis_brand"] != ss["selected_brand"]:
            with st.spinner("브랜드 공통 진단을 실행하는 중입니다."):
                state_ops.ensure_diagnosis(ss, backend.diagnosis)
        diagnosis = ss["brand_diagnosis"]
        show_result_navigation(diagnosis, available)
        if diagnosis is None:
            st.error(ss["diagnosis_error"] or "브랜드 진단을 확인하지 못했습니다.")
            if st.button("브랜드 진단 다시 시도", key="ui_retry_diagnosis"):
                with st.spinner("브랜드 진단을 다시 실행하는 중입니다."):
                    state_ops.ensure_diagnosis(ss, backend.diagnosis, retry=True)
                st.rerun()
        elif ss["current_view"] == "diagnosis":
            if st.button("현재 브랜드 다시 분석", key="ui_refresh_diagnosis"):
                with st.spinner("브랜드 진단을 다시 실행하는 중입니다."):
                    state_ops.ensure_diagnosis(ss, backend.diagnosis, retry=True)
                st.rerun()
            show_diagnosis(diagnosis, available)
        elif ss["current_view"] == "simulation":
            section("01", "투자 조건 입력", "예비 가맹점주 · 신규 창업 기준")
            raw = investment_inputs(backend, tables, diagnosis["brand"])
            if raw is not None:
                state_ops.ensure_simulation(ss, raw, backend.simulation)
                if ss["simulation_error"]:
                    st.error(ss["simulation_error"])
                    if st.button("투자 계산 다시 시도", key="ui_retry_simulation"):
                        state_ops.ensure_simulation(ss, raw, backend.simulation, retry=True)
                        st.rerun()
                if ss["simulation_result"] is not None:
                    show_simulation(ss["simulation_result"])
                    show_report(backend, available)
    if not is_home:
        st.divider()
        st.caption(DISCLAIMER)


if __name__ == "__main__":
    main()
