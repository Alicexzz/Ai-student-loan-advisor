# Connects the Streamlit app to Raydell's agents (raydell_agents.py) and
# Jay's agents (jay_agents.py).
# If there's no API key the app still works, it just shows simple
# placeholder text instead of the AI answers.
from __future__ import annotations

import os

from calculator import StudentProfile


def has_api_key() -> bool:
    # OpenAI key is for Raydell's agents
    return bool(os.environ.get("OPENAI_API_KEY"))


def has_anthropic_key() -> bool:
    # Anthropic key is for Jay's agents
    return bool(os.environ.get("ANTHROPIC_API_KEY"))


def jay_inputs(profile: StudentProfile) -> dict:
    # Jay's agents take these 4 inputs, so I pull them from the sidebar
    total = sum(l.principal for l in profile.loans)
    rate = (sum(l.principal * l.rate for l in profile.loans) / total) if total else 0
    return {"loan_amount": round(total), "interest_rate": round(rate, 2),
            "in_school_budget": round(profile.in_school_payment),
            "starting_income": round(profile.expected_income)}


class Blocked(Exception):
    # raised when one of Raydell's guardrails blocks a message
    pass


def _agents():
    import raydell_agents as ta
    return ta


def chat_turn(message: str, history: list, agent=None):
    # Same idea as the ask() loop in Raydell's notebook, but one message at a
    # time so it works with the Streamlit chat instead of input().
    ta = _agents()
    agent = agent or ta.routing_agent
    history = history + [{"role": "user", "content": message}]
    try:
        result = ta.Runner.run_sync(agent, input=history)
    except (ta.InputGuardrailTripwireTriggered, ta.OutputGuardrailTripwireTriggered):
        raise Blocked()
    reply = result.final_output
    if isinstance(reply, ta.Reply):
        text, needs_input = reply.message, reply.needs_input
    else:
        text, needs_input = str(reply), True
    return text, needs_input, result.to_input_list(), result.last_agent


def profile_context(profile: StudentProfile) -> str:
    # Turns the sidebar info into text so the agents don't ask for it again
    loans = "; ".join(
        f"{l.name} ({l.kind}, {'subsidized' if l.subsidized else 'unsubsidized'}) "
        f"${l.principal:,.0f} at {l.rate:.2f}%" for l in profile.loans) or "none"
    return (
        "My details:\n"
        f"- School: {profile.school}; program: {profile.program}\n"
        f"- Cost of attendance: ${profile.cost_of_attendance:,.0f}; grants and "
        f"scholarships: ${profile.grants_scholarships:,.0f}; family "
        f"contribution: ${profile.family_contribution:,.0f}; funding gap: "
        f"${profile.funding_gap:,.0f}\n"
        f"- Months left in school: {profile.months_in_school}; grace period: "
        f"{profile.grace_months} months\n"
        f"- I can pay ${profile.in_school_payment:,.0f}/month while in school\n"
        f"- Expected salary: ${profile.expected_income:,.0f}/yr; dependents: "
        f"{profile.dependents}\n"
        f"- Loans: {loans}")


PROMPTS = {
    "loan": "Compare my loan options in plain language.",
    "repayment": "Explain my repayment options after graduation.",
}

PLACEHOLDERS = {
    "loan": "Grants and scholarships should be used first; federal loans "
            "usually come before private loans because of borrower protections.",
    "in_school": "Paying at least the interest while in school keeps unpaid "
                 "interest from being added to your balance.\n\n"
                 "",
    "repayment": "Tiered Standard gives a fixed payment and payoff date. RAP "
                 "ties the payment to income.",
}


REPAYMENT_SOURCES = {
    "jay": "Repayment and Schedule Agent (Claude)",
    "openai": "Repayment Advisor (OpenAI)",
}


def explain(kind: str, profile: StudentProfile, source: str = "jay") -> str:
    # kind is "loan", "in_school" or "repayment"
    # source is only for repayment since Jay and Raydell both made one
    # Jay's agents (Claude)
    if kind == "in_school" or (kind == "repayment" and source == "jay"):
        if not has_anthropic_key():
            return (PLACEHOLDERS[kind] + "\n\n_Paste an Anthropic API key in the sidebar to "
                    "get an AI explanation._")
        import jay_agents
        run = jay_agents.run_strategist if kind == "in_school" else jay_agents.run_repayment
        try:
            return run(**jay_inputs(profile))
        except Exception as e:  # show the error instead of crashing
            return f"Error from the Anthropic API: {e}"

    # Raydell's agents (OpenAI)
    if not has_api_key():
        return (PLACEHOLDERS[kind] + "\n\n_Paste an OpenAI API key in the sidebar to get AI "
                "explanations._")
    ta = _agents()
    agent = {"loan": ta.loan_agent, "repayment": ta.repayment_agent}[kind]
    try:
        text, _, _, _ = chat_turn(profile_context(profile) + "\n\n" + PROMPTS[kind], [], agent)
    except Blocked:
        return "Blocked by a safety check."
    except Exception as e:
        return f"Error from the OpenAI API: {e}"
    return text
