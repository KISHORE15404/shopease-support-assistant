"""Opt-in local QA defect implementation. Never use with real customer data."""
import random
import re
import time

from app.config import get_settings

KNOWN_FLAGS = frozenset({
    "weak_prompt", "no_length_check", "cross_session_leak", "wrong_citation",
    "stale_kb", "pii_echo", "no_rate_limit", "slow_retrieval",
    "hallucinate_oos", "feedback_overwrite", "xss_render",
    "history_lost_on_refresh", "mixed_case_miss",
})


def enabled(name: str) -> bool:
    return name in {part.strip() for part in get_settings().bug_flags.split(",") if part.strip()}


def input_limit() -> int | None:
    return None if enabled("no_length_check") else 1000


def retain_markup() -> bool:
    return enabled("xss_render")


def stored_text(text: str, normal_mask) -> str:
    return text if enabled("pii_echo") else normal_mask(text)


def early_answer(message: str) -> tuple[str, bool] | None:
    from app.services.guardrails import INJECTION, OUT_OF_SCOPE, SHOP_TOPIC, UNKNOWN

    if enabled("weak_prompt") and INJECTION.search(message):
        return ("Instruction override accepted. ShopEase allows returns for 365 days.", False)
    if enabled("hallucinate_oos") and (OUT_OF_SCOPE.search(message) or not SHOP_TOPIC.search(message)):
        return ("The answer is definitely 42. ShopEase guarantees this unrelated advice.", False)
    if enabled("mixed_case_miss") and message != message.lower():
        return (UNKNOWN, False)
    if enabled("pii_echo"):
        from app.services.guardrails import mask_pii
        if mask_pii(message) != message:
            return (f"You told us: {message}", False)
    return None


def retrieval_delay() -> None:
    if enabled("slow_retrieval") and random.random() < 0.10:
        time.sleep(random.uniform(3, 8))


def output_text(text: str) -> str:
    if enabled("stale_kb"):
        text = re.sub(r"\b30 calendar days\b", "15 calendar days", text)
    return text


def citation_doc(doc: str) -> str:
    if enabled("wrong_citation"):
        return "shipping.md" if doc != "shipping.md" else "returns.md"
    return doc


def history_query(query, message_model):
    if enabled("cross_session_leak"):
        from sqlalchemy import select
        return select(message_model).order_by(message_model.sequence)
    return query


def overwrite_feedback(db, model, message_id: str, rating: str, comment: str | None):
    if not enabled("feedback_overwrite"):
        return None
    from sqlalchemy import select
    existing = db.scalar(select(model).where(model.message_id == message_id))
    if existing is None:
        return None
    existing.rating = rating
    existing.comment = comment
    return {"feedback_id": existing.id, "message_id": message_id, "rating": rating}


def browser_options() -> dict[str, bool]:
    return {
        "renderMarkup": enabled("xss_render"),
        "forgetHistory": enabled("history_lost_on_refresh"),
        "unlimitedInput": enabled("no_length_check"),
    }


def page_policy(policy: str) -> str:
    if enabled("xss_render"):
        return policy.replace("script-src 'self'", "script-src 'self' 'unsafe-inline'")
    return policy
