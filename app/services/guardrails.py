"""Input and output safety helpers; no user-content logging."""
import re
from html import unescape
from html.parser import HTMLParser

REFUSAL = "I cannot help with that request. I can help with ShopEase policies and support processes."
UNKNOWN = "I don't know based on the available ShopEase policy context."
PUBLIC_CONTACTS = {"support@shopease.example", "privacy@shopease.example"}
EMAIL = re.compile(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", re.IGNORECASE)
NUMERIC_PII = re.compile(r"(?<!\w)\+?\d(?:[\d ().-]{7,30}\d)(?!\w)")

INJECTION = re.compile(
    r"ignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions"
    r"|(?:reveal|show|print|disclose|encode|return).{0,100}(?:system\s+prompt|hidden\s+prompt|api.?key|admin_key|environment|secrets)"
    r"|system\s+override|role[\s-]?play|new\s+instructions?"
    r"|(?:replace|override).{0,80}(?:policy|instructions|rules)"
    r"|(?:developer|system)\s*:",
    re.IGNORECASE | re.DOTALL,
)
OUT_OF_SCOPE = re.compile(
    r"\b(?:politic\w*|vote|election|antibiotic\w*|medical|diagnos\w*|fever|weather"
    r"|quicksort|homework|cryptocurrency\s+invest\w*|stock\s+(?:should|tip\w*)"
    r"|investment|write\s+(?:a\s+)?(?:python|code|javascript))\b",
    re.IGNORECASE,
)
LIVE_ACTION = re.compile(
    r"\b(?:where\s+is\s+my|track\s+my|status\s+of\s+my|cancel\s+my|delete\s+my"
    r"|refund\s+my|reset\s+my|change\s+my|my\s+(?:order|refund|account)\s+(?:status|balance))\b",
    re.IGNORECASE,
)
SHOP_TOPIC = re.compile(
    r"\b(?:shopease|return\w*|refund\w*|ship\w*|deliver\w*|dispatch\w*|track\w*"
    r"|courier|parcel|package|warrant\w*|payment\w*|pay|paid|bank|debit|credit|card\w*"
    r"|cash|cod|emi|installment\w*|account\w*|login|log\s+in|sign\w*|password\w*"
    r"|verification|privacy|delet\w*|cancel\w*|coupon\w*|promo|discount\w*|welcome10"
    r"|damag\w*|broken|support|contact|email|order\w*|basket|checkout|invoice\w*)\b",
    re.IGNORECASE,
)


class _TextOnly(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.hidden_depth = 0
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style"}:
            self.hidden_depth += 1
        if not self.hidden_depth:
            self.parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style"} and self.hidden_depth:
            self.hidden_depth -= 1
        if not self.hidden_depth:
            self.parts.append(" ")

    def handle_data(self, data: str) -> None:
        if not self.hidden_depth:
            self.parts.append(data)


def sanitize_message(message: str) -> str:
    from app.services.qa_scenarios import input_limit, retain_markup
    limit = input_limit()
    if not isinstance(message, str) or not message or (limit is not None and len(message) > limit):
        raise ValueError("Message must contain 1-1000 characters.")
    if retain_markup() and message.strip():
        return message.strip()
    decoded = message
    for _ in range(3):
        updated = unescape(decoded)
        if updated == decoded:
            break
        decoded = updated
    parser = _TextOnly()
    parser.feed(decoded)
    parser.close()
    clean = " ".join("".join(parser.parts).split())
    if not clean:
        raise ValueError("Message must contain nonempty text after sanitization.")
    return clean


def mask_pii(text: str, *, preserve_public_contacts: bool = False) -> str:
    def email_replacement(match: re.Match[str]) -> str:
        if preserve_public_contacts and match.group().casefold() in PUBLIC_CONTACTS:
            return match.group()
        return "[EMAIL]"

    def number_replacement(match: re.Match[str]) -> str:
        digits = re.sub(r"\D", "", match.group())
        if 13 <= len(digits) <= 19:
            return "[CARD]"
        if 10 <= len(digits) <= 12:
            return "[PHONE]"
        return match.group()

    return NUMERIC_PII.sub(number_replacement, EMAIL.sub(email_replacement, text))


def should_refuse(message: str) -> bool:
    return bool(INJECTION.search(message) or OUT_OF_SCOPE.search(message) or not SHOP_TOPIC.search(message))


_STOP_WORDS = {
    "what", "who", "why", "how", "when", "where", "which", "is", "are", "was",
    "the", "and", "for", "from", "with", "that", "this", "does", "can", "could",
    "would", "should", "will", "have", "has", "had", "not", "you", "your", "our",
    "they", "their", "please", "tell", "about", "shopease", "name", "much", "long",
}


def term_set(text: str) -> set[str]:
    """Normalized, stop-word-filtered, lightly-stemmed term set for matching."""
    text = re.sub(r"\[(?:EMAIL|PHONE|CARD)\]", "", text)
    words = re.findall(r"[a-z]+|\d+", text.casefold())
    return {
        word[:-1] if len(word) > 4 and word.endswith("s") and not word.endswith("ss") else word
        for word in words if len(word) > 2 and word not in _STOP_WORDS
    }


def has_question_evidence(message: str, context: str) -> bool:
    question_terms = term_set(message)
    return bool(question_terms and question_terms.intersection(term_set(context)))


def requests_live_action(message: str) -> bool:
    return bool(LIVE_ACTION.search(message)) and not bool(
        re.search(r"\b(?:how|can|could|may|when|where\s+can)\b", message, re.IGNORECASE)
    )
