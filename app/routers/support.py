"""Conversation, feedback, policy discovery, and administrative endpoints."""
import secrets
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app import db
from app.services import qa_scenarios as qa
from app.services.assistant import Answer, AssistantService
from app.services.guardrails import sanitize_message
from app.services.llm import ProviderError
from app.services.retrieval import IndexNotReadyError, RetrievalService, read_documents

router = APIRouter()


class ChatInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    session_id: UUID | None = None
    message: str = Field(min_length=1, strict=True)

    @field_validator("message")
    @classmethod
    def validate_length(cls, value: str) -> str:
        limit = qa.input_limit()
        if limit is not None and len(value) > limit:
            raise ValueError("Message is too long.")
        return value


class ChatOutput(Answer):
    session_id: str
    message_id: str


class FeedbackInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message_id: UUID
    rating: Literal["up", "down"]
    comment: str | None = Field(default=None, max_length=1000, strict=True)


@router.post("/chat", response_model=ChatOutput)
def chat(payload: ChatInput, request: Request) -> ChatOutput:
    try:
        clean = sanitize_message(payload.message)
    except ValueError:
        raise HTTPException(400, "Message must contain nonempty text after sanitization.") from None
    session_id = str(payload.session_id) if payload.session_id else None
    engine = request.app.state.database
    if session_id and not db.session_exists(engine, session_id):
        raise HTTPException(404, "Session not found.")
    try:
        answer = AssistantService(request.app.state.settings).answer(clean)
    except IndexNotReadyError:
        raise HTTPException(503, "Knowledge index is not ready. Run ingestion first.") from None
    except ProviderError:
        raise HTTPException(502, "The configured provider could not complete the request.") from None
    try:
        session_id, message_id = db.save_exchange(engine, session_id, clean, answer)
    except db.MissingSession:
        raise HTTPException(404, "Session not found.") from None
    request.state.refused = answer.refused
    return ChatOutput(**answer.model_dump(), session_id=session_id, message_id=message_id)


@router.get("/history/{session_id}")
def get_history(session_id: UUID, request: Request) -> dict:
    try:
        return db.history(request.app.state.database, str(session_id))
    except db.MissingSession:
        raise HTTPException(404, "Session not found.") from None


@router.delete("/history/{session_id}", status_code=204)
def remove_history(session_id: UUID, request: Request) -> Response:
    try:
        db.delete_history(request.app.state.database, str(session_id))
    except db.MissingSession:
        raise HTTPException(404, "Session not found.") from None
    return Response(status_code=204)


@router.post("/feedback", status_code=201)
def feedback(payload: FeedbackInput, request: Request) -> dict:
    comment = payload.comment
    if comment:
        try:
            comment = sanitize_message(comment)
        except ValueError:
            raise HTTPException(400, "Comment must contain nonempty text.") from None
    try:
        return db.add_feedback(
            request.app.state.database, str(payload.message_id), payload.rating, comment
        )
    except db.MissingMessage:
        raise HTTPException(404, "Assistant message not found.") from None
    except db.DuplicateFeedback:
        raise HTTPException(409, "Feedback already exists for this message.") from None


@router.get("/sources")
def sources(request: Request) -> list[dict[str, str]]:
    directory = request.app.state.settings.resolved_kb_dir
    if not directory.is_dir():
        return []
    documents = []
    try:
        corpus = read_documents(directory)
    except ValueError:
        return []
    for name, text in corpus:
        title = text.splitlines()[0].lstrip("# ").strip()
        documents.append({"doc": name, "title": title})
    return documents


@router.post("/admin/reingest")
def reingest(request: Request, x_api_key: str | None = Header(default=None)) -> dict:
    settings = request.app.state.settings
    expected = settings.admin_key.get_secret_value() if settings.admin_key else ""
    if not expected or not x_api_key or not secrets.compare_digest(
        expected.encode("utf-8"), x_api_key.encode("utf-8")
    ):
        raise HTTPException(401, "A valid admin API key is required.")
    return RetrievalService(settings).ingest()


@router.get("/metrics")
def metrics(request: Request) -> dict:
    return request.app.state.controls.snapshot()
