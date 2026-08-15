"""FastAPI backend: exposes the conversational agent over HTTP for the React UI."""
import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from .agent import make_client, Conversation

logger = logging.getLogger(__name__)

app = FastAPI(title="Airport Investment Intelligence Agent")

# Allow the React dev server (localhost:5173) to call this API.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://localhost:3000"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Single shared conversation for all requests — no per-session state yet.
_client = make_client()
_conversation = Conversation(_client)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)


class ToolCall(BaseModel):
    name: str
    args: dict
    result: dict | None = None


class ChatResponse(BaseModel):
    answer: str
    tool_calls: list[ToolCall] = []


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.post("/chat", response_model=ChatResponse)
def chat(req: ChatRequest) -> ChatResponse:
    try:
        reply = _conversation.ask(req.message)
    except Exception:
        # agent.py already retries transient Gemini errors; anything reaching
        # here is unexpected, so fail into a message instead of a bare 500.
        logger.exception("Unhandled error answering chat request")
        return ChatResponse(answer="Something went wrong answering that. Please try again.")
    return ChatResponse(answer=reply.answer, tool_calls=reply.tool_calls)