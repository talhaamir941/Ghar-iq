"""Money formatting shared by templates and models (no imports, so no circular problems)."""


def format_pkr(value):
    """1500000 -> 'PKR 15 Lakh', 25000000 -> 'PKR 2.5 Crore'."""
    v = int(value)
    for size, name in ((10_000_000, "Crore"), (100_000, "Lakh")):
        if v >= size:
            return f"PKR {v / size:.2f}".rstrip("0").rstrip(".") + f" {name}"
    return f"PKR {v:,}"
