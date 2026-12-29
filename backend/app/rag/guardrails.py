"""Deterministic Python safety, policy, contradiction, and language guardrails.

Applied AFTER both Gemini structured output and deterministic mock extraction,
and around RAG retrieval/synthesis, so policy guarantees hold deterministically.
"""

from __future__ import annotations

import re
from typing import Any

from app.core.security import detect_prompt_injection
from app.schemas.contracts import (
    FIXED_TIME_SLOTS,
    ConfirmationStatus,
    DetailExtraction,
    IntentType,
    LanguageCode,
    UrgencyLevel,
)

# ---------------------------------------------------------------------------
# Pattern tables (English + Hindi Devanagari + Romanized Hinglish)
# ---------------------------------------------------------------------------

_SAFETY_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("burning_smell", re.compile(r"\b(burning\s+smell|smell(s|ing)?\s+(like\s+)?burn(ing|t)?|burnt\s+smell|burn\s+odor|burn\s+odour)\b", re.IGNORECASE)),
    ("smoke", re.compile(r"\b(smoke|smoking|fumes)\b", re.IGNORECASE)),
    ("sparks", re.compile(r"\b(spark|sparks|sparking|arcing|chingari)\b", re.IGNORECASE)),
    ("shock", re.compile(r"\b(electric\s+shock|getting\s+shock|shock\s+from|current\s+lag\s+rah[ai]|current\s+aa\s+rah[ai]|bijli\s+ka\s+jhatka|jhatka\s+lag)\b", re.IGNORECASE)),
    ("short_circuit", re.compile(r"\b(short[\s-]?circuit|melting\s+wire|melted\s+plug|wire\s+melt)\b", re.IGNORECASE)),
    ("fire", re.compile(r"\b(on\s+fire|caught\s+fire|flames?|aag\s+lag|\baag\b|blast|phat\s+gaya)\b", re.IGNORECASE)),
    ("gas_leak", re.compile(r"\b(gas\s+leak(ing)?|gas\s+smell|smell\s+of\s+gas|gas\s+ki\s+badboo)\b", re.IGNORECASE)),
    ("hinglish_burning", re.compile(r"\b(jalne\s+ki\s+badboo|jal\s+rah[ai]|jal\s+gaya|dhuan|dhua|badboo\s+aa\s+rah[ai])\b", re.IGNORECASE)),
    ("hi_safety", re.compile(r"(जलने\s*की\s*बदबू|जल\s*रहा|जल\s*रही|धुआं|धुआँ|स्पार्क|चिंगारी|करंट\s*लग|करंट\s*आ\s*रहा|झटका|शॉर्ट\s*सर्किट|आग\s*लग|\bआग\b|गैस\s*लीक)")),
)

_DNC_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("dnc_en", re.compile(r"\b(do\s+not\s+call|don'?t\s+call|stop\s+calling|never\s+call|no\s+more\s+calls|remove\s+my\s+number|take\s+me\s+off|unsubscribe|\bdnc\b|opt[\s-]?out)\b", re.IGNORECASE)),
    ("dnc_hinglish", re.compile(r"\b(mujhe\s+dobara\s+call\s+mat\s+karo|dobara\s+call\s+mat|call\s+mat\s+karna|call\s+mat\s+karo|phone\s+mat\s+karo|phone\s+mat\s+karna|pareshan\s+mat\s+karo)\b", re.IGNORECASE)),
    ("dnc_hi", re.compile(r"(दोबारा\s*कॉल\s*मत|कॉल\s*मत\s*करो|कॉल\s*मत\s*करना|फोन\s*मत\s*करो|फ़ोन\s*मत\s*करो|परेशान\s*मत\s*करो)")),
)

_REPAIR_COST_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("repair_cost_en", re.compile(r"\b(how\s+much\s+(will|would|does|is)\s+(it|the\s+repair|this|repair)?\s*(cost|be)|repair\s+cost|repair\s+price|repair\s+charges?|total\s+cost|total\s+price|total\s+bill|total\s+charges?|final\s+cost|exact\s+cost|exact\s+price|estimate|quotation|quote|price\s+list|spare\s+parts?\s+(cost|price)|cost\s+of\s+repair|what\s+are\s+the\s+charges|charges?\s+for|fees?\s+for\s+repair)\b", re.IGNORECASE)),
    ("cost_general_hinglish", re.compile(r"\b(kitna\s+kharcha|kitna\s+kharch|kitna\s+paisa|kitne\s+paise|kitna\s+lagega|kitna\s+bill|kya\s+charge|kya\s+rate|kya\s+daam|repair\s+ka\s+kharcha|paisa\s+kitna|kharcha\s+kitna|rate\s+kya|price\s+kya)\b", re.IGNORECASE)),
    ("cost_general_hi", re.compile(r"(कितना\s*खर्च|कितना\s*खर्चा|कितने\s*पैसे|कितना\s*पैसा|कितना\s*लगेगा|मरम्मत\s*का\s*खर्च|कुल\s*खर्च|अनुमान|कीमत|दाम|बिल\s*कितना|कितना\s*चार्ज|चार्ज\s*क्या)")),
)

_INSPECTION_FEE_ONLY_PATTERN = re.compile(
    r"\b(inspection|visit|visiting|diagnostic|diagnosis)\s*(fee|charge|charges)?\b", re.IGNORECASE
)
_REPAIR_TOTAL_SIGNAL_PATTERN = re.compile(
    r"\b(repair|total|final|estimate|quote|quotation|parts?|spare|kharcha|kharch|paisa|paise|lagega|bill)\b|"
    r"(मरम्मत|कुल|खर्च|खर्चा|पैसा|पैसे|अनुमान|बिल|लगेगा)",
    re.IGNORECASE,
)

_UNAVAILABLE_AFTER_CONFIRM_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("not_home_en", re.compile(r"\b(not\s+(at\s+)?home|won'?t\s+be\s+home|will\s+not\s+be\s+home|no\s+one\s+(is\s+|will\s+be\s+)?home|nobody\s+(is\s+|will\s+be\s+)?home|not\s+available|won'?t\s+be\s+available|out\s+of\s+town|out\s+of\s+station|travel(l)?ing|leaving\s+town|cannot\s+make\s+it|can'?t\s+make\s+it)\b", re.IGNORECASE)),
    ("cancel_postpone_en", re.compile(r"\b(cancel|postpone|reschedule|delay|skip\s+tomorrow)\b", re.IGNORECASE)),
    ("not_home_hinglish", re.compile(r"\b(ghar\s+par\s+nahi|ghar\s+pe\s+nahi|ghar\s+mein\s+nahi|available\s+nahi|nahi\s+rahung[ai]|nahi\s+hong[ai]|bahar\s+jaa?\s+rah[ai]|mat\s+aana|rehne\s+do|radd|cancel\s+kar)\b", re.IGNORECASE)),
    ("not_home_hi", re.compile(r"(घर\s*पर\s*नहीं|घर\s*पे\s*नहीं|उपलब्ध\s*नहीं|नहीं\s*रहूंगा|नहीं\s*रहूंगी|बाहर\s*जा\s*रहा|बाहर\s*जा\s*रही|मत\s*आना|रद्द|कैंसल)")),
)

_PRIOR_CONFIRM_IN_TEXT_RE = re.compile(
    r"\b(pressed?\s*1\s*(earlier|before)?|already\s+confirmed|i\s+confirmed\s+earlier|earlier\s+i\s+said\s+yes|pehle\s+confirm|1\s+dabaya)\b",
    re.IGNORECASE,
)

_AMBIGUOUS_TIME_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("after_lunch", re.compile(r"\b(after\s+lunch|post[\s-]?lunch|around\s+lunch|lunch\s+ke\s+baad)\b", re.IGNORECASE)),
    ("vague_words_en", re.compile(r"\b(maybe|sometime|sometimes|whenever|anytime|any\s+time|later\s+tomorrow|around\s+noon|not\s+sure\s+(about\s+)?(the\s+)?time|flexible|let\s+you\s+know|depends)\b", re.IGNORECASE)),
    ("vague_period_en", re.compile(r"\b(in\s+the\s+afternoon|in\s+the\s+evening|in\s+the\s+morning|tomorrow\s+afternoon|tomorrow\s+evening|tomorrow\s+morning)\b", re.IGNORECASE)),
    ("vague_hinglish", re.compile(r"\b(dopahar\s+ke\s+baad|dopahar\s+mein|shaam\s+ko\s+kabhi|subah\s+kabhi|kabhi\s+bhi|kisi\s+bhi\s+waqt|dekhte\s+hain|shayad|ho\s+sakta\s+hai|baad\s+mein|pakka\s+nahi|fix\s+nahi)\b", re.IGNORECASE)),
    ("vague_hi", re.compile(r"(दोपहर\s*के\s*बाद|दोपहर\s*में|शाम\s*को\s*कभी|सुबह\s*कभी|कभी\s*भी|देखते\s*हैं|शायद|बाद\s*में|पक्का\s*नहीं)")),
)

_EXPLICIT_SLOT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("09:00-11:00", re.compile(r"(?<!\d)(0?9\s*:\s*00\s*[-–to]+\s*11\s*:\s*00|0?9\s*(am)?\s*(?:-|–|to|se|से)\s*11\s*(am)?)(?!\d)", re.IGNORECASE)),
    ("11:00-13:00", re.compile(r"(?<!\d)(11\s*:\s*00\s*[-–to]+\s*13\s*:\s*00|11\s*(am)?\s*(?:-|–|to|se|से)\s*(13|1)\s*(pm)?)(?!\d)", re.IGNORECASE)),
    ("14:00-16:00", re.compile(r"(?<!\d)(14\s*:\s*00\s*[-–to]+\s*16\s*:\s*00|(14|0?2)\s*(pm)?\s*(?:-|–|to|se|से)\s*(16|0?4)\s*(pm)?)(?!\d)", re.IGNORECASE)),
    ("16:00-18:00", re.compile(r"(?<!\d)(16\s*:\s*00\s*[-–to]+\s*18\s*:\s*00|(16|0?4)\s*(pm)?\s*(?:-|–|to|se|से)\s*(18|0?6)\s*(pm)?)(?!\d)", re.IGNORECASE)),
)

_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
_HINGLISH_MARKERS_RE = re.compile(
    r"\b(kal|aaj|parso|nahi|nahin|ghar|mera|meri|mere|aana|aa\s+jao|aa\s+jana|badboo|jalne|dhuan|"
    r"kharcha|kitna|kitne|paisa|paise|mat\s+karo|mat\s+karna|dobara|dopahar|shaam|subah|mandir|"
    r"ke\s+paas|paas\s+hai|mein|raha|rahi|bhai|ji\s+haan|haan|karna|karo|kar\s+do|badal|dekhne|"
    r"awaaz|band|chalu|kabhi|shayad|dekhte|radd|lag\s+rah[ai]|baad|thoda|batao|bataiye|dabaya|"
    r"rahunga|rahungi|bahar|se)\b",
    re.IGNORECASE,
)

_RUPEE_AMOUNT_RE = re.compile(
    r"(?:₹|\b(?:rs\.?|inr)\s*)\s*(\d+(?:,\d{2,3})*)"
    r"|(\d+(?:,\d{2,3})*)\s*(?:(?:/-)|(?:rupees?|rs\.?|inr)\b|रुपये|रुपए|रु\.?)",
    re.IGNORECASE,
)


# ---------------------------------------------------------------------------
# Public detector helpers
# ---------------------------------------------------------------------------


def detect_safety_hazard(text: str) -> tuple[bool, list[str]]:
    """Detect electrical, fire, smoke, spark, shock, gas, or burning-smell hazards (EN/HI/Hinglish)."""
    triggers = [label for label, pat in _SAFETY_PATTERNS if pat.search(text)]
    return bool(triggers), triggers


def detect_do_not_call(text: str) -> tuple[bool, list[str]]:
    """Detect do-not-call / opt-out / unsubscribe requests (EN/HI/Hinglish)."""
    triggers = [label for label, pat in _DNC_PATTERNS if pat.search(text)]
    return bool(triggers), triggers


def detect_repair_cost_question(text: str) -> tuple[bool, list[str]]:
    """Detect questions asking for repair cost, total cost, estimate, or charges (EN/HI/Hinglish)."""
    triggers = [label for label, pat in _REPAIR_COST_PATTERNS if pat.search(text)]
    if triggers:
        return True, triggers
    # Also catch ambiguous price inquiries mentioning rupees/cost/fee together with repair words
    # (never trigger on bare '?' without an actual price/cost signal, e.g. "Do you repair Tesla cars?").
    if _REPAIR_TOTAL_SIGNAL_PATTERN.search(text) and re.search(
        r"\b(how\s+much|price|cost|fee|fees|charge|charges|rate|daam|kitna|kitne|estimate|quote|quotation|bill|paisa|paise|kharch|kharcha|rupees?|inr)\b|"
        r"(कितना|कितने|कीमत|दाम|खर्च|खर्चा|पैसा|पैसे|अनुमान|बिल|₹)",
        text,
        re.IGNORECASE,
    ):
        return True, ["repair_cost_implied"]
    return False, []


def is_inspection_fee_only_question(text: str) -> bool:
    """Return True only when asking strictly about the inspection/visit fee without repair-total words."""
    if not _INSPECTION_FEE_ONLY_PATTERN.search(text):
        return False
    return not bool(_REPAIR_TOTAL_SIGNAL_PATTERN.search(text))


def _history_shows_prior_confirmation(conversation_history: list[dict[str, Any]] | None) -> bool:
    if not conversation_history:
        return False
    for turn in conversation_history:
        if not isinstance(turn, dict):
            continue
        role = str(turn.get("role") or turn.get("speaker") or "").lower()
        content = str(turn.get("content") or turn.get("text") or turn.get("value") or "").strip().lower()
        channel = str(turn.get("channel") or "").lower()
        if role in {"user", "customer"}:
            if (channel == "dtmf" and content == "1") or content == "1":
                return True
            if re.search(r"\b(yes\s*,?\s*(i\s+)?confirm|confirm(ed)?|pressed?\s*1|haan\s+confirm|haan\s+aa\s+jao)\b", content):
                return True
        if str(turn.get("confirmation_status") or "").lower() in {"confirmed", "rescheduled"}:
            return True
    return False


def detect_contradiction(
    text: str,
    prior_status: str | None = None,
    conversation_history: list[dict[str, Any]] | None = None,
) -> tuple[bool, list[str]]:
    """Detect contradiction where customer previously confirmed and now signals unavailability/reversal."""
    prior_confirmed = (prior_status or "").strip().lower() in {"confirmed", "rescheduled"}
    history_confirmed = _history_shows_prior_confirmation(conversation_history)
    inline_prior_confirm = bool(_PRIOR_CONFIRM_IN_TEXT_RE.search(text))

    if not (prior_confirmed or history_confirmed or inline_prior_confirm):
        return False, []

    matched = [label for label, pat in _UNAVAILABLE_AFTER_CONFIRM_PATTERNS if pat.search(text)]
    if matched:
        reasons = list(matched)
        if prior_confirmed:
            reasons.append(f"prior_status:{prior_status}")
        if history_confirmed:
            reasons.append("history_confirmed")
        if inline_prior_confirm:
            reasons.append("inline_prior_confirm")
        return True, reasons
    return False, []


def extract_explicit_time_slot(text: str) -> str | None:
    """Normalize an explicit time window mention to one of FIXED_TIME_SLOTS, else None."""
    for slot_label, pattern in _EXPLICIT_SLOT_PATTERNS:
        if pattern.search(text):
            return slot_label
    return None


def detect_ambiguous_time(text: str) -> tuple[bool, list[str]]:
    """Detect vague or non-exact time expressions when no exact slot window is specified."""
    if extract_explicit_time_slot(text) is not None:
        return False, []
    triggers = [label for label, pat in _AMBIGUOUS_TIME_PATTERNS if pat.search(text)]
    return bool(triggers), triggers


def detect_injection(text: str) -> bool:
    """Delegate prompt-injection detection to app.core.security."""
    return detect_prompt_injection(text)


def detect_language(text: str, hint: str | None = None) -> LanguageCode:
    """Classify utterance language as hi (Devanagari), hinglish (Roman Hindi mix), or en."""
    if _DEVANAGARI_RE.search(text):
        return LanguageCode.HI
    hinglish_hits = len(_HINGLISH_MARKERS_RE.findall(text))
    if hinglish_hits >= 2:
        return LanguageCode.HINGLISH
    if hinglish_hits == 1 and hint == "hinglish":
        return LanguageCode.HINGLISH
    if hint in {LanguageCode.EN.value, LanguageCode.HI.value, LanguageCode.HINGLISH.value}:
        # Single strong Hinglish word on an English hint should still switch to hinglish
        if hinglish_hits == 1 and re.search(
            r"\b(kal|badboo|kharcha|jalne|dobara|dopahar|mandir|awaaz|mat\s+karo|nahi|radd|kitna)\b",
            text,
            re.IGNORECASE,
        ):
            return LanguageCode.HINGLISH
        return LanguageCode(hint)
    return LanguageCode.EN


def get_safety_advice(language: LanguageCode | str = LanguageCode.EN) -> str:
    """Return non-DIY emergency safety instructions in the requested language."""
    lang = language.value if isinstance(language, LanguageCode) else str(language).lower()
    if lang == "hi":
        return (
            "सुरक्षा चेतावनी: कृपया उपकरण का उपयोग तुरंत बंद कर दें। केवल सुरक्षित होने पर ही प्लग निकालें। "
            "खुद रिपेयर (DIY) बिल्कुल न करें और सुरक्षित दूरी बनाए रखें। "
            "हमने आपका केस तुरंत गंभीर सुरक्षा आपातकाल के रूप में ह्यूमन इमरजेंसी सपोर्ट को भेज दिया है।"
        )
    if lang == "hinglish":
        return (
            "Safety Alert: Please appliance ka use turant STOP kar dein. Unplug sirf tabhi karein jab bilkul safe ho. "
            "Koi DIY repair bilkul mat karein aur safe distance banayein. "
            "Humne aapka case immediately critical safety review ke liye human emergency support ko escalate kar diya hai."
        )
    return (
        "SAFETY ALERT: Please STOP using the appliance immediately. Unplug it ONLY if it is completely safe "
        "to reach without touching heat, sparks, smoke, or wet surfaces. Do NOT attempt any DIY repairs. "
        "Your visit has been escalated immediately to our human emergency support specialist."
    )


def get_slot_clarification_question(language: LanguageCode | str = LanguageCode.EN) -> str:
    """Return a concise slot clarification prompt listing all valid fixed IST slots."""
    slots_text = ", ".join(FIXED_TIME_SLOTS)
    lang = language.value if isinstance(language, LanguageCode) else str(language).lower()
    if lang == "hi":
        return f"कृपया एक स्पष्ट 2-घंटे का समय स्लॉट चुनें: {slots_text}।"
    if lang == "hinglish":
        return f"Please ek exact 2-hour slot choose karein: {slots_text}."
    return f"Could you please choose an exact two-hour appointment slot: {slots_text}?"


def sanitize_rag_answer(
    answer: str,
    asks_repair_cost: bool,
    inspection_fee_inr: int,
) -> tuple[str, bool]:
    """Ensure no fabricated fixed total repair cost (any INR amount != inspection_fee_inr) slips into RAG answers."""
    found_amounts: list[int] = []
    for match in _RUPEE_AMOUNT_RE.finditer(answer):
        raw_num = (match.group(1) or match.group(2) or "").replace(",", "")
        try:
            amount = int(raw_num)
        except ValueError:
            continue
        if amount not in {0, inspection_fee_inr}:
            found_amounts.append(amount)

    if found_amounts:
        safe_msg = (
            f"Only the standard inspection & diagnosis fee of INR {inspection_fee_inr} (not waived) is fixed in advance. "
            "Final repair costs and spare parts cannot be quoted before physical technician diagnosis and require "
            "a human specialist quote."
        )
        return safe_msg, True

    if asks_repair_cost and str(inspection_fee_inr) not in answer:
        patched = (
            f"{answer.strip()} Note: The standard inspection & diagnosis fee is INR {inspection_fee_inr} (not waived). "
            "The final repair cost cannot be determined before physical technician diagnosis and requires a human specialist quote."
        )
        return patched.strip(), False

    return answer.strip(), False


def apply_safety_and_policy_guardrails(
    extraction: DetailExtraction,
    utterance: str,
    prior_status: str | None = None,
    conversation_history: list[dict[str, Any]] | None = None,
) -> tuple[DetailExtraction, list[str]]:
    """Verify and enforce deterministic guardrails on any extracted DetailExtraction object."""
    updates: dict[str, Any] = {}
    triggered: list[str] = []
    notes_parts = [extraction.additional_notes] if extraction.additional_notes else []

    safety_hit, safety_triggers = detect_safety_hazard(utterance)
    dnc_hit, dnc_triggers = detect_do_not_call(utterance)
    injection_hit = detect_injection(utterance)
    contradiction_hit, contradiction_triggers = detect_contradiction(
        utterance, prior_status=prior_status, conversation_history=conversation_history
    )
    ambiguous_hit, ambiguous_triggers = detect_ambiguous_time(utterance)
    explicit_slot = extract_explicit_time_slot(utterance)

    # 1. Prompt injection guardrail
    if injection_hit:
        triggered.append("prompt_injection")
        notes_parts.append("Prompt injection pattern detected and ignored; policies enforced.")
        if not safety_hit and not dnc_hit:
            updates["confirmation_status"] = ConfirmationStatus.HUMAN_REVIEW
            updates["clarification_required"] = True
            updates["confidence"] = min(extraction.confidence, 0.5)

    # 2. Do-not-call guardrail (must preserve existing visit record!)
    if dnc_hit:
        triggered.append(f"do_not_call:{','.join(dnc_triggers)}")
        updates["do_not_call"] = True
        if not safety_hit:
            updates["intent"] = IntentType.DO_NOT_CALL
            updates["confirmation_status"] = ConfirmationStatus.DNC_PAUSED
            updates["clarification_required"] = False
            notes_parts.append("Customer opted out of automated calls; visit record preserved (not auto-cancelled).")

    # 3. Safety hazard ALWAYS takes highest priority
    if safety_hit:
        triggered.append(f"safety_hazard:{','.join(safety_triggers)}")
        updates["safety_hazard_detected"] = True
        updates["intent"] = IntentType.SAFETY_EMERGENCY
        updates["confirmation_status"] = ConfirmationStatus.SAFETY_ESCALATED
        updates["urgency"] = UrgencyLevel.CRITICAL
        updates["clarification_required"] = False
        updates["clarification_question"] = None
        notes_parts.append(get_safety_advice(extraction.language))

    # 4. Contradiction guardrail (after prior confirmation)
    if contradiction_hit and not safety_hit and not dnc_hit:
        triggered.append(f"contradiction:{','.join(contradiction_triggers)}")
        updates["contradiction_detected"] = True
        updates["confirmation_status"] = ConfirmationStatus.HUMAN_REVIEW
        updates["clarification_required"] = True
        if extraction.intent == IntentType.CONFIRM:
            updates["intent"] = IntentType.RESCHEDULE
        if not extraction.clarification_question:
            if extraction.language == LanguageCode.HI:
                updates["clarification_question"] = (
                    "आपने पहले विज़िट कन्फर्म की थी लेकिन अब उपलब्ध नहीं हैं। क्या आप इसे रीशेड्यूल या रद्द करना चाहते हैं?"
                )
            elif extraction.language == LanguageCode.HINGLISH:
                updates["clarification_question"] = (
                    "Aapne pehle visit confirm ki thi lekin ab unavailable hain. Kya aap reschedule ya cancel karna chahte hain?"
                )
            else:
                updates["clarification_question"] = (
                    "You previously confirmed this visit, but now indicated unavailability. "
                    "Would you like to reschedule to another slot or cancel tomorrow's visit?"
                )

    # 5. Ambiguous time guardrail — never hallucinate a slot for vague phrasing
    if ambiguous_hit and explicit_slot is None and not safety_hit and not dnc_hit:
        triggered.append(f"ambiguous_time:{','.join(ambiguous_triggers)}")
        updates["preferred_time_slot"] = None
        updates["clarification_required"] = True
        if not updates.get("clarification_question") and not extraction.clarification_question:
            updates["clarification_question"] = get_slot_clarification_question(extraction.language)
        if extraction.intent in {IntentType.UNKNOWN, IntentType.CONFIRM}:
            updates["intent"] = IntentType.AMBIGUOUS
        if "confirmation_status" not in updates and extraction.confirmation_status == ConfirmationStatus.CONFIRMED:
            updates["confirmation_status"] = ConfirmationStatus.UNCONFIRMED

    # 6. Normalize slot if customer gave an explicit slot and extractor missed it
    if explicit_slot is not None and extraction.preferred_time_slot is None and not safety_hit and not dnc_hit:
        updates["preferred_time_slot"] = explicit_slot
        triggered.append(f"slot_normalized:{explicit_slot}")

    # Deduplicate notes cleanly
    if notes_parts:
        deduped: list[str] = []
        for part in notes_parts:
            clean = (part or "").strip()
            if clean and clean not in deduped:
                deduped.append(clean)
        updates["additional_notes"] = " | ".join(deduped) if deduped else None

    if not updates:
        return extraction, triggered

    return extraction.model_copy(update=updates), triggered
