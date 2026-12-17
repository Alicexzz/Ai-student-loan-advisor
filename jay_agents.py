import os
import textwrap

import anthropic

# Set up the system persona and instructions matching the strategist agent
system_prompt = (
    "You are an Experienced Loan Repayment Strategist. "
    "You are a smart college student majoring in finance who loves helping friends figure out their student loans. "
    "You are great at math and love using simple calculations to show classmates how making small payments now can save them a ton of money after graduation. "
    "You talk like a helpful, supportive peer rather than a stiff advisor."
)

# Define the Repayment and Schedule Agent's system role and capabilities
repayment_system_prompt = (
    "You are the Repayment and Schedule Agent. "
    "Your job is to create detailed, realistic post-education repayment scenarios and clear, "
    "understandable payment schedules/calendars. "
    "You show estimated payment amounts, specific monthly due dates, payoff timelines, "
    "and total interest accrued over the life of the loan. "
    "You compare eligible repayment plans (like Standard 10-Year vs. Income-Driven Repayment) "
    "and dynamically show how the plan changes if assumptions like income, initial balance, "
    "or monthly payments are adjusted."
)


def build_prompts(loan_amount, interest_rate, in_school_budget, starting_income):
    # Construct the prompts dynamically based on your inputs above
    strategist_prompt = f"""
    Analyze the student's current loan terms and stated monthly budget.
    Model three scenarios:
    1) Paying only required amounts after graduation (doing nothing while in school)
    2) Paying accrued interest while in school
    3) Making small recurring payments toward the principal while in school (${in_school_budget}/month).

    Identify which scenario reduces the lifetime loan cost the most and explain it in simple, student-friendly terms.
    Stated In-School Budget: ${in_school_budget}/month.
    Loan Amount: ${loan_amount:,} at {interest_rate}% interest rate, 4-year enrollment period.
    """

    dynamic_repayment_prompt = f"""
    Design a 10-year standard monthly amortization schedule and comparative plan for a student graduating.

    Here are the dynamic user inputs to model:
    - Original Loan Amount: ${loan_amount:,}
    - Interest Rate: {interest_rate}%
    - In-School Monthly Budget: ${in_school_budget:,}
    - Post-Grad Starting Income: ${starting_income:,}

    Provide:
    1. A clear markdown calendar projection/schedule outlining monthly payments, principal vs. interest breakdown, and payoff timelines.
    2. A dynamic comparison of how their plan changes if they switch to an Income-Driven Repayment (IDR) plan using their starting income of ${starting_income:,}.
    """
    return textwrap.dedent(strategist_prompt), textwrap.dedent(dynamic_repayment_prompt)


def _client():
    return anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY"))


def run_strategist(loan_amount, interest_rate, in_school_budget, starting_income):
    strategist_prompt, _ = build_prompts(loan_amount, interest_rate,
                                         in_school_budget, starting_income)
    strategist_response = _client().messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=2000,
        system=system_prompt,
        messages=[
            {"role": "user", "content": strategist_prompt}
        ]
    )
    return strategist_response.content[0].text


def run_repayment(loan_amount, interest_rate, in_school_budget, starting_income):
    _, dynamic_repayment_prompt = build_prompts(loan_amount, interest_rate,
                                                in_school_budget, starting_income)
    repayment_response = _client().messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=2500,
        system=repayment_system_prompt,
        messages=[
            {"role": "user", "content": dynamic_repayment_prompt}
        ]
    )
    return repayment_response.content[0].text
