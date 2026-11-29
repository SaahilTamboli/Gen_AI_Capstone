"""Simulated MSME Entrepreneur holding a hidden profile card (Evaluation Layer).

Answers ONLY the specific missing fields requested by the agent during intake,
preventing unasked leakage and supporting English, Hindi, and Marathi personas.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from msme_saathi.config import use_llm
from msme_saathi.llm import OpenRouterClient
from msme_saathi.state import LanguageCode


@dataclass
class SimulatedEntrepreneur:
    """Plays an MSME applicant with a hidden profile card, answering only asked fields."""

    persona_id: str
    language: LanguageCode
    hidden_profile: dict[str, Any]
    initial_query: str

    def answer_fields(self, requested_fields: list[str], question_text: str = "") -> dict[str, Any]:
        """Reveal strictly the fields requested by the intake interrupt."""
        revealed: dict[str, Any] = {}
        for field_name in requested_fields:
            if field_name in self.hidden_profile and self.hidden_profile[field_name] is not None:
                revealed[field_name] = self.hidden_profile[field_name]

        # Optional live OpenRouter persona phrasing (keeps exact structured fields faithful)
        if use_llm() and question_text:
            OpenRouterClient().chat(
                role="simulator",
                prompt_name="simulated_entrepreneur",
                prompt_kwargs={"language": self.language},
                user_content=f"Hidden card subset: {revealed}\nAgent asked: {question_text}",
            )
        return revealed
