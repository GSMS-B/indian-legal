"""Typed exception hierarchy for the indian-legal package.

All exceptions inherit from ``IndianLegalError`` so applications can catch
either a specific failure or all library errors cleanly in one block.
"""

from __future__ import annotations

from typing import Sequence


class IndianLegalError(Exception):
    """Base exception for all errors raised by ``indian_legal``."""


class CorpusNotFoundError(IndianLegalError):
    """Raised when the dataset files are not present locally yet."""

    def __init__(self, message: str | None = None) -> None:
        super().__init__(
            message
            or (
                "The Indian Legal corpus is not downloaded or configured yet. "
                "Run `indian_legal.download()` (or `indian-legal download` in "
                "your terminal) once to download it locally, OR call "
                "`indian_legal.set_data_dir('/path/to/data')` to use an "
                "existing local/Kaggle copy."
            )
        )


class DownloadError(IndianLegalError):
    """Raised when downloading or verifying corpus files fails."""


class ActNotFoundError(IndianLegalError):
    """Raised when no Act matches the given ID, acronym, or name."""

    def __init__(self, query: str, suggestions: Sequence[str] = ()) -> None:
        msg = f"No Act found matching {query!r}."
        if suggestions:
            joined = ", ".join(suggestions)
            msg += f" Did you mean: {joined}?"
        else:
            msg += " Try `indian_legal.resolve_act(...)` or `indian_legal.list_acts()` to browse available Acts."
        super().__init__(msg)
        self.query = query
        self.suggestions = list(suggestions)


class AmbiguousActError(IndianLegalError):
    """Raised when an Act name matches multiple Acts without a clear winner."""

    def __init__(self, query: str, candidates: Sequence[dict]) -> None:
        lines = [
            f"{c['act_id']} ({c['status']}): {c['act_name']}"
            for c in candidates[:8]
        ]
        extra = f" ... (+{len(candidates) - 8} more)" if len(candidates) > 8 else ""
        msg = (
            f"Multiple Acts match {query!r}. Pass the exact `act_id` instead:\n  - "
            + "\n  - ".join(lines)
            + extra
        )
        super().__init__(msg)
        self.query = query
        self.candidates = list(candidates)


class SectionNotFoundError(IndianLegalError):
    """Raised when a requested section does not exist in the specified Act."""

    def __init__(
        self,
        act_id: str,
        act_name: str,
        section_numbers: str | Sequence[str],
        suggestions: Sequence[str] = (),
    ) -> None:
        if isinstance(section_numbers, str):
            msg = f"Section {section_numbers!r} was not found in {act_name} ({act_id})."
        else:
            joined_missing = ", ".join(repr(s) for s in section_numbers)
            msg = f"Sections not found in {act_name} ({act_id}): {joined_missing}."
        if suggestions:
            msg += f" Nearby or similar sections: {', '.join(suggestions)}."
        else:
            msg += f" Use `indian_legal.iter_sections(act={act_id!r})` or `indian_legal.list_chapters(act={act_id!r})` to inspect available sections."
        super().__init__(msg)
        self.act_id = act_id
        self.section_numbers = section_numbers
        self.suggestions = list(suggestions)


class ChapterNotFoundError(IndianLegalError):
    """Raised when a requested chapter does not exist in the specified Act."""

    def __init__(
        self,
        act_id: str,
        act_name: str,
        chapter_number: str,
        has_chapters: bool = True,
        available: Sequence[str] = (),
    ) -> None:
        if not has_chapters:
            msg = (
                f"{act_name} ({act_id}) has no chapter divisions in the corpus. "
                f"Use `indian_legal.iter_sections(act={act_id!r})` to read its sections directly."
            )
        else:
            msg = f"Chapter {chapter_number!r} was not found in {act_name} ({act_id})."
            if available:
                preview = ", ".join(available[:15])
                suffix = f" ... (+{len(available) - 15} more)" if len(available) > 15 else ""
                msg += f" Available chapters: {preview}{suffix}."
        super().__init__(msg)
        self.act_id = act_id
        self.chapter_number = chapter_number
        self.has_chapters = has_chapters


class InvalidDirectionError(IndianLegalError):
    """Raised when an unknown concordance mapping direction is supplied."""

    VALID_DIRECTIONS = (
        "bns_to_ipc",
        "ipc_to_bns",
        "bnss_to_crpc",
        "crpc_to_bnss",
        "bsa_to_iea",
        "iea_to_bsa",
    )

    def __init__(self, direction: str) -> None:
        valid = ", ".join(self.VALID_DIRECTIONS)
        super().__init__(
            f"Unknown mapping direction {direction!r}. Choose one of: {valid}."
        )
        self.direction = direction
