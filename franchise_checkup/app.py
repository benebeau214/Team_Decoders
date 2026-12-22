"""Native Streamlit UI: brand exploration, common diagnosis and investment review."""
from __future__ import annotations

import hashlib
import html
import logging
import math
import os
import re
import sys
from pathlib import Path
from typing import SupportsFloat

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

PROJECT_ROOT = Path(__file__).resolve().parents[1]
BRAND_LOGO_DIR = Path(__file__).resolve().parent / "assets" / "brand_logos"
BRAND_LOGOS = {
    "공차": "gongcha.png",
    "컴포즈커피": "compose.png",
    "도미노피자": "dominos.png",
    "투썸플레이스": "twosome.png",
    "이디야커피": "ediya.png",
    "메가MGC커피": "mega_mgc.png",
    "빽다방": "paik.png",
    "카페베네": "caffe_bene.png",
    "명륜진사갈비": "myeongryun.png",
}
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from franchise_checkup import ui_state as state_ops
from franchise_checkup.audit_table import amount_display, table_records
from franchise_checkup.payback import UNCERTAIN_MONTHS
from franchise_checkup.ui_backend import Backend

logger = logging.getLogger(__name__)
DISCLAIMER = "이 서비스는 공개 자료와 가정에 기반한 참고 정보를 제공하며, 기업의 건전성·부실 가능성 또는 투자 적합성을 보증하지 않습니다."
STATUS_LABELS = {"recoverable": f"{UNCERTAIN_MONTHS}개월 이내", "long_term": f"회수 불확실 ({UNCERTAIN_MONTHS}개월 초과)", "unrecoverable": "회수 불가 (월 현금흐름 0 이하)"}
LEVELS = {"낮음": ("low", "낮음"), "보통": ("medium", "보통"), "높음": ("high", "높음"), "자료 확인 필요": ("unknown", "자료 확인 필요"), "판정 불가": ("unknown", "자료 확인 필요"), "확인 필요": ("unknown", "자료 확인 필요"), "해당 없음": ("unknown", "해당 없음")}
METRICS = ("부채비율", "영업이익률", "자본잠식", "계약 해지율")


def escape(value) -> str:
    return html.escape(str(value), quote=True)


def brand_logo_path(brand: str) -> Path | None:
    """Return a bundled logo for a supported brand without guessing filenames."""
    filename = BRAND_LOGOS.get(str(brand).strip())
    if not filename:
        return None
    path = BRAND_LOGO_DIR / filename
    return path if path.is_file() else None


def finite(value) -> float | None:
    try:
        number = float(value)
        return number if math.isfinite(number) else None
    except (TypeError, ValueError, OverflowError):
        return None


def format_percent(value: SupportsFloat | str | None, decimals: int = 1) -> str:
    number = finite(value)
    return "확인 필요" if number is None else f"{number:,.{decimals}f}%"


def format_money(value) -> str:
    number = finite(value)
    if number is None:
        return "확인 필요"
    rounded = round(abs(number), 1)
    eok, rest = divmod(rounded, 10000)
    fmt = lambda n: f"{n:,.1f}".removesuffix(".0")
    return ("−" if number < 0 and rounded else "") + (f"{int(eok):,}억" + (f" {fmt(rest)}만원" if rest else "원") if eok else f"{fmt(rest)}만원")


def format_signal_value(item, value) -> str:
    if item == "자본잠식":
        return {"정상": "잠식 없음", "미발생": "잠식 없음", "잠식 없음": "잠식 없음", "부분잠식": "부분자본잠식", "완전잠식": "완전자본잠식", "부분자본잠식": "부분자본잠식", "완전자본잠식": "완전자본잠식"}.get(str(value), "확인 필요")
    # Match the precision of the backend's financial comparison reasons.
    return format_percent(value, 2)


def describe_payback(months, uncertain=None, profit=None) -> str:
    value = finite(months)
    if value is None:
        net_profit = finite(profit)
        return "회수 불가 (월 현금흐름 0 이하)" if net_profit is not None and net_profit <= 0 else "회수 기간 확인 필요"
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


def request_scroll_top() -> None:
    # A one-shot request, independent of analysis/cache state.
    st.session_state["scroll_top_pending"] = True
    st.session_state["scroll_top_revision"] = st.session_state.get("scroll_top_revision", 0) + 1


def scroll_top_if_requested() -> None:
    if not st.session_state.pop("scroll_top_pending", False):
        return
    revision = int(st.session_state.get("scroll_top_revision", 0))
    # Streamlit has no native page-scroll command. This zero-height component
    # tries the host's scroll containers after the new page has been rendered.
    with st.container(key="scroll_top_bridge"):
        components.html("""
<script>
// Navigation revision: """ + str(revision) + """
(() => {
  try {
    const host = window.parent;
    const doc = host.document;
    let cancelled = false;
    const events = ['wheel', 'touchstart', 'pointerdown', 'keydown'];
    const cancel = () => { cancelled = true; cleanup(); };
    function cleanup() {
      events.forEach(event => doc.removeEventListener(event, cancel, true));
    }
    events.forEach(event => doc.addEventListener(event, cancel, {capture:true, passive:true}));
    function resetScroll() {
      if (cancelled) return;
      // Reset the actual Streamlit scroll host, not merely the iframe.
      doc.querySelectorAll('[data-testid="stMain"], [data-testid="stAppViewContainer"], [data-testid="stApp"], section.main').forEach(el => {
        el.scrollTo({top:0, left:0, behavior:'instant'});
      });
      host.scrollTo({top:0, left:0, behavior:'instant'});
    }
    host.requestAnimationFrame(() => host.requestAnimationFrame(resetScroll));
    window.setTimeout(resetScroll, 120);
    window.setTimeout(() => { resetScroll(); cleanup(); }, 300);
    window.addEventListener('pagehide', cleanup, {once:true});
  } catch (_) {
    // Embedded or restricted deployments may forbid access to the host DOM.
  }
})();
</script>""", height=0, scrolling=False)


def go(view: str) -> None:
    if st.session_state.get("current_view") != view:
        st.session_state["current_view"] = view
        request_scroll_top()


def reset_data() -> None:
    for key, default in state_ops.DEFAULTS.items():
        st.session_state[key] = default
    for key in list(st.session_state):
        if key.startswith("ui_"):
            del st.session_state[key]
    state_ops.initialize(st.session_state)


def safe_data_error(error: Exception) -> str:
    """Expose the error category and known CSV/column names, not internal paths."""
    text = str(error)
    files = ("hq_financials.csv", "franchise_disclosure.csv", "region_sales.csv",
             "audit_notes.csv", "disclosure_clauses.csv", "brand_industry_map.csv", "bok_benchmarks.csv")
    known = [name for name in files if name in text]
    suffix = f" (확인할 파일: {', '.join(known)})" if known else ""
    lower = text.lower()
    if "directory" in lower or "디렉터리" in text:
        return "분석 자료 폴더를 찾을 수 없습니다. 서비스 관리자에게 문의해 주세요."
    if "column" in lower or "필수 열" in text:
        return "분석 자료의 필수 열이 누락되었거나 형식이 올바르지 않습니다." + suffix
    if "누락" in text or isinstance(error, FileNotFoundError) or "missing" in lower:
        return "필수 분석 자료가 누락되었습니다." + suffix
    if "중복" in text or "duplicate" in lower:
        return "분석 자료에 중복된 항목이 있습니다." + suffix
    return "분석 자료를 불러오지 못했습니다. 파일 형식 또는 연결 상태를 확인해 주세요." + suffix


def load_data(backend: Backend) -> dict | None:
    ss = st.session_state
    if ss["tables"] is None and ss["load_error"] is None:
        try:
            with st.spinner("저장소의 분석 자료를 불러오는 중입니다."):
                ss["tables"] = backend.load(PROJECT_ROOT)
                ss["benchmark_tables"] = backend.benchmarks
        except Exception as error:
            logger.exception("Data loading failed")
            ss["tables"] = None
            ss["benchmark_tables"] = None
            ss["load_error"] = safe_data_error(error)
    if ss["load_error"]:
        st.error(ss["load_error"])
        st.button("다시 불러오기", on_click=reset_data, key="ui_retry_load")
        st.caption("잠시 후 다시 불러오거나 서비스 관리자에게 문의해 주세요.")
    backend.tables = ss["tables"]
    backend.benchmarks = ss.get("benchmark_tables")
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
        try:
            brands = backend.brands(tables)
        except Exception:
            logger.exception("Supported brand loading failed")
            st.error("지원 브랜드 목록을 불러오지 못했습니다. 기준자료 연결을 확인해 주세요.")
            return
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
                st.info("현재 브랜드 진단을 이용할 수 없습니다. 투자 계산은 이용 가능한 경우 별도로 확인할 수 있습니다.")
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
                        with st.container(key=f"brand_card_{key}", border=True):
                            logo = brand_logo_path(str(brand))
                            if logo:
                                st.image(str(logo), width="stretch")
                            else:
                                initial = escape(str(brand).strip()[:1] or "?")
                                st.markdown(
                                    f'<div class="fc-brand-logo-placeholder" aria-hidden="true">{initial}</div>',
                                    unsafe_allow_html=True,
                                )
                            # Button label supports limited Markdown; escape its control characters.
                            label = "".join("\\" + ch if ch in "\\`*_[]!<>~" else ch for ch in str(brand))
                            if st.button(label, key=f"ui_brand_{key}", use_container_width=True,
                                         disabled=not (available["diagnosis"] or available["simulation"]), help=f"{brand} 브랜드 진단 보기"):
                                state_ops.select_brand(st.session_state, brand)
                                request_scroll_top()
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
    with st.container(key="result_navigation"):
        with st.container(key="result_brand_row"):
            left, right = st.columns([5, 1], vertical_alignment="center")
            with left:
                raw_year = (diagnosis or {}).get("year") or (ss.get("simulation_brand_data") or {}).get("year")
                year = f"공통 분석 기준연도 {raw_year}년" if raw_year else "기준연도 확인 필요"
                category = (diagnosis or {}).get("category", "")
                meta = " · ".join(str(x) for x in (category, year) if x)
                st.markdown(f'<div class="fc-compact-brand"><div class="fc-brand-name" role="heading" aria-level="1">{escape(ss["selected_brand"])}</div><div class="fc-brand-meta">{escape(meta)}</div></div>', unsafe_allow_html=True)
            with right:
                st.button("← 브랜드 목록", key="ui_go_explore", use_container_width=True, on_click=go, args=("explore",))
        with st.container(key="result_tabs"):
            cols = st.columns(2, gap=None, vertical_alignment="center")
            for col, view, label in ((cols[0], "diagnosis", "브랜드 진단"), (cols[1], "simulation", "개인 맞춤 투자 분석")):
                with col:
                    st.button(label, key=f"ui_go_{view}", type="primary" if ss["current_view"] == view else "secondary", use_container_width=True, disabled=view == "simulation" and not available["simulation"], on_click=go, args=(view,))


def benchmark_view(signal: dict, year) -> tuple[str, str, dict]:
    bench = signal.get("benchmark") or {}
    if not isinstance(bench, dict):
        bench = {}
    # Backend owns grading, including absolute loss even when comparison is missing.
    tone, label = LEVELS.get(str(signal.get("level")), LEVELS["판정 불가"])
    return tone, label, bench


def diagnosis_heading(number: str, title: str, description: str, target: str = "") -> None:
    st.markdown(
        f'<div class="fc-diagnosis-heading" id="{escape(target or "section-" + number)}"><span>{escape(number)}</span><div>'
        f'<h2>{escape(title)}</h2><p>{escape(description)}</p></div></div>',
        unsafe_allow_html=True,
    )


def benchmark_available(bench: dict, year) -> bool:
    return (bench.get("status") == "available" and str(bench.get("reference_year")) == str(year)
            and finite(bench.get("aggregate", bench.get("value"))) is not None and bool(bench.get("industry_code"))
            and bench.get("mapping_status") in ("confirmed", "provisional"))


def signal_html(signal: dict, year, compact: bool = False) -> str:
    item = str(signal.get("item", "지표"))
    tone, level, bench = benchmark_view(signal, year)
    raw = signal.get("value")
    value = "해당 없음" if signal.get("level") == "해당 없음" and raw is None else format_signal_value(item, raw)
    number = finite(raw)
    definitions = {
        "부채비율": ("자기자본(자산에서 부채를 뺀 금액)에 비해 부채가 얼마나 많은지 나타냅니다.", "부채에는 대출금뿐 아니라 매입채무 등도 포함됩니다. 실제 상환 능력은 현금 보유액, 부채 만기, 영업활동으로 확보하는 현금 등을 함께 보아야 합니다.", "부채 증가 원인과 최근 변화, 본사의 현금 확보 상황을 확인하세요."),
        "자본잠식": ("회사의 자기자본이 자본금보다 감소했는지 확인하는 지표입니다.", "자본총계(자기자본)는 자산에서 부채를 뺀 순자산이며, 자본금은 주주가 회사에 출자한 금액 중 회계상 자본금으로 기록된 금액입니다. 자본총계가 양수지만 자본금보다 작으면 부분자본잠식, 0 이하이면 완전자본잠식입니다. 잠식 없음이 전체 재무 상태의 안전을 뜻하지는 않습니다.", "최근 자본총계 변화와 손실 누적 여부를 확인하세요."),
        "영업이익률": ("본업에서 매출 대비 얼마나 이익을 남기는지를 나타냅니다.", "이자비용과 법인세 등을 차감하기 전의 본업 수익성을 보여주며 개별 가맹점의 이익률과 다릅니다.", "수익성 변화가 일시적인지 지속적인지 확인하세요. 영업손실만으로 가맹점 지원 축소를 단정할 수 없습니다.")}
    meaning, explanation, tip = definitions.get(item, ("", "", ""))
    if item == "부채비율" and number is not None and number >= 0:
        explanation = f"자기자본 100원당 부채 약 {number:,.2f}원이라는 의미입니다. " + explanation
    if item == "영업이익률" and number is not None:
        explanation = f"매출 100원당 약 {abs(number):,.2f}원의 {'영업손실' if number < 0 else '영업이익'}이 발생했다는 뜻입니다. " + explanation
    if compact:  # value, level, benchmark and rule are already on the overview cards
        return (f'<div class="fc-report-copy fc-signal-detail"><h4>{escape(meaning)}</h4><p>{escape(explanation)}</p>'
                f'<p class="fc-metric-note"><b>판정 근거:</b> {escape(signal.get("reason") or "자료 확인 필요")}</p>'
                f'<div class="fc-review-tip"><b>가맹점주라면 무엇을 확인해야 할까요?</b><p>{escape(tip)}</p></div></div>')
    comp = ""
    if str(bench.get("reference_year")) == str(year) and bench.get("mapping_status") in ("confirmed", "provisional"):
        for comparison_label, val in [("업종 종합값", bench.get("aggregate", bench.get("value") if bench.get("statistic") == "aggregate" else None)), ("업종 중위수", bench.get("median", bench.get("value") if bench.get("statistic") == "median" else None))]:
            if finite(val) is not None:
                comp += f'<p class="fc-fact">{comparison_label} <b>{escape(format_percent(val, 2))}</b></p>'
    if item != "자본잠식" and signal.get("level") != "해당 없음" and not benchmark_available(bench, year):
        comp += '<p class="fc-fact">판정용 비교 기준 확인 필요</p>'
    if comp:
        comp = f'<div class="fc-metric-comparisons">{comp}</div>'
    rule_notes = {
        "부채비율": "동일 연도 업종 종합값 이하이면 낮음, 초과하면 보통으로 분류합니다. 상대 비교만으로 높음을 부여하지 않습니다.",
        "영업이익률": "영업손실이면 높음, 비적자이면 동일 연도 업종 종합값 이상은 낮음, 미만은 보통으로 분류합니다.",
        "자본잠식": "잠식 없음은 낮음, 부분·완전자본잠식은 높음으로 분류합니다.",
    }
    rule = rule_notes.get(item, "")
    if item in ("부채비율", "영업이익률"):
        rule += " 중위수는 참고값이며 판정에는 사용하지 않습니다."
    if signal.get("level") == "해당 없음":
        rule = "계산 대상이 아닌 지표는 별도로 표시하며, 자본 상태를 함께 확인합니다."
    elif signal.get("level") in ("자료 확인 필요", "판정 불가", "확인 필요"):
        rule += " 필요한 자료가 없으면 임의로 등급을 부여하지 않습니다."
    rule_html = f'<p class="fc-metric-note"><b>적용 기준:</b> {escape(rule)}</p>' if rule else ""
    return f'<article class="fc-report-metric"><div><h3>{escape(item)}</h3><div class="fc-value">{escape(value)}</div><p class="fc-metric-level">검토 필요도 <span class="fc-level {tone}">{escape(level)}</span></p>{comp}</div><div class="fc-report-copy"><h4>{escape(meaning)}</h4><p>{escape(explanation)}</p><p class="fc-metric-note"><b>판정 근거:</b> {escape(signal.get("reason") or "자료 확인 필요")}</p>{rule_html}<div class="fc-review-tip"><b>가맹점주라면 무엇을 확인해야 할까요?</b><p>{escape(tip)}</p></div></div></article>'


def signal_summary_guidance(signal: dict) -> str:
    """Translate a flagged financial fact into a concrete follow-up action."""
    item = str(signal.get("item", ""))
    level = str(signal.get("level", ""))
    value = finite(signal.get("value"))
    if item == "부채비율":
        return "최근 3개년 부채비율 추이와 부채 증가 원인을 보고, 단기차입금 만기와 영업현금흐름으로 상환 부담을 감당할 수 있는지 확인하세요."
    if item == "영업이익률":
        if level == "높음" or (value is not None and value < 0):
            return "최근 3개년 영업손실이 이어졌는지와 적자 원인을 확인하고, 본사가 공시한 비용 절감·수익성 개선 계획이 있는지 확인하세요."
        return "최근 3개년 영업이익률이 회복 중인지 확인하고, 원재료비·인건비 등 비용 증가가 일시적인지 구조적인지 살펴보세요."
    if item == "자본잠식":
        return "최근 자본총계 변화와 누적 손실 원인을 확인하고, 증자 등 자본잠식 해소 계획과 감사보고서의 계속기업 관련 내용을 확인하세요."
    return "최근 연도 추이와 원자료를 함께 확인하고, 일시적인 변화인지 반복되는 문제인지 살펴보세요."


def diagnosis_summary_html(signals: dict[str, dict], diagnosis: dict) -> str:
    flagged = [
        signal for signal in signals.values()
        if signal.get("item") in ("부채비율", "영업이익률", "자본잠식")
        and signal.get("level") in ("보통", "높음")
    ]
    if not flagged:
        reason = diagnosis.get("overall_reason") or "종합 판정의 세부 근거를 확인해 주세요."
        return (
            '<div class="fc-summary-action">'
            f'<p class="fc-summary-observation">{escape(reason)}</p>'
            '<p class="fc-summary-next"><b>다음 확인:</b> 현재 판정만으로 안전성을 보장할 수 없으므로 최근 3개년 추이와 감사·계약 원문을 함께 확인하세요.</p>'
            '</div>'
        )
    return "".join(
        '<div class="fc-summary-action">'
        f'<h4>{escape(signal.get("item") or "재무 지표")}</h4>'
        f'<p class="fc-summary-observation">{escape(signal.get("reason") or "판정 근거 확인 필요")}</p>'
        f'<p class="fc-summary-next"><b>다음 확인:</b> {escape(signal_summary_guidance(signal))}</p>'
        '</div>'
        for signal in flagged
    )


def show_signal(signal: dict, year) -> None:
    st.markdown(signal_html(signal, year), unsafe_allow_html=True)


def mapping_label(value):
    return {"provisional": "잠정 매핑", "confirmed": "프로젝트 매핑 확인", "unmapped": "미매핑"}.get(str(value), value or "확인 필요")


def benchmark_details(signals, year):
    fields = [("industry_name", "적용 업종"), ("industry_code", "업종 코드"),
              ("mapping_status", "매핑 상태"), ("reference_year", "적용 업종 기준연도"),
              ("mapping_basis_year", "업종 매핑 기준연도"),
              ("source_name", "자료명"), ("source_file", "종합값 원자료"),
              ("pdf_page", "PDF 페이지"), ("source_url", "종합값 원자료 주소"),
              ("note", "유의사항"), ("source_note", "종합값 출처 비고")]
    benches = [benchmark_view(signals.get(item, {"item": item}), year)[2] for item in ("부채비율", "영업이익률")]
    common, different = [], []
    for field, label in fields:
        values = [b.get(field) for b in benches]
        if all(v is None or str(v) == "" for v in values):
            continue
        values = [str(mapping_label(v) if field == "mapping_status" else v) if v is not None and str(v) != "" else "확인 필요" for v in values]
        if values[0] == values[1]:
            common.append((label, values[0]))
        else:
            different.append((label, *values))
    return benches, common, different


def _report_table_html(frame: pd.DataFrame, wrapper_class="") -> str:
    """One escaped, read-only table renderer for all report tables."""
    headers = "".join(f'<th scope="col">{escape(col)}</th>' for col in frame.columns)
    rows = "".join(
        '<tr>' + ''.join(f'<td>{escape(value) if not (pd.api.types.is_scalar(value) and pd.isna(value)) else "확인 필요"}</td>' for value in row) + '</tr>'
        for row in frame.itertuples(index=False, name=None)
    )
    return f'<div class="fc-table-wrap {escape(wrapper_class)}"><table class="fc-data-table"><thead><tr>{headers}</tr></thead><tbody>{rows}</tbody></table></div>'


def render_report_table(frame: pd.DataFrame) -> None:
    st.markdown(_report_table_html(frame), unsafe_allow_html=True)


def detail_rows(rows):
    if rows:
        render_report_table(pd.DataFrame(rows, columns=["항목", "내용"]))


def show_benchmark_sources(signals: dict, year) -> None:
    with st.container(key="benchmark_sources"):
        st.markdown('<h3 class="fc-h3 fc-source-title">업종 비교 기준의 상세 출처</h3>', unsafe_allow_html=True)
        benches, common, different = benchmark_details(signals, year)
        for item, bench in zip(("부채비율", "영업이익률"), benches):
            if not benchmark_available(bench, year):
                st.caption(f"{item}: 동일 연도 비교 자료 또는 업종 매핑 확인 필요")
        if common:
            if different:
                st.markdown('<h4 class="fc-detail-heading">공통 적용 자료</h4>', unsafe_allow_html=True)
            detail_rows(common)
        if different:
            st.markdown('<h4 class="fc-detail-heading">지표별로 다른 자료</h4>', unsafe_allow_html=True)
            render_report_table(pd.DataFrame(different, columns=["항목", "부채비율", "영업이익률"]))
        if not common and not different:
            st.caption("제공된 비교 기준 출처가 없습니다.")
        if any(finite(bench.get("median")) is not None for bench in benches):
            st.caption("중위수는 참고값이며, 위 원자료 정보는 종합값에 대한 출처입니다. 중위수의 별도 출처 정보는 기준자료에서 확인해야 합니다.")


def report_toc(title, items):
    links = ''.join(f'<a href="#{escape(anchor)}"><span>{escape(num)}</span><b>{escape(label)}</b><span>↓</span></a>' for anchor, num, label in items)
    st.markdown(f'<nav class="fc-report-toc"><h3>{escape(title)}</h3>{links}<small>항목을 선택하면 해당 내용으로 이동합니다.</small></nav>', unsafe_allow_html=True)


def anchor(name):
    st.markdown(f'<div id="{escape(name)}" class="fc-scroll-anchor"></div>', unsafe_allow_html=True)


def questions(items, title="본사에 확인해 보세요"):
    if not items:
        return
    st.markdown(f'<div class="fc-question-box"><h3>{escape(title)}</h3>' + '<ul>' + ''.join(f'<li>{escape(q)}</li>' for q in items) + '</ul>' + '</div>', unsafe_allow_html=True)


def default_source_table(year, diagnosis=None):
    selected_year = f"{year}년" if year is not None else "확인 필요"
    diagnosis = diagnosis or {}
    # run_brand_diagnosis returns document text only from the selected year.
    # Presence indicates a source, not successful LLM extraction.
    def document_year(key):
        value = diagnosis.get(key)
        return selected_year if isinstance(value, str) and value.strip() else "개별 자료 확인 필요"
    return pd.DataFrame([
        ["본사 재무 상태", "재무제표", selected_year],
        ["업종 비교 기준", "한국은행 기업경영분석", "아래 상세 출처 참조"],
        ["계약 현황", "정보공개서", selected_year],
        ["문서 검토", "감사보고서 주석", document_year("audit_text")],
        ["문서 검토", "정보공개서 계약 조항", document_year("clause_text")],
    ], columns=["분석 항목", "자료 유형", "기준연도"])


def classify_document_flags(flags):
    """문서 확인 항목을 UI 표시 목적에 따라 분류한다."""
    transactions = []
    findings = []
    notices = []

    status_labels = (
        "특수관계자 거래 추출 결과 없음",
        "특수관계자 거래 추출 부분 실패",
        "특수관계자 거래 추출 확인 필요",
        "특수관계자 거래 자동 분석 확인 필요",
        "불리한 계약 조항 자동 분석 확인 필요",
        "특수관계자 거래 추출 실패",
        "감사보고서 주석 원문 없음",
        "감사보고서 주석 자료 누락",
        "불리한 조항 추출 결과 없음",
        "불리한 조항 추출 확인 필요",
        "불리한 계약 조항 추출 실패",
        "정보공개서 계약 조항 원문 없음",
        "정보공개서 계약 조항 자료 누락",
        "원문 근거가 확인되지 않아 제외된 추출 결과",
        "문서 교차 점검 실패",
    )

    for flag in flags:
        if not isinstance(flag, dict):
            continue

        issue = str(flag.get("issue") or "")

        # 내부 검증 오류는 사용자 화면에 표시하지 않는다.
        # 전체 실패 건수는 부분 실패 안내에서 확인할 수 있다.
        if issue == "특수관계자 거래 항목 추출 오류":
            continue

        kind = flag.get("kind")
        if kind == "related_party_transaction":
            transactions.append(flag)
        elif kind == "document_notice":
            notices.append(flag)
        elif kind in ("document_comparison", "contract_clause"):
            findings.append(flag)
        elif issue.startswith("특수관계자 거래 확인:"):
            transactions.append(flag)

        elif issue.startswith(status_labels):
            notices.append(flag)

        else:
            findings.append(flag)

    return transactions, findings, notices



# UI document layout v2: grouped evidence and comparison cards
def _verified_short_evidence_row(line, header, audit_deals):
    """Recognize a shortened paired row from already verified source metadata.

    In a grouped source excerpt the preceding identity row may be absent.
    Match the exact row, header and parsed values; do not fill omitted cells.
    """
    cells = [cell.strip() for cell in line.split("|")]
    labels = ["".join(cell.split()) for cell in header]
    if labels[-2:] not in (["당기", "전기"], ["당기말", "전기말"]):
        return False
    # Only recognize the specific paired layouts supported by audit_table.
    party_headers = {"회사명", "특수관계자", "특수관계자명"}
    type_headers = {"거래내역", "구분", "내역", "계정과목"}
    paired = (len(labels) == 5 and labels[0] in {"구분", "특수관계구분"}
              and labels[1] in party_headers and labels[2] in type_headers)
    paired_single = len(labels) == 4 and labels[0] in party_headers and labels[1] in type_headers
    if not (paired or paired_single) or len(cells) not in (3, 4) or len(cells) >= len(header):
        return False
    for deal in audit_deals:
        if (str(deal.get("row_quote") or "").strip() != line.strip()
                or deal.get("amount_period") not in {"당기", "당기말"}
                or deal.get("table_kind") not in {"transaction", "balance"}):
            continue
        context_headers = [
            ["".join(cell.split()) for cell in raw.split("|")]
            for raw in str(deal.get("context_quote") or "").splitlines() if "|" in raw
        ]
        if labels not in context_headers:
            continue
        if cells[-3:] != [deal.get("transaction_type"), deal.get("current_amount"), deal.get("previous_amount")]:
            continue
        if not deal.get("related_party") or (len(cells) == 4 and cells[0] != deal["related_party"]):
            continue
        return True
    return False


def _evidence_table_html(body, audit_deals=()):
    """Format verified audit-table excerpts without guessing lost columns."""
    lines = str(body).splitlines()
    first = next((i for i, line in enumerate(lines) if "|" in line), None)
    if first is None:
        return None
    metadata = lines[:first]
    # Reuse the source parser to ensure that every displayed row has a
    # supported, unambiguous layout. Otherwise show the source unchanged.
    records = list(table_records(str(body)))
    verified_rows = {r["row_quote"] for r in records}
    header = [cell.strip() for cell in lines[first].split("|")]
    normalized = ["".join(cell.split()) for cell in header]
    data_start = first + 1
    paired = normalized[-2:] in (["당기", "전기"], ["당기말", "전기말"])
    simple = paired and len(header) in (4, 5)
    if not simple:
        if data_start >= len(lines) or "|" not in lines[data_start]:
            return None
        detail = [cell.strip() for cell in lines[data_start].split("|")]
        data_start += 1
        if paired and len(header) == 3 and len(detail) % 2 == 0:
            half = len(detail) // 2
            if detail[:half] != detail[half:]:
                return None
            header = [header[0]] + [f"{period} · {name}" for period in header[1:] for name in detail[:half]]
        elif len(header) == 3 and normalized[1:] in (["수익", "비용"], ["채권", "채무"]):
            # Retain the original group labels without guessing their spans.
            metadata.append("원문 상위 열: " + " · ".join(header))
            header = [header[0], *detail]
        else:
            return None
    data = []
    omitted_identity = False
    for line in lines[data_start:]:
        short_verified = simple and _verified_short_evidence_row(line, header, audit_deals)
        if line.strip() not in verified_rows and not short_verified:
            return None
        cells = [cell.strip() for cell in line.split("|")]
        if len(cells) != len(header):
            if not simple or (not data and not short_verified) or len(cells) not in (3, 4) or len(cells) > len(header):
                return None
            # Continuation rows omit leading identity columns in the original.
            omitted_identity = True
            cells = [""] * (len(header) - len(cells)) + cells
        data.append(cells)
    if not data:
        return None
    caption = '<div class="fc-evidence-caption">' + '<br>'.join(escape(line) for line in metadata) + '</div>' if metadata else ""
    note = '<small class="fc-evidence-note">원문 발췌 · 원문에서 생략된 앞쪽 셀은 빈칸으로 표시했습니다.</small>' if omitted_identity else ""
    return caption + _report_table_html(pd.DataFrame(data, columns=header), "fc-evidence-table") + note


def _document_evidence(entries, audit_deals=()):
    """Render verified tables as columns; preserve other excerpts as text."""
    blocks = []
    for title, body in entries:
        formatted = _evidence_table_html(body, audit_deals)
        if formatted is None:
            formatted = f'<p style="white-space: pre-wrap">{escape(body)}</p>'
        blocks.append(f'<div class="fc-evidence-entry"><h4>{escape(title)}</h4>{formatted}</div>')
    st.markdown('<div class="fc-evidence-list">' + "".join(blocks) + '</div>', unsafe_allow_html=True)


def _audit_evidence_entries(deals):
    """Group exact excerpts by counterparty and verified table context.

    A continuation row can omit the party columns; keep its identity row
    from the verified context as evidence, without inventing column values.
    """
    groups = {}
    for deal in deals:
        party = str(deal.get("related_party") or "거래 상대방 확인 필요")
        row = str(deal.get("row_quote") or deal.get("quote") or "").strip()
        context = str(deal.get("context_quote") or "").strip()
        if not row and not context:
            continue
        lines = context.splitlines()
        # The audit parser appends the party identity row for continuation
        # rows. Separate only that exact party row from the table headers.
        identity = ""
        if lines and "|" in lines[-1] and party in lines[-1] and lines[-1] != row:
            identity = lines.pop()
        headers = tuple(lines)
        key = (party, deal.get("table_kind"), deal.get("amount_period"),
               deal.get("amount_unit"), headers)
        if not headers:
            # Without verified context, do not combine unrelated quotes.
            key += (row,)
        group = groups.setdefault(key, [])
        for source in (identity, row):
            if source and source not in group and source not in headers:
                group.append(source)
    entries = []
    for key, rows in groups.items():
        party, kind, period, _, headers = key[:5]
        label = {"transaction": "기간 중 거래", "balance": "기말 잔액"}.get(kind, "원문 인용")
        entries.append((f"{party} · {label}", "\n".join((*headers, *rows))))
    return entries


def _extract_quoted_party(issue: str) -> str:
    import re
    match = re.search(r"'([^']+)'", issue) or re.search(r'"([^"]+)"', issue)
    return match.group(1).strip() if match else ""


def _comparison_group_meta(issue: str, evidence: str = ""):
    """Return a stable grouping key and user-facing copy for document comparison flags."""
    if "가 제공된 정보공개서 거래에서 확인되지 않습니다" in issue:
        return {
            "kind": "document_comparison",
            "group_key": "audit_only_party",
            "category": "문서 비교",
            "title": "정보공개서에서 확인되지 않은 거래처",
            "description": (
                "감사보고서에는 나타나지만 제공된 정보공개서에서는 같은 거래처가 "
                "확인되지 않았습니다. 문서의 기준 기간, 집계 범위, 기재 방식 차이로 "
                "생길 수 있으므로 실제로 어떤 거래를 뜻하는지 확인이 필요합니다."
            ),
            "questions": [
                "두 문서가 같은 기준연도와 같은 거래 범위를 설명하고 있나요?",
                "해당 거래가 가맹점의 상품 공급가격, 물류비, 로열티에 영향을 미치나요?",
            ],
        }
    if "가 감사보고서 거래에서 확인되지 않습니다" in issue:
        return {
            "kind": "document_comparison",
            "group_key": "disclosure_only_party",
            "category": "문서 비교",
            "title": "감사보고서에서 확인되지 않은 거래처",
            "description": (
                "정보공개서에는 나타나지만 감사보고서에서는 같은 거래처가 "
                "확인되지 않았습니다. 두 문서의 공시 목적과 집계 단위가 다른지, "
                "또는 다른 이름으로 기재된 것은 아닌지 확인이 필요합니다."
            ),
            "questions": [
                "같은 거래처가 다른 이름이나 묶음 항목으로 기재된 것은 아닌가요?",
                "가맹점 비용 구조에 직접 연결되는 거래인지 설명받을 수 있나요?",
            ],
        }
    if "거래의 거래 유형 값" in issue and "다릅니다" in issue:
        return {
            "kind": "document_comparison",
            "group_key": "transaction_type_mismatch",
            "category": "문서 비교",
            "title": "공개 문서 간 거래 유형 표기 차이",
            "description": (
                "같은 거래의 거래 유형이 두 문서에서 다르게 적혀 있습니다. "
                "표현 방식의 차이일 수도 있지만, 어떤 비용·공급 관계를 뜻하는지 "
                "가맹점주 입장에서 이해할 수 있도록 확인하는 편이 좋습니다."
            ),
            "questions": [
                "두 문서가 말하는 거래 유형은 실제로 같은 거래를 뜻하나요?",
                "이 거래 유형이 가맹점의 공급 조건이나 로열티 구조에 어떤 영향을 주나요?",
            ],
        }
    if "거래의 금액 값" in issue and "다릅니다" in issue:
        return {
            "kind": "document_comparison",
            "group_key": "amount_mismatch",
            "category": "문서 비교",
            "title": "공개 문서 간 거래 금액 표기 차이",
            "description": (
                "같은 거래의 금액 표기가 두 문서에서 다르게 나타납니다. "
                "비공개 처리, 단위 차이, 기준 기간 차이 때문일 수 있으므로 "
                "실제 거래 규모와 공시 기준을 확인해 두는 것이 좋습니다."
            ),
            "questions": [
                "금액 차이가 비공개 처리, 단위 차이, 기간 차이 중 무엇 때문인가요?",
                "이 거래 규모가 가맹점 공급가격이나 본사 수익구조와 연결되나요?",
            ],
        }
    if "거래의 관계 값" in issue and "다릅니다" in issue:
        return {
            "kind": "document_comparison",
            "group_key": "relationship_mismatch",
            "category": "문서 비교",
            "title": "공개 문서 간 특수관계 유형 표기 차이",
            "description": (
                "같은 거래 상대방의 관계 표기가 두 문서에서 다릅니다. "
                "지배기업·종속기업·기타 특수관계자 구분은 거래 구조를 이해하는 데 도움이 되므로 "
                "공시 기준을 함께 확인하는 편이 좋습니다."
            ),
            "questions": [
                "해당 거래 상대방의 관계 구분이 문서마다 왜 다른가요?",
                "이 관계가 가맹점 공급 체계나 비용 부담에 영향을 주나요?",
            ],
        }
    return {
        "kind": "document_comparison",
        "group_key": f"other::{issue}",
        "category": "문서 비교",
        "title": "공개 문서 간 거래 정보 비교",
        "description": (
            "감사보고서와 정보공개서의 거래 정보를 비교한 결과, "
            "추가 설명이 필요한 차이가 확인되었습니다."
        ),
        "questions": [
            "두 문서가 같은 기준과 범위의 거래를 설명하고 있나요?",
        ],
    }


CLAUSE_QUESTIONS = {
    "필수품목·구매 강제": ["반드시 지정 업체에서 구매해야 하는 품목과 가격 변경 기준은 무엇인가요?", "다른 공급업체 이용이나 지정 외 상품 판매가 허용되는 예외는 무엇인가요?", "구매·판매 제한을 위반하면 어떤 절차와 제재가 적용되나요?"],
    "위약금·손해배상": ["위약금과 손해배상액은 어떤 기준으로 산정되나요?", "계약 중도 종료 시 부담하는 비용과 예외 조건은 무엇인가요?"],
    "계약 해지·갱신": ["계약 해지 사유와 시정 기회는 어떻게 규정되어 있나요?", "갱신 거절 조건과 통지 절차는 무엇인가요?"],
    "영업지역": ["보호되는 영업지역의 범위와 인근 신규 출점 기준은 무엇인가요?"],
    "광고·판촉비 분담": ["광고·판촉비 분담 비율과 사전 동의 및 정산 기준은 무엇인가요?"],
    "기타": ["해당 조항의 적용 범위와 가맹점주가 부담하는 의무는 무엇인가요?"],
}


def _clause_parts(flag):
    if flag.get("kind") == "contract_clause":
        category = flag.get("clause_type")
        return (category if category in CLAUSE_QUESTIONS else "기타",
                str(flag.get("explanation") or ""))
    issue = str(flag.get("issue") or "")
    if not issue.startswith("점주 확인 조항:"):
        return None
    body = issue.removeprefix("점주 확인 조항:").strip()
    for category in CLAUSE_QUESTIONS:
        if body == category:
            return category, str(flag.get("explanation") or flag.get("reason") or "")
        for sep in (" — ", " – ", " - ", ": "):
            if body.startswith(category + sep):
                return category, body[len(category + sep):].strip()
    # Preserve unfamiliar backend wording instead of silently assigning it to a category.
    return "기타", body


def _document_group_priority(group):
    """Use the highest backend priority among the findings in a card."""
    items = group.get("items") or [group]
    priorities = [
        item["priority"] for item in items
        if type(item.get("priority")) is int and item["priority"] in (1, 2, 3)
    ]
    return min(priorities, default=None)


def _priority_badge(group):
    priority = _document_group_priority(group)
    labels = {1: "우선 확인", 2: "확인 권장", 3: "참고"}
    if priority is None:
        return ""
    # Display the label belonging to the highest-priority member.
    items = group.get("items") or [group]
    label = next(
        (item["priority_label"] for item in items
         if item.get("priority") == priority
         and item.get("priority_label") == labels[priority]),
        labels[priority],
    )
    return f'<span class="fc-priority-badge fc-priority-{priority}">{escape(label)}</span>'


def _finding_heading(index, category, title, group):
    st.markdown(
        '<div class="fc-finding-heading fc-finding-heading-inline">'
        '<div class="fc-finding-meta">'
        f'<span class="fc-finding-category">{escape(category)}</span>{_priority_badge(group)}</div>'
        f'<h3 id="finding-{index}"><span class="fc-finding-index">3.{index}</span> {escape(title)}</h3></div>',
        unsafe_allow_html=True,
    )


def _clause_evidence(flag):
    quote = str(flag.get("quote") or "").strip()
    evidence = str(flag.get("evidence") or "").strip()
    if evidence.startswith("원문 인용:"):
        extracted = evidence.removeprefix("원문 인용:").strip()
        if not quote:
            quote = extracted
        if extracted == quote:
            evidence = ""
    if evidence == quote:
        evidence = ""
    return evidence, quote


def show_contract_clause_group(group, index):
    category = group["category"]
    items = group["items"]
    qs = []
    with st.container(key=f"document_card_{index}", border=True):
        _finding_heading(index, "계약 조건", category, group)
        st.caption(f"확인 포인트 {len(items)}건 · 아래 설명은 자동 분석 결과이며 번호는 계약서의 조항 번호가 아닙니다.")
        for n, flag in enumerate(items, 1):
            _, reason = _clause_parts(flag)
            evidence, quote = _clause_evidence(flag)
            explanation = str(flag.get("explanation") or "").strip()
            parts = list(dict.fromkeys(v for v in (reason, explanation) if v))
            # Keep the explanation and its evidence in one block to avoid
            # excessive spacing between separate Streamlit elements.
            evidence_html = "".join(
                '<div class="fc-clause-source">'
                f'<span>{escape(label)}</span>'
                f'<p>{escape(value)}</p></div>'
                for label, value in (("추가 근거", evidence), ("원문 인용", quote))
                if value
            )
            item_questions = flag.get("questions")
            valid_questions = list(dict.fromkeys(q.strip() for q in item_questions
                                                  if isinstance(q, str) and q.strip())) if isinstance(item_questions, list) else []
            st.markdown(
                '<div class="fc-clause-item">'
                f'<h4>확인 포인트 {n}</h4>'
                + ''.join(f'<p>{escape(v)}</p>' for v in parts)
                + ('<p>원문을 통해 적용 조건을 확인해 주세요.</p>' if not parts else '')
                + (f'<div class="fc-clause-sources">{evidence_html}</div>' if evidence_html else '')
                + '</div>', unsafe_allow_html=True,
            )
            qs.extend(valid_questions or CLAUSE_QUESTIONS.get(category, CLAUSE_QUESTIONS["기타"]))
        if qs:
            questions(list(dict.fromkeys(qs)))
        st.caption("조항의 실제 적용 범위와 적법성은 전체 계약서 및 관련 자료를 통해 별도로 확인해야 합니다.")


_COMPARISON_FIELD_LABELS = {
    "related_party": "거래 상대방",
    "relationship": "특수관계 유형",
    "transaction_type": "거래 유형",
    "amount": "거래 금액",
}


def _structured_comparison_meta(item):
    code = item.get("comparison_type")
    field = item.get("field")
    label = _COMPARISON_FIELD_LABELS.get(field, "거래 정보")
    titles = {
        "audit_only_party": "정보공개서에서 확인되지 않은 거래처",
        "disclosure_only_party": "감사보고서에서 확인되지 않은 거래처",
        "ambiguous_match": "거래의 비교 대상 및 범위 확인",
        "scope_difference": "거래 유형·공시 범위 비교 불가",
        "not_comparable": f"{label} 직접 비교 불가",
        "missing_audit_field": f"감사보고서 {label} 확인 필요",
        "missing_disclosure_field": f"정보공개서 {label} 확인 필요",
        "value_difference": f"공개 문서 간 {label} 표기 차이",
    }
    descriptions = {
        "audit_only_party": "감사보고서에는 나타나지만 제공된 정보공개서 자료에서는 같은 거래처를 확인하지 못했습니다.",
        "disclosure_only_party": "정보공개서에는 나타나지만 추출된 감사보고서 자료에서는 같은 거래처를 확인하지 못했습니다.",
        "ambiguous_match": "동일 거래 상대방의 감사보고서 항목이 여러 건이어서 어느 항목이 정보공개서와 대응하는지 확정할 수 없습니다. 서로 다른 유형의 금액을 합산하거나 불일치로 판정하지 않습니다.",
        "scope_difference": "같은 거래처라도 두 문서의 거래 유형이 서로 달라 동일 거래인지 확정할 수 없습니다. 금액을 직접 대조하지 않습니다.",
        "not_comparable": "비공개·미기재 또는 단위·기간·집계 범위 미확인으로 직접 비교할 수 없습니다. 실제 불일치를 뜻하지 않습니다.",
        "missing_audit_field": "감사보고서에서 비교에 필요한 값의 확인이 필요합니다.",
        "missing_disclosure_field": "정보공개서에서 비교에 필요한 값의 확인이 필요합니다.",
        "value_difference": "두 문서의 표기 차이가 있습니다. 거래 유형·기간·공시 범위 및 단위를 확인해야 합니다.",
    }
    return {
        "kind": "document_comparison",
        "group_key": (code, field),
        "title": titles.get(code, "공개 문서 간 거래 정보 확인"),
        "description": descriptions.get(code, "두 문서의 관련 내용을 확인해 주세요."),
        "questions": [] if item.get("questions") else [
            "두 문서가 같은 기준 기간과 거래 범위를 설명하고 있나요?",
            "해당 거래가 가맹점의 공급가격, 물류비, 로열티와 관련되어 있나요?",
        ],
    }


def _structured_comparison_detail(item):
    code = item.get("comparison_type")
    field = item.get("field")
    audit_deals = item.get("audit_deals") or []
    disclosed = item.get("disclosure_deal") or {}
    party = disclosed.get("related_party") or next(
        (deal.get("related_party") for deal in audit_deals if deal.get("related_party")),
        "확인 필요",
    )
    left, right = item.get("audit_value"), item.get("disclosure_value")
    if code in {"ambiguous_match", "scope_difference"}:
        # 여러 후보는 개별 항목으로 표현하고 금액을 더하지 않는다.
        left = "\n".join(
            f"{deal.get('transaction_type') or '유형 미기재'}: {amount_display(deal)}"
            for deal in audit_deals
        )
        if not left:
            left = "같은 거래처는 확인됨 · 대응 거래 항목 미확인"
        right = f"{disclosed.get('transaction_type') or '유형 미기재'}: {disclosed.get('amount') or '금액 미기재'}"
    elif code == "audit_only_party":
        right = "제공 자료에서 확인되지 않음"
    elif code == "disclosure_only_party":
        left = "추출 결과에서 확인되지 않음"
    return {
        "party": party,
        "label": "거래 유형·금액" if code in {"ambiguous_match", "scope_difference"} else _COMPARISON_FIELD_LABELS.get(field, "거래 정보"),
        "audit": left or "미기재",
        "disclosure": right or "미기재",
        "status": _structured_comparison_meta(item)["title"],
    }


def group_document_findings(findings):
    """Group comparison findings by issue type so the UI avoids near-duplicate cards."""
    result = []
    comparison_groups = {}
    clause_groups = {}

    for flag in findings:
        issue = str(flag.get("issue") or "")
        evidence = str(flag.get("evidence") or "")
        clause = _clause_parts(flag)
        if clause is not None:
            category, _ = clause
            if category not in clause_groups:
                clause_groups[category] = {"kind": "contract_clause_group", "category": category, "items": []}
                result.append(clause_groups[category])
            clause_groups[category]["items"].append(flag)
        elif flag.get("kind") == "document_comparison" or ("감사보고서" in issue and "정보공개서" in issue):
            meta = (_structured_comparison_meta(flag)
                    if flag.get("kind") == "document_comparison"
                    else _comparison_group_meta(issue, evidence))
            key = meta["group_key"]
            if key not in comparison_groups:
                comparison_groups[key] = {**meta, "items": []}
                result.append(comparison_groups[key])
            comparison_groups[key]["items"].append(flag)
        else:
            result.append(flag)
    return result


def order_document_findings(groups):
    """Respect backend priority; retain original order within each rank."""
    return sorted(groups, key=lambda group: _document_group_priority(group) or 4)


def _comparison_detail(item):
    """Read current comparison flags into user-facing structured rows."""
    if item.get("kind") == "document_comparison":
        return _structured_comparison_detail(item)

    import ast
    import re

    issue = str(item.get("issue") or "거래 정보 확인")
    evidence = str(item.get("evidence") or "")
    party = _extract_quoted_party(issue)
    field_labels = {
        "transaction_type": "거래 유형",
        "amount": "거래 금액",
        "relationship": "특수관계 유형",
        "related_party": "거래 상대방",
    }

    if "가 제공된 정보공개서 거래에서 확인되지 않습니다" in issue:
        return {
            "party": party or "확인 필요",
            "label": "거래 상대방",
            "audit": party or "확인됨",
            "disclosure": "확인되지 않음",
            "status": "감사보고서에는 있으나 정보공개서에서는 같은 거래처를 찾지 못함",
        }
    if "가 감사보고서 거래에서 확인되지 않습니다" in issue:
        return {
            "party": party or "확인 필요",
            "label": "거래 상대방",
            "audit": "확인되지 않음",
            "disclosure": party or "확인됨",
            "status": "정보공개서에는 있으나 감사보고서에서는 같은 거래처를 찾지 못함",
        }

    details = evidence.split("; 원문 인용:", 1)[0]
    match = re.fullmatch(r"감사보고서: (\w+)=(.+?); 정보공개서: (\w+)=(.+)", details)
    if match and match.group(1) == match.group(3):
        field = match.group(1)
        try:
            left, right = ast.literal_eval(match.group(2)), ast.literal_eval(match.group(4))
        except (ValueError, SyntaxError):
            left = right = None
        left_text = str(left).strip() if left is not None else "미기재"
        right_text = str(right).strip() if right is not None else "미기재"
        missing = {"", "-", "—", "비공개", "미공개", "미기재", "확인 필요", "None"}
        if left_text in missing or right_text in missing:
            status = "한쪽 문서에 값이 없어 직접 비교하기 어려움"
        elif field == "transaction_type":
            status = "거래 유형의 표현 또는 분류 기준 차이 확인 필요"
        elif field == "amount":
            status = "거래 금액의 단위·기간·비공개 여부 확인 필요"
        elif field == "relationship":
            status = "특수관계 구분 기준 확인 필요"
        else:
            status = "기재 내용 비교 확인 필요"
        return {
            "party": party or "확인 필요",
            "label": field_labels.get(field, "거래 정보"),
            "audit": left_text or "미기재",
            "disclosure": right_text or "미기재",
            "status": status,
        }

    return {
        "party": party or "확인 필요",
        "label": "확인 사항",
        "audit": "자료 확인 필요",
        "disclosure": "자료 확인 필요",
        "status": issue,
    }


def _comparison_question_groups(items, common=()):
    """Move exact, generated party/type prefixes into a heading, not every question."""
    grouped = {}
    for item in items:
        qs = item.get("questions")
        if not isinstance(qs, list):
            continue
        reference = item.get("disclosure_deal") or next(iter(item.get("audit_deals") or []), {})
        party = str(reference.get("related_party") or "").strip()
        label = str(reference.get("transaction_type") or "거래 내용").strip()
        prefix = f"{party}와의 '{label}' 거래"
        heading = f"{party} · {label}" if party else ""
        for q in qs:
            if not isinstance(q, str) or not q.strip():
                continue
            q = q.strip()
            key = heading
            if party and q.startswith(prefix + ": "):
                q = q[len(prefix) + 2:]
            elif party and q.startswith(prefix + "는 "):
                q = "이 거래는 " + q[len(prefix) + 2:]
            elif party and q.startswith(prefix + " "):
                q = "이 거래 " + q[len(prefix) + 1:]
            elif party and q.startswith(f"{party}와의 거래"):
                q = "해당 거래처와의 거래" + q[len(f"{party}와의 거래"):]
            elif party and q.startswith(f"{party} 거래"):
                q = "해당 거래처의 거래" + q[len(f"{party} 거래"):]
            grouped.setdefault(key, []).append(q)
    if common:
        grouped.setdefault("", []).extend(q for q in common if isinstance(q, str) and q.strip())
    return [(heading, list(dict.fromkeys(qs))) for heading, qs in grouped.items() if qs]


def _show_comparison_questions(groups):
    if not groups:
        return
    sections = []
    for heading, qs in groups:
        title = f'<h4>{escape(heading)}</h4>' if heading else ""
        sections.append('<div class="fc-question-group">' + title + '<ul>' +
                        "".join(f'<li>{escape(q)}</li>' for q in qs) + '</ul></div>')
    st.markdown('<div class="fc-question-box fc-comparison-questions"><h3>본사에 확인해 보세요</h3>' +
                "".join(sections) + '</div>', unsafe_allow_html=True)


def show_document_comparison(group, index):
    items = group["items"]
    title = group.get("title") or "공개 문서 간 거래 정보 비교"
    description = group.get("description") or "추가 확인이 필요한 거래 정보 차이를 정리했습니다."
    parties = []
    rows = []
    explanations = []
    impacts = []
    missing_party = bool(items) and all(
        item.get("comparison_type") in {"audit_only_party", "disclosure_only_party"} for item in items
    )

    for item in items:
        record = _comparison_detail(item)
        parties.append(record["party"])
        if missing_party:
            audit_only = item.get("comparison_type") == "audit_only_party"
            rows.append({
                "거래 상대방": record["party"],
                "감사보고서": "추출 결과에서 확인됨" if audit_only else record["audit"],
                "정보공개서": record["disclosure"] if audit_only else "제공 자료에서 확인됨",
            })
        elif item.get("kind") == "document_comparison":
            rows.append({
                "거래 상대방": record["party"],
                "비교 항목": record["label"],
                "감사보고서": record["audit"],
                "정보공개서": record["disclosure"],
            })
        else:
            rows.append({
                "거래 상대방": record["party"], "비교 항목": record["label"],
                "감사보고서": record["audit"], "정보공개서": record["disclosure"],
                "확인 사항": record["status"],
            })
        if item.get("explanation"):
            explanations.append(str(item["explanation"]))
        if item.get("impact"):
            impacts.append(str(item["impact"]))

    if missing_party:
        # Counterparties are already shown in the table. Present the shared
        # limitation once instead of repeating the generated sentence per party.
        source = "제공된 정보공개서 자료" if items[0]["comparison_type"] == "audit_only_party" else "감사보고서 추출 결과"
        description = f"아래 거래처는 {source}에서 확인하지 못했습니다. 문서의 공개 범위·표기 방식이나 추출 범위 차이일 수 있으며, 실제 거래가 없다는 뜻은 아닙니다."
    elif explanations:
        description = "\n\n".join(dict.fromkeys(explanations))
    else:
        parties = list(dict.fromkeys(p for p in parties if p and p != "확인 필요"))
        if parties:
            description += "\n\n대상 거래처: " + ", ".join(parties)

    # Keep the interpretation together, then show its supporting comparison.
    with st.container(key=f"document_card_{index}", border=True):
        _finding_heading(index, "문서 비교", title, group)
        plain(description)
        if impacts:
            st.markdown('<div class="fc-comparison-impact"><h4>가맹점 운영과의 관련성</h4>' +
                        "".join(f'<p>{escape(impact)}</p>' for impact in dict.fromkeys(impacts)) + '</div>',
                        unsafe_allow_html=True)
        st.markdown(_report_table_html(pd.DataFrame(rows).drop_duplicates(), "fc-comparison-table"),
                    unsafe_allow_html=True)
        st.caption("자동 비교 결과이며 실제 거래의 불일치, 위법성 또는 기업 위험을 확정하지 않습니다.")
        _show_comparison_questions(_comparison_question_groups(items, group.get("questions") or []))
        with st.expander("분석 근거 및 문서 원문"):
            entries = []
            audit_deals = []
            for item in items:
                if item.get("kind") == "document_comparison":
                    # Information disclosure CSV is a supplied summary, not a verbatim PDF quote.
                    disclosed = item.get("disclosure_deal")
                    if disclosed:
                        entries.append(("정보공개서 입력 자료", " · ".join(
                            str(disclosed.get(key) or "미기재")
                            for key in ("related_party", "transaction_type", "amount")
                        )))
                    audit_deals.extend(item.get("audit_deals") or [])
                else:
                    entries.append((
                        str(item.get("issue") or "거래 정보 확인"),
                        "\n".join(dict.fromkeys(
                            str(v) for v in (item.get("evidence"), item.get("quote")) if v
                        )),
                    ))
            entries.extend(_audit_evidence_entries(audit_deals))
            if entries:
                _document_evidence(list(dict.fromkeys(entries)), audit_deals)
            else:
                st.caption("이 비교 결과에 연결된 별도 원문 인용은 없습니다.")


def show_document_glossary():
    """One glossary before terms first appear in section 03."""
    with st.expander("문서·거래 용어 알아보기"):
        detail_rows([
            ("당기 / 전기", "해당 회계기간 / 바로 이전 회계기간"),
            ("당기말 / 전기말", "해당 회계기간의 마지막 시점 / 바로 이전 회계기간의 마지막 시점"),
            ("특수관계자", "본사와 지배·지분 관계 등으로 연결된 회사나 사람"),
            ("지배기업 / 종속기업", "다른 기업을 지배하는 회사 / 다른 기업의 지배를 받는 회사"),
            ("매출 / 매입", "상품이나 용역을 판매한 거래 / 상품이나 용역 등을 구매한 거래"),
            ("배당지급 / 배당수취", "주주에게 배당금을 지급함 / 보유한 지분에 대해 배당금을 받음"),
            ("자금대여", "다른 회사 등에 돈을 빌려주는 거래"),
            ("매출채권", "상품이나 용역을 판매했지만 아직 받지 못한 대금"),
            ("로열티", "상표나 브랜드 등을 사용하는 대가로 지급하는 금액"),
        ])


def show_related_party_transactions(flags):
    if not flags:
        return

    st.markdown(
        '<h3 class="fc-document-group-title">'
        '특수관계자 거래 현황</h3>',
        unsafe_allow_html=True,
    )

    plain(
        "감사보고서 주석에서 자동 추출한 본사와 특수관계자 간 주요 거래 및 잔액입니다. "
        "전체 거래 목록은 아니며, 거래 자체가 재무 위험이나 불공정 거래를 뜻하지는 않습니다."
    )

    rows = []
    for flag in flags:
        if flag.get("kind") == "related_party_transaction":
            party = str(flag.get("related_party") or "")
            relationship = str(flag.get("relationship") or "")
            transaction_type = str(flag.get("transaction_type") or "")
            amount = amount_display(flag)
        else:
            issue = str(flag.get("issue") or "")
            party = issue.partition(":")[2].strip()
            evidence = str(flag.get("evidence") or "")
            details, _, _ = evidence.partition("; 원문:")
            parts = details.split(" · ", 2)
            if len(parts) == 3:
                relationship, transaction_type, amount = parts
            else:
                relationship = transaction_type = amount = ""
        amount_text = amount.strip() or "확인 필요"
        if amount_text == "확인 필요":
            amount_text = "-"
        rows.append({
            "거래 상대방": party or "확인 필요",
            "관계": relationship.strip() or "확인 필요",
            "거래 유형": transaction_type.strip() or "확인 필요",
            "금액(원문 표기)": amount_text,
        })

    render_report_table(pd.DataFrame(rows))
    st.caption(
        "금액은 문서 원문 표기입니다. 단위나 기간이 확인되지 않은 항목은 원문에서 확인해 주세요."
    )

    impacts = list(dict.fromkeys(str(flag["impact"]) for flag in flags if flag.get("impact")))
    if not impacts:
        impacts = [
            "본사와 관계회사 간 거래가 가맹점의 공급가격, 필수품목 구매처, 물류비, 로열티 산정과 연결될 수 있습니다.",
            "실제 가맹점에 적용되는 거래인지 본사에 확인해 주세요.",
        ]
    st.markdown(
        '<div class="fc-document-guide"><h4>왜 확인하나요?</h4><ul>'
        + ''.join(f'<li>{escape(impact)}</li>' for impact in impacts)
        + '</ul></div>',
        unsafe_allow_html=True,
    )
    with st.expander("거래 분석 근거 및 문서 원문"):
        audit_deals = [flag for flag in flags if flag.get("kind") == "related_party_transaction"]
        entries = _audit_evidence_entries(audit_deals)
        for flag in flags:
            if flag.get("kind") == "related_party_transaction":
                continue
            party = str(flag.get("issue") or "").partition(":")[2].strip()
            evidence = str(flag.get("evidence") or "")
            _, separator, original = evidence.partition("; 원문:")
            quote = flag.get("quote") or (original.strip() if separator else evidence)
            if quote:
                entries.append((party or "거래 상대방 확인 필요", str(quote)))
        if entries:
            _document_evidence(list(dict.fromkeys(entries)), audit_deals)
        else:
            st.caption("별도로 확인된 원문 인용이 없습니다.")


def show_document_finding(flag, index):
    issue = str(flag.get("issue") or "확인 필요")
    evidence = str(flag.get("evidence") or "")
    explanation = str(flag.get("explanation") or "")
    quote = str(flag.get("quote") or "")

    qs = flag.get("questions")
    if not isinstance(qs, list):
        qs = []

    if issue.startswith("점주 확인 조항:"):
        category = "계약 조건"
        title = issue.removeprefix("점주 확인 조항:").strip()
        description = explanation or (
            "해당 계약 조건이 실제 가맹점 운영에 "
            "어떻게 적용되는지 확인이 필요합니다."
        )

        if not qs:
            qs = [
                "이 계약 조항은 어떤 경우에 적용되나요?",
                "가맹점주가 추가로 부담해야 하는 비용이나 "
                "의무가 있나요?",
            ]

    elif "감사보고서" in issue and "정보공개서" in issue:
        category = "문서 비교"
        title = issue

        description = (
            "감사보고서와 정보공개서에서 거래 정보가 "
            "동일하게 확인되지 않았습니다. "
            "공시 목적, 거래 범위, 비공개 여부 등에 따라 "
            "차이가 발생할 수 있습니다."
        )

        if not qs:
            qs = [
                "두 문서의 거래 정보는 동일한 기간과 "
                "범위의 거래를 설명하고 있나요?",
            ]

    else:
        category = "문서 확인"
        title = issue
        description = explanation or evidence or "자료 확인 필요"

    with st.container(
        key=f"document_card_{index}",
        border=True,
    ):
        _finding_heading(index, category, title, flag)
        plain(description)

        if qs:
            questions(qs)

        if evidence or quote:
            with st.expander("분석 근거 및 문서 원문"):
                entries = []
                if category == "문서 비교":
                    entries.append(("자동 비교 결과", issue))
                if evidence:
                    entries.append(("분석 근거", evidence))
                if quote and quote != evidence:
                    entries.append(("원문 인용", quote))
                _document_evidence(entries)


def show_document_notices(notices):
    messages = []

    for flag in notices:
        issue = str(flag.get("issue") or "")
        evidence = str(flag.get("evidence") or "")

        if flag.get("kind") == "document_notice":
            messages.append(f"{issue}: {evidence}" if evidence else issue)
        elif issue.startswith("특수관계자 거래 추출 부분 실패"):
            messages.append(
                "특수관계자 거래 중 일부 추출 결과의 원문 근거를 확인하지 못했습니다. "
                + evidence
            )
        elif "추출 결과 없음" in issue:
            messages.append(
                f"{issue}. 확인된 항목이 없다는 것이 문서 전체에 문제가 없음을 의미하지는 않습니다."
            )
        elif "자료 누락" in issue or "원문 없음" in issue:
            messages.append(
                f"{issue}. 관련 문서 분석을 수행하지 못했습니다."
            )
        elif issue.startswith("원문 근거가 확인되지 않아 제외된 추출 결과"):
            messages.append(
                "원문 근거를 확인하지 못한 일부 계약 조항 추출 결과를 분석 대상에서 제외했습니다."
            )
        else:
            label = issue.split(" (")[0]
            messages.append(
                f"{label}: 자동 분석 또는 검증을 완료하지 못했습니다. 관련 원문을 확인해 주세요."
            )

    messages = list(dict.fromkeys(messages))
    if not messages:
        return

    st.markdown(
        '<div class="fc-analysis-notice fc-limit-notice" role="note">'
        '<h3>문서 분석의 한계</h3>'
        '<ul class="fc-analysis-notice-list">'
        + "".join(f"<li>{escape(message)}</li>" for message in messages)
        + '</ul>'
        '<p class="fc-analysis-notice-foot">이는 서비스의 분석 범위에 관한 안내이며, 기업의 재무상 위험을 의미하지 않습니다.</p>'
        '</div>', unsafe_allow_html=True,
    )


def show_analysis_warnings(warnings) -> None:
    """Display all source and reference-year notices in one warning panel."""
    messages = list(dict.fromkeys(
        str(w).strip() for w in warnings if w is not None and str(w).strip()
    ))
    if not messages:
        return
    st.markdown(
        '<div class="fc-analysis-notice" role="note">'
        f'<h3>분석 자료 확인 사항 ({len(messages)}건)</h3>'
        '<p>분석에 사용된 자료 및 비교 기준에 관한 주의사항입니다.</p>'
        '<details class="fc-analysis-notice-details"><summary>자세히 보기</summary>'
        '<ul class="fc-analysis-notice-list">'
        + ''.join(f'<li>{escape(message)}</li>' for message in messages)
        + '</ul>'
        '<p class="fc-analysis-notice-foot">기업 자체의 위험 판정과는 구분하여 확인해 주세요.</p>'
        '</details></div>',
        unsafe_allow_html=True,
    )


def contract_history(disclosure, brand: str, year: int) -> pd.DataFrame:
    """Read up to three consecutive disclosure years, excluding duplicates and missing values."""
    from franchise_checkup.signals import calc_termination_rate

    columns = ["연도", "연초 가맹점 수", "해지·종료 비율"]
    required = {"brand", "year", "stores_begin", "contract_terminated", "contract_ended"}
    if not isinstance(disclosure, pd.DataFrame) or not required.issubset(disclosure.columns):
        return pd.DataFrame(columns=columns)
    rows = disclosure.loc[disclosure["brand"].astype(str).str.strip() == brand]
    years = pd.to_numeric(rows["year"], errors="coerce")
    result = []
    for reference in range(int(year) - 2, int(year) + 1):
        matched = rows.loc[years == reference]
        counts = {}
        if len(matched) == 1:
            for field in ("stores_begin", "contract_terminated", "contract_ended"):
                value = finite(matched.iloc[0][field])
                counts[field] = value if value is not None and value >= 0 else None
        result.append({
            "연도": str(reference),
            "연초 가맹점 수": counts.get("stores_begin"),
            "해지·종료 비율": calc_termination_rate(counts),
        })
    return pd.DataFrame(result, columns=columns)


def financial_history(financials, brand: str, year: int) -> list[dict]:
    """Ratios for up to three years; a missing or duplicated year stays None."""
    from franchise_checkup.signals import calc_financial_ratios

    required = {"brand", "year", "total_liabilities", "total_equity", "capital_stock", "revenue", "operating_income"}
    if not isinstance(financials, pd.DataFrame) or not required.issubset(financials.columns):
        return []
    rows = financials.loc[financials["brand"].astype(str).str.strip() == brand]
    years = pd.to_numeric(rows["year"], errors="coerce")
    result = []
    for reference in range(int(year) - 2, int(year) + 1):
        matched = rows.loc[years == reference]
        ratios = calc_financial_ratios(matched.iloc[0].to_dict()) if len(matched) == 1 else {}
        result.append({"year": reference, "부채비율": ratios.get("debt_ratio"),
                       "영업이익률": ratios.get("op_margin"), "자본잠식": ratios.get("capital_status")})
    return result


def _position_bar_html(item: str, value: float, aggregate: float) -> str:
    """Brand dot and industry line over the same level bands the backend uses."""
    if item == "부채비율":
        low, high = 0.0, max(value, aggregate) * 1.4
        bands = [(low, aggregate, "low", "낮음"), (aggregate, high, "medium", "보통")]
    else:
        low, high = min(-5.0, value * 1.3), max(value * 1.5, aggregate * 2)
        bands = [(low, 0.0, "high", "높음(손실)"), (0.0, aggregate, "medium", "보통"), (aggregate, high, "low", "낮음")]
    pos = lambda x: min(100.0, max(0.0, (x - low) / (high - low) * 100))
    fills = "".join(f'<i class="fc-fin-band {tone}" style="left:{pos(a):.1f}%;width:{pos(b) - pos(a):.1f}%"></i>' for a, b, tone, _ in bands)
    labels = "".join(f'<span class="{tone}" style="left:{(pos(a) + pos(b)) / 2:.1f}%">{label}</span>' for a, b, tone, label in bands)
    return (f'<div class="fc-fin-bar"><div class="fc-fin-track">{fills}<i class="fc-fin-ref" style="left:{pos(aggregate):.1f}%"></i></div>'
            f'<div class="fc-fin-labels"><b class="fc-fin-dot" style="left:{pos(value):.1f}%"></b>{labels}</div></div>')


def _trend_svg_html(item: str, history: list[dict]) -> str:
    points = [(i, finite(row.get(item))) for i, row in enumerate(history)]
    known = [v for _, v in points if v is not None]
    if len(known) < 2:
        return '<p class="fc-fact">3개년 추이를 그릴 자료가 부족합니다.</p>'
    lo, hi = min(known), max(known)
    span = (hi - lo) or abs(hi) or 1.0
    lo, hi = lo - span * 0.35, hi + span * 0.35
    if min(known) < 0:
        hi = max(hi, span * 0.25)
    y = lambda v: 98 - (v - lo) / (hi - lo) * 70
    x = lambda i: 40 + i * 120
    drawn = [(i, v) for i, v in points if v is not None]
    parts = []
    if min(known) < 0 and 20 < y(0) < 112:
        parts.append(f'<line x1="8" x2="312" y1="{y(0):.1f}" y2="{y(0):.1f}" class="fc-fin-zero"></line>'
                     f'<text x="312" y="{y(0) - 5:.1f}" text-anchor="end" class="fc-fin-zero-label">0% (아래는 손실)</text>')
    parts.append('<polyline points="' + " ".join(f"{x(i)},{y(v):.1f}" for i, v in drawn) + '" class="fc-fin-line"></polyline>')
    for i, v in points:
        year_text = str(history[i]["year"]) + "년"
        if v is not None:
            point_class = "fc-fin-point last" if i == len(points) - 1 else "fc-fin-point"
            parts.append(f'<circle cx="{x(i)}" cy="{y(v):.1f}" r="5" class="{point_class}"></circle>'
                         f'<text x="{x(i)}" y="{y(v) - 11:.1f}" text-anchor="middle" class="fc-fin-value">{escape(format_percent(v, 1))}</text>')
        else:
            year_text += " 자료 없음"
        parts.append(f'<text x="{x(i)}" y="126" text-anchor="middle" class="fc-fin-year">{year_text}</text>')
    label = item + " 3개년 추이: " + ", ".join(
        str(row["year"]) + "년 " + (format_percent(v, 1) if v is not None else "자료 없음") for row, (_, v) in zip(history, points))
    svg = "".join(parts)
    return f'<p class="fc-fin-trend-title">3개년 추이</p><svg viewBox="0 0 320 132" class="fc-fin-trend" role="img" aria-label="{escape(label)}">{svg}</svg>'


def financial_overview_html(signals: dict, year, fin_row: dict | None, history: list[dict]) -> str:
    """Comparable ratios as cards, capital status on its own (no industry comparison)."""
    rules = {"부채비율": "종합값 이하면 낮음, 초과하면 보통입니다. 상대 비교만으로 높음을 부여하지 않습니다.",
             "영업이익률": "영업손실이면 높음, 비적자이면 종합값 이상은 낮음, 미만은 보통입니다."}
    cards = []
    for item in ("부채비율", "영업이익률"):
        signal = signals.get(item, {"item": item})
        if signal.get("level") == "해당 없음":
            continue  # explained inside the capital card
        tone, level, bench = benchmark_view(signal, year)
        value = finite(signal.get("value"))
        aggregate = finite(bench.get("aggregate", bench.get("value") if bench.get("statistic") == "aggregate" else None))
        has_bench = value is not None and aggregate is not None and benchmark_available(bench, year)
        compare = f'<span class="fc-fact">업종 종합값 {escape(format_percent(aggregate, 2))}</span>' if has_bench else '<span class="fc-fact">판정용 비교 기준 확인 필요</span>'
        bar = _position_bar_html(item, value, aggregate) if has_bench else ""
        cards.append(
            f'<div class="fc-fin-card"><div class="fc-fin-head"><h4>{escape(item)}</h4><span class="fc-level {tone}">검토 필요도 {escape(level)}</span></div>'
            f'<div class="fc-fin-number"><span class="fc-value">{escape(format_signal_value(item, signal.get("value")))}</span>{compare}</div>'
            f'<p class="fc-fact">{escape(rules[item])}</p>{bar}<div class="fc-fin-trend-box">{_trend_svg_html(item, history)}</div></div>'
        )
    capital = signals.get("자본잠식", {"item": "자본잠식"})
    cap_tone, cap_level, _ = benchmark_view(capital, year)
    row = fin_row or {}
    equity = finite(row.get("total_equity"))
    amounts = [("자기자본", equity), ("자본금", finite(row.get("capital_stock"))), ("부채", finite(row.get("total_liabilities")))]
    if equity is not None and equity <= 0:
        amounts = [amounts[0], amounts[2]]  # capital stock is not the point once equity is gone
    strip = "".join(
        '<div><small>' + label + '</small><strong class="' + ("negative" if v is not None and v < 0 else "") + '">'
        + escape(format_money(v)) + '</strong></div>' for label, v in amounts)
    statuses = [format_signal_value("자본잠식", h.get("자본잠식")) for h in history if h.get("자본잠식") not in (None, "NA")]
    trend_html = ""
    if history and len(statuses) == len(history):
        span = str(history[0]["year"]) + "~" + str(history[-1]["year"]) + "년"
        trend = span + " 3년 모두 " + statuses[0] if len(set(statuses)) == 1 else span + ": " + " → ".join(statuses)
        trend_html = '<p class="fc-fact">' + escape(trend) + '</p>'
    debt_note = ""
    if signals.get("부채비율", {}).get("level") == "해당 없음":
        debt_note = ('<div class="fc-review-tip"><b>그래서 부채비율은 업종과 비교하지 않아요</b><p>부채비율은 부채 ÷ 자기자본이라, '
                     '자기자본이 0 이하면 의미 있는 값이 나오지 않습니다. 부채 규모는 위 금액으로 확인하고, 판정은 자본 상태로 합니다.</p></div>')
    capital_html = (
        f'<h3 class="fc-fin-group">자본 상태</h3><div class="fc-fin-card fc-fin-capital"><div>'
        f'<div class="fc-fin-head"><h4>자본잠식</h4><span class="fc-level {cap_tone}">검토 필요도 {escape(cap_level)}</span></div>'
        f'<p class="fc-fin-status">{escape(format_signal_value("자본잠식", capital.get("value")))}</p>'
        f'{trend_html}</div>'
        f'<div><div class="fc-stat-strip">{strip}</div>{debt_note}</div></div>'
    )
    head = ('<div class="fc-fin-group-head"><h3 class="fc-fin-group">업종과 비교한 지표</h3>'
            '<p class="fc-fact">● 이 브랜드 │ 같은 연도 업종 종합값(한국은행)</p></div>')
    card_html = "".join(cards)
    return f'<div class="fc-fin-overview">{head}<div class="fc-fin-cards">{card_html}</div>{capital_html}</div>'


def show_contract_history(disclosure, brand: str, year: int) -> None:
    history = contract_history(disclosure, brand, year)
    if history.empty or not (
        history[["연초 가맹점 수", "해지·종료 비율"]].notna().sum(axis=1).gt(0).sum() >= 2
    ):
        return
    import altair as alt

    with st.container(key="contract_history"):
        st.markdown('<h3 class="fc-h3">최근 3개년 계약 현황</h3>', unsafe_allow_html=True)
        cols = st.columns(2, gap="medium")
        for col, metric, unit, color, fmt in [
            (cols[0], "연초 가맹점 수", "개", "#425a7c", ",.0f"),
            (cols[1], "해지·종료 비율", "%", "#425a7c", ".2f"),
        ]:
            with col:
                st.markdown(f'<p class="fc-contract-chart-title">{metric} ({unit})</p>', unsafe_allow_html=True)
                if history[metric].notna().sum() == 0:
                    st.caption("확인 가능한 자료가 없습니다.")
                    continue
                base = alt.Chart(history).encode(
                    x=alt.X("연도:O", sort=history["연도"].tolist(), title=None,
                            scale=alt.Scale(domain=history["연도"].tolist()),
                            axis=alt.Axis(labelAngle=0, grid=False)),
                    y=alt.Y(f"{metric}:Q", title=None, scale=alt.Scale(zero=True),
                            axis=alt.Axis(format=fmt)),
                    tooltip=[alt.Tooltip("연도:O"), alt.Tooltip(f"{metric}:Q", format=fmt)],
                )
                bars = base.mark_bar(color=color, size=32, cornerRadiusTopLeft=3, cornerRadiusTopRight=3)
                labels = base.mark_text(dy=-9, color="#334155", fontSize=12).encode(
                    text=alt.Text(f"{metric}:Q", format=fmt),
                )
                chart = (bars + labels).properties(height=190).configure_view(stroke=None)
                st.altair_chart(chart, use_container_width=True, theme=None)
                missing = history.loc[history[metric].isna(), "연도"].tolist()
                if missing:
                    st.caption("자료 확인 필요: " + ", ".join(y + "년" for y in missing))
        st.caption("정보공개서의 연도별 자료입니다. 비율은 폐업률이 아니며, 업종 비교 기준이나 위험 판정을 나타내지 않습니다.")


def show_diagnosis(diagnosis: dict, available: dict, disclosure=None, financials=None) -> None:
    year = diagnosis["year"]
    signals = {x.get("item"): x for x in diagnosis.get("signals", []) if isinstance(x, dict)}
    level = diagnosis.get("overall_level") or diagnosis.get("overall_review_priority") or "자료 확인 필요"
    tone, label = LEVELS.get(str(level), ("unknown", "자료 확인 필요"))
    summary_html = diagnosis_summary_html(signals, diagnosis)
    with st.container(key="diagnosis_summary_group"):
        st.markdown(f'<div id="diagnosis-summary" class="fc-report-summary fc-summary-grid"><div><h3>종합 검토 필요도</h3><span class="fc-level {tone}">{escape(label)}</span></div><div><h3>핵심 확인 사항</h3>{summary_html}</div></div>', unsafe_allow_html=True)
        priority = diagnosis.get("review_priority") or {}
        st.caption(priority.get("notice") or "검토 필요도는 프로젝트 내부 참고 기준이며 공식 신용등급이 아닙니다.")
    warnings = list(dict.fromkeys([*diagnosis.get("warnings", []), *diagnosis.get("freshness", [])]))
    notices = list(warnings)
    if priority.get("data_check_needed") is True:
        notices.insert(0, "일부 재무 지표 또는 업종 비교 자료는 추가 확인이 필요합니다. 확인된 검토 필요도와 별개로 자료를 확인해 주세요.")
    show_analysis_warnings(notices)
    # Route the new pipeline's duplicated metadata flags to their existing
    # report sections. Keep every original flag in the backend result for LLM.
    contract_flags, document_flags = [], []
    for flag in diagnosis.get("review_flags", []):
        issue, evidence = flag.get("issue"), flag.get("evidence")
        simple = not any(flag.get(k) for k in ("quote", "questions", "explanation"))
        if simple and issue in ("업종 기준자료 확인", "기준연도 최신성 확인") and evidence in warnings:
            continue  # already displayed verbatim above
        if simple and issue == "계약 종료율 확인":
            contract_flags.append(flag)
        else:
            document_flags.append(flag)
    report_toc("보고서 목차", [("diagnosis-summary", "—", "핵심 진단 요약"), ("financials", "01", "본사의 재무 상태"), ("contracts", "02", "가맹점 계약 현황"), ("findings", "03", "가맹점주가 확인해야 할 사항"), ("sources", "04", "자료 출처와 분석 범위")])
    with st.container(key="diagnosis_financial"):
        diagnosis_heading("01", "본사의 재무 상태", "지표의 의미, 실제 수치, 비교 기준과 확인 사항을 살펴봅니다.", target="financials")
        history = financial_history(financials, diagnosis.get("brand", ""), year)
        st.markdown(financial_overview_html(signals, year, diagnosis.get("fin_row"), history), unsafe_allow_html=True)
        guides = st.container(key="financial_guides")  # one spacing/outline for all four expanders
        for item in ("부채비율", "영업이익률", "자본잠식"):
            with guides.expander(f"{item}은 무엇이고, 무엇을 확인해야 하나요?"):
                st.markdown(signal_html(signals.get(item, {"item": item}), year, compact=True), unsafe_allow_html=True)
        with guides.container(key="benchmark_guide"):
            with st.expander("비교 업종과 검토 필요도는 어떻게 정하나요?"):
                st.markdown('<h4 class="fc-detail-heading">비교 업종 선정</h4>', unsafe_allow_html=True)
                plain("가맹본부의 실제 사업과 수익구조를 바탕으로 비교 업종을 선정합니다. 프로젝트 자체 매핑이며 한국은행의 공식 개별 법인 분류가 아닙니다.")
                benches, common, different = benchmark_details(signals, year)
                mapping_fields = {"적용 업종", "업종 코드", "매핑 상태", "적용 업종 기준연도", "업종 매핑 기준연도"}
                detail_rows([(k,v) for k,v in common if k in mapping_fields])
                mapping_diff = [row for row in different if row[0] in mapping_fields]
                if mapping_diff:
                    render_report_table(pd.DataFrame(mapping_diff, columns=["항목", "부채비율", "영업이익률"]))
                st.markdown('<h4 class="fc-detail-heading">업종 종합값과 중위수</h4>', unsafe_allow_html=True)
                detail_rows([("업종 종합값", "업종 내 기업들의 재무제표 항목을 먼저 합산한 뒤 계산한 비율입니다. 예를 들어 부채비율은 업종 전체 부채 합계 ÷ 자기자본 합계 × 100입니다. 기업별 비율의 단순평균은 아니며, 검토 필요도 판정에 사용합니다."), ("중위수", "개별 기업의 재무비율을 순서대로 나열했을 때 가운데에 해당하는 값입니다. 비교용 참고값입니다.")])
                st.markdown('<h4 class="fc-detail-heading">검토 필요도 판정 기준</h4>', unsafe_allow_html=True)
                render_report_table(pd.DataFrame([['부채비율','종합값 이하','종합값 초과','—'],['자본잠식','잠식 없음','—','부분·완전잠식'],['영업이익률','비적자 및 종합값 이상','비적자 및 종합값 미만','영업손실']], columns=['지표','낮음','보통','높음']))
                plain("종합 검토 필요도는 개별 재무 지표의 판정을 종합합니다. 일부 자료가 없더라도 확인된 높음·보통 판정을 유지하며, 자료가 부족하면 낮음으로 추정하지 않습니다. 계약 해지·종료 비율은 판정에서 제외합니다.")
                st.markdown('<p class="fc-source-hint">상세 자료명과 출처는 <a href="#sources">04. 자료 출처와 분석 범위</a>에서 확인하세요.</p>', unsafe_allow_html=True)
    with st.container(key="diagnosis_contract"):
        diagnosis_heading("02", "가맹점 계약 현황", "계약 해지 및 종료 현황을 사실값으로 확인합니다.", target="contracts")
        term = signals.get("계약 해지·종료 비율") or signals.get("계약 해지율") or {}
        disc = diagnosis.get("disc_row") or {}
        values = [("해지·종료 비율", format_percent(term.get("value", diagnosis.get("termination_rate")), 2))]
        for key, title, unit in (("stores_begin","연초 가맹점","개"),("contract_terminated","계약 해지","건"),("contract_ended","계약 종료","건")):
            n = finite(disc.get(key)); values.append((title, f"{n:,.0f}{unit}" if n is not None and n >= 0 else "확인 필요"))
        stat_strip(values)
        show_contract_history(disclosure, diagnosis.get("brand", ""), year)
        st.markdown('<div class="fc-contract-note"><p><b>산식:</b> (계약 해지 + 종료) ÷ 연초 가맹점 수 × 100</p><p>해지·종료 비율은 폐업률이나 창업 실패율과 동일하지 않으며, 공인 비교 기준이 없어 종합 검토 필요도에 반영하지 않습니다. 계약 해지·종료 사유를 별도로 확인해 주세요.</p></div>', unsafe_allow_html=True)
        if finite(term.get("value", diagnosis.get("termination_rate"))) is None:
            for flag in contract_flags:
                plain(flag.get("evidence") or "계약 해지·종료 자료를 확인해 주세요.")
    with st.container(key="diagnosis_documents"):
        diagnosis_heading(
            "03",
            "가맹점주가 확인해야 할 사항",
            "계약 조건과 거래 문서의 확인 사항, 특수관계자 거래 현황을 살펴봅니다.",
            target="findings",
        )

        transactions, findings, notices = classify_document_flags(
            document_flags
        )

        grouped_findings = order_document_findings(group_document_findings(findings))
        if transactions or any(group.get("kind") == "document_comparison" for group in grouped_findings):
            show_document_glossary()

        st.markdown(
            '<h3 class="fc-document-group-title">'
            '주요 확인 사항</h3>',
            unsafe_allow_html=True,
        )

        plain("계약 조항과 공개 문서 비교 결과를 확인 순서대로 정리했습니다. 확인 순서는 위험 등급이나 계약의 위법성 판정이 아닙니다.")
        if grouped_findings:
            for i, flag in enumerate(grouped_findings, 1):
                if flag.get("kind") == "document_comparison":
                    show_document_comparison(flag, i)
                elif flag.get("kind") == "contract_clause_group":
                    show_contract_clause_group(flag, i)
                else:
                    show_document_finding(flag, i)
        else:
            st.info(
                "별도로 확인된 검토 항목이 없습니다. "
                "계약이나 거래에 문제가 없음을 의미하지는 않습니다."
            )

        if transactions:
            show_related_party_transactions(transactions)

        questions([
            "최신 재무자료와 정보공개서를 확인했나요?",
            "계약 해지·종료 사유와 갱신 조건을 확인했나요?",
        ], "공통 확인 질문")

        show_document_notices(notices)
        if available["diagnosis"] and state_ops.diagnosis_needs_retry(diagnosis):
            with st.expander("문서 분석 다시 시도"):
                st.caption("일부 문서 분석에 실패한 경우 브랜드 진단을 다시 실행할 수 있습니다. 다시 분석해도 모든 항목이 추출된다는 보장은 없으며, 기존 맞춤 보고서는 다시 생성해야 합니다.")
                if st.button("다시 분석", key="ui_retry_document_analysis"):
                    state_ops.invalidate_diagnosis(st.session_state)
                    st.rerun()
    with st.container(key="diagnosis_sources"):
        diagnosis_heading("04", "자료 출처와 분석 범위", "보고서에 사용된 자료와 기준을 한곳에서 확인합니다.", target="sources")
        with st.container(key="diagnosis_source_body"):
            source_rows = diagnosis.get("sources")
            if isinstance(source_rows, list) and source_rows and all(isinstance(x, dict) for x in source_rows):
                # Only display known public-facing columns; never dump arbitrary backend metadata.
                known = {"item": "분석 항목", "source_type": "자료 유형", "year": "기준연도", "분석 항목": "분석 항목", "자료 유형": "자료 유형", "기준연도": "기준연도"}
                rows = []
                for row in source_rows:
                    normalized = {known[k]: v for k,v in row.items() if k in known}
                    if "분석 항목" in normalized and "자료 유형" in normalized:
                        rows.append(normalized)
                if rows:
                    render_report_table(pd.DataFrame(rows).reindex(columns=["분석 항목", "자료 유형", "기준연도"]))
                else:
                    render_report_table(default_source_table(year, diagnosis))
            else:
                render_report_table(default_source_table(year, diagnosis))
            show_benchmark_sources(signals, year)
            st.markdown(
                '<section class="fc-scope-block"><h3 class="fc-h3">분석 대상 및 범위</h3>'
                '<dl class="fc-scope-grid">'
                + ''.join(
                    f'<div><dt>{escape(label)}</dt><dd>{escape(value)}</dd></div>'
                    for label, value in (
                        ("브랜드", diagnosis.get("brand") or "확인 필요"),
                        ("공통 기준연도", f"{year}년" if year is not None else "확인 필요"),
                        ("분석 대상 법인", diagnosis.get("legal_name") or diagnosis.get("corporate_name")),
                        ("업종 매핑 대상 법인", diagnosis.get("mapping_corporate_name") if not (diagnosis.get("legal_name") or diagnosis.get("corporate_name")) else None),
                        ("재무제표 범위", diagnosis.get("statement_scope")),
                    ) if isinstance(value, str) and value.strip() and value not in ("확인 필요", "nan", "None")
                )
                + '</dl></section>', unsafe_allow_html=True,
            )
            st.markdown(
                '<aside class="fc-analysis-notice fc-limit-notice" role="note"><h3>서비스의 한계</h3>'
                f'<p>{escape(DISCLAIMER)}</p>'
                '<p class="fc-analysis-notice-foot">계약의 적법성이나 실제 창업 성공 가능성을 판단하지 않습니다.</p></aside>',
                unsafe_allow_html=True,
            )
    with st.container(key="diagnosis_next"):
        st.button("개인 맞춤 투자 분석 →", key="ui_next_simulation", type="primary", on_click=go, args=("simulation",), disabled=not available["simulation"])


def stat_strip(values):
    st.markdown('<div class="fc-stat-strip">' + ''.join(f'<div><small>{escape(k)}</small><strong>{escape(v)}</strong></div>' for k,v in values) + '</div>', unsafe_allow_html=True)


def parse_amount_input(value: str) -> int | None:
    """Whole man-won inputs only; do not silently treat invalid input as zero."""
    text = str(value).strip()
    if not re.fullmatch(r"-?(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)", text):
        return None
    return max(0, int(text.replace(",", "")))


def normalize_amount_widget(key: str) -> None:
    value = parse_amount_input(st.session_state[key])
    if value is not None:
        normalized = f"{value:,}"
        if st.session_state[key] != normalized:
            st.session_state[key] = normalized


def initial_amount_text(value) -> str:
    number = finite(value)
    if number is None or number < 0:
        return "0"
    # Preserve an old fractional value as invalid text rather than rounding it silently.
    return f"{int(number):,}" if number.is_integer() else str(number)


def investment_inputs(backend: Backend, tables: dict, brand: str):
    ss = st.session_state
    regions = backend.regions(tables)
    if not regions:
        state_ops.clear_simulation(ss)
        st.warning("지역 선택에 필요한 자료가 없어 투자 분석을 진행할 수 없습니다. 브랜드 진단은 계속 이용할 수 있습니다.")
        return None, {}
    previous = ss.get("user_input") or {}
    if previous.get("brand") != brand:
        previous = {}
    # Keep model state separate from temporary Streamlit widget keys (widget cleanup on navigation).
    default_region = "서울특별시" if "서울특별시" in regions else regions[0]
    defaults = {"region": previous.get("region", default_region), "monthly_rent": previous.get("monthly_rent", 0.0), "key_money": previous.get("key_money", 0.0), "loan_amount": previous.get("loan_amount", 0.0), "loan_rate": previous.get("loan_rate", 0.0)}
    brand_key = hashlib.sha256(brand.encode()).hexdigest()[:12]
    def key(field):
        return f"ui_invest_{brand_key}_{field}"
    if defaults["region"] not in regions:
        defaults["region"] = default_region
    if key("region") not in ss or ss[key("region")] not in regions:
        ss[key("region")] = defaults["region"]
    amount_fields = ("monthly_rent", "key_money", "loan_amount")
    for field in amount_fields:
        widget_key = key(field + "_text")
        if widget_key not in ss:
            ss[widget_key] = initial_amount_text(defaults[field])
        else:
            normalize_amount_widget(widget_key)
    if key("loan_rate") not in ss:
        ss[key("loan_rate")] = max(0.0, finite(defaults["loan_rate"]) or 0.0)
    elif isinstance(ss[key("loan_rate")], (int, float)) and ss[key("loan_rate")] < 0:
        ss[key("loan_rate")] = 0.0
    error_slots = {}
    with st.container(border=True):
        st.caption("금액 단위: 만원 · 금리: 연 % · 신규 창업 가정")
        region = st.selectbox("창업 예정 지역 (시도)", regions, key=key("region"))
        error_slots["region"] = st.empty()
        values = {}
        with st.container(key="investment_amounts"):
            cols = st.columns(4, gap="small")
            for col, field, label in zip(cols[:3], amount_fields, (
                "월 임대료 (만원)", "영업 권리금 (만원)", "창업 대출금 (만원)",
            )):
                with col:
                    widget_key = key(field + "_text")
                    text = st.text_input(label, key=widget_key, max_chars=24,
                                         on_change=normalize_amount_widget, args=(widget_key,))
                    values[field] = parse_amount_input(text)
                    error_slots[field] = st.empty()
            with cols[3]:
                values["loan_rate"] = st.number_input(
                    "대출 금리 (연 %)", min_value=0.0, step=0.1,
                    format="%.2f", key=key("loan_rate"),
                )
                error_slots["loan_rate"] = st.empty()
        if all(value == 0 for value in values.values()):
            st.markdown(
                '<div class="fc-default-investment-notice">'
                '<strong>기본 투자 조건에 따른 참고 계산</strong>'
                '<p>현재 월 임대료, 권리금 및 대출 비용을 '
                '모두 0원으로 가정하여 계산하고 있습니다. '
                '실제 창업 계획에 맞게 투자 조건을 수정해 주세요.</p>'
                '</div>',
                unsafe_allow_html=True,
            )
        st.caption("투자 조건을 변경하면 회수 기간이 자동으로 갱신됩니다. AI 보고서는 별도로 생성할 수 있습니다.")
    return {"brand": brand, "region": region, **values, "user_type": "예비"}, error_slots


def show_simulation(result: dict) -> None:
    diagnosis_heading("02", "투자 시뮬레이션", "현재 투자 조건에 대한 가정 기반 참고값입니다.")
    stat_strip([("회수 대상 투자비", format_money(result.get("recovery_investment"))), ("공시 창업비용", format_money(result.get("startup_cost"))), ("월 임대료", format_money((st.session_state.get("user_input") or {}).get("monthly_rent"))), ("월 이자 비용", format_money(result.get("monthly_interest"))), ("연평균 기준 매출", format_money((result.get("avg_sales_info") or {}).get("value")))])
    sales = result.get("avg_sales_info") or {}
    if sales.get("basis"):
        basis = str(sales["basis"])
        basis_label = "전국 평균 매출 기준" if basis == "전국" else basis if basis.startswith("가상") else f"{basis} 지역 평균 매출 기준"
        st.markdown(f'<p class="fc-sim-sales-note">적용 매출 기준: {escape(basis_label)} · 개별 점포의 실제 매출 예측이 아닙니다.</p>', unsafe_allow_html=True)
    for warning in result.get("warnings", []):
        st.warning(str(warning))
    frame = result.get("payback_df")
    required = {"scenario", "monthly_cash_flow", "payback_months"}
    if not isinstance(frame, pd.DataFrame) or frame.empty or not required.issubset(frame.columns):
        st.warning("유효한 시나리오 결과가 없습니다.")
        return
    rows = frame.to_dict("records")
    order = {"보수": 0, "평균": 1, "낙관": 2}
    rows.sort(key=lambda row: order.get(row["scenario"], 3))
    scenarios = result.get("scenarios") or {}
    cards, chart_rows = [], []
    for row in rows:
        name = row["scenario"]
        scenario = name
        months = finite(row["payback_months"])
        status_key = row.get("status")
        status = STATUS_LABELS.get(status_key, "자료 확인 필요")
        status_tone = {"recoverable": "within", "long_term": "long-term", "unrecoverable": "unrecoverable"}.get(status_key, "unknown")
        label = "회수 불가" if status_key == "unrecoverable" else f"{months:,.1f}개월" if months is not None and months >= 0 else "자료 확인 필요"
        assumption = scenarios.get(name, {})
        factor, margin = finite(assumption.get("sales_factor")), finite(assumption.get("margin"))
        assumptions = f"매출 {format_percent(100*factor)} · 임대료·이자 차감 전 이익률 {format_percent(100*margin)}" if factor is not None and margin is not None else "계산 가정 확인 필요"
        cards.append(f'<article class="fc-sim-card is-{status_tone}"><h3>{escape(scenario)} 시나리오</h3><strong class="fc-sim-months">{escape(label)}</strong><p class="fc-sim-assumption">{escape(assumptions)}</p><p class="fc-sim-profit">월 예상 현금흐름 <strong>{escape(format_money(row["monthly_cash_flow"]))}</strong></p><p class="fc-sim-status">{escape(status)}</p></article>')
        chart_rows.append((name, months, label, row.get("status")))
    st.markdown('<div class="fc-sim-cards">' + ''.join(cards) + '</div>', unsafe_allow_html=True)
    valid_months = [m for _, m, _, status in chart_rows
                    if m is not None and m >= 0 and status != "unrecoverable"]
    if valid_months:
        import altair as alt
        with st.container(key="simulation_chart", border=True):
            st.markdown('<h3 class="fc-h3">예상 회수 기간 비교</h3>', unsafe_allow_html=True)
            chart_view = st.radio(
                "회수 기간 표시 범위",
                (f"{UNCERTAIN_MONTHS}개월 기준", "전체 기간"),
                horizontal=True, label_visibility="collapsed", key="ui_payback_chart_view",
            )
            full_range = chart_view == "전체 기간"
            # Display length changes with the view, not the underlying result.
            # Unrecoverable scenarios always remain text-only rows.
            plot_rows = []
            for name, months, label, status in chart_rows:
                bar_length = (
                    (months if full_range else min(months, UNCERTAIN_MONTHS))
                    if months is not None and months >= 0 and status != "unrecoverable"
                    else None
                )
                plot_rows.append({
                    "시나리오": name,
                    "회수 기간": months,
                    "막대 길이": bar_length,
                    "표시 위치": bar_length if bar_length is not None else 0,
                    "표시": ("회수 불가" if status == "unrecoverable" else
                             f"{label} · 초과" if status == "long_term" else label),
                    "회수 판단": STATUS_LABELS.get(status, "자료 확인 필요"),
                    "기준선": UNCERTAIN_MONTHS,
                })
            chart_data = pd.DataFrame(plot_rows)
            # Reserve room for labels beyond the longest visible bar.
            scale_max = max(UNCERTAIN_MONTHS, *valid_months) * 1.65 if full_range else float(UNCERTAIN_MONTHS) * 1.65
            scale = alt.Scale(domain=[0, scale_max], nice=False)
            axis = alt.Axis(
                grid=False, domain=False, tickSize=3,
                **({"tickCount": 4, "format": ",.0f"} if full_range else
                   {"values": [0, UNCERTAIN_MONTHS / 3, UNCERTAIN_MONTHS * 2 / 3, UNCERTAIN_MONTHS]}),
            )
            if full_range:
                st.caption(
                    f"단위: 개월 · 점선은 {UNCERTAIN_MONTHS}개월 기준입니다. "
                    "막대는 계산된 전체 회수 기간을 나타내며, 황갈색은 기준 초과입니다. "
                    "회수 불가는 막대를 표시하지 않습니다."
                )
            else:
                st.caption(
                    f"단위: 개월 · 점선은 {UNCERTAIN_MONTHS}개월 기준입니다. "
                    "황갈색 화살표는 기준 초과를 뜻하며, 옆의 숫자는 계산된 예상 회수 기간입니다. "
                    "초과 기간의 차이는 전체 기간 보기에서 확인할 수 있습니다. "
                    "회수 불가는 막대를 표시하지 않습니다."
                )
            base = alt.Chart(chart_data).encode(
                y=alt.Y("시나리오:N", sort=["보수", "평균", "낙관"], title=None,
                        axis=alt.Axis(labelAngle=0, labelPadding=10, ticks=False, domain=False)),
            )
            # Preserve the backend's unrounded 60-month classification.
            bars = base.transform_filter("isValid(datum['막대 길이'])").mark_bar(
                size=18, cornerRadiusEnd=3
            ).encode(
                x=alt.X("막대 길이:Q", title=None, scale=scale, axis=axis),
                color=alt.condition(
                    alt.FieldEqualPredicate(field="회수 판단", equal=STATUS_LABELS["long_term"]),
                    alt.value("#a07840"), alt.value("#315c88"),
                ),
                tooltip=[alt.Tooltip("시나리오:N"),
                         alt.Tooltip("회수 기간:Q", title="예상 회수 기간 (개월)", format=",.1f"),
                         alt.Tooltip("회수 판단:N")])
            threshold_line = alt.Chart(chart_data).transform_aggregate(
                count="count()", groupby=["기준선"]
            ).mark_rule(color="#64748b", strokeDash=[4, 4], strokeWidth=1.2).encode(
                x=alt.X("기준선:Q", title=None, scale=scale, axis=axis)
            )
            overflow = base.transform_filter(
                alt.FieldEqualPredicate(field="회수 판단", equal=STATUS_LABELS["long_term"])
            ).mark_point(shape="triangle-right", filled=True, color="#a07840", size=125).encode(
                x=alt.X("기준선:Q", title=None, scale=scale, axis=axis),
            )
            labels = base.mark_text(align="left", dx=14, color="#334155", fontSize=13).encode(
                x=alt.X("표시 위치:Q", title=None, scale=scale, axis=axis),
                text="표시:N",
            )
            layers = bars + threshold_line
            if not full_range:
                layers = layers + overflow
            chart = (layers + labels).properties(
                height=max(65, len(chart_data) * 42)
            ).configure_view(stroke=None)
            st.altair_chart(chart, use_container_width=True, theme=None)
    else:
        st.info("표시 가능한 회수 기간이 없습니다. 회수 불가 결과는 0개월로 표시하지 않습니다.")
    with st.container(key="simulation_assumptions"):
        st.markdown('<h3 class="fc-h3">계산 가정 및 유의사항</h3>', unsafe_allow_html=True)
        # Single results/assumptions table avoids a second redundant table and
        # retains the explicit table + chart required in design section 4.1.
        table = []
        for row in rows:
            name = row["scenario"]
            values = scenarios.get(name, {})
            factor, margin = finite(values.get("sales_factor")), finite(values.get("margin"))
            months = finite(row.get("payback_months"))
            period = f"{months:,.1f}개월" if months is not None and months >= 0 else "회수 불가" if row.get("status") == "unrecoverable" else "확인 필요"
            table.append([name, format_percent(100*factor) if factor is not None else "확인 필요",
                          format_percent(100*margin) if margin is not None else "확인 필요",
                          format_money(row.get("monthly_cash_flow")), period,
                          STATUS_LABELS.get(row.get("status"), "자료 확인 필요")])
        render_report_table(pd.DataFrame(table, columns=["시나리오", "기준 매출 대비", "임대료·이자 차감 전 이익률 가정", "월 예상 현금흐름", "예상 회수 기간", "회수 판단"]))
        st.markdown('<div class="fc-sim-notes"><p>위 매출 배율과 이익률은 실제 업종 평균이나 개별 점포의 예상 수익률이 아니라 프로젝트 팀이 설정한 가정값입니다. 이익률을 적용한 금액에서 입력한 월 임대료와 월 이자를 차감해 월 현금흐름을 계산합니다.</p><p>회수 대상 투자비는 공시 창업비용과 권리금의 합입니다. 대출 원금 상환 일정과 세금 등은 반영하지 않아 실제 영업 조건과 다를 수 있습니다.</p>'
                    f'<p>월 현금흐름이 양수이면 회수 대상 투자비를 월 현금흐름으로 나누어 회수 기간을 계산합니다. {UNCERTAIN_MONTHS}개월을 초과하면 회수 불확실로 분류하지만 계산값은 표시합니다. 월 현금흐름이 0 이하이면 회수 기간을 계산할 수 없어 회수 불가로 표시합니다. {UNCERTAIN_MONTHS}개월 기준은 프로젝트 내부 참고 규칙이며 투자 성공 가능성을 의미하지 않습니다.</p></div>', unsafe_allow_html=True)


def report_button(backend, available):
    ss = st.session_state
    if not available["report"] or ss["brand_diagnosis"] is None:
        st.info("현재 AI 맞춤 보고서를 이용할 수 없습니다. 투자 계산 결과는 확인할 수 있습니다.")
        return
    label = "AI 맞춤 보고서 다시 시도" if ss["report_status"] in ("fallback", "error") else "AI 맞춤 보고서 보기" if ss["report_result"] else "AI 맞춤 보고서 생성"
    if st.button(label, key="ui_generate_report", type="primary", disabled=ss["simulation_result"] is None):
        with st.spinner("맞춤 보고서를 생성하는 중입니다."):
            state_ops.request_report(ss, backend.report)
        set_investment_view("report")
        st.rerun()


def personal_evidence_item_html(evidence: str) -> str:
    """Render original quotations separately without rewriting their contents."""
    # Only the explicit quote delimiters emitted by the document backend are
    # recognized. Slashes can separate periods or be part of a source quotation.
    positions = [(evidence.find(marker), marker) for marker in ("; 원문:", "; 원문 인용:")]
    matches = [(pos, marker) for pos, marker in positions if pos >= 0]
    if not matches:
        return f'<li>{escape(evidence)}</li>'
    pos, marker = min(matches)
    detail = evidence[:pos].rstrip()
    quote = evidence[pos + len(marker):].strip()
    if not detail or not quote:
        return f'<li>{escape(evidence)}</li>'
    return (
        f'<li>{escape(detail)}'
        f'<span class="fc-personal-evidence-quote">{escape(marker.lstrip("; "))} {escape(quote)}</span></li>'
    )


def show_report(backend: Backend, available: dict) -> None:
    ss = st.session_state
    report = ss["report_result"]
    retry = ss["report_status"] in ("fallback", "error")
    if retry:
        with st.container(key="report_retry"):
            message_col, button_col = st.columns([5, 2], vertical_alignment="center")
            with message_col:
                st.warning(ss["report_error"] or "보고서를 다시 생성할 수 있습니다.")
            with button_col:
                report_button(backend, available)
    elif ss["report_error"]:
        st.warning(ss["report_error"])
    if report is None:
        if not retry:
            st.info("현재 투자 조건의 보고서를 아직 생성하지 않았습니다.")
            report_button(backend, available)
        return
    raw = ss["user_input"] or {}
    with st.container(key="report_inputs"):
        c1,c2 = st.columns([5,1], vertical_alignment="center")
        with c1:
            st.markdown('<h3 class="fc-h3">보고서에 적용된 입력 조건</h3>', unsafe_allow_html=True)
        with c2:
            st.button("조건 수정", key="ui_edit_conditions", on_click=set_investment_view, args=("simulation",), use_container_width=True)
        stat_strip([("창업 예정 지역",raw.get("region","확인 필요")),("월 임대료",format_money(raw.get("monthly_rent"))),("권리금",format_money(raw.get("key_money"))),("대출금",format_money(raw.get("loan_amount"))),("대출 금리",format_percent(raw.get("loan_rate")))])
    if ss["report_status"] == "mock":
        st.caption("[MOCK] 디자인 확인용 가상 보고서입니다." if backend.preview else "[MOCK] 실제 AI 호출 대신 테스트용 응답을 사용한 보고서입니다.")
    result = ss["simulation_result"] or {}
    frame = result.get("payback_df")
    avg = next((r for r in frame.to_dict("records") if r.get("scenario") in ("평균","기준")), {}) if isinstance(frame,pd.DataFrame) else {}
    months = finite(avg.get("payback_months"))
    months_label = f"{months:,.1f}개월" if months is not None else "회수 불가" if finite(avg.get("monthly_cash_flow")) is not None and float(avg["monthly_cash_flow"]) <= 0 else "자료 확인 필요"
    stats = [("회수 대상 투자비",format_money(result.get("recovery_investment"))),("월 임대료",format_money(raw.get("monthly_rent"))),("월 이자 비용",format_money(result.get("monthly_interest"))),("평균 시나리오 회수 기간",months_label)]
    stats_html = ''.join(f'<div><small>{escape(k)}</small><strong>{escape(v)}</strong></div>' for k,v in stats)
    headline, common_risks = state_ops.report_summary_parts(report)
    risks_html = ("<h3>브랜드 공통 진단에서 확인한 사항</h3>" + "".join(
        f'<p class="fc-text">{escape(risk)}</p>' for risk in common_risks
    )) if common_risks else ""
    st.markdown(f'<div class="fc-report-summary"><h2>나의 투자 조건, 무엇을 확인해야 할까요?</h2><div class="fc-stat-strip">{stats_html}</div><h3>핵심 확인 사항</h3><p class="fc-text">{escape(headline)}</p>{risks_html}</div>', unsafe_allow_html=True)
    items = report["review_items"]
    if items:
        report_toc("나의 주요 검토 사항", [
            (f"personal-item-{i}", f"{i+1:02}", state_ops.report_toc_title(item["factor"]))
            for i, item in enumerate(items)
        ])
    else:
        st.info("반환된 개별 검토 사항이 없습니다. 투자 안전성을 의미하지 않습니다.")
    for i, item in enumerate(items):
        with st.container(key=f"personal_item_{i}"):
            evidence_html = ''.join(personal_evidence_item_html(evidence) for evidence in state_ops.report_evidence_lines(item))
            st.markdown(
                f'<div class="fc-personal-heading" id="personal-item-{i}">'
                f'<span class="fc-personal-number">{i+1:02}</span>'
                f'<h2>{escape(item["factor"])}</h2>'
                f'<span class="fc-personal-category">{escape(item["category"])}</span></div>'
                '<div class="fc-personal-copy"><h3>나의 투자 상황에서는 어떤 의미인가요?</h3>'
                f'<p>{escape(item["impact"])}</p></div>'
                + ('<div class="fc-personal-evidence"><h3>분석 근거</h3><ul>' + evidence_html + '</ul></div>' if evidence_html else ''),
                unsafe_allow_html=True,
            )
            questions(item["questions"], "창업 전에 확인해 보세요")
    st.markdown(f'<p class="fc-personal-disclaimer">{escape(report["disclaimer"])}</p>', unsafe_allow_html=True)


def set_investment_view(view):
    if st.session_state.get("investment_view") != view:
        st.session_state["investment_view"] = view
        request_scroll_top()


def investment_page(backend, tables, diagnosis, available):
    ss = st.session_state
    with st.container(key="investment_page"):
        with st.container(key="investment_subnav"):
            cols = st.columns(2, gap="small")
            for col, view, label in zip(cols, ("simulation","report"), ("투자 시뮬레이션","AI 맞춤 보고서")):
                with col:
                    st.button(label, key=f"ui_invest_view_{view}", type="primary" if ss["investment_view"] == view else "secondary", on_click=set_investment_view, args=(view,), use_container_width=True)
        # Keep the backend's freshness warnings visible in both investment
        # subviews, since users can enter without reading the full diagnosis.
        if diagnosis:
            warnings = list(diagnosis.get("freshness", []))
            if ss["investment_view"] == "report":
                warnings.extend((diagnosis.get("benchmark") or {}).get("warnings", []))
            show_analysis_warnings(warnings)
        if ss["investment_view"] == "report":
            if ss["simulation_result"] is None:
                st.info("먼저 투자 조건을 입력하고 시뮬레이션을 완료해 주세요.")
                st.button("투자 조건 입력", on_click=set_investment_view, args=("simulation",))
            else:
                show_report(backend, available)
            return
        with st.container(key="investment_inputs"):
            diagnosis_heading("01", "나의 투자 조건", "신규 창업을 가정하여 입력해 주세요.")
            raw, error_slots = investment_inputs(backend, tables, ss["selected_brand"])
        if raw is None:
            return
        if ss["simulation_brand_data"] is None:
            st.error(ss["simulation_prepare_error"] or "자료가 부족해 계산할 수 없어요.")
            if st.button("투자 자료 다시 불러오기", key="ui_retry_prepare"):
                with st.spinner("투자 분석 자료를 불러오는 중입니다."):
                    state_ops.ensure_simulation_data(
                        ss, backend.prepare_simulation, retry=True
                    )
                st.rerun()
            return
        state_ops.ensure_simulation(ss, raw, backend.simulation)
        if ss["simulation_error"]:
            st.error(ss["simulation_error"])
            errors = ss.get("simulation_errors") or []
            input_messages = {}
            data_messages = []
            for error in errors:
                if not isinstance(error, dict):
                    continue
                message = error.get("message") or "입력 또는 자료 확인 필요"
                field = error.get("field")
                if error.get("source") == "input" and field in error_slots:
                    input_messages.setdefault(field, []).append(str(message))
                else:
                    data_messages.append(str(message))
            for field, messages in input_messages.items():
                if field in ("monthly_rent", "key_money", "loan_amount") and raw.get(field) is None:
                    error_slots[field].error("0 이상의 정수 금액을 입력해 주세요.")
                else:
                    error_slots[field].error(" · ".join(messages))
            if data_messages:
                st.warning("자료가 부족해 계산할 수 없어요.")
                for message in data_messages:
                    plain(message)
            if not input_messages and st.button("투자 계산 다시 시도", key="ui_retry_simulation"):
                state_ops.ensure_simulation(ss, raw, backend.simulation, retry=True)
                st.rerun()
        if ss["simulation_result"] is not None:
            with st.container(key="investment_results"):
                show_simulation(ss["simulation_result"])
                with st.container(key="simulation_report_cta"):
                    st.markdown('<div class="fc-sim-cta-copy"><h3 class="fc-h3">나의 투자 조건에 대한 해설이 필요하신가요?</h3><p>브랜드 공통 진단과 계산 결과를 연결한 개인별 확인 사항을 제공합니다.</p></div>', unsafe_allow_html=True)
                    report_button(backend, available)


def main() -> None:
    st.set_page_config(page_title="프랜차이즈 건강검진", layout="wide", initial_sidebar_state="collapsed")
    css = Path(__file__).with_name("app.css").read_text(encoding="utf-8")
    st.markdown(f"<style>{css}</style>", unsafe_allow_html=True)
    state_ops.initialize(st.session_state)
    st.session_state.setdefault("investment_view", "simulation")
    ss = st.session_state
    backend = Backend.from_env()
    from llm_client import USE_MOCK
    # Cached results belong to the current data source and analysis settings.
    data_context = (backend.preview, os.getenv("FRANCHISE_DATA_DIR", "").strip(),
                    USE_MOCK, os.getenv("ANTHROPIC_MODEL", "claude-haiku-5-5").strip())
    if ss.get("backend_context") != data_context:
        reset_data()
        ss["backend_context"] = data_context
    with st.container(key="home_masthead"):
        st.button("프랜차이즈 건강검진", key="ui_logo_home", on_click=go,
                  args=("explore",), help="브랜드 목록으로 이동")
    is_home = ss["current_view"] == "explore" or not ss["selected_brand"]
    page = st.empty()
    # On a pending brand analysis replace the previous page as one element,
    # rather than leaving the old home cards behind a spinner.
    if ss["tables"] is not None and not is_home:
        available = backend.available()
        prepare = available["simulation"] and ss["simulation_prepared_brand"] != ss["selected_brand"]
        diagnose = available["diagnosis"] and ss["diagnosis_brand"] != ss["selected_brand"]
        if diagnose and state_ops.restore_cached_diagnosis(ss):
            diagnose = False
        if diagnose or (prepare and ss["brand_diagnosis"] is None):
            page.markdown(
                '<section class="fc-loading-page" role="status" aria-live="polite">'
                '<span class="fc-loading-ring" aria-hidden="true"></span>'
                f'<p class="fc-loading-brand">{escape(ss["selected_brand"])}</p>'
                '<h2>브랜드 자료를 분석하고 있습니다.</h2>'
                '<p>재무 상태와 계약 현황, 문서 확인 사항을 정리하고 있어요.</p></section>',
                unsafe_allow_html=True,
            )
        if prepare or diagnose:
            # Backend is newly constructed on every rerun; restore loaded references.
            backend.tables = ss["tables"]
            backend.benchmarks = ss.get("benchmark_tables")
            if prepare:
                state_ops.ensure_simulation_data(
                    ss, backend.prepare_simulation
                )

            if diagnose:
                state_ops.ensure_diagnosis(
                    ss, backend.diagnosis
                )
    with page.container():
        tables = load_data(backend)
        if tables is not None:
            available = backend.available()
            if is_home:
                show_explore(backend, tables, available)
            else:
                diagnosis = ss["brand_diagnosis"]
                show_result_navigation(diagnosis, available)
                if backend.preview:
                    st.caption("UI PREVIEW · 가상 브랜드·수치·문서·보고서를 표시합니다.")
                else:
                    if USE_MOCK:
                        st.caption("[MOCK] 문서 분석 및 AI 해설은 데모 모드입니다.")
                if ss["current_view"] == "simulation" and available["simulation"]:
                    investment_page(backend, tables, diagnosis, available)
                elif diagnosis is None:
                    st.error(ss["diagnosis_error"] or "현재 브랜드 진단을 이용할 수 없습니다.")
                    if available["diagnosis"] and st.button("브랜드 진단 다시 시도", key="ui_retry_diagnosis"):
                        state_ops.invalidate_diagnosis(ss)
                        st.rerun()
                elif ss["current_view"] == "diagnosis":
                    with st.container(key="diagnosis_page"):
                        show_diagnosis(diagnosis, available, tables.get("franchise_disclosure.csv"), tables.get("hq_financials.csv"))
                st.divider()
                st.caption(DISCLAIMER)
    scroll_top_if_requested()


if __name__ == "__main__":
    main()
