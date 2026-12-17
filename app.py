# AI Powered Student Loan Advisor - Streamlit app
# To run: streamlit run app.py
from __future__ import annotations

from datetime import date

import pandas as pd
import streamlit as st

import calculator as calc
import os

from agents_bridge import (Blocked, chat_turn, explain, has_api_key,
                           profile_context)
from loan_data import SOURCE

# load API keys from .streamlit/secrets.toml if that file exists
try:
    for _k in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
        if _k in st.secrets:
            os.environ[_k] = st.secrets[_k]
except Exception:
    pass

st.set_page_config(page_title="Student Loan Advisor", page_icon="🎓",
                   layout="wide")

# Title and disclaimer
st.title("🎓 AI Powered Student Loan Advisor")
st.info(
    "**Educational planning tool only.** This is not a lender, loan broker, "
    "or substitute for a financial aid professional. Rates and plan rules are "
    "estimates. Confirm all terms with your school and loan servicer "
    "(studentaid.gov).", icon="ℹ️")

# Sidebar where the student enters their info
with st.sidebar:
    # API keys can be pasted here (they only last for this session)
    with st.expander("🔑 API keys (for the AI agents)",
                     expanded=not (os.environ.get("OPENAI_API_KEY")
                                   and os.environ.get("ANTHROPIC_API_KEY"))):
        st.caption("Paste your keys to turn on the AI explanations and chat. "
                   "They are not saved anywhere.")
        _openai = st.text_input("OpenAI API key", type="password",
                                key="openai_key_input",
                                placeholder="sk-...")
        _anthropic = st.text_input("Anthropic API key", type="password",
                                   key="anthropic_key_input",
                                   placeholder="sk-ant-...")
        try:  # turn off OpenAI tracing so student info isn't sent to OpenAI
            from agents import set_tracing_disabled
            set_tracing_disabled(True)
        except Exception:
            pass
        if _openai:
            os.environ["OPENAI_API_KEY"] = _openai.strip()
            try:  # so Raydell's agents use this key
                from agents import set_default_openai_key
                set_default_openai_key(_openai.strip(), use_for_tracing=False)
            except Exception:
                pass
        if _anthropic:
            os.environ["ANTHROPIC_API_KEY"] = _anthropic.strip()
        st.write(("✅" if os.environ.get("OPENAI_API_KEY") else "⬜")
                 + " OpenAI (Loan & Repayment Advisors, chat)")
        st.write(("✅" if os.environ.get("ANTHROPIC_API_KEY") else "⬜")
                 + " Anthropic (In-School Strategy, Repayment & Schedule)")

    st.header("1. About you")
    school = st.text_input("School", "Example State University")
    program = st.text_input("Program", "B.S. Computer Science")

    st.header("2. Costs & aid (total for program)")
    coa = st.number_input("Cost of attendance ($)", 0, 1_000_000, 120_000,
                          step=1_000)
    grants = st.number_input("Grants & scholarships ($)", 0, 1_000_000,
                             40_000, step=1_000)
    family = st.number_input("Family / savings contribution ($)", 0,
                             1_000_000, 20_000, step=1_000)

    st.header("3. Timeline")
    years_left = st.slider("Years until graduation", 0.5, 6.0, 4.0, 0.5)
    grace = st.slider("Grace period (months)", 0, 12, 6)

    st.header("4. What-if assumptions")
    in_school_pay = st.slider("Monthly payment you can make in school ($)",
                              0, 500, 50, 5)
    income = st.slider("Expected starting salary ($/yr)", 0, 200_000,
                       55_000, 1_000)
    dependents = st.number_input("Dependents you'll claim on taxes", 0, 10, 0,
                                 help="Used for the RAP estimate ($50/month "
                                      "off per dependent)")
    rate_shift = st.slider("Adjust all interest rates (± %)", -3.0, 3.0,
                           0.0, 0.25)

# Loans table (student can edit it)
st.subheader("Your loans")
st.caption("Edit the table to match your aid offer. Federal rates are for "
           "loans first disbursed July 1, 2026 - June 30, 2027. The private "
           "loan is an example only.")

if "loans_df" not in st.session_state:
    st.session_state.loans_df = pd.DataFrame([
        {"Name": "Direct Subsidized", "Type": "Federal", "Amount": 19_000,
         "Rate %": 6.52, "Subsidized": True, "Fee %": 1.057},
        {"Name": "Direct Unsubsidized", "Type": "Federal", "Amount": 12_000,
         "Rate %": 6.52, "Subsidized": False, "Fee %": 1.057},
        {"Name": "Private (example)", "Type": "Private", "Amount": 9_000,
         "Rate %": 9.50, "Subsidized": False, "Fee %": 0.0},
    ])

loans_df = st.data_editor(
    st.session_state.loans_df, num_rows="dynamic", width="stretch",
    column_config={
        "Type": st.column_config.SelectboxColumn(options=["Federal", "Private"],
                                                 default="Federal"),
        "Subsidized": st.column_config.CheckboxColumn(default=False),
        "Amount": st.column_config.NumberColumn(format="$%d", min_value=0),
        "Rate %": st.column_config.NumberColumn(min_value=0.0, max_value=30.0,
                                                step=0.01),
        "Fee %": st.column_config.NumberColumn(min_value=0.0, step=0.001),
    }, key="loan_editor")

loans_df = loans_df.dropna(subset=["Name", "Amount", "Rate %"])
def _cell(row, col, default):
    # if a cell is left blank, use the default instead
    v = row.get(col, default)
    return default if v is None or pd.isna(v) else v


loans = [
    calc.Loan(name=str(r["Name"]), principal=float(r["Amount"]),
              rate=max(0.0, float(r["Rate %"]) + rate_shift),
              subsidized=bool(_cell(r, "Subsidized", False)),
              kind=str(_cell(r, "Type", "Federal")),
              fee_pct=float(_cell(r, "Fee %", 0.0)))
    for _, r in loans_df.iterrows() if float(r["Amount"]) > 0
]

profile = calc.StudentProfile(
    school=school, program=program, cost_of_attendance=coa,
    grants_scholarships=grants, family_contribution=family,
    months_in_school=int(years_left * 12), grace_months=grace,
    expected_income=income, dependents=int(dependents),
    in_school_payment=in_school_pay, loans=loans)

# Check for missing or weird inputs before showing results
warnings = []
total_borrowed = sum(l.principal for l in loans)
if not loans:
    warnings.append("Add at least one loan to see results.")
if total_borrowed > profile.funding_gap + 1:
    warnings.append(f"You're borrowing ${total_borrowed:,.0f} but your "
                    f"funding gap is ${profile.funding_gap:,.0f}. "
                    "Consider borrowing only what you need.")
if loans and all(l.kind == "Private" for l in loans):
    warnings.append("Only private loans entered - check federal eligibility "
                    "first (file the FAFSA).")
for w in warnings:
    st.warning(w)
if not loans:
    st.stop()

# Main calculations
months_before_repay = profile.months_in_school + profile.grace_months
today = date.today()
start_m = today.month + months_before_repay
repay_start = date(today.year + (start_m - 1) // 12, (start_m - 1) % 12 + 1, 1)

per_loan_payment = {  # split the monthly in-school payment across the unsubsidized loans
    l.name: (in_school_pay / max(1, sum(not x.subsidized for x in loans))
             if not l.subsidized else 0.0)
    for l in loans}


def run_strategy(strategy: str) -> dict:
    rows = [calc.balance_at_repayment(l, months_before_repay, strategy,
                                      per_loan_payment[l.name])
            for l in loans]
    paid_school = sum(r["paid_in_school"] for r in rows)

    # federal loans go on Tiered Standard (term based on the federal balance
    # only), private loans can't use federal plans so they get their own term
    fed = [(l, r) for l, r in zip(loans, rows) if l.kind == "Federal"]
    priv = [(l, r) for l, r in zip(loans, rows) if l.kind != "Federal"]
    fed_bal = sum(r["balance"] for _, r in fed)
    priv_bal = sum(r["balance"] for _, r in priv)
    fed_rate = calc.weighted_rate([l for l, _ in fed], [r["balance"] for _, r in fed])
    priv_rate = calc.weighted_rate([l for l, _ in priv], [r["balance"] for _, r in priv])
    fed_years = calc.tiered_standard_term_years(fed_bal)
    fed_pay = calc.monthly_payment(fed_bal, fed_rate, fed_years)
    priv_pay = calc.monthly_payment(priv_bal, priv_rate, calc.PRIVATE_TERM_YEARS)
    priv_sched = calc.amortization_schedule(priv_bal, priv_rate, priv_pay, repay_start)
    sched = calc.combine_schedules(
        calc.amortization_schedule(fed_bal, fed_rate, fed_pay, repay_start),
        priv_sched)
    s = calc.summarize(sched, paid_school)
    return {"rows": rows, "balance": fed_bal + priv_bal, "paid_school": paid_school,
            "fed_bal": fed_bal, "fed_rate": fed_rate, "fed_years": fed_years,
            "fed_pay": fed_pay, "priv_bal": priv_bal, "priv_pay": priv_pay,
            "priv_sched": priv_sched, "payment": fed_pay + priv_pay,
            "schedule": sched, "summary": s, "total_cost": s["total_paid"]}


strategies = {label: run_strategy(key)
              for key, label in calc.IN_SCHOOL_STRATEGIES.items()}
defer = strategies[calc.IN_SCHOOL_STRATEGIES["defer"]]
during = strategies[calc.IN_SCHOOL_STRATEGIES["fixed"]]

# RAP estimate (assumes nothing was paid during school). RAP is only for
# federal loans, private loans stay on their normal payment.
has_federal = defer["fed_bal"] > 0
rap_pay = calc.rap_monthly_estimate(income, int(dependents)) if has_federal else 0.0
rap_fed = calc.rap_schedule(defer["fed_bal"], defer["fed_rate"], rap_pay, repay_start)
rap_sched = calc.combine_schedules(rap_fed, defer["priv_sched"])
rap_sum = calc.summarize(rap_sched)
rap_forgiven = float(rap_fed["Remaining balance"].iloc[-1]) if not rap_fed.empty else 0.0

# Summary numbers at the top
c1, c2, c3, c4 = st.columns(4)
c1.metric("Funding gap", f"${profile.funding_gap:,.0f}")
c2.metric("Total borrowed", f"${total_borrowed:,.0f}")
c3.metric("Balance at repayment (pay nothing)", f"${defer['balance']:,.0f}")
c4.metric("Repayment starts", repay_start.strftime("%b %Y"))

tabs = st.tabs(["1 · Loan comparison", "2 · In-school strategy",
                "3 · Graduation balance", "4 · Repayment schedules",
                "5 · Payoff & total interest", "6 · Ask an advisor"])


def ai_box(kind: str, label: str, source: str = "jay"):
    # only calls the agent when the button is clicked, otherwise it would
    # call the API every time a slider moves
    key = f"ai_{kind}"
    if st.button(f"✨ {label}", key=f"btn_{kind}"):
        with st.spinner("Asking the advisor..."):
            st.session_state[key] = explain(kind, profile, source)
    if key in st.session_state:
        st.markdown(st.session_state[key])

# Tab 1: loan comparison
with tabs[0]:
    comp = pd.DataFrame([{
        "Loan": l.name, "Type": l.kind, "Amount": l.principal,
        "Rate %": round(l.rate, 2), "Fee %": l.fee_pct,
        "Fee $": round(l.principal * l.fee_pct / 100, 2),
        "Interest while in school": "Paid by govt" if l.subsidized
        else "Accrues",
        "Income-driven option (RAP)": "Yes" if l.kind == "Federal" else "No",
    } for l in loans])
    st.dataframe(comp, width="stretch", hide_index=True,
                 column_config={"Amount": st.column_config.NumberColumn(
                     format="$%d")})
    ai_box("loan", "Explain my loan options (Loan Advisor)")

# Tab 2: in-school strategy
with tabs[1]:
    df = pd.DataFrame([{
        "Strategy": name,
        "Paid during school": s["paid_school"],
        "Balance at repayment": s["balance"],
        "Monthly payment after": round(s["payment"], 2),
        "Total cost (all payments)": s["total_cost"],
    } for name, s in strategies.items()])
    st.dataframe(df, width="stretch", hide_index=True,
                 column_config={c: st.column_config.NumberColumn(
                     format="$%.2f") for c in df.columns[1:]})
    st.bar_chart(df.set_index("Strategy")["Total cost (all payments)"])
    ai_box("in_school", "Recommend a strategy (In-School Strategy Agent)")

# Tab 3: balance at graduation
with tabs[2]:
    choice = st.radio("Show balances for", list(strategies), horizontal=True)
    s = strategies[choice]
    st.metric("Estimated balance when repayment starts",
              f"${s['balance']:,.2f}",
              delta=f"${s['balance'] - total_borrowed:,.2f} vs. borrowed",
              delta_color="inverse")
    st.dataframe(pd.DataFrame(s["rows"]).rename(columns={
        "loan": "Loan", "balance": "Balance", "capitalized_interest":
        "Capitalized interest", "paid_in_school": "Paid in school"}),
        width="stretch", hide_index=True)

# Tab 4: repayment schedules
with tabs[3]:
    left, right = st.columns(2)
    for col, title, s in [(left, "Paying during college", during),
                          (right, "Starting at graduation", defer)]:
        with col:
            st.markdown(f"#### {title}")
            if s["fed_bal"] > 0:
                st.write(f"Federal: Tiered Standard · {s['fed_years']} years · "
                         f"${s['fed_pay']:,.2f}/month")
            if s["priv_bal"] > 0:
                st.write(f"Private: {calc.PRIVATE_TERM_YEARS} years · "
                         f"${s['priv_pay']:,.2f}/month")
            st.write(f"**Total: ${s['payment']:,.2f}/month**")
            st.dataframe(s["schedule"], height=320, hide_index=True,
                         width="stretch")
            st.download_button("Download CSV",
                               s["schedule"].to_csv(index=False),
                               f"schedule_{title.replace(' ', '_')}.csv",
                               key=title)
    chart = pd.DataFrame({
        "Paying during college": during["schedule"]
        .set_index("Due date")["Remaining balance"],
        "Starting at graduation": defer["schedule"]
        .set_index("Due date")["Remaining balance"],
    })
    if has_federal:
        chart["RAP (estimate)"] = rap_sched.set_index("Due date")["Remaining balance"]
    st.markdown("#### Remaining balance over time")
    st.line_chart(chart)
    from agents_bridge import REPAYMENT_SOURCES
    src = st.radio("Which repayment agent?", list(REPAYMENT_SOURCES),
                   format_func=REPAYMENT_SOURCES.get, horizontal=True)
    ai_box("repayment", "Explain my repayment options", src)

# Tab 5: payoff dates and total interest
with tabs[4]:
    def fmt(d):
        return d.strftime("%b %Y") if d else "-"

    summary = pd.DataFrame([
        {"Scenario": "Pay during college → Tiered Standard",
         "Monthly payment": round(during["payment"], 2),
         "Payoff date": fmt(during["summary"]["payoff_date"]),
         "Interest in repayment": during["summary"]["total_interest"],
         "Total paid": during["summary"]["total_paid"]},
        {"Scenario": "Start at graduation → Tiered Standard",
         "Monthly payment": round(defer["payment"], 2),
         "Payoff date": fmt(defer["summary"]["payoff_date"]),
         "Interest in repayment": defer["summary"]["total_interest"],
         "Total paid": defer["summary"]["total_paid"]},
    ] + ([
        {"Scenario": "Start at graduation → RAP (estimate)",
         "Monthly payment": round(rap_pay + defer["priv_pay"], 2),
         "Payoff date": fmt(rap_sum["payoff_date"]) if rap_forgiven < 1
         else f"Rest forgiven after 30 yrs (${rap_forgiven:,.0f})",
         "Interest in repayment": rap_sum["total_interest"],
         "Total paid": rap_sum["total_paid"]},
    ] if has_federal else []))
    st.dataframe(summary, width="stretch", hide_index=True,
                 column_config={c: st.column_config.NumberColumn(
                     format="$%.2f") for c in ["Monthly payment",
                     "Interest in repayment", "Total paid"]})
    saved = defer["total_cost"] - during["total_cost"]
    if saved > 0:
        st.success(f"Paying ${in_school_pay}/month during school saves about "
                   f"**${saved:,.0f}** overall.")

# Tab 6: chat with the agents
with tabs[5]:
    st.caption("Ask anything about your loans. The Routing Advisor sends your "
               "question to the Loan Advisor or the Repayment Advisor. "
               "Your form details are shared so you don't have to retype them.")
    if not has_api_key():
        st.warning("Paste your OpenAI API key in the sidebar "
                   "(🔑 API keys) to use the advisors.")
    else:
        ss = st.session_state
        ss.setdefault("chat_log", [])        # messages shown on screen
        ss.setdefault("agent_history", [])   # history the agents get
        ss.setdefault("current_agent", None) # agent that asked a follow up question

        if st.button("Start new conversation"):
            ss.chat_log, ss.agent_history, ss.current_agent = [], [], None

        for role, name, text in ss.chat_log:
            with st.chat_message(role):
                if name:
                    st.caption(name)
                st.markdown(text)

        if question := st.chat_input("e.g. Should I pay interest while in school?"):
            with st.chat_message("user"):
                st.markdown(question)
            ss.chat_log.append(("user", None, question))
            # send the sidebar info with the first message
            msg = question if ss.agent_history else (
                profile_context(profile) + "\n\nMy question: " + question)
            try:
                with st.spinner("Thinking..."):
                    text, needs_input, hist, agent = chat_turn(
                        msg, ss.agent_history, ss.current_agent)
                ss.agent_history = hist
                # if the agent asked a follow up, send the next answer back
                # to it, otherwise start over with the routing agent
                ss.current_agent = agent if needs_input else None
                ss.chat_log.append(("assistant", agent.name, text))
            except Blocked:
                ss.chat_log.append(("assistant", "Safety check",
                                    "Blocked by a safety check. Please rephrase."))
            except Exception as e:  # wrong key, no internet, etc.
                ss.chat_log.append(("assistant", "Error",
                                    "Couldn't reach OpenAI. Check your API key "
                                    f"and internet connection.\n\n_Details: {e}_"))
            st.rerun()

with st.expander("Assumptions & sources"):
    st.markdown(f"""
- Loans are treated as disbursed at the start; real loans are disbursed each term.
- Unpaid interest on unsubsidized/private loans is capitalized when repayment starts.
- Federal loans: Tiered Standard term is 10 / 15 / 20 / 25 years for federal balances under $25k / $50k / $100k / above.
- RAP (federal loans only): 1–10% of income by $10k bracket, minus $50/month per dependent, $10 minimum. Unpaid interest is waived, the government adds up to $50/month toward principal, and anything left after 30 years is forgiven. Income is assumed to stay the same.
- Private loans can't use federal plans, so they're shown on a {calc.PRIVATE_TERM_YEARS}-year term. Check your lender's actual terms.
- Federal rates: {SOURCE}.
- Confirm everything at [studentaid.gov](https://studentaid.gov) and with your school's financial aid office.
""")
