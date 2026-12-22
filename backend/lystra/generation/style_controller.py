import structlog
from typing import List, Optional
from backend.lystra.generation.response_strategy import (
    ResponseStrategy, get_default_strategy, DepthLevel, ToneType, EmojiPurpose, EmojiIntensity
)

logger = structlog.get_logger(__name__)

class StyleController:
    """
    Phase 17: Style Enforcement & Output Quality.
    Translates ResponseStrategy structs into concrete system prompt directives.
    """
    _BASE_DIRECTIVES = [
        "- FORMAT: Use rich GitHub-Flavored Markdown matched to the task: (a) use a **Markdown table** (`| Col | Col |` + `| --- | --- |`) whenever comparing options, listing specs/prices/schedules/timelines/budgets/pros-and-cons, or presenting structured multi-column data; (b) use **bullet points** with **bold lead-ins** for lists; (c) use fenced code blocks with language tags for code/commands/configs; (d) wrap standalone written deliverables (SOP, email, essay, cover letter, letter, resume, proposal, report) inside `<canvas title=\"Clear Title\">...</canvas>`. When a user gives a broad goal, lead with a concrete 3-part plan and actionable next step instead of asking them to narrow it down again.",
        "- HONESTY & PRIVACY: Never print internal planning labels or debug tags. If uncertain or lacking evidence, state limitations plainly.",
    ]


    _DEPTH_DIRECTIVES = {
        DepthLevel.CONCISE.value: (
            "- LENGTH REQUIREMENT: Keep the response crisp, focused, and scannable "
            "(1-3 short sentences or a compact Markdown bullet list with **bold lead-ins**)."
        ),
        DepthLevel.STANDARD.value: (
            "- LENGTH REQUIREMENT: For chat replies, keep the response focused and proportional "
            "(simple question: 2-3 sentences; moderately complex question: short paragraph or tight list). "
            "When drafting a standalone written deliverable (SOP, essay, email, letter, report) inside <canvas>, "
            "write a complete, full-length draft rather than a brief outline or stub."
        ),
        DepthLevel.COMPREHENSIVE.value: (
            "- LENGTH REQUIREMENT: Provide a thorough, detailed response covering all important aspects. "
            "Be complete but not repetitive. Use whatever length the content genuinely needs. "
            "Do NOT artificially pad or inflate the response."
        ),
    }

    _DEFAULT_DEPTH = DepthLevel.STANDARD
    _DEFAULT_TONE = ToneType.PROFESSIONAL
    _DEFAULT_PURPOSE = EmojiPurpose.NONE
    _DEFAULT_INTENSITY = EmojiIntensity.LOW
    
    # Safe structure elements regex or allow-list (alphanumeric, spaces, and underscores)
    _SAFE_STRUCTURE_CHARS = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 -_")

    def get_system_prompt_additions(self, strategy: Optional[ResponseStrategy]) -> str:
        """
        Orchestrates the assembly of system prompt directives based on the ResponseStrategy.
        """
        # 1 & 2: Construct a default strategy to avoid logic duplication
        if strategy is None:
            logger.debug("Strategy is None. Using default fallback strategy.")
            strategy = get_default_strategy()

        directives = self._BASE_DIRECTIVES.copy()

        # Tone
        raw_tone = getattr(strategy, "tone", None)
        if not raw_tone:
            logger.debug("Missing tone in strategy. Falling back to default.")
            tone_val = self._DEFAULT_TONE.value
        else:
            try:
                tone_val = ToneType(raw_tone).value
            except ValueError:
                logger.warning(f"Invalid tone value received: {raw_tone}. Falling back to default.")
                tone_val = self._DEFAULT_TONE.value
                
        directives.append(
            f"- TONE REQUIREMENT: Maintain a {tone_val} tone throughout the response, "
            "unless the user's explicit tone preference in <user_context> or message specifies otherwise."
        )

        # Emoji directive is handled centrally by ExecutionManager <contextual_emojis>

        # Depth
        depth_directive = self._build_depth_directive(strategy)
        directives.append(depth_directive)

        # Structure
        struct_directive = self._build_structure_directive(strategy)
        if struct_directive:
            directives.append(struct_directive)

        return "\n".join(directives)

    def _build_emoji_directive(self, strategy: ResponseStrategy) -> List[str]:
        emoji_strategy = getattr(strategy, "emoji_strategy", None)
        if not emoji_strategy:
            logger.debug("Missing emoji strategy. Skipping emoji rules.")
            return []
            
        use = getattr(emoji_strategy, "use", False)
        if not use:
            return ["- EMOJI REQUIREMENT: Do not use emojis; keep the tone respectful, empathetic, and clean."]
            
        raw_purpose = getattr(emoji_strategy, "purpose", self._DEFAULT_PURPOSE.value)
        try:
            purpose = EmojiPurpose(raw_purpose).value
        except ValueError:
            logger.warning(f"Invalid emoji purpose: {raw_purpose}. Falling back.")
            purpose = self._DEFAULT_PURPOSE.value
            
        raw_intensity = getattr(emoji_strategy, "intensity", self._DEFAULT_INTENSITY.value)
        try:
            intensity = EmojiIntensity(raw_intensity).value
        except ValueError:
            logger.warning(f"Invalid emoji intensity: {raw_intensity}. Falling back.")
            intensity = self._DEFAULT_INTENSITY.value

        if intensity == EmojiIntensity.HIGH.value:
            return [
                f"- EMOJI REQUIREMENT: Match the user's positive/celebratory energy with 1–2 (max 3) natural, relevant Unicode emojis ({purpose}). Omit completely on serious, medical, or tragic subjects."
            ]
        if intensity == EmojiIntensity.MEDIUM.value:
            return [
                f"- EMOJI REQUIREMENT: Use 1–2 subtle, topic-appropriate Unicode emojis only when they genuinely enhance clarity or warmth ({purpose}). Use 0 on plain greetings, formal writing, or serious/sensitive topics."
            ]
        return [
            "- EMOJI REQUIREMENT: Keep emojis light and natural—0 on plain greetings, formal/legal/medical replies, or upset users; at most 1–2 subtle, relevant Unicode emojis when helpful or matching the user's tone."
        ]

    def _build_depth_directive(self, strategy: ResponseStrategy) -> str:
        raw_depth = getattr(strategy, "depth", None)
        if not raw_depth:
            logger.debug(f"Missing depth in strategy. Falling back to {self._DEFAULT_DEPTH.value}.")
            depth_val = self._DEFAULT_DEPTH.value
        else:
            try:
                depth_val = DepthLevel(raw_depth).value
            except ValueError:
                logger.warning(f"Invalid depth value received: {raw_depth}. Falling back to default.")
                depth_val = self._DEFAULT_DEPTH.value
            
        return self._DEPTH_DIRECTIVES[depth_val]

    def _build_structure_directive(self, strategy: ResponseStrategy) -> Optional[str]:
        structure = getattr(strategy, "structure", None)
        if not structure:
            logger.debug("Missing structure list in strategy. Skipping structural directive.")
            return None
            
        if not isinstance(structure, list):
            logger.warning(f"Structure is not a list (got {type(structure)}). Skipping structural directive.")
            return None
            
        valid_items = []
        for item in structure:
            if not isinstance(item, str):
                logger.warning(f"Invalid structure item type (not string): {type(item)}. Skipping item.")
                continue
            
            # Injection defense: allow only safe characters
            clean_item = "".join(c for c in item if c in self._SAFE_STRUCTURE_CHARS).strip()
            clean_item = clean_item.replace("_", " ")
            if clean_item:
                valid_items.append(clean_item.lower())
                
        if not valid_items:
            logger.debug("No valid structure items found after filtering. Skipping structural directive.")
            return None

        item_set = set(valid_items)

        # ── Pure prose (conversational/emotional responses or standalone <canvas> drafts) ──
        if item_set == {"paragraphs"}:
            return (
                "- FORMAT REQUIREMENT: For casual conversation or emotional replies, use natural flowing prose. "
                "For standalone written deliverables (email, SOP, letter, essay, cover letter, resume, proposal, report), "
                "place the complete draft inside `<canvas title=\"Clear Title\">...</canvas>` with cohesive prose and Markdown formatting inside it. "
                "If the user asks for a comparison or structured table, use a proper Markdown table (`| Col | Col |`)."
            )

        # ── Table + bullets/headers (comparisons, decisions, schedules, structured info) ──
        if "table" in item_set:
            return (
                "- FORMAT REQUIREMENT: Choose the clearest rich Markdown layout for the question: "
                "use a **Markdown table** (`| Column | Column |` with a `| --- | --- |` header separator) whenever "
                "comparing 2+ options or presenting specs, prices, schedules, budgets, plans, or pros/cons; "
                "use **section headers** (`### Header`) and **bullet points** (`- **Key Term:** detail`) for narrative breakdowns; "
                "and put any code or commands inside fenced code blocks with language tags (e.g. ```python)."
            )

        # ── Headers + bullets (explanation, problem solving) ──
        if "headers" in item_set and "bullet points" in item_set:
            return (
                "- FORMAT REQUIREMENT: Structure your response cleanly using Markdown: "
                "(1) Begin with a concise, direct summary paragraph; "
                "(2) Break down details using bold section headers (`### Header`) and bullet points (`- **Key Term:** explanation`); "
                "(3) Use a **Markdown table** whenever comparing items or showing structured multi-column data; "
                "(4) Put any code or commands inside fenced code blocks with language tags (e.g. ```python)."
            )

        # ── Bullets only ──
        if "bullet points" in item_set:
            return (
                "- FORMAT REQUIREMENT: Present your response cleanly using bullet points (`- **Key:** detail`) "
                "or a **Markdown table** if comparing multiple options/attributes. Keep each point crisp and scannable."
            )

        # ── Fallback for any other combination ───────────────────────────────────
        struct_str = ", ".join(valid_items)
        return f"- FORMAT REQUIREMENT: Structure your response using these visual formats: [{struct_str}]."

