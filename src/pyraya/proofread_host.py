# ******************************************************************************
# Copyright (c) 2026, RoXimn. All rights reserved.
# ******************************************************************************
"""The engine-backed :class:`~pyraya.proofread_dialog.ProofreadHost` adapter.

The separation plane the proofread dialog anticipated, mapped onto the real
engine: pure forwarding from the four protocol methods to the shared
romanalfaz engine's wrappers — segmentation, membership, Arabic-script
suggestions — and the widget's learn funnel. The dialog module stays
engine-free by design; this module is the sanctioned exception home. The
widget constructs the host; it is exported from ``pyraya``, so a host
building its own dialog can construct it directly.
"""

from collections.abc import Callable, Sequence

from .proofread_dialog import SuggestionOption
from .roman_input import RomanInputEngine


# ******************************************************************************
class EngineProofreadHost:
    """The :class:`~pyraya.proofread_dialog.ProofreadHost` over the shared engine.

    Pure forwarding: every engine wrapper already guards an unavailable
    engine (``None`` / ``False`` / ``[]``), so the adapter adds no fallbacks
    of its own. The learn callback follows the widget's funnel contract —
    the accepted word or ``None``; the seam only needs the boolean.

    Args:
        engine: The shared :class:`~pyraya.roman_input.RomanInputEngine`
            the seam calls forward to.
        learn: The widget's learn funnel — the accepted word or ``None``;
            the adapter only needs to know whether the call succeeded.
    """

    def __init__(self, engine: RomanInputEngine, learn: Callable[[str], str | None]) -> None:
        self._engine = engine
        self._learn = learn

    def splitPhrase(self, text: str) -> str | None:
        """Return the segmentation outcome for *text*.

        Pure forwarding to :meth:`RomanInputEngine.segmentPhrase`.

        Args:
            text: the phrase's original text.

        Returns:
            The split outcome (spaces inserted where missing), or `None`
            when there is nothing to insert.
        """
        return self._engine.segmentPhrase(text)

    def isKnown(self, word: str) -> bool:
        """Whether *word* is a known word in the dictionary.

        Pure forwarding to :meth:`RomanInputEngine.hasWord`.

        Args:
            word: the word to look up.

        Returns:
            True when the dictionary knows *word*.
        """
        return self._engine.hasWord(word)

    def suggestions(self, word: str) -> Sequence[SuggestionOption]:
        """The tiered suggestions for *word*.

        Pure forwarding to :meth:`RomanInputEngine.suggestArabicTiers`,
        mapping each ``(suggestion, tier)`` pair to
        ``SuggestionOption(suggestion.arabic, tier)``.

        Args:
            word: the unknown word to look up.

        Returns:
            The suggestions in ascending tier order (empty when none).
        """
        return [
            SuggestionOption(text=suggestion.arabic, tier=tier)
            for suggestion, tier in self._engine.suggestArabicTiers(word)
        ]

    def learn(self, text: str) -> bool:
        """Add *text* straight into the vocabulary.

        The funnel's result gates the boolean; exactly one call per learn.

        Args:
            text: the word to learn.

        Returns:
            True when the word was learned, False otherwise.
        """
        return self._learn(text) is not None
