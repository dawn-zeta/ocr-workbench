from dataclasses import dataclass
from typing import Protocol, Sequence

QTY_SCALE = 10_000
RATE_SCALE = 10_000
DEFAULT_FORMULA_ID = "standard"


class FormulaNotFoundError(Exception):
    pass


@dataclass(slots=True)
class LineAmounts:
    net_cents: int
    tax_cents: int
    gross_cents: int


class AccountingFormula(Protocol):
    id: str
    label: str

    def calculate_line(
        self,
        amount_mode: str,
        amount_cents: int,
        rate_scaled: int,
    ) -> LineAmounts: ...


class StandardTaxFormula:
    id = DEFAULT_FORMULA_ID
    label = "标准税费核算"

    def calculate_line(
        self,
        amount_mode: str,
        amount_cents: int,
        rate_scaled: int,
    ) -> LineAmounts:
        if amount_mode == "exclusive":
            net_cents = amount_cents
            tax_cents = round_half_up_div(amount_cents * rate_scaled, RATE_SCALE)
            return LineAmounts(net_cents=net_cents, tax_cents=tax_cents, gross_cents=net_cents + tax_cents)

        gross_cents = amount_cents
        net_cents = round_half_up_div(gross_cents * RATE_SCALE, RATE_SCALE + rate_scaled)
        return LineAmounts(net_cents=net_cents, tax_cents=gross_cents - net_cents, gross_cents=gross_cents)


FORMULA_REGISTRY: dict[str, AccountingFormula] = {
    DEFAULT_FORMULA_ID: StandardTaxFormula(),
}


def get_formula(formula_id: str | None) -> AccountingFormula:
    key = (formula_id or "").strip() or DEFAULT_FORMULA_ID
    formula = FORMULA_REGISTRY.get(key)
    if formula is None:
        raise FormulaNotFoundError(f"不支持的核算公式：{key}")
    return formula


def round_half_up_div(numerator: int, denominator: int) -> int:
    if denominator <= 0:
        return 0
    negative = numerator < 0
    abs_num = -numerator if negative else numerator
    quotient, remainder = divmod(abs_num, denominator)
    rounded = quotient + (1 if remainder * 2 >= denominator else 0)
    return -rounded if negative else rounded


def parse_scaled(raw: str, scale: int) -> int | None:
    text = raw.strip().replace(",", "")
    if not text:
        return None
    parts = text.split(".")
    if len(parts) > 2 or not parts[0].isdigit():
        return None
    if len(parts) == 2 and (not parts[1] or not parts[1].isdigit()):
        return None
    int_part = parts[0]
    frac_part = parts[1] if len(parts) == 2 else ""
    base = 10**scale
    padded = (frac_part + "0" * scale)[:scale]
    scaled = int(int_part or "0") * base + int(padded or "0")
    if len(frac_part) > scale and frac_part[scale] >= "5":
        scaled += 1
    return scaled


def parse_qty_scaled(raw: str) -> int | None:
    return parse_scaled(raw, 4)


def parse_price_cents(raw: str) -> int | None:
    return parse_scaled(raw, 2)


def parse_rate_scaled(raw: str) -> int | None:
    scaled = parse_scaled(raw, 4)
    if scaled is None or scaled > RATE_SCALE:
        return None
    return scaled


@dataclass(slots=True)
class LineInput:
    name: str
    qty: str
    unit_price: str
    tax_rate: str
    recognized_amount: int | None = None
    diff_confirmed: bool = False


@dataclass(slots=True)
class LineCalc:
    amount_cents: int | None
    net_cents: int | None
    tax_cents: int | None
    gross_cents: int | None
    missing_fields: list[str]
    diff_cents: int | None
    diff_pending: bool


@dataclass(slots=True)
class DocumentCalc:
    lines: list[LineCalc]
    subtotal_cents: int
    tax_cents: int
    total_cents: int
    missing_count: int
    row_diff_pending_count: int
    total_diff_cents: int | None
    total_diff_pending: bool
    issue_count: int

    def issue_summary(self) -> str:
        parts: list[str] = []
        diff_count = self.row_diff_pending_count + (1 if self.total_diff_pending else 0)
        if diff_count:
            parts.append(f"{diff_count} 处差异待确认")
        if self.missing_count:
            parts.append(f"{self.missing_count} 项必填为空")
        return "、".join(parts)


def calculate_line(item: LineInput, amount_mode: str, formula_id: str = DEFAULT_FORMULA_ID) -> LineCalc:
    formula = get_formula(formula_id)
    missing_fields: list[str] = []
    if not item.name.strip():
        missing_fields.append("品名")

    qty_scaled = parse_qty_scaled(item.qty)
    if qty_scaled is None or qty_scaled <= 0:
        missing_fields.append("数量")

    price_cents = parse_price_cents(item.unit_price)
    if price_cents is None:
        missing_fields.append("单价")

    rate_scaled = parse_rate_scaled(item.tax_rate)
    if rate_scaled is None:
        missing_fields.append("税率")

    amount_cents: int | None = None
    net_cents: int | None = None
    tax_cents: int | None = None
    gross_cents: int | None = None

    if qty_scaled is not None and qty_scaled > 0 and price_cents is not None:
        amount_cents = round_half_up_div(qty_scaled * price_cents, QTY_SCALE)
        amounts = formula.calculate_line(amount_mode, amount_cents, rate_scaled or 0)
        net_cents = amounts.net_cents
        tax_cents = amounts.tax_cents
        gross_cents = amounts.gross_cents

    recognized = item.recognized_amount
    diff_cents = amount_cents - recognized if recognized is not None and amount_cents is not None else None
    diff_pending = diff_cents is not None and diff_cents != 0 and not item.diff_confirmed

    return LineCalc(
        amount_cents=amount_cents,
        net_cents=net_cents,
        tax_cents=tax_cents,
        gross_cents=gross_cents,
        missing_fields=missing_fields,
        diff_cents=diff_cents,
        diff_pending=diff_pending,
    )


def calculate_document(
    items: Sequence[LineInput],
    amount_mode: str,
    recognized_total: int | None,
    total_diff_confirmed: bool,
    formula_id: str = DEFAULT_FORMULA_ID,
) -> DocumentCalc:
    get_formula(formula_id)
    lines: list[LineCalc] = []
    subtotal_cents = 0
    tax_cents = 0
    total_cents = 0
    missing_count = 0
    row_diff_pending_count = 0

    for item in items:
        line = calculate_line(item, amount_mode, formula_id)
        lines.append(line)
        missing_count += len(line.missing_fields)
        if line.diff_pending:
            row_diff_pending_count += 1
        if line.net_cents is not None and line.tax_cents is not None and line.gross_cents is not None:
            subtotal_cents += line.net_cents
            tax_cents += line.tax_cents
            total_cents += line.gross_cents

    total_diff_cents = total_cents - recognized_total if recognized_total is not None else None
    total_diff_pending = (
        total_diff_cents is not None and total_diff_cents != 0 and not total_diff_confirmed
    )

    return DocumentCalc(
        lines=lines,
        subtotal_cents=subtotal_cents,
        tax_cents=tax_cents,
        total_cents=total_cents,
        missing_count=missing_count,
        row_diff_pending_count=row_diff_pending_count,
        total_diff_cents=total_diff_cents,
        total_diff_pending=total_diff_pending,
        issue_count=missing_count + row_diff_pending_count + (1 if total_diff_pending else 0),
    )
