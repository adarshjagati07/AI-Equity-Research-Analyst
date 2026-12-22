"""Check the hand-transcribed numbers in truth.csv with the tables' own arithmetic.

Usage: uv run python docs/ablations/0005-ocr/check_truth.py
"""

import csv
from decimal import Decimal
from pathlib import Path

PROFIT_AND_LOSS = [
    "sales - gst = revenue",
    "revenue + other_income = total_income",
    "materials + purchases + inventories + excise + employees + finance + depreciation"
    " + other_expenses = total_expenses",
    "total_income - total_expenses = pbt",
    "pbt - current_tax - deferred_tax = pat",
    "pat + associates = pat_total",
    "oci_1 + oci_2 + oci_3 + oci_4 = oci_total",
    "pat_total + oci_total = tci",
    "pat_owners + pat_nci = pat_total",
    "oci_owners + oci_nci = oci_total",
    "tci_owners + tci_nci = tci",
]
BANK = [
    "int_a + int_b + int_c + int_d = interest",
    "oth_a + oth_b = other_income",
    "interest + other_income = total_income",
    "op_1 + op_2 + op_3 = opex",
    "op_1 + op_2 = opex",
    "int_expended + opex = total_exp",
    "total_income - total_exp = op_profit",
    "op_profit - provisions = pbt",
    "pbt - tax = pat",
    "pat_before_mi - minority = net_profit",
    "cf_pat + cf_tax = adj_0",
    "adj_total + wc_1 + wc_2 + wc_3 + wc_4 + wc_5 + wc_6 = wc_total",
    "inv_1 + inv_2 + inv_3 + inv_4 = inv_total",
    "wc_total + taxes_paid = cf_operating",
    " + ".join(f"liab_{i}" for i in range(1, 9)) + " = liab_total",
    " + ".join(f"asset_{i}" for i in range(1, 7)) + " = asset_total",
    " + ".join(f"adj_{i}" for i in range(9)) + " + adj_floating = adj_total",
]
TCS = [
    " + ".join(f"nca_{i}" for i in range(1, 14)) + " = nca_total",
    " + ".join(f"ca_{i}" for i in range(1, 11)) + " = ca_total",
    "nca_total + ca_total = total_assets",
]


def number(printed: str) -> Decimal:
    value = Decimal(printed.strip("()%").replace(",", ""))
    return -value if printed.startswith("(") else value


def main() -> None:
    pages: dict[tuple[str, str, str], dict[str, list[Decimal]]] = {}
    with (Path(__file__).parent / "truth.csv").open(encoding="utf-8") as file:
        for line in csv.DictReader(file):
            page = pages.setdefault((line["set"], line["file"], line["page"]), {})
            page[line["row"]] = [number(value) for value in line["values"].split()]
    for name, rows in pages.items():
        columns = max(len(values) for values in rows.values())
        checked: set[tuple[str, int]] = set()
        failed = 0
        for identity in PROFIT_AND_LOSS + BANK + TCS:
            left, total = identity.split(" = ")
            terms = left.replace("- ", "+ -").split(" + ")
            if total == "opex" and ("op_3" in rows) != ("op_3" in terms):
                continue
            if any(term.lstrip("-") not in rows for term in [*terms, total]):
                continue
            for i in range(columns):
                # A shorter row has a dash in the later columns.
                got = sum(
                    (-1 if term[0] == "-" else 1)
                    * (rows[term.lstrip("-")][i] if i < len(rows[term.lstrip("-")]) else 0)
                    for term in terms
                )
                difference = abs(got - rows[total][i])
                if difference > Decimal("0.02"):
                    failed += 1
                    print("  DOES NOT ADD UP", name, "column", i + 1, identity[:60], difference)
                else:
                    checked |= {(term.lstrip("-"), i) for term in [*terms, total]}
        count = sum(len(values) for values in rows.values())
        inside = sum((row, i) in checked for row in rows for i in range(len(rows[row])))
        print(
            f"{name[0]}: {name[1]} p{name[2]}: {count} numbers, {inside} in a sum that adds up, "
            f"{failed} sums fail"
        )


if __name__ == "__main__":
    main()
