# ******************************************************************************
# Copyright (c) 2026, RoXimn. All rights reserved.
# ******************************************************************************
"""Roman-script input engine for PyRaya.

A thin, lazily-loaded wrapper around a :class:`romanalfaz.RomanAlfaz`
dictionary engine. It merges the three edit-distance tiers (exact,
edit distance 1, edit distance 2) into a single ordered, globally
deduplicated list of :class:`Suggestion` objects, romanizes Arabic-script
words into the encoded roman form the lookup consumes, and exposes
:meth:`RomanInputEngine.learnRomanWord`, which learns an Arabic-script
word into the attached Vocabulary, guarded by full mappability. The
module also carries the :class:`_SharedEngine` holder owning the
application-wide shared :class:`Vocabulary` and the shared engine
every widget borrows, and the built-in :class:`AddWordDialog`, the
pure-UI learn-word dialog with live mappability feedback.

The engine (and its ~0.3 s cold dictionary load) is created on the first
overlay activation, or the first spell-check re-highlight whose block
contains a candidate word — never during widget construction. The
package's own ``qamoos.sym`` wordlist is the engine's only source —
loaded with ``includeBuiltIn=False``, so romanalfaz's bundled
``UrduWords5k.sym`` baseline never seeds the index; if it is missing or
malformed (:class:`romanalfaz.DictionaryNotFoundError`), the engine
surfaces an unavailable state rather than raising: suggestions are empty
and :meth:`RomanInputEngine.learnRomanWord` still works.
"""

import string
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QKeyEvent,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPalette,
    QPen,
    QResizeEvent,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractScrollArea,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QLineEdit,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)
from romanalfaz import DictionaryNotFoundError, RomanAlfaz, Script
from romanalfaz.algorithm import tafseerUrduAr2Rm
from romanalfaz.engine import Suggestion, Vocabulary

from .theme import TierCount, resolveTheme

__all__ = [
    "RomanInputEngine",
    "RomanOverlay",
    "AddWordDialog",
    "ArabicScriptRanges",
    "ArabicScriptSeparators",
    "ArabicScriptWordChars",
    "OverlayLayoutSpacing",
    "SuggestionListMargin",
    "SuggestionList",
    "RomanLineEdit",
    "MaxVisibleRows",
]

# ******************************************************************************
#: The package's own roman wordlist (SymSpell ``word$frequency`` lines),
#: loaded as the engine's only source on construction — ``includeBuiltIn=False``
#: keeps romanalfaz's bundled ``UrduWords5k.sym`` baseline out of the index.
_DefaultVocabulary = Path(__file__).with_name("qamoos.sym")

# ******************************************************************************
#: The vertical spacing between the overlay's line edit and its suggestion
#: list, in pixels. One constant (B5): the overlay's layout, its size hint,
#: and the host's flip/pinning arithmetic all budget this same gap — a
#: spelled-out literal in either module would silently diverge from the
#: other.
OverlayLayoutSpacing = 4

# ******************************************************************************
#: The horizontal margin the suggestion list leaves around a row on both
#: sides, in pixels. One constant (B5): the list's size hint and the line
#: edit's size hint split the same row budget, so the two hints stay
#: consistent under one number.
SuggestionListMargin = 6


#: The Arabic-script code point ranges: the script's own block and its
#: supplement, Extended-A, and presentation-form ranges. They are the domain
#: of the word-matter and separator classification below. The classification
#: is derived from Unicode general categories over these ranges rather than
#: hand-listed, so a character a hand list missed — a per-mille sign, a
#: presentation form pasted from a PDF, a supplementary-range letter — cannot
#: fall through the gap between the two tables.
ArabicScriptRanges: tuple[tuple[str, str], ...] = (
    ("\u0600", "\u06ff"),  # Arabic
    ("\u0750", "\u077f"),  # Arabic Supplement
    ("\u08a0", "\u08ff"),  # Arabic Extended-A
    ("\ufb50", "\ufdff"),  # Arabic Presentation Forms-A
    ("\ufe70", "\ufeff"),  # Arabic Presentation Forms-B
)


def _arabicScriptChars(*categories: str) -> frozenset[str]:
    """The Arabic-script characters in one of the given general categories.

    Args:
        categories: One-character general-category prefixes (``"L"`` for
            letters, ``"M"`` for marks, ``"P"`` for punctuation).

    Returns:
        Every character of :data:`ArabicScriptRanges` whose Unicode general
        category starts with one of ``categories``.
    """
    return frozenset(
        chr(codePoint)
        for start, end in ArabicScriptRanges
        for codePoint in range(ord(start), ord(end) + 1)
        if unicodedata.category(chr(codePoint))[0] in categories
    )


#: Arabic-script word matter: every letter (``L*``) and combining mark
#: (``M*``) in :data:`ArabicScriptRanges`. Digits (``Nd``), punctuation
#: (``P*``), symbols (``S*``), and format characters (``Cf``) in the same
#: ranges are boundaries: they never join a word run. The widget's
#: ``_isArabicChar`` is membership in this one derived set.
ArabicScriptWordChars: frozenset[str] = _arabicScriptChars("L", "M")

#: The punctuation marks of the Arabic script: every ``P*`` character in
#: :data:`ArabicScriptRanges` — the Arabic comma, semicolon, question mark,
#: and the Urdu full stop, plus the date, decimal, and thousands separators,
#: the per-mille and per-ten-thousand signs, the triple dot, the percent
#: sign, the five pointed star, and the ornate parentheses. They terminate a
#: word run exactly like the Latin marks do, and a separator-key commit on
#: one of them writes it out together with the committed word.
ArabicScriptSeparators: frozenset[str] = _arabicScriptChars("P")

#: Characters that trigger a separator-key commit: every punctuation mark
#: of the keyboard, every digit, space, newline, and the Arabic script's own
#: separator marks (:data:`ArabicScriptSeparators`). Digits are committing
#: keys too: a digit typed over an active overlay terminates the word and
#: commits, with the digit as the separator, exactly like the punctuation.
_Separators = set(string.punctuation) | set(string.digits) | {" ", "\n"} | ArabicScriptSeparators

#: The suggestion list's panel style: an opaque base, a subtle border, and
#: the rounded-corner radius. The list floats over the document text, so
#: the base must be opaque for the rows to stay readable. Every colour of
#: the panel and the rows — the tier tints, the selected-row highlight,
#: the undefined-word underline, the panel background, border, and text —
#: resolves per paint from :mod:`pyraya.theme`'s stop for the list's own
#: palette.
_ListRadius = 6

#: The maximum number of suggestion rows shown at once; the list scrolls to
#: keep the selected row visible while navigating.
MaxVisibleRows: int = 5

#: The margin added to the engine's longest roman word length to form the
#: input cap, in characters. The cap is a one-sided length approximation of
#: the exact "can this input still match" test — which depends on how many
#: vowels the pipeline can delete, only knowable after running the pipeline.
#: A typed word is cut off only if it is longer than the longest dictionary
#: word plus the search depth plus this margin AND carries at least three
#: removable vowels; two keeps that miss window narrow while still covering the
#: common over-typing pattern (doubled vowels), so a realistic word never
#: feels strangulated.
_InputLengthMargin: int = 2


# ******************************************************************************
@dataclass(frozen=True, slots=True)
class _SuggestionRow:
    """One rendered row of the passive suggestion list.

    Every row holds a :class:`Suggestion` (homogeneous); the undefined-word
    (``+ [..]``) row carries a default-constructed blank one.

    Args:
        suggestion: The suggestion backing the row; for the undefined-word
            row a blank :class:`Suggestion` (``isUndefined()`` true).
        arabic: The Arabic-script text drawn in the document font; for the
            undefined-word row this is the ``+ [<typed roman>]`` label
            (elided above 8 characters, display-only).
        tier: The edit-distance tier (0 = exact, 1, 2); -1 for the
            undefined-word row.
    """

    suggestion: Suggestion
    arabic: str
    tier: int


# ******************************************************************************
class RomanInputEngine:
    """Thin wrapper around a :class:`romanalfaz.RomanAlfaz` engine.

    The package's own wordlist (:data:`_DefaultVocabulary`, ``qamoos.sym``)
    is loaded on construction as the engine's only source — passed to
    :class:`RomanAlfaz` with ``includeBuiltIn=False``, so the bundled
    ``UrduWords5k.sym`` baseline never seeds the index — and the attached
    in-memory :class:`Vocabulary` is added via
    :meth:`RomanAlfaz.addVocabulary` (so local mutations automatically
    update the lookup index). The attached Vocabulary is the
    application-wide shared one, and :meth:`learnRomanWord` learns into
    it, guarded by full mappability.

    Args:
        localVocabulary: The in-memory dictionary to attach;
            ``None`` for a default-wordlist-only engine.
        distance: The maximum edit distance searched (tiers: exact,
            distance 1, …, distance ``distance``).
        maxPredictions: The per-tier candidate cap.
        maxSuggestions: The cap on the merged, deduplicated suggestion list.
    """

    def __init__(
        self,
        localVocabulary: Vocabulary | None = None,
        *,
        distance: int = 2,
        maxPredictions: int = 5,
        maxSuggestions: int = 10,
    ) -> None:
        self._localVocabulary = localVocabulary
        self._distance = distance
        self._maxPredictions = maxPredictions
        self._maxSuggestions = maxSuggestions
        self._alfaz: RomanAlfaz | None = None
        self.available = False
        try:
            # The package's own wordlist is the engine's only source:
            # passed to RomanAlfaz with includeBuiltIn=False, which keeps
            # the bundled UrduWords5k.sym baseline out of the index (0.3.0a4
            # composes explicit vocabularies additively with the built-in
            # base by default). A missing or malformed file surfaces as the
            # same unavailable state as a bundled-wordlist miss.
            defaultVocabulary = Vocabulary.load(str(_DefaultVocabulary))
            alfaz = RomanAlfaz(vocabularies=[defaultVocabulary], includeBuiltIn=False)
            if localVocabulary is not None:
                alfaz.addVocabulary(localVocabulary)
            self._alfaz = alfaz
            self.available = True
        except (DictionaryNotFoundError, OSError, ValueError):
            self._alfaz = None
            self.available = False

    # ==========================================================================
    @property
    def vocabularies(self) -> tuple[Vocabulary, ...]:
        """Every Vocabulary the engine consults, in attachment order.

        The complete complement behind ``hasWord``: the package's own
        qamoos default wordlist plus the attached local Vocabulary (the
        application-wide shared one). Empty when the engine is unavailable.

        Returns:
            A tuple of the engine's vocabularies.
        """
        if self._alfaz is None:
            return ()
        return tuple(self._alfaz.vocabularies)

    # ==========================================================================
    @property
    def maxInputLength(self) -> int:
        """The current input cap, in characters.

        ``maxRomanWordLength + distance + _InputLengthMargin``, read fresh
        from the engine on every access, so the cap tracks the collective
        vocabulary (qamoos plus any attached host Vocabulary, including
        learned words) with no staleness. Returns ``distance +
        _InputLengthMargin`` (i.e., ``maxRomanWordLength = 0``) when the
        engine is unavailable or its dictionary is empty.
        """
        alfaz = self._alfaz
        if alfaz is None:
            return self._distance + _InputLengthMargin
        return (alfaz.maxRomanWordLength or 0) + self._distance + _InputLengthMargin

    # ==========================================================================
    def suggest(self, romanWord: str) -> list[Suggestion]:
        """Suggest Arabic-script words for a roman word.

        Merges the three edit-distance tiers in tier order, deduplicates
        globally by Arabic word (the earlier tier wins), and caps the list
        at ``maxSuggestions``. The input word is truncated to
        :attr:`maxInputLength` before lookup (see :meth:`suggestTiers`); the
        truncation is internal and does not affect the commit path.

        Args:
            romanWord: The roman-script word to look up.

        Returns:
            The ordered, deduplicated, capped suggestion list; empty when the
            engine is unavailable or nothing matches.
        """
        return [suggestion for suggestion, _ in self.suggestTiers(romanWord)]

    # ==========================================================================
    def suggestTiers(self, romanWord: str) -> list[tuple[Suggestion, int]]:
        """Suggest Arabic-script words with each suggestion's tier index.

        Like :meth:`suggest`, but returns ``(suggestion, tier)`` pairs so the
        overlay can color-code rows by edit-distance tier (0 = exact,
        1 = distance 1, 2 = distance 2) without re-deriving the distance.

        The input word is first truncated to :attr:`maxInputLength` (the
        collective vocabulary's longest word plus the search depth plus the
        margin) so the per-keystroke cost stays bounded. The truncation is
        internal to the suggestion pathway: the line edit and the commit path
        are untouched, so a long typed word still commits in full.

        Args:
            romanWord: The roman-script word to look up.

        Returns:
            The tiered, globally deduplicated, capped list; empty when the
            engine is unavailable or nothing matches.
        """
        alfaz = self._alfaz
        if not self.available or alfaz is None:
            return []
        # Cap the input word to the collective vocabulary's longest word plus
        # the search depth plus the margin, so the per-keystroke suggest cost
        # stays bounded. The cap is internal to the suggestion pathway: the
        # line edit and the commit path are untouched, so a long typed word
        # still commits in full.
        cap = self.maxInputLength
        if len(romanWord) > cap:
            romanWord = romanWord[:cap]
        tierLists = alfaz.suggest(
            romanWord,
            distance=self._distance,
            maxPredictions=self._maxPredictions,
        )
        merged: list[tuple[Suggestion, int]] = []
        seen: set[str] = set()
        for tier, tierList in enumerate(tierLists):
            for suggestion in tierList:
                if suggestion.arabic in seen:
                    continue
                seen.add(suggestion.arabic)
                merged.append((suggestion, tier))
                if len(merged) >= self._maxSuggestions:
                    return merged
        return merged

    # ==========================================================================
    def suggestArabicTiers(self, arabicWord: str) -> list[tuple[Suggestion, int]]:
        """Suggest Arabic-script words for Arabic-script input, by tier.

        The arabic-script twin of :meth:`suggestTiers`: the input is looked
        up in the normalized arabic dictionary (romanalfaz's ``Script.ARABIC``
        pathway) instead of the encoded-roman dictionary, so no
        romanization round trip is needed. The arabic dictionary is keyed on
        normalized words — positional variants, presentation forms, and
        lam-alef ligatures fold — so a suggestion is the dictionary key
        itself, carrying the frequency summed across the surface forms that
        normalize alike; a known word lands in the exact tier. Roman-script
        input matches nothing in this pathway and yields empty tiers.

        Args:
            arabicWord: The Arabic-script word to look up.

        Returns:
            The tiered, globally deduplicated, capped list of
            ``(suggestion, tier)`` pairs; empty when the engine is
            unavailable, the input is empty, or nothing matches.
        """
        alfaz = self._alfaz
        if not self.available or alfaz is None or not arabicWord:
            return []
        # Cap the input word like the roman pathway does, so a pathological
        # segment cannot blow up the lookup cost.
        cap = self.maxInputLength
        if len(arabicWord) > cap:
            arabicWord = arabicWord[:cap]
        tierLists = alfaz.suggest(
            arabicWord,
            distance=self._distance,
            maxPredictions=self._maxPredictions,
            script=Script.ARABIC,
        )
        merged: list[tuple[Suggestion, int]] = []
        seen: set[str] = set()
        for tier, tierList in enumerate(tierLists):
            for suggestion in tierList:
                if suggestion.arabic in seen:
                    continue
                seen.add(suggestion.arabic)
                merged.append((suggestion, tier))
                if len(merged) >= self._maxSuggestions:
                    return merged
        return merged

    # ==========================================================================
    def hasWord(self, arabicWord: str) -> bool:
        """Whether the dictionary knows the given Arabic-script word.

        A plain membership check on the romanalfaz engine (normalized
        spelling comparison); no edit-distance suggestions are generated.

        Args:
            arabicWord: The Arabic-script word to check.

        Returns:
            True if the word is in the dictionary; False when the engine
            is unavailable (mirroring ``suggest`` / ``suggestTiers``) or
            the word is not known.
        """
        alfaz = self._alfaz
        if not self.available or alfaz is None:
            return False
        return alfaz.hasWord(arabicWord)

    # ==========================================================================
    def segmentPhrase(self, arabicWord: str) -> str | None:
        """Segment run-together Arabic-script text by inserting missing spaces.

        Thin wrapper over ``RomanAlfaz.segmentWords`` (renamed from
        ``wordSegmentation`` in romanalfaz 0.3.0a4) at edit distance zero:
        the input is preserved code point for code point (positional
        variants, tatweel, diacritics, punctuation, digits, and existing
        spacing all ride through) with a space inserted at each boundary.
        The index stays in sync with the attached Vocabulary, so learned
        words participate immediately.

        Args:
            arabicWord: The Arabic-script text to segment.

        Returns:
            The input with the missing spaces inserted, or ``None`` when
            there is nothing to insert or the engine is unavailable.
        """
        alfaz = self._alfaz
        if not self.available or alfaz is None:
            return None
        return alfaz.segmentWords(arabicWord)

    # ==========================================================================
    def romanizeArabic(self, arabicWord: str) -> str:
        """Romanize an Arabic-script word into the encoded roman form.

        Uses ``tafseerUrduAr2Rm`` and lowercases the result, so the form
        round-trips exactly with the romanalfaz lookup (e.g. ``خوش`` →
        ``khosh``, ``میری`` → ``myry``, ``دوست`` → ``dost``). Vowel-like
        marks derived from ی/ہ/ے are kept when present and dropped
        otherwise.

        Args:
            arabicWord: The Arabic-script word to romanize.

        Returns:
            The lowercased encoded roman.
        """
        encoded, _undef = tafseerUrduAr2Rm(arabicWord)
        return encoded.lower()

    # ==========================================================================
    def learnRomanWord(self, arabicWord: str) -> str:
        """Learn an Arabic-script word into the attached Vocabulary.

        Mappability is validated **before** the mutation:
        ``tafseerUrduAr2Rm`` must return ``undef == 0``, because the
        recompile the mutation triggers hard-asserts ``undef == 0`` and names
        the offending word. ``add`` with ``isCompleted=True`` is one
        mutation — one change notification, one ``recompileLookup`` — and
        the word lands in ``completed`` so the host's ``Vocabulary.save``
        persists it. ``add`` is idempotent: a retry increments the count,
        never duplicates the entry.

        Args:
            arabicWord: The Arabic-script word to learn.

        Returns:
            The Arabic word, unchanged.

        Raises:
            AssertionError: When no Vocabulary is attached, or the word is
                unmappable.
        """
        _encoded, undef = tafseerUrduAr2Rm(arabicWord)
        if self._localVocabulary is None:
            raise AssertionError("no Vocabulary attached")
        if undef:
            raise AssertionError(f"unmappable word {arabicWord!r}: {undef} unmapped character(s)")
        self._localVocabulary.add(arabicWord, isCompleted=True)
        return arabicWord


# ******************************************************************************
class AddWordDialog(QDialog):
    """Built-in learn-word dialog.

    An editable Arabic-script word field (pre-filled with the trigger
    word), a read-only roman preview, and live mappability feedback:
    OK is enabled only while the field is non-empty **and** mappable
    (``tafseerUrduAr2Rm`` returns ``undef == 0``). OK accepts the dialog;
    Cancel rejects it. The dialog is pure UI — it never mutates the
    Vocabulary; the caller learns the returned word.

    Fonts follow the editor split: the word field and the roman preview
    carry an explicit editor font (pushed through :meth:`applyEditorFont`
    — the dialog is parentless, so the widget supplies it), while the
    chrome keeps the app/UI font.
    """

    def __init__(self, prefill: str = "", hint: str = "", parent: QWidget | None = None) -> None:
        """Create the learn-word dialog.

        Args:
            prefill: The Arabic-script word pre-filled into the field
                (typically the trigger word).
            hint: The roman text shown in the preview while the field is
                empty (the typed roman); ``""`` shows the ``"—"``
                placeholder.
            parent: The parent widget.
        """
        super().__init__(parent)
        self._hint = hint
        self._field = QLineEdit(self)
        self._field.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        # Read-only by construction: the preview is a plain QLabel whose
        # text is driven solely by ``_updatePreview``; the no-interaction
        # flag keeps it inert under the mouse as well.
        self._preview = QLabel(self)
        self._preview.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        self._buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        self._buttons.clicked.connect(self._onButtonClicked)
        self._field.textChanged.connect(self._updatePreview)
        layout = QVBoxLayout(self)
        layout.addWidget(self._field)
        layout.addWidget(self._preview)
        layout.addWidget(self._buttons)
        self._field.setText(prefill)
        # ``setText("")`` on an already-empty field emits no
        # ``textChanged``, so seed the preview explicitly either way.
        self._updatePreview()

    # ==========================================================================
    def word(self) -> str:
        """The Arabic word in the field (``""`` when empty)."""
        return self._field.text()

    # ==========================================================================
    def applyEditorFont(self, font: QFont) -> None:
        """Push the editor font into the content surfaces.

        The font split: the word field and the roman preview carry an
        explicit editor font, while the chrome — the OK/Cancel button box —
        keeps the app/UI font (the dialog's base). The dialog is created
        parentless, so it cannot capture the editor font itself: the widget
        pushes it here at creation and on every live editor font change.

        Args:
            font: The editor's font to apply to the content surfaces.
        """
        self._field.setFont(QFont(font))
        self._preview.setFont(QFont(font))

    # ==========================================================================
    def _onButtonClicked(self, button: QAbstractButton) -> None:
        """OK accepts the dialog; Cancel rejects it.

        ``QDialogButtonBox.clicked`` emits ``clicked(QAbstractButton*)`` —
        one argument, no ``StandardButton`` overload — so the button is
        matched by identity against the box's standard buttons.
        """
        if button is self._buttons.button(QDialogButtonBox.StandardButton.Ok):
            self.accept()
        elif button is self._buttons.button(QDialogButtonBox.StandardButton.Cancel):
            self.reject()

    # ==========================================================================
    def _updatePreview(self) -> None:
        """Update the preview text and the OK button's state.

        An empty field shows the hint (or ``"—"``) and disables OK; an
        unmappable word shows a warning naming the unmappable character
        count and disables OK; a mappable word shows its lowercased
        ``tafseerUrduAr2Rm`` roman form (the
        :meth:`RomanInputEngine.romanizeArabic` form) and enables OK.
        """
        okButton = self._buttons.button(QDialogButtonBox.StandardButton.Ok)
        assert okButton is not None
        text = self._field.text()
        if not text:
            self._preview.setText(self._hint or "—")
            okButton.setEnabled(False)
            return
        encoded, undef = tafseerUrduAr2Rm(text)
        if undef:
            unit = "character" if undef == 1 else "characters"
            self._preview.setText(f"unmappable: {undef} {unit}")
            okButton.setEnabled(False)
            return
        self._preview.setText(encoded.lower())
        okButton.setEnabled(True)


# ******************************************************************************
class _SharedEngine(QObject):
    """The application-wide shared engine and Vocabulary holder.

    Created once per process (the module-level ``_sharedEngine``
    singleton). Owns the shared :class:`romanalfaz.Vocabulary` and the
    shared :class:`RomanInputEngine` (which wraps the shared
    :class:`romanalfaz.RomanAlfaz` and attaches the shared Vocabulary) —
    so one ``Vocabulary.add`` triggers exactly one change notification
    and one index update regardless of widget count, and the ~0.3 s
    dictionary cold load happens once per process.

    The holder also observes every Vocabulary the engine consults (the
    qamoos default wordlist and the shared local Vocabulary): it appends
    its own callback to each vocabulary's ``onChangeCallbacks`` when the
    engine is built, detaches them when the engine is discarded, and
    re-emits :attr:`vocabularyChanged` on any mutation — so a direct
    ``localDictionary().add(...)`` or a change to the engine's default
    wordlist reaches the widgets as well.
    """

    #: Emitted whenever any Vocabulary the engine consults is mutated, or
    #: when :meth:`replaceVocabulary` installs a new shared Vocabulary.
    vocabularyChanged = Signal()

    def __init__(self) -> None:
        super().__init__()
        self._vocabulary = Vocabulary()
        self._engine: RomanInputEngine | None = None
        self._hookedVocabularies: list[tuple[Vocabulary, Callable[[], None]]] = []
        self._vocabularyCallback: Callable[[], None] = self._onVocabularyChanged

    # ==========================================================================
    @property
    def vocabulary(self) -> Vocabulary:
        return self._vocabulary

    # ==========================================================================
    def engine(self) -> RomanInputEngine:
        """Return the shared engine, creating it lazily on first use."""
        if self._engine is None:
            self._engine = RomanInputEngine(localVocabulary=self._vocabulary)
            self._hookVocabularies(self._engine)
        return self._engine

    # ==========================================================================
    def replaceVocabulary(self, vocabulary: Vocabulary) -> None:
        """Swap the shared Vocabulary and discard a cached engine."""
        self._detachVocabularyHooks()
        self._vocabulary = vocabulary
        self._engine = None
        self.vocabularyChanged.emit()

    # ==========================================================================
    def reset(self) -> None:
        """Test-only seam: a fresh empty Vocabulary, engine discarded."""
        self._detachVocabularyHooks()
        self._vocabulary = Vocabulary()
        self._engine = None

    # ==========================================================================
    def _hookVocabularies(self, engine: RomanInputEngine) -> None:
        """Attach the change callback to every Vocabulary the engine consults."""
        for vocabulary in engine.vocabularies:
            if any(vocabulary is hooked for hooked, _ in self._hookedVocabularies):
                continue
            vocabulary.onChangeCallbacks.append(self._vocabularyCallback)
            self._hookedVocabularies.append((vocabulary, self._vocabularyCallback))

    # ==========================================================================
    def _detachVocabularyHooks(self) -> None:
        """Detach every change callback this holder attached."""
        for vocabulary, callback in self._hookedVocabularies:
            while callback in vocabulary.onChangeCallbacks:
                vocabulary.onChangeCallbacks.remove(callback)
        self._hookedVocabularies.clear()

    # ==========================================================================
    def _onVocabularyChanged(self) -> None:
        """One hooked vocabulary mutated: fan the fact out to the widgets."""
        self.vocabularyChanged.emit()


# ******************************************************************************
_sharedEngine = _SharedEngine()


# ******************************************************************************
class SuggestionList(QWidget):
    """Passive row display for roman-input suggestions.

    A lightweight widget that renders each row with only its Arabic-script
    text in the document font, color-coded by edit-distance tier (green =
    exact, orange = distance 1, red = distance 2). The selected row is
    emphasized with a stronger tint and an accent border; the undefined-word
    (Learn) row is drawn in a distinct dashed gray style. At most
    ``maxVisibleRows`` rows are shown at once; the list scrolls so the
    selected row stays visible while navigating. The preferred width covers
    the widest rendered row with the configurable margin on both sides, so
    no row's text is clipped. The rows sit on an opaque panel with a subtle
    border and rounded corners, so the list stays readable when it overlaps
    the document text; the panel's colours — tier tints, selected-row
    emphasis, undefined-word underline, background, border, and text —
    resolve per paint from :mod:`pyraya.theme`'s stop for the widget's own
    palette, so the list follows a theme change like the document does.

    This widget never takes focus — all key handling lives in the overlay's
    :class:`RomanLineEdit`.
    """

    def __init__(
        self,
        font: QFont,
        parent: QWidget | None = None,
        maxVisibleRows: int = MaxVisibleRows,
        margin: int = SuggestionListMargin,
    ) -> None:
        """Create the suggestion list.

        Args:
            font: The document font used to render the Arabic words.
            parent: The parent widget (the overlay).
            maxVisibleRows: The maximum number of rows shown at once; the
                list scrolls to keep the selected row in view.
            margin: The horizontal margin (in pixels) left on both sides of
                the widest rendered row.
        """
        super().__init__(parent)
        self._maxVisibleRows = maxVisibleRows
        self._margin = margin
        self._rows: list[_SuggestionRow] = []
        self._selectedIndex: int = -1
        self._firstRow: int = 0
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Maximum)
        # The list floats over the document: keep the widget backing
        # transparent so only the opaque panel painted in ``paintEvent``
        # covers the text behind, and the rounded corners stay clear.
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        # The font is the widget's own live font: metrics are read fresh
        # from it on every use, so a later setFont repoints paint, row
        # height, and size hints together.
        self.setFont(font)

    # ==========================================================================
    def setRows(self, rows: list[_SuggestionRow]) -> None:
        """Replace the rendered rows and reset the selection to row 0."""
        self._rows = list(rows)
        self._selectedIndex = 0 if self._rows else -1
        self._firstRow = 0
        self.setVisible(bool(self._rows))
        self.updateGeometry()
        self.update()

    # ==========================================================================
    def rowCount(self) -> int:
        """The number of rendered rows."""
        return len(self._rows)

    # ==========================================================================
    def selectedIndex(self) -> int:
        """The highlighted row index, or -1 when there are no rows."""
        return self._selectedIndex

    # ==========================================================================
    def firstRow(self) -> int:
        """The index of the topmost visible row."""
        return self._firstRow

    # ==========================================================================
    def visibleRowCount(self) -> int:
        """The number of rows that fit in the widget's current height."""
        return max(1, self.height() // self._rowHeight())

    # ==========================================================================
    def select(self, index: int) -> None:
        """Highlight the given row (ignored when out of range).

        The visible window is scrolled so the highlighted row stays in view.
        """
        if 0 <= index < len(self._rows):
            self._selectedIndex = index
            self._scrollToRow(index)
            self.update()

    # ==========================================================================
    def rowHeight(self) -> int:
        """One row's height: the font line height plus padding."""
        return self._rowHeight()

    # ==========================================================================
    def quantizedHeight(self, height: int) -> int:
        """The greatest exact number of rows that fits in ``height``.

        Args:
            height: A pixel height, typically the widget's own current height.

        Returns:
            ``height`` rounded down to an integral multiple of the row
            height (``0`` before the first row's threshold): the widget's
            own panel only ever reaches the bottom edge of its last
            visible row, so no blank strip of list background is painted
            below the rows.
        """
        rowHeight = self._rowHeight()
        if rowHeight <= 0:
            return max(0, height)
        return max(0, height - (height % rowHeight))

    # ==========================================================================
    def selectedRow(self) -> _SuggestionRow | None:
        """The highlighted row, or ``None`` when no row is highlighted."""
        if 0 <= self._selectedIndex < len(self._rows):
            return self._rows[self._selectedIndex]
        return None

    # ==========================================================================
    def selectedSuggestion(self) -> Suggestion | None:
        """The highlighted suggestion, or ``None`` when no row is selected."""
        row = self.selectedRow()
        return row.suggestion if row is not None else None

    # ==========================================================================
    def isUndefinedWordSelected(self) -> bool:
        """True when the highlighted row is the undefined-word (Learn) row."""
        row = self.selectedRow()
        return row is not None and row.suggestion.isUndefined()

    # ==========================================================================
    def sizeHint(self) -> QSize:
        """The preferred size: the widest row plus margin, up to ``maxVisibleRows`` rows.

        The width covers the widest rendered row with the margin on both
        sides, so no row's text is clipped; the height is capped at the
        visible-row limit, so the list scrolls rather than growing with the
        full suggestion count.
        """
        if not self._rows:
            return QSize(0, 0)
        width = max(self._rowWidth(row) for row in self._rows)
        width += 2 * self._margin
        visible = min(len(self._rows), self._maxVisibleRows)
        return QSize(width, self._rowHeight() * visible)

    # ==========================================================================
    def _rowHeight(self) -> int:
        """One row's height: the current font's line height plus padding."""
        return self.fontMetrics().height() + 6

    # ==========================================================================
    def _rowWidth(self, row: _SuggestionRow) -> int:
        """The row's text width in the current font."""
        return self.fontMetrics().horizontalAdvance(row.arabic)

    # ==========================================================================
    def changeEvent(self, event: QEvent) -> None:
        """Refresh geometry and scroll window when the font changes.

        The rows keep no font or metrics snapshot: paint, row height, and
        the size hint all read the widget's live font. A font change can
        still resize the rows and change how many fit, so the geometry is
        invalidated, the selected row re-clamped into view, and the panel
        repainted.
        """
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:
            self.updateGeometry()
            if self._selectedIndex >= 0:
                self._scrollToRow(self._selectedIndex)
            else:
                self._firstRow = 0
            self.update()

    # ==========================================================================
    def resizeEvent(self, event: QResizeEvent) -> None:
        """Re-clamp the scroll window and repaint when the widget is resized."""
        super().resizeEvent(event)
        if self._selectedIndex >= 0:
            self._scrollToRow(self._selectedIndex)
        else:
            self._firstRow = 0
        self.update()

    # ==========================================================================
    def _scrollToRow(self, index: int) -> None:
        """Scroll the visible window so the row at ``index`` is in view."""
        count = len(self._rows)
        visible = self.visibleRowCount()
        if index < self._firstRow:
            self._firstRow = index
        elif index >= self._firstRow + visible:
            self._firstRow = index - visible + 1
        self._firstRow = max(0, min(self._firstRow, count - visible))

    # ==========================================================================
    def paintEvent(self, event: QPaintEvent) -> None:
        """Draw the visible rows: tier tints, the selected-row accent, text.

        Rows outside the visible window — above ``firstRow`` or below the
        widget's bottom — are not drawn.

        The rows sit on an opaque panel with a border and rounded corners:
        the list floats over the document, so a transparent base would let
        the document text show through the rows and make them unreadable.
        The panel's base and the rows' text read the host palette's ``Base``
        and ``Text`` roles per paint; the tints and accents resolve per
        paint from the theme stop for the widget's own palette, so a theme
        or palette change repoints the panel without a paint-event hook.
        """
        if not self._rows:
            return
        tokens = resolveTheme(self.palette())
        semantic = tokens.semantic
        tierForegrounds = (
            semantic.success.foreground,
            semantic.warning.foreground,
            semantic.danger.foreground,
        )
        last = min(len(self._rows), self._firstRow + self.visibleRowCount())
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(
            QRectF(0.5, 0.5, self.width() - 1, self.height() - 1),
            _ListRadius,
            _ListRadius,
        )
        # The opaque base is painted first, so the translucent tier tints
        # composite over it rather than over the document behind.
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self.palette().color(QPalette.ColorRole.Base))
        painter.drawPath(path)
        # The rows are clipped to the panel so no tint pokes past the
        # rounded corners.
        painter.setClipPath(path)
        # NoBrush so the row and border strokes below only draw outlines
        # rather than re-filling the panel with the base color.
        painter.setBrush(Qt.BrushStyle.NoBrush)
        font = self.font()
        metrics = self.fontMetrics()
        rowHeight = self._rowHeight()
        baseline = metrics.ascent() + (rowHeight - metrics.height()) // 2
        painter.setFont(font)
        for i in range(self._firstRow, last):
            y = (i - self._firstRow) * rowHeight
            row = self._rows[i]
            undefined = row.suggestion.isUndefined()
            if undefined:
                color = tokens.undefinedWord
            else:
                fg = tierForegrounds[row.tier]
                color = QColor(fg.red(), fg.green(), fg.blue(), tokens.rowTintAlpha)
            if i == self._selectedIndex:
                color = QColor(color.red(), color.green(), color.blue(), tokens.selectedAlpha)
            painter.fillRect(QRect(0, y, self.width(), rowHeight), QBrush(color))
            if i == self._selectedIndex:
                painter.setPen(QPen(tokens.accentBorder, 1))
            elif undefined:
                painter.setPen(QPen(tokens.undefinedWord, 1, Qt.PenStyle.DashLine))
            else:
                painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRect(0, y, self.width() - 1, rowHeight - 1)

            painter.setPen(QPen(self.palette().color(QPalette.ColorRole.Text)))
            arabicWidth = metrics.horizontalAdvance(row.arabic)
            x = self.width() - self._margin - arabicWidth
            painter.drawText(x, y + baseline, row.arabic)
        # The border is stroked on top of the rows, after clearing the clip
        # so the outer half of the stroke is not clipped away.
        painter.setClipping(False)
        painter.setPen(QPen(tokens.listBorder, 1))
        painter.drawPath(path)
        painter.end()


# ******************************************************************************
class RomanLineEdit(QLineEdit):
    """The overlay's roman line edit — all key handling lives here.

    The roman text renders in left-to-right character order, so position 0 is
    the visually left edge and the text end the visually right edge. Typing
    letters/digits edits the roman text and refreshes the suggestions
    synchronously. Space and any typed punctuation character commit the
    selected suggestion together with the separator character; a plain
    Enter commits the word without one, and Ctrl+Enter commits the word
    plus a newline. Left at the visually left edge, or Right at the
    visually right edge, commits at the edge (no separator character);
    in-text Left/Right move the cursor visually left/right without
    committing. Up/Down move the highlighted suggestion with wraparound;
    Ctrl+Up and Ctrl+Down (the exact Ctrl mask, no Shift/Alt/Meta) commit
    the selected word bare and move the document cursor one line up or
    down. Esc emits ``canceled`` with the key's modifiers: the host
    distinguishes a plain Esc (dismiss only) from Ctrl+Esc (dismiss plus
    assist mode off) by them. Wheel events are explicitly
    forwarded to the nearest scroll-area ancestor, because
    ``QCoreApplication.sendEvent`` does not bubble to parents.

    The line edit is mouse-transparent (``WA_TransparentForMouseEvents``):
    mouse presses in the document area reach the document even while the
    overlay is shown, so a click or drag over the word never lands in the
    line edit. Keyboard focus is independent of mouse hit-testing — the host
    still calls ``setFocus`` to put the keys there.
    """

    def __init__(self, overlay: "RomanOverlay", parent: QWidget | None = None) -> None:
        """Create the line edit bound to its overlay.

        Args:
            overlay: The owning :class:`RomanOverlay`.
            parent: The parent widget (the overlay).
        """
        super().__init__(parent)
        # Mouse-transparent: presses over the word reach the document (see
        # the class docstring); keyboard focus is unaffected.
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._overlay = overlay

    # ==========================================================================
    def wheelEvent(self, event: QWheelEvent) -> None:
        """Forward the wheel event into the nearest scroll-area ancestor.

        ``QCoreApplication.sendEvent`` neither bubbles wheel events to
        parents nor dispatches them onto a scroll area, so the ancestor's
        ``wheelEvent`` is invoked directly.
        """
        node: QObject | None = self._overlay.parent()
        while node is not None and not isinstance(node, QAbstractScrollArea):
            node = node.parent()
        if isinstance(node, QAbstractScrollArea):
            node.wheelEvent(event)
        event.accept()

    # ==========================================================================
    def sizeHint(self) -> QSize:
        """The preferred size: the typed text's advance plus margin per side.

        The width is the content width of the typed roman text plus the
        suggestion list's margin (:data:`SuggestionListMargin`) on both
        sides, not the generic ``QLineEdit`` default, so the overlay covers
        only the word and the typed text.
        """
        base = super().sizeHint()
        width = self.fontMetrics().horizontalAdvance(self.text()) + 2 * SuggestionListMargin
        return QSize(width, base.height())

    # ==========================================================================
    def keyPressEvent(self, event: QKeyEvent) -> None:
        """Handle the overlay key table (see the spec key-handling table)."""
        overlay = self._overlay
        key = event.key()
        text = event.text()
        modifiers = event.modifiers().value
        if key == Qt.Key.Key_Escape:
            overlay.canceled.emit(modifiers)
            event.accept()
            return
        if key in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            # Up/Down with the exact Ctrl mask (no Shift/Alt/Meta) commits
            # the selected word bare and moves the document cursor one
            # line; every other Up/Down (plain, Ctrl+Shift, …) navigates
            # the suggestion list.
            if modifiers == Qt.KeyboardModifier.ControlModifier.value:
                overlay.commit(key, text, modifiers)
                event.accept()
                return
            overlay.moveSelection(-1 if key == Qt.Key.Key_Up else 1)
            event.accept()
            return
        if key in (Qt.Key.Key_Space, Qt.Key.Key_Return) or (text and text in _Separators):
            overlay.commit(key, text, modifiers)
            event.accept()
            return
        if key == Qt.Key.Key_Left and self.cursorPosition() == 0:
            overlay.commit(key, text, modifiers)
            event.accept()
            return
        if key == Qt.Key.Key_Right and self.cursorPosition() == len(self.text()):
            overlay.commit(key, text, modifiers)
            event.accept()
            return
        super().keyPressEvent(event)


# ******************************************************************************
class RomanOverlay(QWidget):
    """Frameless, non-modal overlay for roman-script editing of an Arabic word.

    A small child widget (typically parented to the host widget's viewport,
    so it scrolls with the text automatically) containing a
    :class:`RomanLineEdit` — where all editing happens — and a passive
    :class:`SuggestionList`: below the line edit by default, or above it in
    the flipped orientation (:meth:`setListAbove`), so the host can keep the
    line edit pinned to a low anchor when the list no longer fits below. The
    overlay uses a right-to-left layout direction with right-aligned text, so
    typed text grows leftward from the word's right edge, matching the
    document flow.

    The overlay is mouse-transparent (``WA_TransparentForMouseEvents``): no
    part of it intercepts mouse presses, so clicks, drags, shift-drags, and
    double-clicks in the document area reach the document even while the
    overlay is shown. Nothing in the overlay relies on mouse events — the
    suggestion list is a passive NoFocus display and the line edit handles
    only keys — so transparency is safe on both the container and the line
    edit.

    The host widget positions and sizes the overlay over the word's rectangle
    and consumes the signals below.

    Signals:
        committed: ``(typedRoman: str, selected: object, key: int,
            keyText: str, modifiers: int)`` — emitted on a committing key
            stroke: a separator-key commit (Space, Enter, typed punctuation —
            a plain Enter commits the word without a newline, Ctrl+Enter
            commits the word plus a newline, and Ctrl+Up / Ctrl+Down commit
            the word bare and move the document cursor one line up or down),
            or an edge commit (Left at the
            visually left edge, i.e. the start of the text, or Right at the
            visually right edge, i.e. the end, which commits without a
            separator). ``typedRoman`` is the overlay's typed text;
            ``selected`` is the highlighted row's :class:`Suggestion` — the
            undefined-word row emits a blank ``Suggestion`` (``isUndefined()``
            true, ``encodedRoman`` set to the typed roman) — or ``None`` only
            when no row is selected (empty text); ``key`` is the committing
            ``Qt.Key``, ``keyText`` its ``event.text()``, and ``modifiers``
            the committing ``Qt.KeyboardModifiers``.
        canceled: ``(modifiers: int)`` — emitted when Esc is pressed,
            carrying the key event's ``Qt.KeyboardModifiers`` value: the
            host distinguishes a plain Esc (dismiss only, assist stays on)
            from Ctrl+Esc (dismiss plus assist off) by it.
    """

    committed = Signal(str, object, int, str, int)
    canceled = Signal(int)

    def __init__(
        self,
        engine: RomanInputEngine,
        font: QFont,
        parent: QWidget | None = None,
    ) -> None:
        """Create the overlay bound to a roman-input engine.

        Args:
            engine: The :class:`RomanInputEngine` used for suggestions.
            font: The document font, so suggested Arabic previews exactly as
                it will render in the document.
            parent: The parent widget (typically the host's viewport).
        """
        super().__init__(parent)
        # Mouse-transparent on both this container and the line edit: the
        # container is a plain QWidget that ignores mouse events, and the
        # line edit must not intercept presses meant for the document (see
        # the class docstring).
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._engine = engine
        self.setFont(font)
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self._lineEdit = RomanLineEdit(self)
        self._lineEdit.setAlignment(Qt.AlignmentFlag.AlignRight)
        self._list = SuggestionList(font, self)
        # The default orientation: the line edit on top, the suggestion list
        # below it. ``setListAbove`` swaps the two when the host needs the
        # list above the line edit (the flipped orientation over a low
        # anchor); the footprint is the same in both.
        self._listAbove = False
        layout = QVBoxLayout(self)
        self._layout = layout
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(OverlayLayoutSpacing)
        layout.addWidget(self._lineEdit)
        layout.addWidget(self._list)
        # A trailing stretch absorbs any leftover vertical space when the
        # suggestion list is shorter than the overlay (or hidden for empty
        # text). Without it, QBoxLayout splits the leftover across the layout
        # gaps, and the line edit drifts away from its anchor edge — down in
        # the default orientation, up in the flipped one — every time the
        # list's height changes during editing.
        layout.addStretch()
        # The rows refresh on every line-edit text change, connected here
        # before the host's ``_ensureOverlay`` hook, so the refresh always
        # precedes the host's re-placement: the placement's width derives
        # from the suggestion list's hint, so a placement on the previous
        # keystroke's rows would size the overlay for the previous text.
        self._lineEdit.textChanged.connect(self.refreshSuggestions)

    # ==========================================================================
    def setFont(self, font: QFont) -> None:  # pyrefly: ignore [bad-override]
        """Apply ``font`` to the overlay and both of its child widgets.

        The overlay's own font is set first; the line edit and suggestion
        list are then updated explicitly, so both follow even after an
        earlier explicit font assignment or a parent cascade. The list's
        metrics are live, so its row height and size hint follow at once.
        """
        super().setFont(font)
        lineEdit = getattr(self, "_lineEdit", None)
        if lineEdit is not None:
            lineEdit.setFont(font)
        suggestionList = getattr(self, "_list", None)
        if suggestionList is not None:
            suggestionList.setFont(font)

    # ==========================================================================
    def engine(self) -> RomanInputEngine:
        """The roman-input engine this overlay uses."""
        return self._engine

    # ==========================================================================
    def lineEdit(self) -> RomanLineEdit:
        """The overlay's roman line edit (all editing happens here)."""
        return self._lineEdit

    # ==========================================================================
    def suggestionList(self) -> SuggestionList:
        """The passive suggestion row display (below the line edit by default,
        above it in the flipped orientation)."""
        return self._list

    # ==========================================================================
    def listAbove(self) -> bool:
        """Whether the suggestion list is laid out above the line edit."""
        return self._listAbove

    # ==========================================================================
    def setListAbove(self, above: bool) -> None:
        """Lay the suggestion list above or below the line edit.

        The default orientation has the list below the line edit; the
        flipped orientation, which the host uses when the list would
        overflow the viewport below the anchor, puts the list above it.
        The line edit's slot in the layout swaps accordingly — the host
        re-places the overlay so the line edit stays pinned to the anchor
        in both orientations — while the trailing stretch remains last, so
        the line edit stays anchored to the orientation's outer edge and
        the list's height changes during editing never displace it. The
        swap is applied immediately (the layout is re-activated), so the
        caller can read the line edit's in-overlay position right away
        even when the overlay's size is unchanged.

        Args:
            above: True for the flipped orientation (the list above the
                line edit), False for the default (the list below it).
        """
        if above == self._listAbove:
            return
        self._listAbove = above
        layout = self._layout
        layout.removeWidget(self._list)
        layout.insertWidget(0 if above else 1, self._list)
        # ``update()`` only queues a layout request, which the event loop
        # processes after the current call returns: if the host then re-
        # places the overlay without a size change (the flipped footprint
        # can equal the previous one, so the resize is a no-op and the
        # layout is not re-run), the swap would not be applied yet and the
        # host would read the line edit's in-overlay position stale.
        # ``activate()`` applies the new order immediately, so the host's
        # re-anchor sees the swapped layout.
        layout.activate()

    # ==========================================================================
    def setText(self, roman: str) -> None:
        """Set the line edit's roman text.

        The rows refresh through the line edit's ``textChanged`` signal
        (connected in the constructor), so the caller can read them back
        immediately — except when the text is unchanged, in which case no
        signal fires and the rows are already current for it.

        Args:
            roman: The roman-script text to edit (e.g. the romanized form of
                the word under the cursor, or the first typed character).
        """
        self._lineEdit.setText(roman)
        self._lineEdit.setCursorPosition(len(roman))

    # ==========================================================================
    def _learnRowLabel(self, text: str) -> str:
        """The undefined-word row's display label for the typed roman.

        Words of at most 8 characters display in full; longer words elide
        to their first and last 4 characters with ``..`` between, capping
        the label at 14 Latin characters (``+ [`` + 10 + ``]``) and thus
        the suggestion list's maximum width. Display-only: the row's
        suggestion still carries the full typed roman, so a commit writes
        the complete word.
        """
        if len(text) > 8:
            text = text[:4] + ".." + text[-4:]
        return f"+ [{text}]"

    # ==========================================================================
    def refreshSuggestions(self) -> None:
        """Rebuild the suggestion rows from the current line-edit text.

        Empty text hides the list. A non-empty text appends a trailing
        undefined-word row, ``+ [<typed roman>]`` (input above 8 characters
        elided to its first and last 4 with ``..`` between) after every
        suggestion row regardless of match tier — an exact match included,
        not withheld at tier 0 — unless the engine is unavailable, in
        which case no rows and no undefined-word row are offered.
        """
        text = self._lineEdit.text()
        if not text:
            self._list.setRows([])
            return
        tiered = self._engine.suggestTiers(text)
        rows: list[_SuggestionRow] = []
        for suggestion, tier in tiered:
            # The row palette stops at the deepest tier it defines: an
            # engine built with a larger ``distance`` yields deeper tiers,
            # which are clipped to :data:`TierCount` so the paint stays
            # total.
            rows.append(
                _SuggestionRow(
                    suggestion=suggestion,
                    arabic=suggestion.arabic,
                    tier=min(tier, TierCount - 1),
                ),
            )
        if self._engine.available:
            # The undefined-word row is constructed from a default-constructed
            # blank Suggestion carrying the typed roman, so the commit emits
            # it like any other row's suggestion; the label is display-only
            # (elided above 8 characters), never the committed text.
            rows.append(
                _SuggestionRow(
                    suggestion=Suggestion(encodedRoman=text),
                    arabic=self._learnRowLabel(text),
                    tier=-1,
                ),
            )
        self._list.setRows(rows)

    # ==========================================================================
    def moveSelection(self, delta: int) -> None:
        """Move the highlighted suggestion row by ``delta`` (wrapping)."""
        count = self._list.rowCount()
        if count == 0:
            return
        current = self._list.selectedIndex()
        if current < 0:
            self._list.select(0)
            return
        self._list.select((current + delta) % count)

    # ==========================================================================
    def commit(self, key: int, keyText: str, modifiers: int) -> None:
        """Emit :attr:`committed` for the current text, selection, and key.

        The host derives the commit policy from the arguments: the committed
        word from the selected row's :class:`Suggestion` (the undefined-word
        row's blank ``Suggestion`` commits the typed roman as the session
        no-op), and the separator from ``key`` and ``keyText`` — plain
        ``Key_Return`` commits without a newline, ``Key_Return`` with
        ``ControlModifier`` with a newline, ``Key_Up`` / ``Key_Down`` (the
        exact-Ctrl Up/Down) bare, ``Key_Space`` and typed punctuation with
        ``keyText``, and ``Key_Left`` / ``Key_Right`` are edge commits.

        Args:
            key: The committing ``Qt.Key``.
            keyText: The committing event's ``text()``.
            modifiers: The committing ``Qt.KeyboardModifiers``.
        """
        self.committed.emit(
            self._lineEdit.text(),
            self._list.selectedSuggestion(),
            key,
            keyText,
            modifiers,
        )

    # ==========================================================================
    def sizeHint(self) -> QSize:
        """Preferred size: the line edit plus the suggestion list.

        The height is the same in both orientations — the line edit, the
        :data:`OverlayLayoutSpacing` gap, and the list — so the host can
        flip the list without re-deriving the overlay's footprint.

        The line edit is budgeted at the height the layout will actually
        allocate it: a line edit's minimum size hint can exceed its size
        hint (a style/font quirk), and the layout honours the larger
        minimum. Budgeting the bare size hint would starve the list by the
        difference — enough for the host's row quantisation to drop a whole
        row, or collapse a single-row list to nothing.
        """
        line = self._lineEdit.sizeHint()
        lineHeight = max(line.height(), self._lineEdit.minimumSizeHint().height())
        listHint = self._list.sizeHint()
        width = max(line.width(), listHint.width())
        height = lineHeight + OverlayLayoutSpacing + listHint.height()
        return QSize(width, height)
