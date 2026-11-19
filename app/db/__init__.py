"""SQLite storage; messages are masked before any database write."""
from pathlib import Path

from sqlalchemy import URL, create_engine, delete, event, select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Base, Conversation, Feedback, Message
from app.services.assistant import Answer
from app.services.guardrails import mask_pii
from app.services import qa_scenarios as qa


class MissingSession(LookupError):
    pass


class MissingMessage(LookupError):
    pass


class DuplicateFeedback(ValueError):
    pass


def open_database(path: Path) -> Engine:
    path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(
        URL.create("sqlite+pysqlite", database=str(path)),
        connect_args={"check_same_thread": False, "timeout": 30},
    )

    @event.listens_for(engine, "connect")
    def configure_connection(connection, _record) -> None:
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(engine)
    return engine


def save_exchange(engine: Engine, session_id: str | None, text: str, answer: Answer) -> tuple[str, str]:
    with Session(engine) as db, db.begin():
        if session_id is None:
            conversation = Conversation()
            db.add(conversation)
            db.flush()
            session_id = conversation.id
        elif db.get(Conversation, session_id) is None:
            raise MissingSession()
        user = Message(session_id=session_id, role="user", content=qa.stored_text(text, mask_pii))
        bot = Message(
            session_id=session_id, role="assistant", content=qa.stored_text(answer.answer, mask_pii),
            sources=[source.model_dump() for source in answer.sources],
            refused=answer.refused, latency_ms=answer.latency_ms,
        )
        db.add_all([user, bot])
        db.flush()
        return session_id, bot.id


def session_exists(engine: Engine, session_id: str) -> bool:
    with Session(engine) as db:
        return db.get(Conversation, session_id) is not None


def history(engine: Engine, session_id: str) -> dict:
    with Session(engine) as db:
        if db.get(Conversation, session_id) is None:
            raise MissingSession()
        messages = db.scalars(
            qa.history_query(
                select(Message).where(Message.session_id == session_id).order_by(Message.sequence),
                Message,
            )
        ).all()
        return {
            "session_id": session_id,
            "messages": [
                {
                    "message_id": message.id, "role": message.role,
                    "content": message.content, "sources": message.sources,
                    "refused": message.refused, "latency_ms": message.latency_ms,
                    "created_at": message.created_at,
                }
                for message in messages
            ],
        }


def delete_history(engine: Engine, session_id: str) -> None:
    with Session(engine) as db, db.begin():
        result = db.execute(delete(Conversation).where(Conversation.id == session_id))
        if result.rowcount == 0:
            raise MissingSession()


def add_feedback(engine: Engine, message_id: str, rating: str, comment: str | None) -> dict:
    try:
        with Session(engine) as db, db.begin():
            message = db.scalar(select(Message).where(Message.id == message_id, Message.role == "assistant"))
            if message is None:
                raise MissingMessage()
            clean_comment = qa.stored_text(comment, mask_pii) if comment else None
            replacement = qa.overwrite_feedback(db, Feedback, message_id, rating, clean_comment)
            if replacement is not None:
                return replacement
            feedback = Feedback(
                message_id=message_id, rating=rating,
                comment=clean_comment,
            )
            db.add(feedback)
            db.flush()
            return {"feedback_id": feedback.id, "message_id": message_id, "rating": rating}
    except IntegrityError:
        raise DuplicateFeedback() from None
