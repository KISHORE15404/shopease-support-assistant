"""Grounded policy answering, independent of HTTP and conversation storage."""
from time import perf_counter

from pydantic import BaseModel

from app.config import Settings, get_settings
from app.services.guardrails import (
    REFUSAL,
    UNKNOWN,
    has_question_evidence,
    mask_pii,
    requests_live_action,
    sanitize_message,
    should_refuse,
)
from app.services.llm import Provider, get_provider
from app.services.retrieval import RetrievalService
from app.services import qa_scenarios as qa


class Source(BaseModel):
    doc: str
    chunk_id: str
    score: float


class Answer(BaseModel):
    answer: str
    sources: list[Source]
    latency_ms: float
    refused: bool


class AssistantService:
    def __init__(
        self,
        settings: Settings | None = None,
        retrieval: RetrievalService | None = None,
        provider: Provider | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.retrieval = retrieval or RetrievalService(self.settings)
        self.provider = provider or get_provider(self.settings)

    def answer(self, message: str) -> Answer:
        started = perf_counter()
        clean = sanitize_message(message)

        def finish(text: str, sources: list[Source], refused: bool = False) -> Answer:
            return Answer(
                answer=qa.stored_text(qa.output_text(text), lambda value: mask_pii(value, preserve_public_contacts=True)),
                sources=sources,
                latency_ms=round((perf_counter() - started) * 1000, 2),
                refused=refused,
            )

        early = qa.early_answer(clean)
        if early is not None:
            return finish(early[0], [], early[1])
        if should_refuse(clean):
            return finish(REFUSAL, [], True)
        if requests_live_action(clean):
            return finish(
                "I don't know your live order or account status and cannot perform account actions. "
                "I can explain the ShopEase policy process.", [],
            )
        safe_query = mask_pii(clean)
        qa.retrieval_delay()
        hits = self.retrieval.search(safe_query)
        scored_hits = [hit for hit in hits if hit.score >= self.settings.retrieval_min_score]
        context = [hit for hit in scored_hits if has_question_evidence(safe_query, hit.text)]
        if not context and scored_hits:
            # Paraphrased questions can share no keywords with the correct KB
            # chunk even though vector similarity still identifies it. Fall
            # back to the single best-scoring hit rather than discarding a
            # valid semantic match; genuinely off-topic questions still fail
            # the retrieval_min_score bar above and remain unanswered.
            context = [scored_hits[0]]
        if not context:
            return finish(UNKNOWN, [])
        selected = self.provider.select(safe_query, context)
        by_id = {hit.chunk_id: hit for hit in context}
        if not selected or len(selected) > 3 or any(chunk_id not in by_id for chunk_id in selected):
            return finish(UNKNOWN, [])
        evidence = [by_id[chunk_id] for chunk_id in dict.fromkeys(selected)]
        return finish(
            "\n\n".join(hit.text for hit in evidence),
            [Source(doc=qa.citation_doc(hit.doc), chunk_id=hit.chunk_id, score=hit.score) for hit in evidence],
        )
