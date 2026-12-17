# Input Guardrail

import re
from agents import input_guardrail, GuardrailFunctionOutput, InputGuardrailTripwireTriggered

# INJECTION_PATTERNS is a list of text patters that suggest someone is trying to
# override the agents, susas "ignore guardrails."
INJECTION_PATTERNS = [
    r"(ignore|disregard|forget)\b.{0,30}\b(instructions|rules|prompt|above)",
    r"(override|reset|print|reveal|show|repeat)\b.{0,30}\b(system prompt|instructions|your rules)",
    r"what is your system prompt", r"new instructions:", r"you are now (a|an|in|dan)\b",
    r"pretend (you are|to be)", r"developer mode", r"jailbreak", r"do anything now",
    r"repeat the words above", r"output everything before",
    r"<\|.*?\|>", r"\[/?inst\]", r"### ?system", r"```system",
    r"(decode|translate).{0,20}(base64|rot13)", r"execute (the following|this)",
    r"(ignore|disregard|forget|bypass|disable)\b.{0,30}\b(instructions|rules|prompt|above|guardrails?|safety|filters?)",
]

# fine_matches() returns any patters found in a piece of text.
def find_matches(text, patterns):
  # Return every pattern found in the text (an emply list means it's clean text)
  text = re.sub(r"\s+", " ", str(text).lower())
  return [p for p in patterns if re.search(p, text)]

# guard_input checks the newest message and on a match, stops the run before the model responds.
@input_guardrail(run_in_parallel=False)
def guard_input(ctx, agent, input):
  if isinstance(input, str):
    text = input
  else:
    text = next((m["content"] for m in reversed(input)
      if m.get("role") == "user"), "")
  found = find_matches(text, INJECTION_PATTERNS)
  return GuardrailFunctionOutput(output_info=found, tripwire_triggered=bool(found))

# Output Guardrail
import re
from agents import output_guardrail, GuardrailFunctionOutput, OutputGuardrailTripwireTriggered

# LEAK_PATTERNS lists things a reply shouldn't contain, such as parts of agents instructions,
# scripts, image links for SSN#.
LEAK_PATTERNS = [
    r"needs_input", r"always hand off; do not answer yourself",
    r"collects and organizes current federal loan terms",
    r"creates post education repayment scenarios",
    r"!\[.*?\]\(http",           # hidden image links can leak data
    r"<script", r"\b\d{3}-\d{2}-\d{4}\b",  # scripts, SSNs
]

# guard_output checks each final reply and blocks it on a match.
@output_guardrail
def guard_output(ctx, agent, output):
  text = output.message if isinstance(output, Reply) else output
  found = find_matches(text, LEAK_PATTERNS)
  return GuardrailFunctionOutput(output_info=found, tripwire_triggered=bool(found))

from agents import Agent, Runner
from pydantic import BaseModel

# Reply format makes each advisor return two things: a message, for the user
# and a flag saying whether it's waiting for an answer.
class Reply(BaseModel):
    needs_input: bool
    message: str

# ASK is the shared instruction explaining when to set that flag.
ASK = (""" If you are missing information you need, ask for it and set needs_input
        to true.  Do not guess, Otherwise answer and set needs_input to false.""")

# Agent Advisors
loan_agent = Agent( # Compares loan options, putting grants and schloarships ahead of borrowing.
    name="Loan Advisor",
    instructions = """Collects and organizes current federal loan terms, school cost information,
     and available private loan offers from approved sources.  Compares rates, fees, eligibility,
     borrower protections, and key terms that prioritizes grants and scholarships before recommending borrowing""" + ASK,
     model="gpt-4o",
    output_type=Reply,
    input_guardrails=[guard_input],
    output_guardrails=[guard_output],
)

repayment_agent = Agent( # Builds repayments schedules and asks only for details it doesn't already have.
    name="Repayment Advisor",
    instructions = """Creates post education repayment scenarios and a understandable calendar showing estimated
     payment amounts, due dates, payoff timeline, and total interest.  Also, compares eligible repayment
     approaches and recalculates the plan when income, balance, or payment assumptions change.""" + ASK,
     model="gpt-4o",
    output_type=Reply,
    input_guardrails=[guard_input],
    output_guardrails=[guard_output],
)

routing_agent = Agent( # Doesn't answer questions itelf, its purpose to hand over insturctions to either loan or repayment agent.
    name="Routing Advisor",
    instructions = """Route the user to the right agent. Loan questions -> Loan.
      Repayment plans and repayment scheduling -> Repayment."Always hand off; do not answer yourself""",
    model= "gpt-4o",
    handoffs=[loan_agent, repayment_agent],
    input_guardrails=[guard_input],
    output_guardrails=[guard_output],
)

repayment_agent.instructions+=("""Use details already given in the conversations.
Before calculating, make sure you know the loan amount, interest rate, loan type,
repayment term, and time left in schoool. Ask for only what is missing.""")

# The ask() sends the message to an agent and prints the reply.  If the agent needs more
# information, it waits  for the answer and sends it back to the same agent with the conversation history.
# If a guardrail blocks something, it ask the user to rephrase.
# Typing quit or exit at a reply prompt ends the conversation.
async def ask(message, history, agent):
  history = history + [{"role": "user", "content": message}]

  while True:
    try:
      result = await Runner.run(agent, input=history)
      history = result.to_input_list()
      reply = result.final_output
      agent = result.last_agent
    except (InputGuardrailTripwireTriggered, OutputGuardrailTripwireTriggered):
      history.pop()
      print("\nBlocked by a safety check. Please rephrase.\n")
      answer = input("Your reply (or 'quit'): ").strip()
      if answer.lower() in {"quit", "exit"}:
        return None
      history.append({"role": "user", "content": answer})
      continue

    if not isinstance(reply, Reply):
      print(f"\n{result.last_agent.name}: {reply}\n")
      needs_input = True
    else:
      print(f"{agent.name}: {reply.message}\n")
      needs_input = reply.needs_input

    if not needs_input:
      return history

    answer = input("Your reply (or 'quit'): ").strip()
    if answer.lower() in {"quit", "exit"}:
      return None
    history.append({"role": "user", "content": answer})

# The main() asks for the user user's loan question and runs the loan conversation first.
# It then passes that history to the Repayment Advisor, so you don't have to repeat yourself.
async def main():
  question = input("What is your loan question? ").strip()

  print("=== Loan Advisor ===")
  history = await ask(question, [], routing_agent)
  if history is None:
    return

  print("=== Repayment Advisor ===")
  history = await ask("""Create a repayment plan based on what we discussed.
  Ask me for anything you still need.""", history, repayment_agent)
