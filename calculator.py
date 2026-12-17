# All the loan math for the app. No AI here, just Python, so the numbers
# are the same every time.
# Money is in dollars and rates are yearly percentages (6.52 means 6.52%).
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

import math

import pandas as pd

# private loans can't use the federal plans, so I assume a normal 10 year term
PRIVATE_TERM_YEARS = 10


# Data the app passes around (loan info and the student's info)
@dataclass
class Loan:
    name: str
    principal: float           # how much was borrowed
    rate: float                # yearly rate in %, ex. 6.52
    subsidized: bool = False   # govt covers interest while in school
    kind: str = "Federal"      # "Federal" or "Private"
    fee_pct: float = 0.0       # loan fee in %


@dataclass
class StudentProfile:
    school: str
    program: str
    cost_of_attendance: float
    grants_scholarships: float
    family_contribution: float
    months_in_school: int
    grace_months: int
    expected_income: float
    dependents: int            # dependents claimed on taxes (used for RAP)
    in_school_payment: float   # what they can pay per month in school
    loans: list[Loan] = field(default_factory=list)

    @property
    def funding_gap(self) -> float:
        return max(0.0, self.cost_of_attendance - self.grants_scholarships
                   - self.family_contribution)


# While in school
IN_SCHOOL_STRATEGIES = {
    "defer": "Pay nothing while in school",
    "interest_only": "Pay the interest only",
    "fixed": "Pay a fixed monthly amount",
}


def balance_at_repayment(loan: Loan, months: int, strategy: str,
                         monthly_payment: float = 0.0) -> dict:
    # Goes month by month through school + the grace period. Any interest
    # that isn't paid gets added to the balance when repayment starts.
    # To keep it simple I treat the whole loan as given out on day one.
    r = loan.rate / 100 / 12
    principal = loan.principal
    unpaid_interest = 0.0
    paid = 0.0

    for _ in range(months):
        interest = 0.0 if loan.subsidized else principal * r
        if strategy == "defer":
            unpaid_interest += interest
        elif strategy == "interest_only":
            paid += interest
        elif strategy == "fixed":
            pay = monthly_payment
            to_interest = min(pay, interest)
            unpaid_interest += interest - to_interest
            to_principal = min(pay - to_interest, principal)
            principal -= to_principal
            paid += to_interest + to_principal

    return {
        "loan": loan.name,
        "balance": round(principal + unpaid_interest, 2),
        "capitalized_interest": round(unpaid_interest, 2),
        "paid_in_school": round(paid, 2),
    }


# After graduation
def tiered_standard_term_years(total_balance: float) -> int:
    # Tiered Standard plan (new loans from July 2026): the more you owe,
    # the longer the repayment period.
    if total_balance < 25_000:
        return 10
    if total_balance < 50_000:
        return 15
    if total_balance < 100_000:
        return 20
    return 25


def monthly_payment(balance: float, rate: float, years: int) -> float:
    n = years * 12
    r = rate / 100 / 12
    if balance <= 0:
        return 0.0
    if r == 0:
        return balance / n
    return balance * r / (1 - (1 + r) ** -n)


def rap_monthly_estimate(income: float, dependents: int) -> float:
    # RAP payment: $10,001-20,000 pays 1% of income, $20,001-30,000 pays 2%,
    # and so on up to 10% over $100,000. $10,000 or less pays the $10 minimum.
    # Then $50/month comes off per dependent, but never below $10.
    if income <= 10_000:
        pct = 0.0
    else:
        pct = min(10, math.ceil(income / 10_000) - 1) / 100
    monthly = income * pct / 12 - 50 * max(0, dependents)
    return round(max(10.0, monthly), 2)


def rap_schedule(balance: float, rate: float, payment: float, start: date,
                 max_months: int = 360) -> pd.DataFrame:
    # RAP schedule with its two extra rules:
    # 1. if the payment doesn't cover the interest, the rest of the interest
    #    is waived (so the balance never grows)
    # 2. if the payment lowers the principal by less than $50, the govt adds
    #    enough to bring it up to $50 (but not more than the payment itself)
    # Whatever is left after 30 years (360 payments) is forgiven.
    r = rate / 100 / 12
    rows = []
    y, m = start.year, start.month
    for i in range(1, max_months + 1):
        if balance <= 0.005:
            break
        interest = balance * r
        pay = min(payment, balance + interest)
        interest_paid = min(pay, interest)
        principal_paid = pay - interest_paid
        match = 0.0
        if principal_paid < 50:
            match = max(0.0, min(50.0, pay) - principal_paid)
        match = min(match, balance - principal_paid)
        balance -= principal_paid + match
        rows.append({
            "Month #": i,
            "Due date": date(y, m, 1),
            "Payment": round(pay, 2),
            "Interest": round(interest_paid, 2),
            "Principal": round(principal_paid, 2),
            "Govt match": round(match, 2),
            "Remaining balance": round(max(balance, 0), 2),
        })
        m += 1
        if m > 12:
            m, y = 1, y + 1
    return pd.DataFrame(rows)


def combine_schedules(*schedules: pd.DataFrame) -> pd.DataFrame:
    # Adds federal and private schedules together month by month
    parts = [s for s in schedules if not s.empty]
    if not parts:
        return pd.DataFrame(columns=["Month #", "Due date", "Payment",
                                     "Interest", "Principal",
                                     "Remaining balance"])
    longest = max(parts, key=len)
    out = longest[["Month #", "Due date"]].copy()
    for col in ["Payment", "Interest", "Principal", "Govt match",
                "Remaining balance"]:
        total = sum(s[col].reindex(range(len(longest)), fill_value=0)
                    if col in s else 0 for s in parts)
        if col == "Govt match" and not any(col in s for s in parts):
            continue
        out[col] = total.round(2) if hasattr(total, "round") else total
    return out


def amortization_schedule(balance: float, rate: float, payment: float,
                          start: date, max_months: int = 360) -> pd.DataFrame:
    # Builds the month by month payment table. Stops when the loan is paid
    # off or after max_months.
    r = rate / 100 / 12
    rows = []
    y, m = start.year, start.month
    for i in range(1, max_months + 1):
        if balance <= 0.005:
            break
        interest = balance * r
        pay = min(payment, balance + interest)
        principal_part = pay - interest
        # if the payment is less than the interest (can happen with RAP),
        # I just keep the balance from growing instead of modeling RAP's
        # interest help
        if principal_part < 0:
            principal_part = 0.0
        balance = balance - principal_part
        rows.append({
            "Month #": i,
            "Due date": date(y, m, 1),
            "Payment": round(pay, 2),
            "Interest": round(interest if pay >= interest else pay, 2),
            "Principal": round(principal_part, 2),
            "Remaining balance": round(max(balance, 0), 2),
        })
        m += 1
        if m > 12:
            m, y = 1, y + 1
    return pd.DataFrame(rows)


def summarize(schedule: pd.DataFrame, paid_in_school: float = 0.0) -> dict:
    if schedule.empty:
        return {"months": 0, "payoff_date": None, "total_interest": 0,
                "total_paid": paid_in_school, "remaining": 0}
    return {
        "months": int(len(schedule)),
        "payoff_date": schedule["Due date"].iloc[-1],
        "total_interest": round(float(schedule["Interest"].sum()), 2),
        "total_paid": round(float(schedule["Payment"].sum()) + paid_in_school, 2),
        "remaining": float(schedule["Remaining balance"].iloc[-1]),
    }


def weighted_rate(loans: list[Loan], balances: list[float]) -> float:
    total = sum(balances)
    if total == 0:
        return 0.0
    return sum(l.rate * b for l, b in zip(loans, balances)) / total
