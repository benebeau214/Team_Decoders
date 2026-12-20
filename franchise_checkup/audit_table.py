"""Conservative source-row verification for related-party audit tables.

Only layouts with unambiguous column/period labels are interpreted. Flattened PDF
headers with lost column spans are deliberately left unverified.
"""
import re

AUDIT_CONTEXT_FIELDS = (
    "amount_unit", "amount_period", "table_kind", "current_amount",
    "previous_amount", "context_quote", "row_quote",
)

_UNIT = re.compile(r"\(\s*단\s*위\s*:\s*(원|천원|만원|백만원|억원)\s*\)")
_NUMBER = re.compile(r"(?:-|-?\d+(?:,\d{3})*(?:\.\d+)?|\(\d+(?:,\d{3})*(?:\.\d+)?\))")
_SECTION = re.compile(r"^\s*\(\d+\)")
_PERIOD_MARK = re.compile(r"<\s*(당\s*기|전\s*기)\s*>")
_RELATION = re.compile(r"(?:최상위\s*)?(?:지배기업|종속기업|종속회사|관계기업|관계회사|기타\s*특수관계자|공동기업|기타)")


def _cells(line):
    return [cell.strip() for cell in line.split("|")]


def _compact(value):
    return re.sub(r"\s+", "", value)


def _amount_cell(value):
    return not value or bool(_NUMBER.fullmatch(value))


def _record(party, relation, kind, period, unit, context, row, category, current, previous):
    return {
        "related_party": party, "relationship": relation,
        "transaction_type": category, "amount_unit": unit,
        "amount_period": period, "table_kind": kind,
        "current_amount": current, "previous_amount": previous,
        "context_quote": "\n".join(dict.fromkeys(v for v in context if v)),
        "row_quote": row.strip(),
    }


def table_records(note_text):
    """Yield verified cells from supported layouts, not all possible tables."""
    lines = note_text.splitlines()
    section = unit_line = period_line = unit = period = ""
    header = None
    party = relation = identity = ""
    for i, line in enumerate(lines):
        if not line.strip():
            continue
        if _SECTION.match(line):
            section = line
            unit_line = period_line = unit = period = ""
            header = None
        marker = _UNIT.search(line)
        if marker:
            unit, unit_line = marker[1], line
            header = None
        marker = _PERIOD_MARK.search(line)
        if marker:
            period = _compact(marker[1])
            period_line = line
            header = None
        if "|" not in line:
            if not marker and not _UNIT.search(line):
                header = None
            continue
        cells = _cells(line)
        labels = [_compact(c) for c in cells]
        relation_headers = {"구분", "특수관계구분"}
        party_headers = {"회사명", "특수관계자", "특수관계자명"}
        type_headers = {"거래내역", "구분", "내역", "계정과목"}
        if labels[-2:] in (["당기", "전기"], ["당기말", "전기말"]):
            with_relation = (len(labels) == 5 and labels[0] in relation_headers
                             and labels[1] in party_headers and labels[2] in type_headers)
            without_relation = (len(labels) == 4 and labels[0] in party_headers
                                and labels[1] in type_headers)
            if with_relation or without_relation:
                basis = labels[-2]
                # A balance table may label its columns 당기/전기 rather than 당기말/전기말.
                # Only use balance classification if the table caption explicitly mentions balances.
                if "잔액" in section or "잔액" in unit_line:
                    basis = "당기말"
                header = ("paired" if with_relation else "paired_single", basis, line, [])
                party = relation = identity = ""
                continue
            if len(labels) == 3 and labels[0] in party_headers and i + 1 < len(lines):
                detail = lines[i + 1]
                columns = _cells(detail)
                half = len(columns) // 2
                # Lost group spans are safe only for identical, unique, repeated column blocks.
                if (half and len(columns) == 2 * half and columns[:half] == columns[half:]
                        and len(set(columns[:half])) == half
                        and all(c and not _amount_cell(c) for c in columns)):
                    header = ("paired_wide", labels[-2], line, columns[:half])
                    identity = detail
                    continue
        if labels[0] in {"특수관계자명", "회사명"} and labels[1:] in (
            ["수익", "비용"], ["채권", "채무"]
        ) and period and i + 1 < len(lines):
            next_line = lines[i + 1]
            columns = _cells(next_line)
            # Only the immediately following detailed column labels are used.
            if "|" in next_line and all(c and not _amount_cell(c) for c in columns):
                header = ("wide_header", labels[1], line, columns)
                identity = next_line
                continue
        if header is None:
            continue
        layout, label, head_line, columns = header
        if layout == "paired_wide":
            if line == identity:
                continue
            n = len(columns)
            if len(cells) != 2 * n + 1 or not all(_amount_cell(c) for c in cells[1:]):
                header = None
                continue
            if not cells[0] or _compact(cells[0]) in {"합계", "계", "총계"}:
                continue
            for category, current, previous in zip(columns, cells[1:n + 1], cells[n + 1:]):
                yield _record(cells[0], "", "balance" if label == "당기말" else "transaction",
                              label, unit, [section, unit_line, head_line, identity],
                              line, category, current, previous)
            continue
        if layout == "wide_header":
            if line == identity:
                continue
            if len(cells) != len(columns) + 1 or not all(_amount_cell(c) for c in cells[1:]):
                header = None
                continue
            if not cells[0] or _compact(cells[0]) in {"합계", "계", "총계"}:
                continue
            kind = "balance" if label == "채권" else "transaction"
            actual_period = period + ("말" if kind == "balance" else "")
            for category, value in zip(columns, cells[1:]):
                if value and value != "-":
                    yield _record(cells[0], "", kind, actual_period, unit,
                                  [section, unit_line, period_line, head_line, identity],
                                  line, category, value if period == "당기" else "",
                                  value if period == "전기" else "")
            continue
        # First two columns may be omitted in continuation rows of this layout.
        if len(cells) not in (3, 4, 5) or not all(_amount_cell(c) for c in cells[-2:]):
            header = None
            continue
        if layout == "paired" and len(cells) == 5 and cells[0] and cells[1]:
            relation, party, identity = cells[0], cells[1], line
        elif len(cells) == 4 and cells[0] and (layout == "paired_single" or
                                               (party and not _RELATION.fullmatch(cells[0]))):
            party, identity = cells[0], line
        elif len(cells) != 3 or not party:
            header = None
            continue
        if _compact(party) in {"합계", "계", "총계"} or not cells[-3]:
            continue
        yield _record(party, relation, "balance" if label == "당기말" else "transaction",
                      label, unit, [section, unit_line, head_line, identity if identity != line else ""],
                      line, cells[-3], cells[-2], cells[-1])


def verify_table_item(item, records):
    """Match an LLM-selected item to an exact source row; never infer column spans."""
    matches = [
        row for row in records
        if row["related_party"] == item["related_party"]
        and row["transaction_type"] == item["transaction_type"]
        and row["row_quote"] in item["quote"]
        and item["amount"] and item["amount"] in {row["current_amount"], row["previous_amount"]}
        and (not item["relationship"] or item["relationship"] == row["relationship"])
    ]
    if len(matches) != 1:
        return None
    row = matches[0]
    return {
        **item,
        **{field: row[field] for field in AUDIT_CONTEXT_FIELDS},
        "relationship": row["relationship"] or item["relationship"],
        # Paired rows always expose the current column, even when it is '-'.
        "amount": row["previous_amount"] if row["amount_period"].startswith("전기")
        else row["current_amount"],
    }


def amount_display(deal):
    """Display source amount with verified context; no assumed unit or period."""
    amount = deal.get("amount") or "미기재"
    if "amount_period" not in deal:
        return amount  # compatibility for mock/legacy results
    unit = deal.get("amount_unit")
    period = deal.get("amount_period")
    if unit and amount not in {"-", "미기재"}:
        amount += " " + unit
    elif not unit and not re.search(r"(?:원|천원|만원|백만원|억원)$", amount):
        amount += " (단위 확인 필요)"
    display = f"{amount} ({period or '기간 확인 필요'})"
    previous = deal.get("previous_amount")
    if previous and period in {"당기", "당기말"}:
        suffix = f" {unit}" if unit and previous != "-" else ""
        previous_period = "전기말" if period == "당기말" else "전기"
        display += f" / {previous}{suffix} ({previous_period})"
    return display
