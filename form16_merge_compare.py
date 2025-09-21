# Combine 1–2 Form 16 PDFs and compare Old vs New regimes (AY 2025-26).
# Auto-detects Professional Tax (Sec 16(iii)) and Standard Deduction (Sec 16(ia).
# Handles: HRA (auto/manual/calc), home-loan (self/let), extra 80C/80CCC.
# Works with paths containing spaces/parentheses. Text PDFs only (not scans).

import pdfplumber, re, os, sys

# ---------- Config: AY 2025-26 slabs ----------
CESS = 0.04
OLD_SLABS = [
    {"upto": 250000,  "rate": 0.00},
    {"upto": 500000,  "rate": 0.05},
    {"upto": 1000000, "rate": 0.20},
    {"upto": 10**9,   "rate": 0.30},
]
NEW_SLABS = [
    {"upto": 300000,  "rate": 0.00},
    {"upto": 700000,  "rate": 0.05},
    {"upto": 1000000, "rate": 0.10},
    {"upto": 1200000, "rate": 0.15},
    {"upto": 1500000, "rate": 0.20},
    {"upto": 10**9,   "rate": 0.30},
]
STD_DEDUCTION = 50000.0        # allowed in BOTH regimes
PT_CAP = 2500.0                # max allowed for the year

# ---------- Helpers ----------
def clean_amt(x: str) -> float:
    if not x:
        return 0.0
    x = re.sub(r"[^\d.-]", "", str(x))
    try:
        return float(x)
    except:
        return 0.0

def find_amount(text: str, labels, default: float = 0.0, window: int = 160) -> float:
    """
    Return the FIRST currency-looking number (₹/Rs) shortly AFTER the label.
    Fall back to first large plain number. Avoids grabbing list numbers like '3.'.
    """
    for lbl in labels:
        m = re.search(lbl, text, re.I)
        if not m:
            continue
        seg = text[m.end(): m.end() + window]

        m1 = re.search(r"(?:₹|Rs\.?)\s*([0-9][\d,]*(?:\.\d{1,2})?)", seg, re.I)
        if m1:
            return clean_amt(m1.group(1))

        m2 = re.search(r"\b([0-9][\d,]{3,}(?:\.\d{1,2})?)\b", seg)
        if m2:
            return clean_amt(m2.group(1))
    return default

def compute_tax_for_slabs(income: float, slabs) -> float:
    tax, last = 0.0, 0.0
    for s in slabs:
        upto, rate = s["upto"], s["rate"]
        taxable = max(0.0, min(income, upto) - last)
        tax += taxable * rate
        last = upto
        if income <= upto:
            break
    return round(tax * (1 + CESS), 2)

def calc_hra_exemption(basic_da_m, hra_recv_m, rent_m, is_metro, months=12) -> float:
    """
    HRA exemption = min(
        HRA received,
        50% (metro) / 40% (non-metro) of Salary (basic+DA),
        Rent paid − 10% of Salary (basic+DA)
    ), for the eligible months.
    Also normalizes if annual figures are accidentally entered (>200k treated as annual).
    """
    def _norm(v): return v/12.0 if v > 200000 else v
    basic_da_m, hra_recv_m, rent_m = _norm(basic_da_m), _norm(hra_recv_m), _norm(rent_m)
    try:
        months = int(months)
    except:
        months = 12
    if months < 1 or months > 12:
        print("Months must be between 1 and 12 — using 12.")
        months = 12
    sal = basic_da_m * months
    hra_recv = hra_recv_m * months
    pct = 0.50 if is_metro else 0.40
    cond2 = pct * sal
    cond3 = max(0.0, (rent_m * months) - 0.10 * sal)
    return max(0.0, min(hra_recv, cond2, cond3))

def read_paths():
    # If paths passed as separate CLI args, keep them as-is.
    if len(sys.argv) > 1:
        parts = sys.argv[1:]
    else:
        raw = input("Enter 1 or 2 Form 16 PDF paths (comma-separated): ").strip()
        parts = [p.strip() for p in raw.split(",") if p.strip()]
    return [p.strip().strip('"').strip("'") for p in parts[:2]]

def clamp_months(m):
    try:
        m = int(m)
    except:
        return 12
    if m < 1 or m > 12:
        print("Months must be between 1 and 12 — using 12.")
        return 12
    return m

def extract_from_pdf(path: str):
    """Extract key fields from a single Form 16 (text PDF)."""
    with pdfplumber.open(path) as pdf:
        pages = [p.extract_text() or "" for p in pdf.pages]
    full = "\n".join(pages)
    oneline = re.sub(r"\s+", " ", full)
    if len(oneline) < 200:
        raise ValueError("Looks like a scanned PDF (no embedded text).")

    salary_17_1 = find_amount(full, [
        r"Salary\s+as\s+per\s+provisions.*17\(1\)",
        r"sec\.*17\(1\)"
    ])
    income_salaries = find_amount(full, [
        r'Income chargeable under the head\s*"Salaries"',
        r"Income chargeable under the head.*Salaries"
    ])
    std_deduction = find_amount(full, [
        r"Standard deduction.*16\(ia\)",
        r"Standard deduction"
    ])
    professional_tax = find_amount(full, [
        r"Tax on Employment.*16\(iii\)",
        r"Professional\s*Tax",
        r"tax on employment",
        r"\bPT\b.*16\(iii\)"
    ])
    sec16_total = find_amount(full, [
        r"Total amount of deductions under section 16",
        r"5\.\s*Total amount of deductions.*16"
    ])
    ch6a_agg = find_amount(full, [
        r"Aggregate of deductible amount.*Chapter VI-A",
        r"Total deduction under Chapter VI-A",
        r"Chapter VI-A total"
    ])
    taxable_income_reported = find_amount(full, [r"Total taxable income", r"12\.\s*Total taxable income"])
    tds_total = find_amount(full, [r"Total tax paid", r"tax deducted from salary", r"Total tax deducted"])

    # Sec-10 bits
    hra_exempt_from_pdf = find_amount(full, [
        r"House rent allowance.*10\(13A\)", r"House rent allowance", r"HRA.*10\(13A\)"
    ])
    ltc_exempt = find_amount(full, [r"Travel concession", r"10\(5\)"])
    sec10_total_from_pdf = find_amount(full, [
        r"Total amount of exemption claimed under section 10",
        r"Total amount of exemption claimed"
    ])

    # Infer Sec-10 total from identity: IncomeSalaries ≈ Salary17(1) − Sec10 − Sec16
    sec10_inferred = 0.0
    if salary_17_1 and income_salaries:
        sec16_for_infer = sec16_total if sec16_total else (std_deduction + professional_tax)
        sec10_inferred = max(0.0, salary_17_1 - sec16_for_infer - income_salaries)

    return {
        "salary_17_1": salary_17_1,
        "income_salaries": income_salaries,
        "std_deduction": std_deduction,
        "professional_tax": professional_tax,
        "sec16_total": sec16_total if sec16_total is not None else 0.0,
        "ch6a_agg": ch6a_agg if ch6a_agg is not None else 0.0,
        "taxable_income_reported": taxable_income_reported,
        "tds_total": tds_total,
        "hra_exempt_from_pdf": hra_exempt_from_pdf,
        "ltc_exempt": ltc_exempt,
        "sec10_total_from_pdf": sec10_total_from_pdf,
        "sec10_inferred": sec10_inferred,
    }

# ---------- Main ----------
def main():
    paths = read_paths()
    if not paths:
        print("No file paths provided.")
        return
    for p in paths:
        if not os.path.isfile(p):
            print(f"File not found: {p}")
            return

    rows = []
    for p in paths:
        try:
            rows.append(extract_from_pdf(p))
        except Exception as e:
            print(f"{os.path.basename(p)} → {e}")
            return

    # Combine basic sums
    sum_salary17 = sum(r["salary_17_1"] for r in rows)
    sum_income_salaries = sum(r["income_salaries"] for r in rows)
    sum_ch6a = sum(r["ch6a_agg"] for r in rows)
    sum_tds = sum(r["tds_total"] for r in rows)
    sum_std_detected = sum(r["std_deduction"] for r in rows)
    sum_pt_detected = sum(r["professional_tax"] for r in rows)

    # ---- Sec-10 total (prefer inferred) ----
    sec10_inferred_total = sum(r["sec10_inferred"] for r in rows)
    sec10_pdf_total = sum(r["sec10_total_from_pdf"] for r in rows)
    sec10_total = sec10_inferred_total if sec10_inferred_total > 0 else sec10_pdf_total

    # ---- HRA/LTC refinement for the whole year ----
    print("\nHRA handling for the YEAR:")
    print("  1) Auto  – keep Sec-10 as inferred from PDFs")
    print("  2) Manual – enter HRA exemption total (and optionally LTC)")
    print("  3) Calculate – compute HRA from basic/HRA/rent/city for full year")
    choice = (input("Choose 1/2/3 [1]: ").strip() or "1")

    ltc_extra = 0.0
    if choice == "2":
        try:
            hra_manual = float(input("Enter total HRA exemption for the year (₹): ").replace(",", "") or 0)
        except:
            hra_manual = 0.0
        try:
            ltc_extra = float(input("Enter LTC exemption for the year (₹) [0]: ").replace(",", "") or 0)
        except:
            ltc_extra = 0.0
        sec10_total = hra_manual + ltc_extra
    elif choice == "3":
        try:
            basic_da_m = float(input("Monthly Basic + DA (₹): ").replace(",", ""))
            hra_recv_m = float(input("Monthly HRA received (₹): ").replace(",", ""))
            rent_m     = float(input("Monthly rent paid (₹): ").replace(",", ""))
            metro_inp  = (input("Metro? (y/n) [n]: ").strip().lower() or "n")
            months_inp = input("Months eligible [12]: ").strip() or "12"
            months     = clamp_months(months_inp)
            hra_calc   = calc_hra_exemption(basic_da_m, hra_recv_m, rent_m, metro_inp == "y", months)
            print(f"Computed HRA exemption for the year: ₹{hra_calc:,.2f}")
            try:
                ltc_extra = float(input("Enter LTC exemption for the year (₹) [0]: ").replace(",", "") or 0)
            except:
                ltc_extra = 0.0
            sec10_total = hra_calc + ltc_extra
        except Exception:
            print("HRA calculation input error — using inferred Sec-10.")

    # ---- Professional Tax (auto; prompt only if zero) ----
    pt_auto_total = min(PT_CAP, max(0.0, sum_pt_detected))
    if pt_auto_total > 0:
        pt_total = pt_auto_total   # auto-accept detected PT
        print(f"\nDetected Professional Tax from PDFs: ₹{pt_total:,.2f} (capped at ₹{PT_CAP:,.0f})")
    else:
        try:
            pt_total = float(input("\nTotal Professional Tax paid across employers (₹) [0]: ").replace(",", "") or 0)
        except:
            pt_total = 0.0
        pt_total = min(PT_CAP, max(0.0, pt_total))

    # ---- Home loan ----
    prop_mode = (input("\nProperty type? (self/let) [self]: ").strip().lower() or "self")
    try:
        hl_interest = float(input("Home-loan interest for the FY (₹): ").replace(",", "") or 0)
    except:
        hl_interest = 0.0

    rent_annual = municipal_tax = 0.0
    if prop_mode == "let":
        try:
            rent_annual   = float(input("Annual rent received (₹): ").replace(",", "") or 0)
            municipal_tax = float(input("Municipal taxes paid (₹): ").replace(",", "") or 0)
        except:
            rent_annual = municipal_tax = 0.0

    # ---- Extra Chapter VI-A (old only) ----
    try:
        extra_80c_80ccc = float(input("\nExtra 80C+80CCC (NOT in these Form 16s) (₹) [0]: ").replace(",", "") or 0)
    except:
        extra_80c_80ccc = 0.0
    extra_80c_80ccc = min(150000.0, max(0.0, extra_80c_80ccc))

    # ---- OLD regime taxable ----
    # Old salary component for the YEAR:
    # = Σ Salary u/s 17(1) − Sec-10 total − (Std Deduction 50k + PT total)
    salary_old_component = max(0.0, sum_salary17 - sec10_total - (STD_DEDUCTION + pt_total))

    # House property under OLD:
    if prop_mode == "self":
        hp_old = -min(200000.0, hl_interest)  # set-off cap
    else:
        nav = max(0.0, rent_annual - municipal_tax)
        hp_old = nav - 0.30 * nav - hl_interest
        hp_old = max(hp_old, -200000.0)

    gross_total_old = salary_old_component + hp_old
    taxable_old = max(0.0, gross_total_old - sum_ch6a - extra_80c_80ccc)

    # ---- NEW regime taxable ----
    # New allows ONLY standard deduction (no PT, no Sec-10). HP loss not set off.
    salary_new_component = max(0.0, sum_salary17 - STD_DEDUCTION)

    if prop_mode == "self":
        hp_new = 0.0
    else:
        nav = max(0.0, rent_annual - municipal_tax)
        hp_new = nav - 0.30 * nav - hl_interest
        hp_new = max(0.0, hp_new)  # loss cannot be set off

    taxable_new = max(0.0, salary_new_component + hp_new)

    # ---- Taxes ----
    tax_old = compute_tax_for_slabs(taxable_old, OLD_SLABS)
    tax_new = compute_tax_for_slabs(taxable_new, NEW_SLABS)
    better  = "Old Regime" if tax_old < tax_new else "New Regime"
    diff    = abs(tax_old - tax_new)

    # ---- Output ----
    fmt = lambda x: f"₹{x:,.2f}"
    print("\n=== Combined from PDFs ===")
    print(f"Σ Salary u/s 17(1):           {fmt(sum_salary17)}")
    print(f"Σ Income under 'Salaries':    {fmt(sum_income_salaries)}")
    print(f"Σ Std Deduction detected:     {fmt(sum_std_detected)}  (used once: {fmt(STD_DEDUCTION)})")
    print(f"Σ Professional Tax detected:  {fmt(sum_pt_detected)}  (used: {fmt(pt_total)})")
    print(f"Σ Chapter VI-A (from F16s):   {fmt(sum_ch6a)}")
    print(f"Σ TDS:                        {fmt(sum_tds)}")

    print("\n=== Your inputs / derived ===")
    print(f"Sec-10 total used (HRA+LTC):  {fmt(sec10_total)}")
    print(f"Home-loan interest:           {fmt(hl_interest)}  | Property: {prop_mode}")
    if prop_mode == "let":
        print(f"  Rent: {fmt(rent_annual)}  | Municipal tax: {fmt(municipal_tax)}")
    print(f"Extra 80C+80CCC (old only):   {fmt(extra_80c_80ccc)}")

    print("\n=== Computation bases ===")
    print(f"OLD: Salary {fmt(salary_old_component)} + HP {fmt(hp_old)} - Ch.VI-A {fmt(sum_ch6a)} - Extra {fmt(extra_80c_80ccc)}")
    print(f"NEW: Salary {fmt(salary_new_component)} + HP {fmt(hp_new)}")

    print("\n=== Tax (incl 4% cess) ===")
    print(f"Old Regime tax: {fmt(tax_old)}")
    print(f"New Regime tax: {fmt(tax_new)}")
    print(f"Recommended: {better}  |  Difference: {fmt(diff)}")
    print("\n(Info) Compare with Σ TDS to estimate refund/payable.")
    print("If any PDF is scanned (no text), use an OCR workflow and re-run.")

if __name__ == "__main__":
    main()
