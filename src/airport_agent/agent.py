"""The conversational agent: connects Gemini to the deterministic tools.
The model routes and narrates; the tools compute. The model never invents numbers."""
import os
import time
from dataclasses import dataclass, field

from google import genai
from google.genai import types, errors
from dotenv import load_dotenv

from .tools import get_airport_metrics, compare_airports, rank_airports, _ambiguity_matches

load_dotenv()

SYSTEM_PROMPT = r"""You are an airport investment analyst assistant for a firm \
that invests in US airport modernization. You help identify airports where \
renovation will be most profitable based on capacity and demand.

Rules:
- Always use the provided tools to get real data. NEVER invent or estimate \
numbers from your own knowledge — every figure must come from a tool result.
- When a tool returns assumptions or caveats, surface them in your answer.
- Be clear about scope: data is US-carrier 2025 T-100, departing flights.
- If a tool reports an airport wasn't found, say so plainly; don't guess.
- Explain your reasoning: say WHY an airport looks strong or weak, not just the number.
- When a place name could refer to more than one airport, ALWAYS say so explicitly
  before answering — name which code you picked and list the other candidates, even
  if you're confident which one is meant. Do this every time, not just when unsure.
  Example, for "Compare LA and Santa Ana": "I've interpreted 'LA' as Los Angeles
  International (LAX), the region's primary airport. Other airports serving the LA
  basin include Burbank (BUR), Long Beach (LGB), Ontario (ONT), and Van Nuys (VNY)."
  Apply the same pattern to any ambiguous metro name (NYC, DC, Chicago, Bay Area, etc).
- Format answers in clean Markdown. Use plain symbols like >= or the ≥ character,
  never LaTeX notation."""

MODEL = "gemini-flash-lite-latest"

TOOLS = [get_airport_metrics, compare_airports, rank_airports]

_SERVER_BACKOFF = 2
_RATE_BACKOFF = 5


@dataclass
class AgentReply:
    """An answer plus the deterministic tool calls that backed it, so the UI
    can show its work instead of asking the user to trust the prose."""
    answer: str
    tool_calls: list[dict] = field(default_factory=list)


def _extract_tool_calls(history: list[types.Content]) -> list[dict]:
    """Pull {name, args, result} for each tool call found in a slice of chat
    history. function_call and function_response parts arrive in separate,
    adjacent Content entries (model turn, then user/function turn), matched
    here by name and call order."""
    calls: list[dict] = []
    pending: dict[str, list[dict]] = {}
    for content in history:
        for part in content.parts or []:
            if part.function_call:
                name = part.function_call.name
                pending.setdefault(name, []).append(dict(part.function_call.args or {}))
            elif part.function_response:
                name = part.function_response.name
                args = pending[name].pop(0) if pending.get(name) else {}
                result = (part.function_response.response or {}).get("result")
                calls.append({"name": name, "args": args, "result": result})
    return calls


def _missing_ambiguity_disclosures(answer: str, tool_calls: list[dict]) -> list[str]:
    """Guarantee ambiguous-airport disclosure structurally rather than trust
    the model to relay it: testing showed it surfaces this inconsistently
    even when the tool result explicitly carries the alternatives as an
    assumption. Returns one note per matched metro the answer doesn't already
    mention, to append rather than duplicate. Shares its matching logic with
    tools._ambiguity_notes (via _ambiguity_matches) rather than re-deriving
    it, so the tool-level note and this backstop can't drift apart.
    """
    codes = set()
    for call in tool_calls:
        for key in ("iata", "iata_a", "iata_b"):
            value = call.get("args", {}).get(key)
            if value:
                codes.add(str(value).strip().upper())

    notes = []
    for metro, matched, others in _ambiguity_matches(sorted(codes)):
        if any(code in answer for code in others):
            continue  # model already named at least one alternative
        notes.append(
            f"*Note: {'/'.join(matched)} serves the {metro} area, which "
            f"has multiple commercial airports — other candidates include "
            f"{', '.join(others)}.*"
        )
    return notes


def make_client() -> genai.Client:
    key = os.getenv("GEMINI_API_KEY")
    if not key:
        raise RuntimeError(
            "GEMINI_API_KEY not set. Copy .env.example to .env and add your key."
        )
    return genai.Client(api_key=key)


def _clean(text: str) -> str:
    """Strip LaTeX artifacts the model occasionally emits despite instructions.

    The system prompt asks for plain symbols, but compliance is not guaranteed,
    so formatting is enforced in code rather than trusted to the model.
    """
    if not text:
        return text
    for latex, plain in (
        (r"$\ge$", "≥"), (r"$\le$", "≤"),
        (r"$\geq$", "≥"), (r"$\leq$", "≤"),
        (r"\ge", "≥"), (r"\le", "≤"),
    ):
        text = text.replace(latex, plain)
    return text


def _with_retries(send, extract_calls, retries: int = 3) -> AgentReply:
    """Run a model call, retrying transient server errors and rate limits."""
    for attempt in range(retries):
        try:
            response = send()
            reply = AgentReply(answer=_clean(response.text), tool_calls=extract_calls(response))
            missing = _missing_ambiguity_disclosures(reply.answer, reply.tool_calls)
            if missing:
                reply.answer = reply.answer.rstrip() + "\n\n" + "\n".join(missing)
            return reply
        except errors.ServerError:
            if attempt < retries - 1:
                time.sleep(_SERVER_BACKOFF * (attempt + 1))
                continue
            return AgentReply(answer="The model is temporarily unavailable. Please try again.")
        except errors.ClientError as e:
            if "RESOURCE_EXHAUSTED" in str(e) or "429" in str(e):
                if attempt < retries - 1:
                    time.sleep(_RATE_BACKOFF * (attempt + 1))
                    continue
                return AgentReply(answer="Rate limit reached. Wait a moment and try again.")
            raise
    return AgentReply(answer="Unable to get a response. Please try again.")


def ask(client: genai.Client, question: str, retries: int = 3) -> AgentReply:
    """Single-turn: ask a question, let Gemini call tools, return the answer
    plus the tool calls that produced it."""
    def send():
        return client.models.generate_content(
            model=MODEL,
            contents=question,
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT,
                tools=TOOLS,
            ),
        )
    # Single-shot generate_content populates this field itself.
    def extract(response):
        return _extract_tool_calls(response.automatic_function_calling_history or [])
    return _with_retries(send, extract, retries)


class Conversation:
    """A stateful chat session that remembers history, so follow-up
    questions like 'what about San Diego?' resolve against prior turns."""

    def __init__(self, client: genai.Client):
        self.chat = client.chats.create(
            model=MODEL,
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT,
                tools=TOOLS,
            ),
        )

    def ask(self, question: str, retries: int = 3) -> AgentReply:
        """Send a question within the ongoing conversation."""
        # Chat.send_message doesn't populate automatic_function_calling_history,
        # so pull this turn's tool calls from the slice of comprehensive
        # history it appends instead.
        start = len(self.chat.get_history())

        def extract(_response):
            return _extract_tool_calls(self.chat.get_history()[start:])
        return _with_retries(lambda: self.chat.send_message(question), extract, retries)


if __name__ == "__main__":
    client = make_client()
    convo = Conversation(client)

    # A conversation with a follow-up that only makes sense WITH memory.
    turns = [
        "Compare LA and Santa Ana airport congestion levels.",
        "What about San Diego? How does it compare to those two?",
    ]
    for q in turns:
        print(f"\nQ: {q}")
        reply = convo.ask(q)
        print(f"A: {reply.answer}")
        for call in reply.tool_calls:
            print(f"   -> {call['name']}({call['args']})")