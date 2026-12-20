import csv
import json
from pathlib import Path

import pytest

from franchise_checkup.audit_table import amount_display, table_records
from franchise_checkup.llm_tasks import extract_related_party_deals, _extract_related_party_deals_llm
from franchise_checkup.pipeline import _audit_review_flags
from franchise_checkup.signals import cross_check_documents

DATA = Path(__file__).resolve().parents[1] / "data" / "audit_notes.csv"


def note_for(brand):
    with DATA.open(encoding="utf-8-sig", newline="") as file:
        return next(row["note_text"] for row in csv.DictReader(file)
                    if row["brand"] == brand and row["year"] == "2025")


def extract(note, party, category, amount, quote, relationship=""):
    item = {"related_party": party, "transaction_type": category,
            "amount": amount, "relationship": relationship, "quote": quote}
    return _extract_related_party_deals_llm(note, lambda _: json.dumps({"items": [item]}))


def test_gongcha_prior_value_cannot_be_presented_as_current():
    note = note_for("공차")
    row = "기타 특수관계자 | GC Australia Pty Ltd | 매출 등 | - | 17,058"
    result = extract(note, "GC Australia Pty Ltd", "매출 등", "17,058", row)
    assert result["status"] == "ok"
    item = result["items"][0]
    assert item["amount"] == item["current_amount"] == "-"
    assert item["previous_amount"] == "17,058"
    assert item["amount_unit"] == "천원"
    assert item["amount_period"] == "당기"
    assert "17,058 천원 (전기)" in amount_display(item)
    assert "당기 | 전기" in item["context_quote"]
    assert item["row_quote"] == row


def test_gongcha_balance_and_inherited_counterparty():
    note = note_for("공차")
    result = extract(note, "Gongcha Global Limited", "매출채권", "843,607",
                     "지배기업 | Gongcha Global Limited | 매출채권 | 843,607 | -")
    assert result["items"][0]["table_kind"] == "balance"
    assert result["items"][0]["amount_period"] == "당기말"
    result = extract(note, "Gongcha Global Limited", "매입 등", "30,941,674",
                     "매입 등 | 30,941,674 | 43,621,338")
    assert result["status"] == "ok"
    assert "Gongcha Global Limited" in result["items"][0]["context_quote"]


def test_myeongryun_column_header_is_valid_evidence():
    note = note_for("명륜진사갈비")
    row = "(주)엠지물류 | 7,994,796,094 | - | 3,084,000 | 67,389,258,964 | 373,797,260 | 6,686,081,222"
    result = extract(note, "(주)엠지물류", "매입", "67,389,258,964", row)
    assert result["status"] == "ok"
    item = result["items"][0]
    assert item["amount_unit"] == "원"
    assert item["amount_period"] == "당기"
    assert item["table_kind"] == "transaction"
    assert "매출 | 이자수익 | 기타수익 | 매입" in item["context_quote"]
    # Same row, but sales amount cannot be passed off as a purchase amount.
    bad = extract(note, "(주)엠지물류", "매입", "7,994,796,094", row)
    assert bad["status"] == "validation_error"
    assert bad["errors"][0]["reason"] == "table_cell_mismatch"


def test_domino_paired_columns_are_verified():
    records = list(table_records(note_for("도미노피자")))
    delivery = next(r for r in records if r["transaction_type"] == "운반비")
    assert delivery["related_party"] == "㈜청오물류"
    assert delivery["current_amount"] == "7,635,892"
    balance = next(r for r in records if r["transaction_type"] == "매출채권 등")
    assert balance["amount_period"] == "당기말"


def test_ambiguous_grouped_columns_not_guessed():
    note = "(단위: 천원)\n회사명 | 당기 | 전기\n매출 | 매입 | 이자수익\nA | 100 | 200 | 300"
    assert list(table_records(note)) == []


def test_unknown_period_and_scope_are_not_amount_mismatches():
    note = "당사는 A에게 매출 100만원을 인식하였다."
    result = extract(note, "A", "매출", "100만원", note)
    item = result["items"][0]
    assert item["amount_period"] == ""
    disclosure = {"related_party": "A", "relationship": "관계회사",
                  "transaction_type": "매입", "amount": "200만원"}
    flags = cross_check_documents([item], disclosure)
    assert [f["comparison_type"] for f in flags] == ["scope_difference"]
    disclosure["transaction_type"] = "매출"
    flags = cross_check_documents([item], disclosure)
    assert next(f for f in flags if f["field"] == "amount")["comparison_type"] == "not_comparable"


def test_context_reaches_pipeline_and_comparison_without_internal_representation():
    note = note_for("공차")
    row = "지배기업 | Gongcha Global Limited | 매출 등 | 880,843 | 113,174"
    result = extract(note, "Gongcha Global Limited", "매출 등", "880,843", row)
    disc = {"related_party": "Gongcha Global Limited", "relationship": "지배기업",
            "transaction_type": "매출 등", "amount": "비공개"}
    flags = _audit_review_flags(note, disc, lambda *_: result, cross_check_documents, lambda _: "")
    assert flags[0]["amount_period"] == "당기"
    assert "880,843 천원 (당기)" in flags[0]["evidence"]
    assert flags[1]["comparison_type"] == "not_comparable"
    assert flags[1]["audit_deals"][0]["context_quote"] == flags[0]["context_quote"]
    assert "880,843 천원" in flags[1]["audit_value"]


def test_wrong_number_substring_is_rejected():
    note = "(단위: 천원)\n구 분 | 회사명 | 거래내역 | 당기 | 전기\n지배기업 | A | 매출 | 1,100 | 200"
    row = note.splitlines()[-1]
    result = extract(note, "A", "매출", "100", row)
    assert result["status"] == "validation_error"

@pytest.mark.parametrize("brand", ["공차", "도미노피자", "명륜진사갈비", "메가MGC커피", "빽다방"])
def test_verified_table_selection_is_independent_of_llm(brand):
    note = note_for(brand)
    def forbidden(_):
        raise AssertionError("Enough verified rows; no LLM call should be made")
    first = extract_related_party_deals(note, forbidden)
    second = extract_related_party_deals(note, forbidden)
    assert first == second
    assert first["status"] == "ok"
    assert len(first["items"]) == 8
    assert all(item["quote"] in note and item["amount_unit"] for item in first["items"])
    assert all(item["amount"] == item["current_amount"] for item in first["items"])


def test_small_verified_table_kept_when_supplement_fails():
    note = "(단위: 천원)\n회사명 | 거래내역 | 당기 | 전기\nA | 매입 | 100 | 200"
    result = extract_related_party_deals(note, lambda _: "invalid json")
    assert result["status"] == "partial_error"
    assert result["items"][0]["amount"] == "100"
    assert result["errors"][0]["reason"] == "supplemental_extraction_failed"


def test_mixed_source_preserves_table_and_supplements_prose():
    quote = "B와의 매출 거래액은 500만원이다."
    note = "(단위: 천원)\n회사명 | 거래내역 | 당기 | 전기\nA | 매입 | 100 | 200\n" + quote
    calls = []
    def llm(prompt):
        calls.append(prompt)
        return json.dumps({"items": [
            {"related_party": "B", "relationship": "", "transaction_type": "매출",
             "amount": "500만원", "quote": quote}
        ]})
    result = extract_related_party_deals(note, llm)
    assert result["status"] == "ok"
    assert [item["related_party"] for item in result["items"]] == ["A", "B"]
    assert "최대 7건" in calls[0]
    assert "중복 반환하지 말고" in calls[0]

def test_mega_explicit_period_columns_and_inherited_relationship():
    records = list(table_records(note_for("메가MGC커피")))
    dividend = next(r for r in records if r["related_party"] == "(주)우윤" and
                    r["transaction_type"] == "배당지급" and r["amount_period"] == "당기")
    assert dividend["current_amount"] == "69,000,006"
    inherited = next(r for r in records if r["related_party"] == "프리미어파트너스 유한회사"
                     and r["transaction_type"] == "전환우선주상환")
    assert inherited["relationship"] == "주주"
    assert inherited["current_amount"] == "11,000,000"
    assert "(주)우윤" in inherited["context_quote"]
    purchase = next(r for r in records if r["related_party"] == "(주)우윤" and
                    r["transaction_type"] == "매입 등")
    assert (purchase["current_amount"], purchase["previous_amount"]) == ("2,336,386", "2,280,917")
    assert any(r["table_kind"] == "balance" and r["amount_period"] == "당기말" for r in records)
    assert not any(r["transaction_type"] in {"지분율(%)", "출자"} for r in records)


def test_wide_table_does_not_guess_misaligned_columns():
    note = "(1) 특수관계자 거래\n(단위: 천원)\n특수관계구분 | 특수관계자명 | 매출 | 매입\n당기 | 전기 | 전기 | 당기\n주주 | A | 1 | 2 | 3 | 4"
    assert list(table_records(note)) == []


def test_ppaik_transposed_table_has_verified_party_and_value():
    records = list(table_records(note_for("빽다방")))
    sale = next(r for r in records if r["related_party"] == "㈜성림쓰리에이통상"
                and r["transaction_type"].startswith("재화의 판매") and r["amount_period"] == "당기")
    assert sale["current_amount"] == "3,714"
    assert sale["relationship"] == ""  # lost group widths must not be guessed
    assert "전체 특수관계자 합계" in sale["context_quote"]
    result = extract_related_party_deals(note_for("빽다방"), lambda _: pytest.fail("unexpected LLM call"))
    assert len({r["transaction_type"] for r in result["items"]}) >= 3


def test_transposed_wrong_total_or_missing_amount_not_verified():
    header = "당기 | (단위 : 천원)\n | 전체 특수관계자 | 전체 특수관계자 합계\n | 종속기업 | 관계기업\n | A | B\n"
    for row in ["매입, 특수관계자거래 | 100 | 20 | 121",
                "매입, 특수관계자거래 | 100 |  | 100"]:
        assert list(table_records(header + row)) == []
