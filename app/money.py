from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext


MAX_AMOUNT_KOPEKS = 100_000_000_000  # 1 000 000 000,00 ₽ per unit/expense (prevents SQLite int64 overflow)
MAX_QUANTITY = 1_000_000


def parse_rubles_to_kopeks(
    value: str | int | Decimal,
    *,
    allow_negative: bool = False,
    max_kopeks: int | None = MAX_AMOUNT_KOPEKS,
) -> int:
    if isinstance(value, bool) or not isinstance(value, (str, int, Decimal)):
        raise ValueError("Укажите сумму строкой, целым числом или Decimal")
    try:
        amount = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError("Некорректная сумма") from exc
    if not amount.is_finite() or amount.as_tuple().exponent < -2:
        raise ValueError("Сумма должна иметь не более двух знаков после запятой")
    if amount < 0 and not allow_negative:
        raise ValueError("Сумма не может быть отрицательной")
    numerator, denominator = amount.as_integer_ratio()
    kopeks = numerator * 100 // denominator
    if max_kopeks is not None and abs(kopeks) > max_kopeks:
        raise ValueError(f"Сумма превышает допустимый предел ({format_rubles(max_kopeks)})")
    return kopeks


def kopeks_to_decimal(kopeks: int) -> Decimal:
    with localcontext() as context:
        context.prec = max(context.prec, len(str(abs(kopeks))))
        return Decimal(kopeks).scaleb(-2)


def format_rubles(kopeks: int) -> str:
    rubles, remainder = divmod(abs(kopeks), 100)
    sign = "-" if kopeks < 0 else ""
    whole = f"{rubles:,}".replace(",", " ")
    fraction = f",{remainder:02d}" if remainder else ""
    return f"{sign}{whole}{fraction} ₽"


def calc_margin_percent(profit_kopeks: int, revenue_kopeks: int) -> Decimal | None:
    if revenue_kopeks == 0:
        return None
    with localcontext() as context:
        context.prec = max(context.prec, len(str(abs(profit_kopeks))) + len(str(abs(revenue_kopeks))) + 5)
        return (Decimal(profit_kopeks) * Decimal(100) / Decimal(revenue_kopeks)).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )


def format_percent(value: Decimal | None) -> str:
    return "—" if value is None else f"{value:.2f}%".replace(".", ",")
