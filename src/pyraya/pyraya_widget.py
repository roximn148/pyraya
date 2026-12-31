# ******************************************************************************
# Copyright (c) 2026, RoXimn. All rights reserved.
# ******************************************************************************
"""PyRaya — a self-contained PySide6 (Qt) text editor widget for Urdu.

The public entry point is :class:`PyRaya`, a drop-in ``QPlainTextEdit`` for
right-to-left (Nastaliq) Urdu text in Qt applications — currently PySide6 only.

PyRaya ships with a configurable, dedicated :class:`PyRayaHighlighter` that
provides rule-based formatting for Urdu and mixed-script text, and supports
text regions: spans tagged with a :class:`~pyraya.regions.RegionType` stored
as a custom integer property on the document's character formats. Resolution
is two steps — a stored tag wins, and untagged characters take the widget's
seed kind (:meth:`PyRaya.seedRegionKind`) — so every character of the
document reports exactly one region kind at any time. The palette is
view-only: it tints the resolved kinds in the text layout and never feeds
back into identity.
"""

import logging
from collections.abc import Callable, Generator, Iterable, Iterator, Sequence
from time import monotonic
from typing import cast

from PySide6.QtCore import (
    Property,
    QEvent,
    QPoint,
    QPointF,
    QRect,
    QRectF,
    QRegularExpression,
    Qt,
    Signal,
    Slot,
)
from PySide6.QtGui import (
    QAction,
    QBrush,
    QColor,
    QFont,
    QFontDatabase,
    QFontMetrics,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPalette,
    QPen,
    QResizeEvent,
    QSyntaxHighlighter,
    QTextBlock,
    QTextBlockFormat,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
    QTextFormat,
    QTextLayout,
    QTextLine,
    QTextOption,
)
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QLayout,
    QMenu,
    QPlainTextDocumentLayout,
    QPlainTextEdit,
    QTextEdit,
    QWidget,
)
from romanalfaz.engine import Suggestion, Vocabulary

from .gutter import DigitSet, GutterArea
from .notebook import lineBaseline, paintPaper
from .proofread_dialog import ProofreadDialog
from .proofread_host import EngineProofreadHost
from .regions import (
    RegionColors,
    RegionKindProperty,
    RegionType,
    SeedRegionKind,
    TextRegion,
    _decodeDocumentJson,
    _encodeDocumentJson,
    resolveRegionKind,
    substituteChar,
    substituteText,
)
from .roman_input import (
    AddWordDialog,
    ArabicScriptRanges,
    ArabicScriptWordChars,
    OverlayLayoutSpacing,
    RomanInputEngine,
    RomanOverlay,
    _sharedEngine,
)
from .theme import EditorStyle, SpellCheckUnderlineColor, ThemeTokens, resolveTheme
from .wide_layout import layout_text_width, set_layout_text_width, wide_layout_available
from .wrapping import DefaultWrapPairs, WrapPair, WrapPairs

logger = logging.getLogger(__name__)

__all__ = [
    "PyRaya",
    "PyRayaHighlighter",
    "PyRayaFonts",
    "DefaultFontSize",
    "SpellCheckUnderlineColor",
    "EditorStyle",
]

# ******************************************************************************
#: Preferred font stack, in order of preference. The first entry is the default.
PyRayaFonts: tuple[str, ...] = (
    "Jalebi Mono",
    "Kawkab Mono",
    "Mehr Nastaliq Web",
    "Jameel Noori Nastaleeq",
    "Baloo Bhaijaan 2",
    "Noto Naskh Arabic",
    "Noto Nastaliq Urdu",
    "Noto Sans Arabic",
    "Amiri",
    "Scheherazade New",
    "Geeza Pro",
)

#: Default point size applied to the default font.
DefaultFontSize: float = 14.0

#: The trigger-character lookup behind selection enveloping: every pair's
#: trigger characters mapped to the pair. Two pairs sharing a trigger
#: resolve to the earlier :data:`~pyraya.wrapping.WrapPairs` entry.
_PairByTrigger: dict[str, WrapPair] = {
    trigger: pair for pair in WrapPairs.values() for trigger in pair.triggers
}

# :data:`SpellCheckUnderlineColor` — the spell-check underline colour —
# lives in :mod:`pyraya.theme` (a copy of the light stop's danger-role
# foreground) and is re-exported from this module so the spell-check
# pass and the import path stay put.

#: Maximum interval between two Esc presses that count as a double tap.
EscDoubleTapInterval: float = 0.3

#: The character budget of one side of the proofread dialog's Original-field
#: context snippet: whole neighbouring words are accumulated (with their
#: separating spaces) until the next would pass this many characters, so a
#: side reads as roughly two dozen characters of the phrase's surroundings.
#: A side whose nearest word alone exceeds the budget comes back empty —
#: the snippet never splits a word.
_ContextCharBudget: int = 24


#: Format characters that may sit inside an Arabic-script word: ZWNJ, ZWJ,
#: LRM, RLM, and the Arabic letter mark. They are transparent — they
#: continue a run but never start or end one — so ``ک‌ام`` is one word while
#: ``‏کام`` is the word ``کام``, and a run of only joiners is no word at all.
_WordJoiners: frozenset[str] = frozenset({"\u200c", "\u200d", "\u200e", "\u200f", "\u061c"})

#: The character class covering every Arabic-script range, for the
#: highlighter's default ink rule. Built from :data:`ArabicScriptRanges`, so
#: the formatting rule and the word-matter classification share one domain.
_ArabicScriptPattern: str = (
    "["
    + "".join(f"\\x{{{ord(start):04x}}}-\\x{{{ord(end):04x}}}" for start, end in ArabicScriptRanges)
    + "]+"
)


def _isAcceptableFont(font: object) -> bool:
    """Whether ``font`` is a valid request for :meth:`PyRaya.setFont`.

    A font is invalid when it is not a :class:`~PySide6.QtGui.QFont`, or
    when it names no family at all. When the platform reports installed
    families, at least one requested family must be installed; a
    multi-family stack is accepted when any entry is installed, because
    Qt falls back through the stack. A platform with no font database at
    all (for example the offscreen test platform) has nothing to verify
    against, so the non-empty font is accepted and left to Qt's fallback
    resolution.

    Args:
        font: The candidate value.

    Returns:
        True when the font may be applied.
    """
    if not isinstance(font, QFont):
        return False
    families = [family for family in font.families() if family]
    if not families:
        return False
    available = {family.casefold() for family in QFontDatabase.families()}
    if not available:
        return True
    return any(family.casefold() in available for family in families)


def _isArabicChar(char: str) -> bool:
    """Whether a character is Arabic-script word matter.

    A letter or combining mark in one of :data:`ArabicScriptRanges` — the
    derived table (:data:`ArabicScriptWordChars`) that every word-run
    consumer shares. Digits, punctuation, symbols, and format characters
    inside the same ranges are boundaries, so ``کام۔`` is the word ``کام``
    followed by the separator ``۔`` and ``دوست۵`` is ``دوست`` followed by
    the digit.
    """
    return char in ArabicScriptWordChars


def _continuesWordRun(char: str) -> bool:
    """Whether a character can sit inside a word run.

    Word matter, or one of the invisible :data:`_WordJoiners` a copied word
    may carry. Joiners never start or end a run: :func:`_wordRunAround`
    trims them from both edges.
    """
    return char in ArabicScriptWordChars or char in _WordJoiners


def _trimJoiners(text: str, start: int, end: int) -> tuple[int, int]:
    """Shrink a joiner-bearing span down to its word matter.

    Joiners are transparent inside a run but never form one, so both edges
    are walked inward past them. This is the single edge rule shared by the
    point query and the whole-text walk — keeping it in one place is what
    stops the two from disagreeing about where a word starts or ends.

    Args:
        text: The text the span indexes into.
        start: The span's left edge.
        end: The span's right edge (exclusive).

    Returns:
        The span with any leading and trailing joiners removed.
    """
    while start < end and text[start] in _WordJoiners:
        start += 1
    while end > start and text[end - 1] in _WordJoiners:
        end -= 1
    return (start, end)


def _wordRunAround(text: str, local: int) -> tuple[int, int] | None:
    """The maximal block-local Arabic-script run containing or ending at ``local``.

    The one executable owner of the word-run scan (B2): a run is a
    maximal substring whose characters all pass :func:`_continuesWordRun`,
    trimmed of joiners at both edges — a joiner never forms a word, though
    it may sit inside one. The scan also encodes the Arabic-separator
    boundary rule (؟ ، ؛ ۔ ٫ ٬ ؜ terminate a word like the Latin marks do).
    A word run cannot cross a block — the block separator is not Arabic —
    so ``text`` is a block's text and the scan stops at its edges.

    ``local`` may sit at the run's start, inside it, or at its end
    (``start <= local <= end``): the end is a position past the last
    Arabic character, so a cursor parked on the whitespace or the
    separator after a word — or at the run's end itself — still belongs
    to that run: the run's end position is over the word.

    Args:
        text: The block text to scan (never includes a block separator).
        local: The block-local position, ``0 <= local <= len(text)``.

    Returns:
        ``(start, end)`` block-local bounds of the containing or
        ending run, or ``None`` when no run meets the position.
    """
    if local < 0 or local > len(text):
        return None
    start = local
    while start > 0 and _continuesWordRun(text[start - 1]):
        start -= 1
    end = local
    while end < len(text) and _continuesWordRun(text[end]):
        end += 1
    start, end = _trimJoiners(text, start, end)
    if start >= end:
        return None
    return (start, end)


def wordRuns(text: str) -> Iterator[tuple[int, int]]:
    """Yield the offset span of every word in ``text``, in document order.

    The forward counterpart of the widget's word-under-cursor query. It is
    one left-to-right pass that takes the same word class
    (:func:`_continuesWordRun`) and the same edge rule
    (:func:`_trimJoiners`), so a run found here is exactly the run the point
    query reports at either of its ends — the walk never defines a second
    notion of where a word begins.

    The pairs are **offsets, not substrings**: ``text[start:end]`` is the
    word, and the caller slices. An interior joiner stays inside the span; a
    joiner on either edge does not.

    The pass is linear, with one set lookup per character and no allocation
    beyond the yielded tuples, so a long text costs the same per character
    as a short one. It reads ``text`` as it was when the call was made and is
    not a snapshot: do not hold the iterator across a change to the
    underlying string or document.

    Args:
        text: The text to scan. A document's blocks are separate texts, so
            the widget method joins them by adding each block's position.

    Yields:
        ``(start, end)`` offsets, ascending, one pair per word run.
    """
    index = 0
    length = len(text)
    while index < length:
        if not _continuesWordRun(text[index]):
            index += 1
            continue
        start = index
        while index < length and _continuesWordRun(text[index]):
            index += 1
        start, end = _trimJoiners(text, start, index)
        if start < end:
            yield (start, end)


def _whitespaceWords(text: str) -> list[tuple[int, int]]:
    """Every whitespace-delimited run in *text*, as ``(start, end)`` spans.

    The word notion behind the proofread context snippet: a *word* is a
    maximal run of non-whitespace characters, so the boundary is script
    agnostic (Urdu, Latin, digits, and punctuation-attached forms all read
    as one token). Spans are ascending and never overlap.

    Args:
        text: the text to scan.

    Returns:
        The runs' spans in ascending order; empty when *text* is blank.
    """
    words: list[tuple[int, int]] = []
    start = -1
    for index, char in enumerate(text):
        if char.isspace():
            if start >= 0:
                words.append((start, index))
                start = -1
        elif start < 0:
            start = index
    if start >= 0:
        words.append((start, len(text)))
    return words


def _contextSide(
    text: str,
    spanStart: int,
    spanEnd: int,
    *,
    before: bool,
    budget: int = _ContextCharBudget,
) -> str:
    """One side of a phrase's whole-word context snippet.

    Walks the whitespace-delimited words lying entirely outside
    ``[spanStart, spanEnd)`` — the ones before it when *before*, the ones
    after it otherwise — and accumulates them nearest-first until the next
    whole word (plus its separating space) would pass *budget* characters.
    The first word alone over budget yields ``""``: the snippet never
    splits a word, and a neighbour too wide to show is left out entirely.

    The returned string is in **logical** order, ready to concatenate as
    ``prefix + phrase + postfix`` so the document's bidi layout places the
    sides correctly: the prefix side is ordered farthest-first (its nearest
    word sits adjacent to the phrase), the postfix side nearest-first.

    Args:
        text: the block-local text the span indexes into.
        spanStart: the phrase span's start offset.
        spanEnd: the phrase span's end offset (exclusive).
        before: ``True`` for the side preceding the span, ``False`` for the
            side following it.
        budget: the side's character budget (words plus their separators).

    Returns:
        The logical-order snippet, or ``""`` when no word fits.
    """
    words = _whitespaceWords(text)
    if before:
        # Entirely before the span; nearest to the span first (largest end).
        candidates = [(start, end) for start, end in words if end <= spanStart]
        candidates.sort(key=lambda span: span[1], reverse=True)
    else:
        # Entirely after the span; nearest to the span first (smallest start).
        candidates = [(start, end) for start, end in words if start >= spanEnd]
        candidates.sort(key=lambda span: span[0])
    selected: list[str] = []
    total = 0
    for start, end in candidates:
        word = text[start:end]
        added = len(word) + (1 if selected else 0)  # the word + a separating space
        if total + added > budget:
            break
        selected.append(word)
        total += added
    if not selected:
        return ""
    # ``selected`` is nearest-first; the prefix side reads farthest-first so
    # its nearest word stays adjacent to the phrase in logical order.
    return " ".join(reversed(selected)) if before else " ".join(selected)


def _charFormatAt(document: QTextDocument, position: int) -> QTextCharFormat:
    """Return the character format stored at a document offset.

    ``QTextCursor.charFormat()`` reports the format of the character
    before the cursor, so the cursor is placed one offset past the target.
    The offset must therefore stay below ``characterCount() - 1`` so the
    cursor never lands past the trailing terminator; region lookups guard
    that boundary. A fresh, document-bound cursor is used because the
    widget cursor can report stale formats while it carries a selection.

    Args:
        document: The document to read.
        position: The document character offset to observe.

    Returns:
        The :class:`~PySide6.QtGui.QTextCharFormat` stored at the offset.
    """
    cursor = QTextCursor(document)
    cursor.setPosition(position + 1)
    return cursor.charFormat()


def _offsetAfterChanges(offset: int, changes: Sequence[tuple[int, int, str]]) -> int:
    """Map a pre-edit document *offset* through a set of replacements.

    Each change is ``(start, end, replacement)`` in pre-edit document
    coordinates, non-overlapping. An offset at or after a change's end
    shifts by the change's length delta; an offset strictly inside a
    replaced span clamps into the replacement, preserving its relative
    position up to the replacement's length; an offset at or before a
    change's start is untouched.

    Args:
        offset: The pre-edit document offset.
        changes: The applied replacements.

    Returns:
        The offset in the post-edit document.
    """
    shift = 0
    for start, end, replacement in sorted(changes, key=lambda change: change[0]):
        if end <= offset:
            shift += len(replacement) - (end - start)
        elif start < offset:
            return start + shift + min(offset - start, len(replacement))
    return offset + shift


# ******************************************************************************
class PyRayaHighlighter(QSyntaxHighlighter):
    """Rule-based formatting highlighter for Urdu and mixed-script text.

    Formatting is driven by an ordered list of ``(QRegularExpression,
    QTextCharFormat)`` rules. Rules are applied in order, and later rules
    override earlier ones for overlapping matches, so broad rules should
    precede specific ones.

    The highlighter also paints the resolved region kinds into the text
    layout: each character's kind — stored tag first, else the seed — is
    merged with its kind's tint, while tint-less (Native) stretches get
    their background explicitly removed. The pass derives *which* runs to
    paint from the block's format runs, so it is one document-format read
    per run; the writes are merged over the current per-character layout
    formats so the rule foregrounds survive. The paint touches the layout
    rather than the document, so it is not recorded in the undo stack and
    cannot bury user edits behind it.

    Args:
        document: The document to highlight.
        engineProvider: Optional callable returning the roman-input
            engine (or ``None``) that the spell-check pass queries for
            dictionary membership; ``None`` disables the pass. When
            provided, the pass is gated by the highlighter's own
            :meth:`isSpellCheckEnabled` flag.
        colors: The palette mapping each tintable
            :class:`~pyraya.regions.RegionType` to its view tint. A
            highlighter created by ``PyRaya`` shares the widget's own
            palette here; omitted, a copy of the module-level default
            palette is used.
        seed: The kind untagged characters resolve to. A highlighter
            created by ``PyRaya`` shares the widget's seed; omitted, the
            module-level :data:`~pyraya.regions.SeedRegionKind` is used.
        palette: The palette the :meth:`~pyraya.theme.resolveTheme` tokens
            are resolved from, seeding the default rules' foregrounds;
            omitted, the application palette is used. A highlighter
            created by ``PyRaya`` passes the widget's own palette, so the
            highlighter and the widget start on the same stop.
        onErrorFound: Optional callback invoked whenever the spell-check
            pass underlines at least one unknown word while highlighting a
            block. ``PyRaya`` uses it to raise its ``hasErrors`` property;
            the highlighter never clears the flag itself.
    """

    # ==========================================================================
    def __init__(
        self,
        document: QTextDocument,
        engineProvider: Callable[[], RomanInputEngine | None] | None = None,
        colors: dict[RegionType, QColor] | None = None,
        seed: RegionType | None = None,
        palette: QPalette | None = None,
        onErrorFound: Callable[[], None] | None = None,
        style: EditorStyle = EditorStyle.Plain,
    ) -> None:
        super().__init__(document)
        self._engineProvider = engineProvider
        self._onErrorFound = onErrorFound
        self._style = style
        self._spellCheckEnabled = True
        self._regionWashEnabled = True
        self._regionColors: dict[RegionType, QColor] = (
            {kind: QColor(color) for kind, color in RegionColors.items()}
            if colors is None
            else colors
        )
        self._seed = SeedRegionKind if seed is None else seed
        # The theme tokens resolved from the palette at construction: the
        # default rules' foregrounds come from them, and a palette change
        # re-resolves them through :meth:`retheme`. The highlighter a
        # ``PyRaya`` creates receives the widget's own palette, so both
        # resolve the same stop; a standalone highlighter takes the
        # application palette's.
        self._tokens = resolveTheme(QApplication.palette() if palette is None else palette)
        # True while the rule list starts with the default rules: a theme
        # change then rebuilds them from the new stop and keeps every rule
        # a host appended after them. ``setRules`` and ``clearRules``
        # replace the list outright, so they clear the flag.
        self._defaultsInstalled = True
        self._rules: list[tuple[QRegularExpression, QTextCharFormat]] = self._defaultRules()
        self.rehighlight()

    # ==========================================================================
    @property
    def rules(self) -> list[tuple[QRegularExpression, QTextCharFormat]]:
        """A copy of the current formatting rules."""
        return list(self._rules)

    # ==========================================================================
    def addRule(self, pattern: QRegularExpression, charFormat: QTextCharFormat) -> None:
        """Append a formatting rule and re-highlight the document.

        Args:
            pattern: The regular expression to match.
            charFormat: The character format to apply to matches.
        """
        self._rules.append((pattern, charFormat))
        self.rehighlight()

    # ==========================================================================
    def setRules(self, rules: Sequence[tuple[QRegularExpression, QTextCharFormat]]) -> None:
        """Replace all formatting rules and re-highlight the document.

        The replacement is a host decision: the rule list no longer starts
        with the default rules, so a later theme change leaves the host's
        rules alone.

        Args:
            rules: An iterable of ``(pattern, charFormat)`` tuples.
        """
        self._defaultsInstalled = False
        self._rules = list(rules)
        self.rehighlight()

    # ==========================================================================
    def clearRules(self) -> None:
        """Remove all formatting rules and re-highlight the document.

        The rule list no longer starts with the default rules, so a later
        theme change leaves the (empty) list alone.
        """
        self._defaultsInstalled = False
        self._rules = []
        self.rehighlight()

    # ==========================================================================
    @property
    def tokens(self) -> ThemeTokens:
        """The theme tokens the default rules' foregrounds were built from."""
        return self._tokens

    # ==========================================================================
    def retheme(self, palette: QPalette, style: EditorStyle | None = None) -> bool:
        """Re-resolve the theme tokens and active style.

        A no-op retheme — one that resolves to the tokens and style the
        highlighter already paints — returns ``False`` and re-highlights
        nothing, so it never bumps the document's revision. The comparison
        is direct token equality: ``resolveTheme`` is a pure stop selector,
        so two palettes resolving to the same stop produce identical
        bundles — a palette change that only moves the ``Base`` within the
        same stop is a no-op for the document. A real change updates the
        tokens (and style, when supplied), rebuilds the default rules from
        the new stop/style while every rule a host appended after them
        stays put, re-highlights the document, and returns ``True``.

        Args:
            palette: The palette to resolve.
            style: The active editor style, or None to keep the current
                one.

        Returns:
            Whether the tokens or style changed (and the document was
            re-highlighted).
        """
        tokens = resolveTheme(palette)
        newStyle = self._style if style is None else style
        if tokens == self._tokens and newStyle is self._style:
            return False
        self._tokens = tokens
        self._style = newStyle
        if self._defaultsInstalled:
            defaultRules = self._defaultRules()
            self._rules = defaultRules + self._rules[len(defaultRules) :]
        self.rehighlight()
        return True

    # ==========================================================================
    def highlightBlock(self, block: str) -> None:
        """Apply the formatting rules to a single text block.

        After the rules, every character's resolved kind is painted into
        the text layout (:meth:`_paintResolvedKinds`). When spell
        check is enabled, RomanUrdu words the
        dictionary does not know additionally get the wavy spell-check
        underline, painted into the text layout only (see
        :meth:`setSpellCheckEnabled`).

        Args:
            block: The text of the block to highlight.
        """
        for pattern, charFormat in self._rules:
            iterator = pattern.globalMatch(block)
            while iterator.hasNext():
                match = iterator.next()
                start = match.capturedStart(0)
                length = match.capturedLength(0)
                self.setFormat(start, length, charFormat)
        self._paintResolvedKinds(block)
        self._underlineUnknownWords(block)

    # ==========================================================================
    def _uniformRuns(self, start: int, end: int) -> Generator[tuple[int, int, QTextCharFormat]]:
        """Yield maximal runs of equal current layout format within a range.

        Consecutive characters whose current layout formats compare equal
        by :class:`QTextCharFormat`'s property-orientated equality would
        otherwise be rewritten identically, one write per character: the
        caller can paint one merged write per yielded run instead. The
        yielded templates are per-run copies — mutating one does not
        affect the buffer.

        Args:
            start: The first block-local position of the range.
            end: The position one past the range.

        Yields:
            ``(start, length, format)`` triples covering the range in
            order.
        """
        if start >= end:
            return
        runStart = start
        runFormat = self.format(start)
        for position in range(start + 1, end):
            charFormat = self.format(position)
            if charFormat != runFormat:
                yield runStart, position - runStart, runFormat
                runStart = position
                runFormat = charFormat
        yield runStart, end - runStart, runFormat

    # ==========================================================================
    def _paintResolvedKinds(self, block: str) -> None:
        """Merge every character's resolved kind's tint into the layout.

        Each format run's kind is resolved in two steps (stored tag, else
        the seed — :func:`~pyraya.regions.resolveRegionKind`) and its
        kind's tint is merged into the text layout; the document's
        character formats are not modified. Kinds the palette does not
        colour (Native is colourless) are skipped — but explicitly: their
        stretch's background is **removed**, because leaving it alone
        would let the tint of a previous paint survive the re-tagging
        (the layout format of a long-lived document is the last paint's
        result, not a clean request). Only the background property is
        decided here: the merged writes read the current per-character
        layout format back (:meth:`format`) instead of painting as a
        background-only write, because ``QSyntaxHighlighter.setFormat``
        replaces the whole per-character format — a background-only
        write would wipe the rules' foregrounds: text would fall back to
        the default ink instead of the rule colors, and with visible
        whitespace the space's designed light-gray dot would render as a
        heavy black mark. The merged writes collapse to per uniform run
        (:meth:`_uniformRuns`): characters whose current layout formats
        compare equal are rewritten once.

        Args:
            block: The text of the block being highlighted.
        """
        current = self.currentBlock()
        base = current.position()
        limit = len(block)
        for it in cast("Iterable[QTextBlock.iterator]", current):
            fragment = it.fragment()
            start = fragment.position() - base
            end = min(start + fragment.length(), limit)
            tint = (
                self._regionColors.get(resolveRegionKind(fragment.charFormat(), self._seed))
                if self._regionWashEnabled
                else None
            )
            for runStart, runLength, runFormat in self._uniformRuns(max(start, 0), end):
                if tint is None:
                    runFormat.clearProperty(QTextCharFormat.Property.BackgroundBrush)
                else:
                    runFormat.setBackground(QBrush(tint))
                self.setFormat(runStart, runLength, runFormat)

    # ==========================================================================
    def setSpellCheckEnabled(self, enabled: bool) -> None:
        """Enable or disable the spell-check underline, re-highlighting.

        While enabled, RomanUrdu words the dictionary does not know get
        the wavy spell-check underline in the text layout (display only —
        the document's character formats and the undo stack are never
        touched). Toggling re-highlights the whole document, so the
        underline is removed or restored immediately.

        Args:
            enabled: Whether unknown RomanUrdu words are underlined.
        """
        if self._spellCheckEnabled == enabled:
            return
        self._spellCheckEnabled = enabled
        self.rehighlight()

    # ==========================================================================
    def isSpellCheckEnabled(self) -> bool:
        """Whether the spell-check underline is active."""
        return self._spellCheckEnabled

    # ==========================================================================
    def setRegionWashEnabled(self, enabled: bool) -> None:
        """Enable or disable painting the region background wash.

        The wash is display-only and on by default. Disabling clears every
        layout ``BackgroundBrush`` while preserving foreground inks,
        underlines and all other layout properties; enabling repaints the
        current per-kind tints. The rewrite is revision-free and records
        no undo step (the stored region tags are untouched).

        Args:
            enabled: Whether region backgrounds are painted.
        """
        if self._regionWashEnabled == enabled:
            return
        self._regionWashEnabled = enabled
        self._repaintRegionWashLayouts()

    # ==========================================================================
    def isRegionWashEnabled(self) -> bool:
        """Whether the region background wash is painted."""
        return self._regionWashEnabled

    # ==========================================================================
    def _repaintRegionWashLayouts(self) -> None:
        """Rewrite layout backgrounds to match the current wash state.

        Each block's current layout format ranges are split at the
        document-format region runs, and each piece's background is set
        to its kind's current tint (wash on) or cleared (wash off) while
        every other layout property is preserved. A direct
        ``QTextLayout.setFormats`` write is display-only: no document
        revision change, no undo command and no signals.
        """
        document = self.document()
        block = document.firstBlock()
        while block.isValid():
            self._rewriteBlockWash(block)
            block = block.next()

    # ==========================================================================
    def _rewriteBlockWash(self, block: QTextBlock) -> None:
        """Rewrite one block's layout background brushes in place."""
        layout = block.layout()
        existing = layout.formats()
        if not existing:
            return
        base = block.position()
        limit = len(block.text())
        regionRuns: list[tuple[int, int, RegionType]] = []
        for it in cast("Iterable[QTextBlock.iterator]", block):
            fragment = it.fragment()
            start = max(fragment.position() - base, 0)
            end = min(start + fragment.length(), limit)
            if start < end:
                regionRuns.append(
                    (
                        start,
                        end,
                        resolveRegionKind(fragment.charFormat(), self._seed),
                    )
                )
        rebuilt: list[QTextLayout.FormatRange] = []
        for r in existing:
            rStart = cast(int, r.start)
            rEnd = rStart + cast(int, r.length)
            rFormat = cast(QTextCharFormat, r.format)
            matched = False
            for regStart, regEnd, kind in regionRuns:
                start = max(rStart, regStart)
                end = min(rEnd, regEnd)
                if start >= end:
                    continue
                matched = True
                replacement = QTextCharFormat(rFormat)
                tint = self._regionColors.get(kind) if self._regionWashEnabled else None
                if tint is None:
                    replacement.clearProperty(QTextCharFormat.Property.BackgroundBrush)
                else:
                    replacement.setBackground(QBrush(tint))
                rebuilt.append(self._copyFormatRange(r, start, end - start, replacement))
            if not matched:
                replacement = QTextCharFormat(rFormat)
                if not self._regionWashEnabled:
                    replacement.clearProperty(QTextCharFormat.Property.BackgroundBrush)
                rebuilt.append(self._copyFormatRange(r, rStart, rEnd - rStart, replacement))
        layout.setFormats(rebuilt)

    # ==========================================================================
    @staticmethod
    def _copyFormatRange(
        r: QTextLayout.FormatRange, start: int, length: int, fmt: QTextCharFormat
    ) -> QTextLayout.FormatRange:  # noqa: E501
        """Copy a format range with a new start, length and format.

        The range wrapper borrows its C++ object, so values are copied out
        while the wrapper lives. The bundled stubs declare the attributes
        as ``...``, so the assignments carry a local suppression.
        """
        copy = QTextLayout.FormatRange()
        copy.start = start  # pyrefly: ignore [bad-assignment]
        copy.length = length  # pyrefly: ignore [bad-assignment]
        copy.format = fmt  # pyrefly: ignore [bad-assignment]
        return copy

    # ==========================================================================
    def _underlineUnknownWords(self, block: str) -> None:
        """Paint the wavy spell-check underline under unknown RomanUrdu words.

        The block's word runs (``wordRuns`` — the widget's one word-run
        mechanism, shared with ``PyRaya.wordRuns``) whose ends both belong to
        RomanUrdu (by the two-step resolution) are collected as candidate
        words first; with no candidates the pass returns without touching the
        engine provider, so the
        engine (and its dictionary cold load) is created only the first
        time a block containing a candidate word is re-highlighted. The
        ends' kinds are resolved from the block's format runs — one
        document-format read per run, replacing the per-candidate two
        ``QTextCursor`` queries the scan used to pay. Each candidate is
        then consulted against the engine, and a word the dictionary does
        not know is underlined with the theme stop's spell-check underline
        colour in the text layout, merged over the character's other
        layout formats. The document's character formats are never
        modified. The pass is also a no-op while spell check is disabled,
        or when the engine provider returns ``None`` or an unavailable
        engine (a missing dictionary must never underline every word).

        Args:
            block: The text of the block being highlighted.
        """
        if not self._spellCheckEnabled:
            return
        candidates: list[tuple[int, int]] = []
        kindRuns: list[tuple[int, int, RegionType]] = []
        for start, end in wordRuns(block):
            if not kindRuns:
                kindRuns = self._blockRegionRuns(len(block))
            if (
                self._kindInRuns(kindRuns, start) is not RegionType.RomanUrdu
                or self._kindInRuns(kindRuns, end - 1) is not RegionType.RomanUrdu
            ):
                continue
            candidates.append((start, end))
        if not candidates:
            return
        provider = self._engineProvider
        engine = provider() if provider is not None else None
        if engine is None or not engine.available:
            return
        underlined = False
        for start, end in candidates:
            if engine.hasWord(block[start:end]):
                continue
            underlined = True
            for runStart, runLength, runFormat in self._uniformRuns(start, end):
                runFormat.setUnderlineStyle(QTextCharFormat.UnderlineStyle.SpellCheckUnderline)
                runFormat.setUnderlineColor(self._tokens.semantic.danger.foreground)
                self.setFormat(runStart, runLength, runFormat)
        if underlined and self._onErrorFound is not None:
            self._onErrorFound()

    # ==========================================================================
    def _blockRegionRuns(self, limit: int) -> list[tuple[int, int, RegionType]]:
        """The current block's (start, end, kind) runs, block-local.

        One document-format read per format run through
        :func:`~pyraya.regions.resolveRegionKind` (stored tag first, then
        the seed); runs cover the block's text positions exactly
        (fragments partition the real text), so a run-local kind lookup
        reproduces the per-character reads.
        """
        base = self.currentBlock().position()
        runs: list[tuple[int, int, RegionType]] = []
        for it in cast("Iterable[QTextBlock.iterator]", self.currentBlock()):
            fragment = it.fragment()
            start = fragment.position() - base
            end = min(start + fragment.length(), limit)
            if start < end:
                runs.append((start, end, resolveRegionKind(fragment.charFormat(), self._seed)))
        return runs

    # ==========================================================================
    def _kindInRuns(self, runs: list[tuple[int, int, RegionType]], position: int) -> RegionType:
        """The region kind covering a block-local position in the run list."""
        for start, end, kind in runs:
            if start <= position < end:
                return kind
        return self._seed

    # ==========================================================================
    def _defaultRules(self) -> list[tuple[QRegularExpression, QTextCharFormat]]:
        """The default formatting rules for Urdu-mixed text.

        Built from the current :data:`tokens`' foregrounds, so a theme
        change rebuilding them takes the new stop's colours; the primary
        ink rule reads the Notebook ink while the Notebook style is
        active, else the stop's standard ink.
        """
        primaryInk = (
            self._tokens.notebook.ink if self._style is EditorStyle.Notebook else self._tokens.ink
        )
        return [
            (QRegularExpression(_ArabicScriptPattern), self._charFormat(primaryInk)),
            # (
            #     QRegularExpression("[\u064b-\u065f]"),
            #     self._charFormat(self._tokens.diacritics),
            # ),
            (
                QRegularExpression("[\u0660-\u0669]+"),
                self._charFormat(self._tokens.arabicDigits),
            ),
            (
                QRegularExpression("[\u06f0-\u06f9]+"),
                self._charFormat(self._tokens.arabicDigits),
            ),
            (QRegularExpression("[\u0000-\u007f]+"), self._charFormat(self._tokens.latin)),
            (QRegularExpression("[0-9]+"), self._charFormat(self._tokens.asciiDigits)),
            (QRegularExpression(r"\p{P}+"), self._charFormat(self._tokens.punctuation)),
            (QRegularExpression(r"\s+"), self._charFormat(self._tokens.whitespace)),
        ]

    # ==========================================================================
    @staticmethod
    def _charFormat(color: QColor, *, italic: bool = False) -> QTextCharFormat:
        """Build a character format from a color and optional italic flag.

        Args:
            color: The foreground color.
            italic: Whether the text should be italicized.

        Returns:
            A character format with the given color (and italic if requested).
        """
        fmt = QTextCharFormat()
        fmt.setForeground(QBrush(color))
        fmt.setFontItalic(italic)
        return fmt


# ******************************************************************************
class PyRaya(QPlainTextEdit):
    """Self-contained PySide6 text editor widget for Urdu/Nastaliq text.

    A drop-in ``QPlainTextEdit`` for embedding Urdu text editing in a Qt UI.
    Configures right-to-left layout, right-aligned paragraphs, a configurable
    font stack (default ``Jalebi Mono``, the first installed entry of
    :data:`PyRayaFonts` — the Nastaliq web/mono fonts follow it), visible
    whitespace, a dedicated rule-based :class:`PyRayaHighlighter`
    for formatting, and text regions: spans tagged with a
    :class:`~pyraya.regions.RegionType` stored as a custom character-format
    property. Every character resolves to exactly one kind — a stored tag
    wins, and untagged text takes this widget's
    :meth:`seedRegionKind` seed — and clearing regions removes the stored
    tag intent.
    """

    #: Emitted once when a region-touching operation invoked through the
    #: widget has completed: :meth:`setRegionType`, :meth:`clearRegions`,
    #: a non-empty :meth:`setPlainText`, and every roman-input commit that
    #: writes text (edge commits write nothing and do not emit; a
    #: recolouring :meth:`setRegionColor` is view-only and emits nothing).
    #: Document edits made outside these operations are never inspected
    #: for region changes and do not emit — this keeps the signal
    #: cost-free during typing.
    regionsChanged = Signal()

    #: Emitted when a roman-input commit writes a word to the document:
    #: ``(word, roman)`` — the word committed (the selected Arabic word, or
    #: the typed roman for an undefined-word commit) and the typed roman.
    romanWordCommitted = Signal(str, str)

    wordAdded = Signal(str)

    #: Emitted when assist mode actually changes, with the new value:
    #: :meth:`setAssistEnabled`, Ctrl+Space (on) and Ctrl+Esc (off) in the
    #: document, Ctrl+Esc on the overlay, the double-Esc tap, and
    #: :meth:`setRomanInputEnabled`'s reset to on when the feature is
    #: re-enabled. A call that leaves the mode as it was emits nothing.
    assistModeChanged = Signal(bool)

    #: Emitted when the spell-check underline switch actually changes, with
    #: the new value. A repeated :meth:`setSpellCheckEnabled` call emits
    #: nothing.
    spellCheckChanged = Signal(bool)

    #: Emitted when the region background wash switch actually changes,
    #: with the new value. A repeated :meth:`setRegionWashEnabled` call
    #: emits nothing.
    regionWashChanged = Signal(bool)

    #: Emitted when the line-wrap mode actually changes, with the new value
    #: (``True`` when long lines wrap at the widget width, ``False`` under
    #: ``NoWrap``). A repeated :meth:`setLineWrapMode` call that leaves the
    #: mode as it was emits nothing. It fires from the :meth:`setLineWrapMode`
    #: chokepoint, so it reports every change path — the raw enum, the
    #: :meth:`setLineWrapEnabled` facade, or a host shortcut.
    lineWrapChanged = Signal(bool)

    #: Emitted when the visible-whitespace switch actually changes, with the
    #: new value. A repeated :meth:`setShowWhitespace` call that leaves the
    #: flag as it was emits nothing. It fires from :meth:`setShowWhitespace`,
    #: the toggle's single chokepoint.
    whitespaceChanged = Signal(bool)

    #: Emitted when this widget's dictionary is replaced
    #: (:meth:`setLocalDictionary`) or learns a word, carrying the
    #: :class:`romanalfaz.Vocabulary` now in effect — the same instance
    #: :meth:`localDictionary` returns. The dictionary is application-wide,
    #: but the signal notifies this widget's listeners only: other instances
    #: pick a swap up on their next re-highlight, and announcing the change
    #: to them is the host's job.
    dictionaryChanged = Signal(object)

    #: Emitted when :attr:`hasErrors` actually changes, with the new value.
    #: The highlighter sets the flag True when it underlines an unknown
    #: word; the proofreader clears it at commit (before the writes) and on
    #: a zero-candidate sweep. Repeated writes emit nothing.
    hasErrorsChanged = Signal(bool)

    #: Coarse invalidation hint: the list returned by :meth:`errorRuns` may
    #: have changed — re-fetch it to see the current errors. Unlike the
    #: change-only signals above, this one makes no promise that the list
    #: actually differs: it fires on any document change (typing, undo/redo,
    #: region tag writes and their undo, whole-document replacement), on
    #: :meth:`setSpellCheckEnabled`, and on any mutation of any vocabulary
    #: the engine consults (the qamoos default and the shared local one),
    #: and may fire more than once for one logical change. While spell
    #: check is off it stays silent for document and dictionary triggers
    #: (the list is empty and cannot change); the toggle itself still emits.
    errorRunsInvalidated = Signal()

    # ==========================================================================
    def _getHasErrors(self) -> bool:
        """The declarative :attr:`hasErrors` property's getter."""
        return self._hasErrors

    #: Whether the document currently contains a known spelling unknown: set
    #: True by the highlighter whenever it underlines an unknown RomanUrdu
    #: word, cleared by the proofreader. A read-only declarative Qt property
    #: (:class:`~PySide6.QtCore.Property`) with :attr:`hasErrorsChanged` as
    #: its notify signal.
    hasErrors = Property(bool, _getHasErrors, notify=hasErrorsChanged)

    # ==========================================================================
    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        font: QFont | None = None,
        gutterFont: QFont | None = None,
    ) -> None:
        """Initialize the widget.

        Args:
            parent: Optional parent widget; defaults to a top-level window.
            font: Optional one-time editor font. When supplied it is
                validated and applied once through the same path as
                :meth:`setFont` instead of building and then replacing the
                default font. When omitted the default PyRaya font stack at
                :data:`DefaultFontSize` is applied.
            gutterFont: Optional one-time gutter font override. ``None``
                means the gutter follows the editor font.

        Raises:
            ValueError: If a supplied font is invalid or has no installed
                family.
        """
        super().__init__(parent)
        if font is not None and not _isAcceptableFont(font):
            raise ValueError("font must be a valid QFont with an installed family")
        if gutterFont is not None and not _isAcceptableFont(gutterFont):
            raise ValueError("gutterFont must be a valid QFont with an installed family")
        # Guards :meth:`changeEvent`'s FontChange diagnostic while
        # PyRaya's own font application is in flight.
        self._applyingFont = False
        self._alignment: Qt.AlignmentFlag = Qt.AlignmentFlag.AlignRight
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.setShowWhitespace(True)
        # Roman-input overlay state: the feature and assist mode are on by
        # default so the widget is ready for roman Urdu out of the box; the
        # dictionary and engine are borrowed from the application-wide
        # shared holder (the engine is created lazily on first use). All of
        # these fields must exist before the highlighter is constructed:
        # its constructor re-highlights (even the empty) document, and the
        # spell-check pass queries the shared engine through the provider
        # passed below.
        self._romanInputEnabled = True
        # Selection enveloping (auto-wrap): the feature is on by default and
        # the enabled pair set is the keyboard-reachable default. The
        # trigger lookup is derived from the pair set, so a runtime
        # reconfiguration refreshes both.
        self._autoWrapEnabled = True
        self._wrapPairs: frozenset[str] = DefaultWrapPairs
        self._wrapTriggers = frozenset(
            char for name in self._wrapPairs for char in WrapPairs[name].triggers
        )
        # Written directly: the funnel below needs the overlay state that is
        # initialised right after these fields, and no listener can exist
        # yet, so construction emits nothing.
        self._assistMode = True
        # The monotonic-clock timestamp of the last plain-Esc press, or
        # ``None``: a second plain Esc within :data:`EscDoubleTapInterval`
        # turns assist mode off, irrespective of whether the overlay is
        # shown.
        self._lastEscAt: float | None = None
        # The host learn dialog handler: receives the trigger word and
        # returns the chosen Arabic word on accept, or ``None`` on cancel.
        # ``None`` restores the built-in :class:`AddWordDialog`.
        self._addWordHandler: Callable[[str], str | None] | None = None
        # The built-in learn dialog currently open: ``_learnDialog`` tracks
        # it so :meth:`_applyEditorFont` can push a font change into the
        # modal loop. ``None`` outside the built-in path or while no dialog
        # is open — a host-installed handler dialog is never referenced
        # here, so host-owned dialogs stay out of the font-propagation
        # scope.
        self._activeLearnDialog: AddWordDialog | None = None
        # The PyRaya-owned proofreading dialog currently open, tracked so a
        # live font change (:meth:`_applyEditorFont`) reaches it too. Unlike
        # the host's learn handler dialog, this dialog is owned by PyRaya.
        self._activeProofreadDialog: ProofreadDialog | None = None
        # The proofread items (candidate spans) the open dialog reviews, plus
        # PyRaya's pre-open enabled state: the non-modal dialog's ``finished``
        # handler commits the reviewed changes and restores the state. ``None``
        # items / state outside the open cascade.
        self._proofreadItems: list[tuple[int, int, str]] | None = None
        self._proofreadWasEnabled = True
        self._activeWord: tuple[int, int] | None = None
        self._anchorPosition: int | None = None
        # A view-caused suspension of the overlay: the word-rect hit test
        # (scroll, resize, reflow) deactivated the overlay while its word
        # was fully outside the viewport, and remembered
        # ``(word, anchorPosition, typedText, documentRevision)`` so the
        # resumption on a view event that reveals the anchor is possible.
        # User decisions (a mouse press, Esc, a new activation) and
        # document edits drop it.
        self._suspendedOverlay: tuple[tuple[int, int] | None, int, str, int] | None = None
        self._selectionRange: tuple[int, int] | None = None
        self._committing = False
        # Guarding :meth:`_syncOverlay` during :meth:`setPlainText`: the
        # replacement signals with the cursor already over the new text, and a
        # word under a RomanUrdu seed would seed the overlay over text that a
        # subsequent region write may tag differently — the replacement itself
        # is not a typing or cursor decision.
        self._replacingText = False
        self._mouseActive = False
        self._menuOpening = False
        # The ``(cursor position, document revision)`` pair the last sync
        # ran for: both ``cursorPositionChanged`` and ``contentsChanged``
        # funnel into :meth:`_syncOverlay` per keystroke, and the second
        # signal with an unchanged pair coalesces to an early exit.
        # :meth:`_deactivateOverlay` invalidates the pair, so a
        # state-changing user decision forces the next signal to
        # re-examine. ``bypassMouse`` always proceeds.
        self._syncedOverlayInputs: tuple[int, int] | None = None
        # NoWrap wide line box: Qt computes text alignment inside the
        # document layout's private line-box width, which the base keeps at
        # the viewport width — under NoWrap a line wider than the viewport
        # then lands right- or center-aligned left of the document origin.
        # The widget widens that box through the guarded private-width
        # bridge (:mod:`pyraya.wide_layout`). ``_widestNaturalWidth`` caches
        # the widest natural line width — the per-keystroke sync measures
        # only the changed range, full walks re-seed it — and
        # ``_pendingContentChanges`` accumulates the ``(position,
        # changed)`` ranges a batched edit touched. View/layout-only
        # throughout: no edit, undo step, modified flag, revision bump, or
        # ``regionsChanged``.
        self._widestNaturalWidth: float = 0.0
        self._pendingContentChanges: list[tuple[int, int]] = []
        # Gutter (line-number strip): off by default; the host opts in via
        # setGutterEnabled. The gutter is a sibling of the viewport, placed
        # at the right edge of contentsRect, and reserves a right margin via
        # setViewportMargins. The gutter font is an optional override: None
        # means it follows the editor font, and a QFont is a stored copy
        # isolated from later editor font changes.
        self._gutterEnabled = False
        self._gutterFormat: DigitSet = DigitSet.Eastern
        self._gutterWidth: int = 0
        self._gutterFontOverride: QFont | None = (
            QFont(gutterFont) if gutterFont is not None else None
        )
        self._minOverlayWidth: int = 0
        self._overlay: RomanOverlay | None = None
        # Per-widget region palette: the widget seeds the colourable
        # kind's tint from its own palette's theme stop at construction
        # and owns its colors (the palette is view-only; the highlighter
        # shares the same mapping so recolours repaint). A palette change
        # repoints the tint through :meth:`_applyTheme` unless
        # :meth:`setRegionColor` has pinned it. The seed — copied from
        # the module initial value — resolves untagged text; it is fixed
        # at construction and readable, never settable.
        self._regionColors: dict[RegionType, QColor] = {
            RegionType.RomanUrdu: QColor(resolveTheme(self.palette()).regionTint),
        }
        self._regionTintPinned = False
        self._seedRegionKind: RegionType = SeedRegionKind
        # Set by every format-only region write (and by a batch tag
        # removal): format-only writes and their undo do not trigger a
        # re-highlight, so the undo()/redo() overrides consume this flag
        # to repaint the layout tint once.
        self._pendingTagRepaint: bool = False
        # Whether the document currently holds an underlined unknown word.
        # Initialised before the highlighter is constructed: its constructor
        # re-highlights (even the empty) document and may report through
        # :meth:`_setHasErrors`.
        self._hasErrors: bool = False
        # Re-entrancy guard for :attr:`errorRunsInvalidated`: an operation
        # that coalesces several invalidation sources (the spell-check
        # toggle's re-highlight, setLocalDictionary, a learn) suppresses the
        # intermediate emissions and raises one invalidation once it settles.
        self._suppressErrorRunsInvalidated: bool = False
        # The active fixed design-time style: Plain (the existing simple
        # themed implementation) is the default, so current behaviour is
        # unchanged. Only selecting a style is runtime state.
        self._style: EditorStyle = EditorStyle.Plain
        # Apply the one initial editor font (the host-supplied one, or the
        # default PyRaya stack) through the single propagation path. The
        # constructor never applies the default first and then replaces it.
        initialFont = QFont(font) if font is not None else self._defaultEditorFont()
        self._applyEditorFont(initialFont)
        self._highlighter = PyRayaHighlighter(
            self.document(),
            engineProvider=self._spellEngine,
            colors=self._regionColors,
            seed=self._seedRegionKind,
            palette=self.palette(),
            onErrorFound=self._reportErrorsFound,
            style=self._style,
        )
        # Aligning the initial (empty) document records an undo command and
        # marks the document modified; disable undo/redo around it and reset
        # the modified flag with document signals blocked so the fresh
        # widget starts clean and emits no modificationChanged signal.
        document = self.document()
        document.blockSignals(True)
        try:
            document.setUndoRedoEnabled(False)
            self.setAlignment(Qt.AlignmentFlag.AlignRight)
            document.setUndoRedoEnabled(True)
            document.setModified(False)
        finally:
            document.blockSignals(False)
        # PySide6 does not dispatch QWidget.createPopupMenu or
        # QWidget.contextMenuEvent to Python overrides on QPlainTextEdit
        # subclasses, so the context menu is handled via the
        # customContextMenuRequested signal below. This policy makes Qt
        # emit that signal (instead of an automatic empty popup) when the
        # context menu event reaches the widget's viewport.
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._onCustomContextMenuRequested)
        # The wide NoWrap line box tracks the document: a batched edit can
        # emit several contentsChange before its contentsChanged (a
        # whole-document replacement does), so the ranges accumulate here
        # and are measured once the layout has caught up — QTextDocument
        # notifies the document layout between the two signals, so the
        # changed blocks' layouts are settled by then. The sync connects
        # ahead of the overlay and wash handlers below: a width write
        # relayouts every block, and those handlers should read the
        # settled layout, not the one the write is about to clear.
        document.contentsChange.connect(self._rememberContentChange)
        document.contentsChanged.connect(self._syncWideLineWidthFromContent)
        # PySide6 emits the widget's cursorPositionChanged without its
        # position argument to Python slots, so the sync handler must be
        # argument-free; the document's cursorPositionChanged is not emitted
        # at all by cursor moves, hence the widget-level signal.
        self.cursorPositionChanged.connect(self._syncOverlay)
        document.contentsChanged.connect(self._syncOverlay)
        # The current-line wash is Qt's own full-width extra selection: it
        # rides over Plain/Notebook paper and beneath the glyphs, with no
        # custom paint layer. The stored cursor is a copy, so every caret
        # move rebuilds the one-item selection.
        self.cursorPositionChanged.connect(self._updateCurrentLineHighlight)
        document.contentsChanged.connect(self._updateCurrentLineHighlight)
        # Coarse error-list invalidation: any document change may alter the
        # unknown-word spans, and the shared holder's vocabulary hook reports
        # mutations of every dictionary the engine consults (including a
        # direct localDictionary() write, which dictionaryChanged does not
        # announce). Both funnel through the spell-check gate.
        document.contentsChanged.connect(self._onErrorRunsSourceChanged)
        _sharedEngine.vocabularyChanged.connect(self._onErrorRunsSourceChanged)
        # The overlay is a viewport child and does not scroll by itself:
        # its position is re-derived from the document's geometry after
        # every scroll so it stays over the word it edits (argument-free
        # receiver like the cursor sync handler above).
        self.verticalScrollBar().valueChanged.connect(self._onScrollChanged)
        # The gutter's updateRequest handler: dy != 0 is the fast-path
        # scroll (shifts the painted pixels); dy == 0 is a partial repaint.
        # The width recompute runs in the same handler, before the gutter
        # repaints, so the strip tracks the largest visible line number.
        self.updateRequest.connect(self._onGutterUpdateRequest)
        self._updateCurrentLineHighlight()

    # ==========================================================================
    @property
    def highlighter(self) -> PyRayaHighlighter:
        """The widget's dedicated formatting highlighter."""
        return self._highlighter

    # ==========================================================================
    def changeEvent(self, event: QEvent) -> None:
        """Handle palette changes and diagnose external font changes.

        A ``setPalette`` on this widget, or an application palette swap
        reaching it, arrives as a ``PaletteChange`` (or
        ``ApplicationPaletteChange``); both re-resolve the theme through
        :meth:`_applyTheme` — view-only, edit-free — and then fall through
        to the base handler.

        A ``FontChange`` event coming from outside :meth:`setFont` (a
        stylesheet, Qt internals, or a direct C++ font write) is logged as
        a warning that points the host to ``PyRaya.setFont(...)``. The
        event handler performs no font change and no corrective
        propagation: only the explicit Python call keeps the overlay and
        gutter synchronized.

        Args:
            event: The event to handle.
        """
        if event.type() in (
            QEvent.Type.PaletteChange,
            QEvent.Type.ApplicationPaletteChange,
        ):
            self._applyTheme()
        elif event.type() == QEvent.Type.FontChange and not getattr(self, "_applyingFont", True):
            logger.warning(
                "PyRaya received an external FontChange event; set fonts through "
                "PyRaya.setFont(font) so the overlay and gutter stay synchronized."
            )
        super().changeEvent(event)

    # ==========================================================================
    def _applyTheme(self) -> None:
        """Re-resolve the widget's colours from its palette.

        The region tint follows the palette's theme stop unless
        :meth:`setRegionColor` has pinned it: the per-widget palette is
        repointed, and the highlighter's retheme re-highlights — which
        repaints the tint along with the rules and the spell-check
        underline, so no separate tint pass is needed. The highlighter's
        tokens and default rules re-resolve through its
        :meth:`~PyRayaHighlighter.retheme` — a no-op retheme
        re-highlights nothing, so a no-op theme change bumps neither the
        document's revision nor the undo stack and emits no
        ``regionsChanged``.
        """
        if not self._regionTintPinned:
            new = QColor(resolveTheme(self.palette()).regionTint)
            if self._regionColors[RegionType.RomanUrdu] != new:
                self._regionColors[RegionType.RomanUrdu] = new
        self._highlighter.retheme(self.palette(), self._style)
        self.viewport().update()
        gutter = self._findGutter()
        if gutter is not None:
            gutter.update()
        self._updateCurrentLineHighlight()

    # ==========================================================================
    def editorStyle(self) -> EditorStyle:
        """The active fixed editor style.

        Named ``editorStyle`` rather than ``style`` so it does not collide
        with ``QWidget.style()``.

        Returns:
            The current :class:`EditorStyle` member; ``Plain`` by default.
        """
        return self._style

    # ==========================================================================
    def setEditorStyle(self, style: EditorStyle) -> None:
        """Select the active fixed editor style.

        Styles are fixed at PyRaya design time: only the selection is
        runtime state. Switching to :attr:`EditorStyle.Notebook` turns on
        the notebook paper, rules, margin rule and notebook primary ink;
        :attr:`EditorStyle.Plain` restores the existing simple themed
        implementation. A no-op call changes nothing. The switch is
        view-only: it records no undo step, leaves the modified flag and
        region tags alone, and emits no region signal; the ink-affecting
        switch re-highlights like a real retheme.

        Args:
            style: The :class:`EditorStyle` member to activate.

        Raises:
            TypeError: If ``style`` is not an :class:`EditorStyle` member.
        """
        if not isinstance(style, EditorStyle):
            raise TypeError("style must be an EditorStyle member")
        if style is self._style:
            return
        self._style = style
        self._highlighter.retheme(self.palette(), self._style)
        self.viewport().update()
        gutter = self._findGutter()
        if gutter is not None:
            gutter.update()

    # ==========================================================================
    def paintEvent(self, event: QPaintEvent) -> None:
        """Paint the viewport, preceded by Notebook paper and rules.

        In :attr:`EditorStyle.Plain` this is the base implementation,
        untouched. In :attr:`EditorStyle.Notebook` the paper (tiled stop
        texture, or flat page colour when blank/missing) and the 1 px
        horizontal rule at every visible visual line's baseline paint
        first, anchored to the document's content offset, and the base
        paint then draws glyphs, selection and highlighter ink on top.

        Args:
            event: The paint event.
        """
        if self._style is EditorStyle.Notebook:
            self._paintNotebookDecorations(event.rect())
        super().paintEvent(event)

    # ==========================================================================
    def _updateCurrentLineHighlight(self) -> None:
        """Rebuild the current-line full-width extra selection.

        The selection uses a collapsed copy of the widget cursor, so an
        active text selection does not turn the current-line wash into a
        selection highlight. Qt paints the full-width selection over the
        active style's paper and beneath the glyphs; the colour is the
        active theme stop's fixed ``currentLineTint``. The update is
        display-only: no document format, revision, undo step, modified
        flag or region signal changes.

        The slot is inert while a whole-document replacement is in flight
        (``_replacingText``): :meth:`setPlainText` and :meth:`clear` fire
        ``contentsChanged`` synchronously mid-swap, when the widget cursor is
        transiently invalid, and re-entering ``setExtraSelections`` in that
        window corrupts the heap. Both callers re-arm the wash once the
        replacement finishes.
        """
        if self._replacingText:
            return
        cursor = self.textCursor()
        cursor.clearSelection()
        charFormat = QTextCharFormat()
        charFormat.setBackground(resolveTheme(self.palette()).currentLineTint)
        charFormat.setProperty(QTextFormat.Property.FullWidthSelection, True)
        selection = QTextEdit.ExtraSelection()
        # The bundled stubs type ExtraSelection's attributes as ``...``
        # (the same gap as QTextLayout.FormatRange): assignments carry the
        # ignore, reads would need casts — the fresh format avoids the read.
        selection.cursor = cursor  # pyrefly: ignore [bad-assignment]
        selection.format = charFormat  # pyrefly: ignore [bad-assignment]
        self.setExtraSelections([selection])

    # ==========================================================================
    def _paintNotebookDecorations(self, rect: QRect) -> None:
        """Paint the Notebook paper and per-visual-line rules into the viewport.

        Args:
            rect: The dirty rectangle in viewport coordinates.
        """
        tokens = resolveTheme(self.palette())
        offset = self.contentOffset()
        painter = QPainter(self.viewport())
        paintPaper(painter, rect, tokens, QPointF(offset))
        painter.setPen(QPen(tokens.notebook.rule, 1))
        block = self.firstVisibleBlock()
        last = self.document().lastBlock()
        while block.isValid():
            top = self.blockBoundingGeometry(block).translated(offset).top()
            if top > rect.bottom():
                break
            layout = block.layout()
            for index in range(layout.lineCount()):
                line = layout.lineAt(index)
                lineTop = top + line.y()
                if lineTop > rect.bottom():
                    break
                if lineTop + line.height() < rect.top():
                    continue
                y = int(round(lineBaseline(self, block, line)))
                painter.drawLine(rect.left(), y, rect.right(), y)
            if block == last:
                break
            block = block.next()
        painter.end()

    # ==========================================================================
    def availableFonts(self) -> list[str]:
        """Return the font families installed on the system.

        Returns:
            A list of installed font family names.
        """
        return list(QFontDatabase.families())

    # ==========================================================================
    def setFont(self, font: QFont) -> bool:  # pyrefly: ignore [bad-override]
        """Set the editor font and propagate it through the widget.

        This is the single editor-font pathway and a deliberate, heavy
        operation — not a lightweight raw ``QWidget.setFont`` call. An
        accepted font reflows the document, updates the overlay (line edit
        and suggestion list, with fresh metrics and re-placement), and
        repoints the gutter when it has no override. Hosts should call it
        when the editor font actually changes (user setting or theme
        change), not per keystroke.

        The full supplied :class:`~PySide6.QtGui.QFont` is preserved —
        family stack, point size, weight, style, and other attributes. An
        invalid font (no family) or a font whose families are all absent
        from a non-empty font database is rejected before any state
        change. A platform with no font database at all accepts the
        non-empty font and leaves resolution to Qt.

        Font changes are view/layout-only: they never edit the document,
        never enter the undo stack, never mark it modified, and never
        change region tags. Parent-widget and application font changes do
        not propagate into PyRaya; the host calls this method explicitly.
        A font change that bypasses this method (for example through a
        stylesheet) is not propagated and logs a warning.

        Args:
            font: The :class:`~PySide6.QtGui.QFont` to apply.

        Returns:
            True when the font was accepted and applied; False when the
            font was rejected and all state was left untouched.
        """
        if not _isAcceptableFont(font):
            return False
        self._applyEditorFont(QFont(font))
        return True

    # ==========================================================================
    def setAlignment(self, alignment: Qt.AlignmentFlag) -> None:
        """Set the paragraph alignment for all blocks, existing and new.

        Args:
            alignment: The alignment flag to apply to every text block.
        """
        doc = self.document()
        to = doc.defaultTextOption()
        to.setAlignment(alignment)
        doc.setDefaultTextOption(to)

        self._syncBlockAlignment()

    # ==========================================================================
    def setShowWhitespace(self, enabled: bool) -> None:
        """Toggle visible whitespace (tabs and spaces).

        Flips ``QTextOption.Flag.ShowTabsAndSpaces`` on the document's
        default text option — the one switch Qt offers for drawing spaces
        and tabs as visible marks. A real change raises
        :attr:`whitespaceChanged` once the option has been written, with the
        new value; a call that leaves the flag as it was is inert (no option
        write, no signal). The toggle is view-only: no undo step, modified
        flag, revision bump, contents change, or ``regionsChanged``.

        Args:
            enabled: Whether to render tabs and spaces as visible characters.
        """
        if self.isShowWhitespace() == enabled:
            return
        option = self.document().defaultTextOption()
        flags = option.flags()
        if enabled:
            flags |= QTextOption.Flag.ShowTabsAndSpaces
        else:
            flags &= ~QTextOption.Flag.ShowTabsAndSpaces
        option.setFlags(flags)
        self.document().setDefaultTextOption(option)
        self.whitespaceChanged.emit(enabled)

    # ==========================================================================
    def isShowWhitespace(self) -> bool:
        """Whether visible whitespace (tabs and spaces) is on.

        Reads the live ``ShowTabsAndSpaces`` flag from the document's
        default text option, the toggle's single source of truth.

        Returns:
            True if tabs and spaces render as visible characters.
        """
        option = self.document().defaultTextOption()
        return bool(option.flags() & QTextOption.Flag.ShowTabsAndSpaces)

    # ==========================================================================
    def setGutterEnabled(self, enabled: bool) -> None:
        """Enable or disable the line-number gutter.

        When enabled, reserves the right margin via
        ``setViewportMargins(0, 0, width, 0)`` and creates the
        :class:`GutterArea` child widget (sibling of the viewport).
        When disabled, removes the margin and hides the gutter.

        Args:
            enabled: Whether to show the gutter.
        """
        self._gutterEnabled = enabled
        if enabled:
            self._ensureGutter()
            self._updateGutterWidth()
        else:
            self._removeGutter()

    # ==========================================================================
    def isGutterEnabled(self) -> bool:
        """Whether the gutter is enabled.

        Returns:
            True if the gutter is currently enabled.
        """
        return self._gutterEnabled

    # ==========================================================================
    def setGutterFormat(self, digitSet: DigitSet) -> None:
        """Set the digit set for line numbers.

        Args:
            digitSet: The digit set to render in.
        """
        self._gutterFormat = digitSet
        if self._gutterEnabled:
            gutter = self._findGutter()
            if gutter is not None:
                gutter.setDigitSet(digitSet)
                gutter.update()

    # ==========================================================================
    def gutterFormat(self) -> DigitSet:
        """The current digit set for line numbers.

        Returns:
            The :class:`DigitSet` in effect.
        """
        return self._gutterFormat

    # ==========================================================================
    def setGutterFont(self, font: QFont | None) -> bool:
        """Set or clear the gutter font override.

        ``None`` clears the override so the gutter follows the editor font
        again. A :class:`~PySide6.QtGui.QFont` stores a copy as the gutter
        override, isolated from later editor font changes. An invalid or
        uninstalled font is rejected before any state change.

        While the gutter is enabled an accepted change updates the painted
        font and recomputes the gutter width; while disabled it is stored
        and applied when the gutter is next enabled.

        Args:
            font: The gutter font override, or ``None`` to clear it.

        Returns:
            True when accepted; False when the font was rejected and all
            state was left untouched.
        """
        if font is not None:
            if not _isAcceptableFont(font):
                return False
            self._gutterFontOverride = QFont(font)
        else:
            self._gutterFontOverride = None
        self._syncGutterFont()
        return True

    # ==========================================================================
    def gutterFont(self) -> QFont:
        """The effective gutter font.

        Returns:
            A copy of the gutter font in effect: the stored override when
            set, otherwise the current editor font.
        """
        return self._effectiveGutterFont()

    # ==========================================================================
    def setPlainText(self, text: str) -> None:
        """Replace the entire document text.

        The replacement text carries no region tags: all of it resolves to
        the widget's :meth:`seedRegionKind` seed (no stored property, so
        the resolved kinds are re-derived from the seed alone), and
        ``regionsChanged`` is emitted for a non-empty replacement. An active
        or view-suspended roman-input overlay is dismissed and its cached
        anchor/word state dropped, with focus returned to the document.

        Args:
            text: The new document text.
        """
        # The replacement's signals fire with the cursor already over the new
        # text; the funnel stays inert for the whole write so a word under a
        # RomanUrdu seed is never seeded as an overlay over provisional text
        # (the same contract as the roman-input ``_committing`` guard).
        self._replacingText = True
        super().setPlainText(text)
        self._replacingText = False
        # The wide NoWrap line box re-measures the new document before the
        # wash reads cursor geometry — the write relayouts every block, so
        # the wash must see the settled layout (NoWrap off: this is inert).
        self._syncWideLineWidth(full=True)
        # The replacement's signals fired inside the guarded window, so the
        # wash was skipped; re-arm it once on the new document — the stored
        # cursor copy would otherwise point into the previous text.
        self._updateCurrentLineHighlight()
        # A whole-document replacement invalidates every overlay anchor and
        # word offset: dismiss an open overlay (which also returns focus from
        # RomanLineEdit to the document) and drop any view suspension, or the
        # stale overlay would survive over the new text and commit its old
        # word at the old offsets.
        if self._overlayActive() or self._suspendedOverlay is not None:
            self._deactivateOverlay()
        if self.document().characterCount() > 1:
            self.regionsChanged.emit()

    # ==========================================================================
    def clear(self) -> None:
        """Remove all document text, guarding the current-line wash.

        ``QPlainTextEdit::clear`` does not route through :meth:`setPlainText`,
        so it would otherwise leave ``_replacingText`` unset while its
        ``contentsChanged`` fires mid-clear — the same reentrant window the
        guard closes for :meth:`setPlainText`. The wash is re-armed once the
        document is empty, and an active or view-suspended overlay is
        dismissed with its cached anchor/word state dropped. No
        ``regionsChanged`` is emitted: an empty document resolves entirely to
        the seed, matching the empty-replacement case.
        """
        self._replacingText = True
        super().clear()
        self._replacingText = False
        # The wide NoWrap line box re-measures the emptied document (the
        # same ordering as :meth:`setPlainText`: box first, wash second).
        self._syncWideLineWidth(full=True)
        self._updateCurrentLineHighlight()
        if self._overlayActive() or self._suspendedOverlay is not None:
            self._deactivateOverlay()

    # ==========================================================================
    def setLineWrapMode(self, wrap: QPlainTextEdit.LineWrapMode) -> None:
        """Set the line-wrap mode, keeping the wide ``NoWrap`` line box in step.

        The base handler resets the document layout's line-box width to the
        viewport width (``relayoutDocument``) and re-establishes the block
        layouts. Under ``NoWrap`` that box is too narrow for lines wider
        than the viewport — right- and center-aligned overflow would land
        left of the document origin — so after the base handler this
        override re-measures the document and re-widens the box through the
        guarded private-width bridge, and parks the horizontal scrollbar at
        the RTL start (the right side) instead of leaving Qt's cursor-driven
        position. Leaving ``NoWrap`` needs nothing: the base handler's reset
        restores normal wrapping. The sync and the scroll anchor are
        view/layout-only — no edit, undo step, modified flag, revision
        bump, or ``regionsChanged``.

        A real mode change raises :attr:`lineWrapChanged` (change-only) once
        the mode and its view consequences have settled, so a host's wrap
        toggle stays in sync no matter which path flipped the mode.

        Args:
            wrap: The wrap mode to apply.
        """
        previous = self.lineWrapMode()
        super().setLineWrapMode(wrap)
        if wrap == QPlainTextEdit.LineWrapMode.NoWrap:
            self._syncWideLineWidth(full=True)
            self._anchorNoWrapScrollToRtlStart()
        if wrap != previous:
            self.lineWrapChanged.emit(wrap == QPlainTextEdit.LineWrapMode.WidgetWidth)

    # ==========================================================================
    def setLineWrapEnabled(self, enabled: bool) -> None:
        """Enable or disable line wrapping — whether long lines wrap or overflow.

        A boolean facade over :meth:`setLineWrapMode` for hosts wiring a
        "Word Wrap" toggle: ``True`` wraps at the widget width
        (``QPlainTextEdit.LineWrapMode.WidgetWidth``), ``False`` disables
        wrapping (``NoWrap``), leaving one overflowing line and a horizontal
        scrollbar. Disabling routes through :meth:`setLineWrapMode`, so it
        also picks up the wide ``NoWrap`` line-box sync and the RTL-start
        scroll anchor.

        This is line wrapping, not selection enveloping — see
        :meth:`setAutoWrapEnabled` for the bracket/quote auto-wrap feature.

        Args:
            enabled: Whether long lines wrap at the widget width.
        """
        self.setLineWrapMode(
            QPlainTextEdit.LineWrapMode.WidgetWidth
            if enabled
            else QPlainTextEdit.LineWrapMode.NoWrap
        )

    # ==========================================================================
    def isLineWrapEnabled(self) -> bool:
        """Whether line wrapping is enabled (long lines wrap at the widget width)."""
        return self.lineWrapMode() == QPlainTextEdit.LineWrapMode.WidgetWidth

    # ==========================================================================
    def undo(self) -> None:
        """Undo the last command, repainting a tag write's layout tint.

        A region write raises :attr:`_pendingTagRepaint` on its way into
        the history; when this undo made its layout stale, one
        re-highlight repairs it boundedly (at most one whole-document
        re-highlight per undo chain after a tag write). Measured: Qt
        also auto-re-highlights an undo on its own ``contentsChange``
        reactions, so this override is belt-and-braces — and it covers
        the *programmatic* path only (``widget.undo()``); the keyboard
        Ctrl+Z path goes through the widget control and Qt's own
        re-highlight, not through this override.
        """
        super().undo()
        if self._pendingTagRepaint:
            self._pendingTagRepaint = False
            self._highlighter.rehighlight()

    # ==========================================================================
    def redo(self) -> None:
        """Redo the last undone command, repainting a tag write's tint.

        Same bounded repair as :meth:`undo`: redoing a tag write
        re-highlights here instead of waiting for an unrelated event —
        programmatic redo only (the keyboard path is Qt's own
        re-highlight).
        """
        super().redo()
        if self._pendingTagRepaint:
            self._pendingTagRepaint = False
            self._highlighter.rehighlight()

    # ==========================================================================
    def addFormatRule(self, pattern: QRegularExpression, charFormat: QTextCharFormat) -> None:
        """Add a formatting rule to the highlighter.

        Args:
            pattern: The regular expression to match.
            charFormat: The character format to apply to matches.
        """
        self._highlighter.addRule(pattern, charFormat)

    # ==========================================================================
    def setFormatRules(self, rules: Sequence[tuple[QRegularExpression, QTextCharFormat]]) -> None:
        """Replace the highlighter's formatting rules.

        Args:
            rules: An iterable of ``(pattern, charFormat)`` tuples.
        """
        self._highlighter.setRules(rules)

    # ==========================================================================
    def clearFormatRules(self) -> None:
        """Remove all formatting rules from the highlighter."""
        self._highlighter.clearRules()

    # ==========================================================================
    def regions(self) -> list[TextRegion]:
        """Return the document's text regions as sorted, non-overlapping spans.

        Every character reports exactly one **resolved** kind — a stored
        tag wins, and untagged text takes the widget's
        :meth:`seedRegionKind` seed — so the spans cover the real text
        (``[0, characterCount() - 1)``), adjacent same-kind stretches
        merged into one span.

        Returns:
            A list of :class:`~pyraya.regions.TextRegion` spans ordered by
            start offset.
        """
        return self._regionSpans()

    # ==========================================================================
    def toJson(self) -> str:
        """Serialize the document's text and region information as a JSON string.

        The snapshot is version 1:

        .. code-block:: json

           {"version": 1,
            "text": "hello world",
            "regions": {"docCharCount": 11, "kind": "Native", "starts": [0, 5]}}

        ``text`` is the document's plain text. ``regions`` is the complete
        resolved region tagging: every character of the real text is covered,
        adjacent same-kind spans are merged, and untagged text appears with the
        seed kind (:meth:`seedRegionKind`). ``docCharCount`` is the source
        document's real character count (``document().characterCount() - 1``,
        in UTF-16 code units). ``kind`` names the :class:`~pyraya.regions.RegionType`
        member of the span starting at offset 0; ``starts`` are strictly
        increasing offsets where span *i* runs from ``starts[i]`` to
        ``starts[i+1]`` (the last to ``docCharCount``), and the kinds alternate
        from ``kind``. An empty document serializes to
        ``{"docCharCount": 0, "starts": []}`` (no ``kind``).

        Reading is view-only: no undo step, no revision bump, no modified-flag
        change, and no :attr:`regionsChanged`.

        Returns:
            The version-1 snapshot JSON string.
        """
        return _encodeDocumentJson(self.toPlainText(), self._regionSpans())

    # ==========================================================================
    def setJson(self, data: str) -> None:
        """Replace the document's text and region information from a JSON string.

        Validates the whole snapshot before touching the document, then
        replaces it: the text is set, and every span is written as an explicit
        :data:`~pyraya.regions.RegionKindProperty` tag (seed-kind spans
        included) so every character carries a tag and :meth:`regions` equals
        the snapshot's spans. Afterwards the undo stack is empty, the modified
        flag is ``False``, the roman-input overlay is dismissed (as with
        :meth:`setPlainText`), and :attr:`regionsChanged` is emitted once when
        the text or stored tags changed (none for an identical load).

        Args:
            data: The version-1 snapshot JSON string produced by :meth:`toJson`.

        Raises:
            TypeError: ``data`` is not a ``str``.
            ValueError: The snapshot is not valid JSON, carries an unsupported
                version, has missing or extra keys, or holds an invalid region
                block. The document is left untouched.
        """
        if not isinstance(data, str):
            raise TypeError("data must be a str")
        text, spans = _decodeDocumentJson(data)
        # A load whose text and stored tags already match the snapshot writes
        # nothing and emits nothing.
        if self.toPlainText() == text and self._storedTagsMatchTarget(spans):
            return
        self._replacingText = True
        super().setPlainText(text)
        self._replacingText = False
        document = self.document()
        document.setUndoRedoEnabled(False)
        try:
            self._writeAllRegionTags(spans)
        finally:
            document.setUndoRedoEnabled(True)
        document.setModified(False)
        self._syncWideLineWidth(full=True)
        self._updateCurrentLineHighlight()
        if self._overlayActive() or self._suspendedOverlay is not None:
            self._deactivateOverlay()
        self._highlighter.rehighlight()
        self._pendingTagRepaint = False
        self.viewport().update()
        self.regionsChanged.emit()

    # ==========================================================================
    def _storedTagsMatchTarget(self, target: list[TextRegion]) -> bool:
        """Whether the document's stored tags already equal ``target``.

        Every character must carry an explicit stored tag whose kind matches
        the target span that covers it. Untagged text (which resolves to the
        seed) does not count as a match: a snapshot whose resolved view equals
        untagged text still writes the explicit tags.

        Args:
            target: The spans the document should carry after the load.

        Returns:
            True when the stored tags already equal ``target``.
        """
        limit = self.document().characterCount() - 1
        if limit <= 0:
            return not target
        stored = self._storedTagRuns()
        if not stored:
            return False
        # The stored tags must cover [0, limit) contiguously — any gap means
        # untagged text, which is not an explicit match.
        if stored[0][0] != 0 or stored[-1][1] != limit:
            return False
        for i in range(len(stored) - 1):
            if stored[i][1] != stored[i + 1][0]:
                return False
        # Compare the merged resolved spans against the target.
        return self._regionSpans() == target

    # ==========================================================================
    def _writeAllRegionTags(self, spans: list[TextRegion]) -> None:
        """Write an explicit stored tag over every span in one edit block.

        Used by :meth:`setJson` after the text has been replaced: every span
        of the target is tagged with its kind, so the document mirrors the
        snapshot completely. The writes run inside a single edit block (one
        undo step when undo is enabled) and re-highlight the touched blocks so
        the tint follows immediately.

        Args:
            spans: The spans to tag, covering the document's real text.
        """
        document = self.document()
        blocker = QTextCursor(document)
        blocker.beginEditBlock()
        try:
            for span in spans:
                start, end = self._clampRange(span.start, span.end)
                if start >= end:
                    continue
                cursor = QTextCursor(document)
                cursor.setPosition(start)
                cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
                fmt = QTextCharFormat()
                fmt.setProperty(RegionKindProperty, int(span.kind))
                cursor.mergeCharFormat(fmt)
        finally:
            blocker.endEditBlock()

    # ==========================================================================
    def wordRuns(self) -> Iterator[tuple[int, int]]:
        """Yield the offset span of every word in the document, in order.

        Walks the document's blocks and adds each block's position, so the
        pairs are absolute document offsets and no full-text copy is made. A
        word run cannot cross a block: the block separator is not Arabic, and
        the module-level scan stops at the edges of the text it is given.

        Reading only — no edit, no undo step, and no document revision bump.
        Like the module-level :func:`wordRuns`, the iterator reflects the
        document as it is at iteration time, so an edit during the walk
        invalidates it.

        Yields:
            ``(start, end)`` document offsets, ascending, one pair per word.
        """
        block = self.document().begin()
        while block.isValid():
            base = block.position()
            for start, end in wordRuns(block.text()):
                yield (base + start, base + end)
            block = block.next()

    # ==========================================================================
    def seedRegionKind(self) -> RegionType:
        """The kind this widget's untagged text resolves to.

        Copied from the module-level
        :data:`~pyraya.regions.SeedRegionKind` initial value at
        construction and read-only afterwards — there is no setter and no
        constructor parameter.

        Returns:
            The fixed seed :class:`~pyraya.regions.RegionType`.
        """
        return self._seedRegionKind

    # ==========================================================================
    def setRegionType(
        self, kind: RegionType, start: int | None = None, end: int | None = None
    ) -> None:
        """Tag a character range (or the current selection) with a region kind.

        The kind is stored as the
        :data:`~pyraya.regions.RegionKindProperty` custom property on the
        character formats — a stored tag always wins over the seed, even
        when it equals it, because tags record intent. Existing regions
        overlapping the range are split and the range is retagged;
        adjacent same-kind spans merge in the resolved view. The write is
        one undo step, and the touched blocks are re-highlighted so the
        tint follows immediately.

        Args:
            kind: The region kind to apply.
            start: Start offset; defaults to the selection start.
            end: End offset (exclusive); defaults to the selection end.
        """
        if start is None or end is None:
            cursor = self.textCursor()
            if not cursor.hasSelection():
                return
            start, end = cursor.selectionStart(), cursor.selectionEnd()
        start = max(0, start)
        end = min(end, self.document().characterCount())
        if start >= end:
            return
        self._applyRegionTags(start, end, kind)
        self.regionsChanged.emit()

    # ==========================================================================
    def regionTypeAt(self, position: int) -> RegionType | None:
        """Return the resolved region kind at a character offset.

        Args:
            position: The character offset to query.

        Returns:
            The :class:`~pyraya.regions.RegionType` covering the offset as
            resolved from the stored tag or the seed. Every text offset
            resolves to exactly one kind, so None is returned only for
            offsets at or past the document's trailing terminator.
        """
        if not 0 <= position < self.document().characterCount() - 1:
            return None
        return self._regionKindAt(position)

    # ==========================================================================
    def clearRegions(self) -> None:
        """Remove every stored region tag from the document.

        The removal is one batch apply inside a single edit block — one
        undo step that replays every stored span, so one ``undo()``
        restores all of them. Where a tag equals the seed the removal is
        behaviourally invisible (the text still resolves to the seed);
        with no stored tags the call does nothing and ``regionsChanged``
        is not emitted.
        """
        matches = self._storedTagRuns()
        if not matches:
            return
        self._batchRemoveTags(matches)
        self.regionsChanged.emit()

    # ==========================================================================
    def setRegionColor(self, kind: RegionType, color: QColor) -> bool:
        """Change the widget's view tint for a region kind.

        The palette is per widget and view-only: the change recolours this
        widget's tint immediately (the highlighter repaints the layout),
        leaving the module-level
        :data:`~pyraya.regions.RegionColors` default and other widgets'
        palettes untouched. No document state is touched and
        ``regionsChanged`` is **not** emitted — the palette never feeds
        back into the region identity. Kinds the palette does not colour
        (Native is colourless) are rejected. The call pins the tint: a
        later palette change no longer repoints this kind's tint.

        Args:
            kind: The region kind to recolour.
            color: The new tint color; its alpha controls subtlety.

        Returns:
            True if the tint was applied; False when the kind carries no
            tint to recolour.
        """
        if kind not in self._regionColors:
            return False
        # The pin outlives a palette change: a theme change repoints the
        # tint only while it is unpinned.
        self._regionTintPinned = True
        color = QColor(color)
        if self._regionColors[kind] == color:
            return True
        previous = self._regionColors[kind]
        self._regionColors[kind] = color
        # The tint repaint cannot go through the highlighter: even a no-op
        # ``rehighlightBlock`` bumps the document revision (probed
        # unconditional), and the palette is view-only — the document must
        # not move. The repaint is a direct layout re-write instead: a
        # recolour changes nothing but the background brush values.
        self._repaintLayoutTint(previous, color)
        self.viewport().update()
        return True

    # ==========================================================================
    def _repaintLayoutTint(self, previous: QColor, color: QColor) -> None:
        """Recolour the kind tint in the text layouts, revision-free.

        The layout is the only place a recolour shows, and it is
        revision-neutral when written directly
        (:meth:`QTextLayout.setFormats` with identical formats probes no
        revision bump, while ``QSyntaxHighlighter.rehighlightBlock`` bumps
        one unconditionally). Every block's current format ranges are
        read once, and the whole range list written back with the
        background brushes equal to ``previous`` replaced by ``color`` —
        the wash merged the kinds' brush values verbatim, so a
        value-swap reproduces exactly what a re-highlight would paint.
        A layout write is a display write: no undo command, no
        ``contentsChanged``, no ``regionsChanged``.
        """
        document = self.document()
        block = document.firstBlock()
        while block.isValid():
            layout = block.layout()
            rebuilt: list[QTextLayout.FormatRange] = []
            changed = False
            for r in layout.formats():
                rformat = cast(QTextCharFormat, r.format)
                brush = (
                    rformat.background()
                    if rformat.hasProperty(QTextCharFormat.Property.BackgroundBrush)
                    else None
                )
                if brush is not None and brush.color() == previous:
                    replacement = QTextCharFormat(rformat)
                    replacement.setBackground(QBrush(color))
                    rebuilt.append(self._copyFormatRange(r, replacement))
                    changed = True
                else:
                    rebuilt.append(self._copyFormatRange(r, rformat))
            if changed:
                layout.setFormats(rebuilt)
            block = block.next()

    @staticmethod
    def _copyFormatRange(
        r: QTextLayout.FormatRange, fmt: QTextCharFormat
    ) -> QTextLayout.FormatRange:  # noqa: E501
        """Copy a format range with one format replaced.

        The range wrapper borrows its C++ object, so every attribute is
        read back to plain values while the wrapper lives and written to
        a fresh range. The bundled stubs declare the attributes as
        ``...``, so the assignments carry a local suppression.
        """
        copy = QTextLayout.FormatRange()
        copy.start = cast(int, r.start)  # pyrefly: ignore [bad-assignment]
        copy.length = cast(int, r.length)  # pyrefly: ignore [bad-assignment]
        copy.format = fmt  # pyrefly: ignore [bad-assignment]
        return copy

    # ==========================================================================
    def setRomanInputEnabled(self, enabled: bool) -> None:
        """Enable or disable the roman-script overlay input feature.

        Enabled by default so the widget is ready for roman Urdu out of the
        box. While disabled, roman keystrokes type into the document as
        before and no overlay machinery runs. Enabling the feature resets
        assist mode to on and only marks the feature ready — the
        :class:`~pyraya.roman_input.RomanInputEngine` (and its dictionary
        load) happens on first overlay activation.

        Args:
            enabled: Whether the overlay input feature is active.
        """
        self._romanInputEnabled = enabled
        if enabled:
            self._setAssistMode(True)
        else:
            self._deactivateOverlay()

    # ==========================================================================
    def isRomanInputEnabled(self) -> bool:
        """Whether the roman-script overlay input feature is enabled."""
        return self._romanInputEnabled

    # ==========================================================================
    def setAutoWrapEnabled(self, enabled: bool) -> None:
        """Enable or disable selection enveloping (auto-wrap).

        Enabled by default so a trigger key pressed over a selection
        envelopes it with the matching bracket or quote pair out of the
        box. While disabled, every trigger character types into the
        document as before — over a selection it replaces it, Qt's own
        typing behavior. The flag changes only through this setter, so it
        emits no signal (the :meth:`setRomanInputEnabled` precedent).

        Args:
            enabled: Whether selection enveloping is active.
        """
        self._autoWrapEnabled = enabled

    # ==========================================================================
    def isAutoWrapEnabled(self) -> bool:
        """Whether selection enveloping (auto-wrap) is enabled."""
        return self._autoWrapEnabled

    # ==========================================================================
    def setWrapPairs(self, names: Iterable[str]) -> None:
        """Reconfigure the bracket and quote pairs that envelope selections.

        Replaces the enabled subset of the fixed
        :data:`~pyraya.wrapping.WrapPairs` table with the named pairs;
        the default is
        :data:`~pyraya.wrapping.DefaultWrapPairs`. A trigger character
        whose pair is not named types as usual, and a trigger of a newly
        named pair envelopes from the next keystroke on. The change is
        local to this widget — the table itself is immutable data — and
        writes no undo step, so it emits nothing.

        Args:
            names: The :attr:`WrapPair.name <pyraya.wrapping.WrapPair>`
                values of the enabled pairs.

        Raises:
            ValueError: If a name is not in the
                :data:`~pyraya.wrapping.WrapPairs` table.
        """
        unknown = sorted(set(names) - set(WrapPairs))
        if unknown:
            raise ValueError(f"Unknown wrap pair(s): {', '.join(unknown)}")
        self._wrapPairs = frozenset(names)
        self._wrapTriggers = frozenset(
            char for name in self._wrapPairs for char in WrapPairs[name].triggers
        )

    # ==========================================================================
    def setAssistEnabled(self, enabled: bool) -> None:
        """Enable or disable overlay assist mode.

        While assist mode is off, the user is left alone: typing and mouse
        presses never activate the overlay, and only Ctrl+Space in the
        document turns the mode back on. Disabling the mode hides a shown
        overlay; enabling it only marks the mode ready and does not show
        the overlay.

        Args:
            enabled: Whether assist mode is active.
        """
        self._setAssistMode(enabled)

    # ==========================================================================
    def _setAssistMode(self, enabled: bool) -> None:
        """Apply an assist-mode value through one funnel and notify listeners.

        Every write to the mode goes through here — :meth:`setAssistEnabled`,
        Ctrl+Space (on) and Ctrl+Esc (off) in the document, Ctrl+Esc on the
        overlay, the double-Esc tap, and :meth:`setRomanInputEnabled`'s reset
        to on — so :attr:`assistModeChanged` cannot miss a flip path. Turning the
        mode off hides a shown overlay first; a call that leaves the mode as
        it was still enforces the off state but emits nothing.

        Args:
            enabled: Whether assist mode should be active.
        """
        changed = self._assistMode != enabled
        self._assistMode = enabled
        if not enabled:
            self._deactivateOverlay()
        if changed:
            self.assistModeChanged.emit(enabled)

    # ==========================================================================
    def isAssistEnabled(self) -> bool:
        """Whether overlay assist mode is enabled.

        While assist mode is off, the user is left alone: typing and mouse
        presses never activate the overlay, and only Ctrl+Space in the
        document turns the mode back on.
        """
        return self._assistMode

    # ==========================================================================
    def localDictionary(self) -> Vocabulary:
        """The application-wide shared in-memory :class:`romanalfaz.Vocabulary`.

        Owned by the :class:`_SharedEngine` holder and borrowed by every
        widget. It is mutated by :meth:`RomanInputEngine.learnRomanWord`
        (the learn-word path); ``Vocabulary.save``/``Vocabulary.load`` exist
        for host persistence, and ``isModified()`` is the host's mutation
        flag. The instance always follows the holder, so a replacement
        installed through :meth:`setLocalDictionary` is visible here at
        once.

        Returns:
            The currently installed shared :class:`Vocabulary` instance. It
            is stable until :meth:`setLocalDictionary` installs another.
        """
        return _sharedEngine.vocabulary

    # ==========================================================================
    def setLocalDictionary(self, vocabulary: Vocabulary) -> None:
        """Replace the application-wide shared in-memory dictionary.

        The host's startup path for a persisted dictionary: build or load
        the whole :class:`romanalfaz.Vocabulary` standalone — one
        :meth:`Vocabulary.load`, or any number of ``add`` calls made before
        it is attached — then hand it here. The holder swaps the Vocabulary
        and discards the cached engine, so the next lookup attaches the
        populated dictionary in one pass — a constant cost that never grows
        with the number of stored words. Adding the same words one by one
        to an already-attached Vocabulary would recompile the whole
        lookup index after every word (about 0.2 s per word here), which is
        what this method exists to avoid.

        The swap is application-wide and replaces rather than merges: pass a
        Vocabulary holding every word the session should know. Every widget
        sees it through :meth:`localDictionary`; this widget's document is
        re-highlighted so its spell-check underlines follow the new
        dictionary immediately, and other widgets pick the new dictionary up
        on their next re-highlight.

        Args:
            vocabulary: The pre-populated Vocabulary to install.
        """
        # The swap itself and the re-highlight both invalidate; coalesce
        # them into one emission after the widget has settled.
        self._suppressErrorRunsInvalidated = True
        try:
            _sharedEngine.replaceVocabulary(vocabulary)
            self._highlighter.rehighlight()
        finally:
            self._suppressErrorRunsInvalidated = False
        self.dictionaryChanged.emit(vocabulary)
        self._invalidateErrorRuns()

    # ==========================================================================
    def regionColors(self) -> dict[RegionType, QColor]:
        """Return the widget's region palette as a copy.

        The palette maps every colourable
        :class:`~pyraya.regions.RegionType` to the view tint the layout
        paints its stretches with on this widget. It starts from the
        widget's own palette's theme stop (resolved at construction); a
        palette change repoints it through :meth:`_applyTheme` unless
        :meth:`setRegionColor` has pinned the kind, and
        :meth:`setRegionColor` mutates the widget's own palette — never
        another widget's palette, and never any document state (the
        palette is view-only).

        Returns:
            A deep copy of the per-widget ``kind -> color`` mapping: the
            returned colors are independent ``QColor`` values, so mutating
            a returned color cannot reach the widget's palette or any
            other widget.
        """
        return {kind: QColor(color) for kind, color in self._regionColors.items()}

    # ==========================================================================
    def romanEngine(self) -> RomanInputEngine | None:
        """The shared roman-input engine, or ``None`` while disabled.

        Returns the application-wide shared engine, created lazily on first
        use (with its ~0.3 s dictionary cold load); every widget borrows
        the same instance.

        Returns:
            The shared engine when the feature is enabled; ``None``
            otherwise.
        """
        if not self._romanInputEnabled:
            return None
        return self._ensureEngine()

    # ==========================================================================
    def setAddWordHandler(self, handler: Callable[[str], str | None] | None) -> None:
        """Install a host learn dialog in place of the built-in AddWordDialog.

        The handler receives the trigger word (the Arabic word for the
        right-click trigger, the typed roman for the + [..] row) and returns
        the chosen Arabic word on accept, or ``None`` on cancel. ``None``
        restores the built-in dialog.

        Args:
            handler: The host callable, or ``None`` for the built-in dialog.
        """
        self._addWordHandler = handler

    # ==========================================================================
    def setSpellCheckEnabled(self, enabled: bool) -> None:
        """Enable or disable the spell-check underline.

        On by default, fully independent of the roman-input feature:
        RomanUrdu words the dictionary does not keep getting the wavy
        underline while roman input is disabled, and vice versa. Toggling
        re-highlights the whole document.

        Args:
            enabled: Whether unknown RomanUrdu words are underlined.
        """
        if self._highlighter.isSpellCheckEnabled() == enabled:
            return
        # The toggle re-highlights (firing contentsChanged); coalesce that
        # intermediate invalidation and emit once after the flip settles.
        self._suppressErrorRunsInvalidated = True
        try:
            self._highlighter.setSpellCheckEnabled(enabled)
        finally:
            self._suppressErrorRunsInvalidated = False
        self.spellCheckChanged.emit(enabled)
        self.errorRunsInvalidated.emit()

    # ==========================================================================
    def isSpellCheckEnabled(self) -> bool:
        """Whether the spell-check underline is active."""
        return self._highlighter.isSpellCheckEnabled()

    # ==========================================================================
    def setRegionWashEnabled(self, enabled: bool) -> None:
        """Enable or disable painting the region background wash.

        On by default and independent of :meth:`setSpellCheckEnabled` and
        the palette: turning it off clears the layout backgrounds without
        touching stored region tags or foreground inks, while
        :meth:`setRegionColor` and palette changes still keep the current
        tint ready to show when the wash is enabled again. The switch is
        view-only — no undo step, modified flag, revision bump or
        ``regionsChanged``.

        Args:
            enabled: Whether region backgrounds are painted.
        """
        if self._highlighter.isRegionWashEnabled() == enabled:
            return
        self._highlighter.setRegionWashEnabled(enabled)
        self.viewport().update()
        self.regionWashChanged.emit(enabled)

    # ==========================================================================
    def isRegionWashEnabled(self) -> bool:
        """Whether the region background wash is painted."""
        return self._highlighter.isRegionWashEnabled()

    # ==========================================================================
    def _reportErrorsFound(self) -> None:
        """Highlighter callback: an unknown word was underlined."""
        self._setHasErrors(True)

    # ==========================================================================
    def _setHasErrors(self, value: bool) -> None:
        """Update :attr:`hasErrors`, emitting only on a real flip."""
        if self._hasErrors == value:
            return
        self._hasErrors = value
        self.hasErrorsChanged.emit(value)

    # ==========================================================================
    def _invalidateErrorRuns(self) -> None:
        """Emit :attr:`errorRunsInvalidated` if spell check is active.

        The coalesced path used after an operation that combined several
        invalidation sources: suppressed while spell check is off (the list
        is empty and cannot change) or while an outer guard is active.
        """
        if self._suppressErrorRunsInvalidated or not self.isSpellCheckEnabled():
            return
        self.errorRunsInvalidated.emit()

    # ==========================================================================
    def _onErrorRunsSourceChanged(self) -> None:
        """A document or vocabulary change occurred: invalidate the error list.

        Connected to the document's ``contentsChanged`` and to the shared
        holder's ``vocabularyChanged``. Silent while spell check is off or
        while an operation is coalescing its emissions.
        """
        self._invalidateErrorRuns()

    # ==========================================================================
    def _refreshHasErrorsFlag(self) -> None:
        """Recompute :attr:`hasErrors` against the live document.

        The latch is raised per re-highlighted block and only ever cleared by
        a commit or an empty sweep, so after an operation that changes which
        words are unknown — a proofread commit edits text, a learn makes a
        word known — a block the highlighter did not re-run can leave the flag
        stale. This recomputes it from the candidate scan (the same word-run /
        RomanUrdu / ``hasWord`` gate the spell-check pass uses), pulling only
        the first candidate — the flag needs existence, not the full list — so
        the scan stops at the first unknown word. :attr:`hasErrorsChanged` is
        emitted only on a real flip.
        """
        self._setHasErrors(next(self._iterProofreadCandidates(), None) is not None)

    # ==========================================================================
    def _ensureEngine(self) -> RomanInputEngine:
        """The application-wide shared roman-input engine, created lazily on
        first use.

        Both the roman-input overlay and the spell-check pass consult the
        same instance, and every widget borrows it, so the ~0.3 s dictionary
        cold load happens at most once per process.

        Returns:
            The shared engine, creating it on first use.
        """
        return _sharedEngine.engine()

    # ==========================================================================
    def _spellEngine(self) -> RomanInputEngine:
        """The spell-check pass's engine provider.

        Returns the shared engine unconditionally: the highlighter gates
        the pass on its own switch, and the widget accessor must not
        depend on the roman-input flag or ``romanEngine()``'s
        None-while-disabled contract.
        """
        return self._ensureEngine()

    # ==========================================================================
    def _learnDialog(self, trigger: str, prefill: str = "") -> str | None:
        """Open the learn UI; the chosen Arabic word on accept, ``None`` on cancel.

        The handler path returns the handler's result. The built-in path
        re-opens the dialog on ``AssertionError`` (the mappability
        pre-validation is belt-and-braces behind the dialog's live feedback,
        so this stays open with the user's text until they accept or cancel),
        and treats an empty accepted field as a cancel. This funnel stays on
        the overlay's ``+ Learn`` row; the proofread dialog learns directly
        through :meth:`_learnWordDirect`.
        """
        if self._addWordHandler is not None:
            word = self._addWordHandler(trigger)
            if word:
                self._learnWord(word)
            return word or None
        arabic = prefill
        while True:
            dialog = AddWordDialog(arabic, hint=trigger)
            # The built-in dialog is PyRaya-owned (the handler path never
            # references a dialog) and parentless, so it cannot capture the
            # editor font itself: push it into the content surfaces at
            # creation (the chrome keeps the app font) and track it so a
            # font change during the modal loop reaches the open dialog
            # too (:meth:`_applyEditorFont`).
            dialog.applyEditorFont(QFont(self.font()))
            self._activeLearnDialog = dialog
            try:
                if dialog.exec() != QDialog.DialogCode.Accepted:
                    return None
                word = dialog.word()
                if not word:
                    return None
                try:
                    self._learnWord(word)
                    return word
                except AssertionError:
                    arabic = word  # stay open: re-open with the user's text
            finally:
                self._activeLearnDialog = None

    # ==========================================================================
    def _learnWord(self, word: str) -> None:
        """Learn ``word`` into the shared Vocabulary and clear its underline.

        ``RomanInputEngine.learnRomanWord`` (one mutation, one recompile),
        then a whole-document re-highlight so the spell-check underline for
        the word clears immediately, then a recompute of ``hasErrors`` (the
        re-highlight cannot lower the latch, so learning the last unknown word
        would otherwise leave it stale-True), then ``dictionaryChanged`` (the
        dictionary now knows the word) and ``wordAdded`` (the word itself).
        """
        self._suppressErrorRunsInvalidated = True
        try:
            self._ensureEngine().learnRomanWord(word)
            self._highlighter.rehighlight()
        finally:
            self._suppressErrorRunsInvalidated = False
        self._refreshHasErrorsFlag()
        self.dictionaryChanged.emit(self.localDictionary())
        self.wordAdded.emit(word)
        self._invalidateErrorRuns()

    # ==========================================================================
    def _learnWordDirect(self, word: str) -> str | None:
        """Learn ``word`` straight into the shared Vocabulary — no dialog.

        The proofread dialog's Learn Word funnel: the word lands in the
        dictionary in one step (:meth:`_learnWord`'s mutation, re-highlight,
        and signals). An unmappable word — or a missing Vocabulary — refuses
        gracefully: ``None``, which the dialog surfaces as its inline
        feedback. The built-in ``AddWordDialog`` and a host-installed
        handler stay on the overlay's ``+ Learn`` row; the dialog never
        opens them.

        Args:
            word: the Arabic-script word to learn.

        Returns:
            The word on success, ``None`` on refusal.
        """
        try:
            self._learnWord(word)
        except AssertionError:
            return None
        return word

    # ==========================================================================
    def _addToDictionary(self, word: str) -> None:
        """The "Add to dictionary" context-menu trigger: the dialog learns.

        Routes through :meth:`_learnDialog` — the same funnel as the overlay's
        ``+ Learn`` row: a host-installed handler takes precedence, otherwise
        the built-in :class:`AddWordDialog` opens prefilled with *word*. The
        dialog learns the accepted word internally on both paths, so nothing
        further follows its result; ``None`` (cancel) simply means the word
        was not learned and the Vocabulary is left untouched.
        """
        self._learnDialog(word, prefill=word)

    # ==========================================================================
    def _wordTextAtCursor(self) -> str | None:
        """The document text of the RomanUrdu word run under the cursor.

        The run :meth:`_wordUnderCursor` reports, sliced out of its own
        block — it never re-scans, so the text is exactly the span the
        overlay, the spell-check pass, and the learn actions agree on.
        ``None`` when the cursor rests on no word.
        """
        word = self._wordUnderCursor()
        if word is None:
            return None
        start, end = word
        block = self.document().findBlock(start)
        base = block.position()
        return block.text()[start - base : end - base]

    # ==========================================================================
    def _learnCandidateSpan(self) -> tuple[int, int, str] | None:
        """The learn/proofread candidate span under the cursor.

        ``None`` when the cursor has a selection, when there is no word run,
        when the engine is unavailable, or when the engine already knows the
        word. The word is the maximal Arabic run :meth:`_wordUnderCursor`
        returns — entirely RomanUrdu-resolved, so the same candidate logic
        the spell-check pass computes.
        """
        if self.textCursor().hasSelection():
            return None
        word = self._wordUnderCursor()
        if word is None:
            return None
        start, end = word
        block = self.document().findBlock(start)
        base = block.position()
        text = block.text()[start - base : end - base]
        engine = self._ensureEngine()
        # Mirror the highlighter's available guard: with no dictionary
        # ``hasWord`` is False for every word, which would offer the
        # learn/proofread entries over all of them.
        if not engine.available:
            return None
        if engine.hasWord(text):
            return None
        return (start, end, text)

    # ==========================================================================
    def _contextAround(self, start: int, end: int) -> tuple[str, str]:
        """The ``(prefix, postfix)`` whole-word context snippet around a span.

        Each side accumulates whole neighbouring words from the span's own
        block up to :data:`_ContextCharBudget` characters, snapped to word
        boundaries. A word run cannot cross a block, so the snippet stops at
        the paragraph edge: the words come from this block only, and a span
        at the block's edge yields ``""`` on that side. The result is plain
        text — the dialog never sees a document position.

        Args:
            start: the phrase span's document offset.
            end: the phrase span's end offset (exclusive).

        Returns:
            ``(prefix, postfix)`` snippets, either possibly ``""``.
        """
        block = self.document().findBlock(start)
        if not block.isValid():
            return ("", "")
        text = block.text()
        base = block.position()
        localStart = start - base
        localEnd = end - base
        return (
            _contextSide(text, localStart, localEnd, before=True),
            _contextSide(text, localStart, localEnd, before=False),
        )

    # ==========================================================================
    def _iterProofreadCandidates(self) -> Iterator[tuple[int, int, str]]:
        """Lazily yield every unknown RomanUrdu word run, in document order.

        The spell-check pass's exact scope: ``wordRuns`` whose two ends
        resolve to :attr:`RegionType.RomanUrdu <pyraya.regions.RegionType>`
        (so Native-tagged spans are exempt) and whose text ``hasWord``
        rejects. Being a generator, a caller that only needs to know whether
        any candidate exists — the :attr:`hasErrors` recompute — can pull the
        first item and abandon the rest; :meth:`_proofreadCandidates` drains
        it into a list for the sweep.
        """
        engine = self._ensureEngine()
        if not engine.available:
            return
        for start, end in self.wordRuns():
            if (
                self._regionKindAt(start) is not RegionType.RomanUrdu
                or self._regionKindAt(end - 1) is not RegionType.RomanUrdu
            ):
                continue
            block = self.document().findBlock(start)
            base = block.position()
            text = block.text()[start - base : end - base]
            if engine.hasWord(text):
                continue
            yield (start, end, text)

    # ==========================================================================
    def _proofreadCandidates(self) -> list[tuple[int, int, str]]:
        """Every unknown RomanUrdu word run in the document, in order.

        Collected when a sweep is invoked, never at menu-build time; the lazy
        scan itself lives in :meth:`_iterProofreadCandidates`.
        """
        return list(self._iterProofreadCandidates())

    # ==========================================================================
    @Slot()
    def proofreadDocument(self) -> None:
        """Open the proofreading dialog over every unknown word in the document.

        The public, signal-connectable entry point to the document-level
        proofread flow behind the context menu's "Proofread document" action,
        so a host can wire it to a toolbar button, menu item, or shortcut. The
        call is modal: it blocks until the dialog closes.

        Gated — does nothing when spell check is off, or when
        :attr:`hasErrors` is False (no errors, no dialog, which also skips the
        whole-document candidate scan). Otherwise it collects the unknown
        RomanUrdu word runs and opens the :class:`ProofreadDialog` over them,
        committing accepted differences through the stale-span tripwire.

        Example:
            Connect a button to it::

                button.clicked.connect(editor.proofreadDocument)
        """
        if not self.isSpellCheckEnabled():
            return
        if not self.hasErrors:
            return
        items = self._proofreadCandidates()
        if not items:
            self._setHasErrors(False)
            return
        self._runProofreadDialog(items)

    # ==========================================================================
    def errorRuns(self) -> Iterator[tuple[int, int]]:
        """Yield the spell-check error spans in document order.

        A generator over the same scope the spell checker underlines — word
        runs whose two ends resolve to
        :attr:`~pyraya.regions.RegionType.RomanUrdu` (Native-tagged spans are
        exempt) and whose text the dictionary rejects. Each item is a
        ``(start, end)`` pair of absolute document offsets; no full-document
        list is materialized, so a host can walk the spans and stop at the
        first one it wants. Call ``list(editor.errorRuns())`` when index or
        random access is needed.

        The generator reads the live document and dictionary as it
        advances — it is not a snapshot, so re-fetch it after
        :attr:`errorRunsInvalidated` rather than holding one across a
        change. It yields nothing while spell check is off or the engine is
        unavailable, and both gates (along with the engine's cold load) are
        deferred until the first pull. Reading only — no edit, no undo step
        and no document revision bump.

        Yields:
            ``(start, end)`` document offsets, ascending, one pair per
            unknown word run.
        """
        if not self.isSpellCheckEnabled():
            return
        for start, end, _ in self._iterProofreadCandidates():
            yield (start, end)

    # ==========================================================================
    def _proofreadWord(self, item: tuple[int, int, str]) -> None:
        """Open the proofreading dialog over one word span.

        The word trigger runs the dialog in commit-on-accept mode: Accept
        Phrase commits (closes Accepted) and Commit All stays disabled —
        over a single phrase there is nothing else to commit.
        """
        if not self.isSpellCheckEnabled():
            return
        self._runProofreadDialog([item], commitOnAccept=True)

    # ==========================================================================
    def _spanStillHolds(self, start: int, end: int, word: str) -> bool:
        """Whether the document text at ``[start, end)`` still equals ``word``.

        The stale-span tripwire's check: a candidate span is safe to write
        at only while the document still holds the reviewed word there. Word
        runs are block-local, so the span lies within a single block; a host
        mutation that shifts or replaces the region makes the slice differ
        (or pushes the span past the block's text), which reads as stale.
        """
        document = self.document()
        if not 0 <= start <= end:
            return False
        block = document.findBlock(start)
        if not block.isValid():
            return False
        base = block.position()
        text = block.text()
        if end > base + len(text):
            return False
        return text[start - base : end - base] == word

    # ==========================================================================
    def _runProofreadDialog(
        self, items: Sequence[tuple[int, int, str]], *, commitOnAccept: bool = False
    ) -> None:
        """Construct, show, and commit the PyRaya-owned proofreading dialog.

        The dialog is shown **non-modally**: the host application keeps working
        while it is open, and PyRaya itself is disabled so no interaction
        reaches the editor. The dialog is parented to PyRaya's own parent — a
        sibling, not a child — so disabling PyRaya does not disable the dialog
        (a child of a disabled parent is disabled too, probed on Qt 6.12). The
        dialog's ``finished`` signal drives :meth:`_onProofreadDialogFinished`,
        which commits the reviewed changes and restores PyRaya's pre-open
        enabled state. A second open while one is active is a no-op.

        A stale-span tripwire guards the commit: while the dialog is open a
        host mutation (a timer or a queued call) can change the document, so
        the candidate spans may no longer map to the reviewed words. Each
        changed span is re-verified against the live document before any write;
        if one is stale the whole commit is dropped — rather than corrupting
        the document at stale offsets — and the skip is logged. The check is on
        the span text itself, not on a document signal: the learn funnel's
        layout-only re-highlight fires ``contentsChanged`` and bumps the
        revision without touching the text, so a legitimate learn-then-commit
        cascade stays clean.

        *commitOnAccept* is the word trigger's mode: the dialog's Accept
        Phrase commits (closes Accepted) and Commit All stays disabled; the
        document trigger (the default) keeps the historic flow — Accept
        Phrase advances, Commit All commits.

        While the dialog is open the editor cursor follows the current phrase
        (collapsed at the phrase's start, scrolled into view) via the dialog's
        ``phraseShown`` signal; when the dialog finishes the cursor stays
        where that navigation left it — the commits never move it
        (:meth:`_applyProofreadChanges` re-positions it past the edits).
        """
        if self._activeProofreadDialog is not None:
            return  # one proofread dialog at a time
        # The dialog's Learn Word adds straight to the dictionary — the
        # learn dialog (and the host handler) never open over the cascade.
        host = EngineProofreadHost(self._ensureEngine(), self._learnWordDirect)
        # The dialog never sees document positions, so each phrase's context
        # snippet is computed here (the widget holds the spans) and passed as
        # plain text, positionally parallel to the phrases.
        phrases = [word for _, _, word in items]
        contexts = [self._contextAround(start, end) for start, end, _ in items]
        positions = [self._proofreadPositionLabel(start) for start, _, _ in items]
        # The dialog is parented to PyRaya's own parent (a sibling, not a
        # child): disabling PyRaya while the dialog is open must not disable
        # the dialog — a child of a disabled parent is disabled too (probed on
        # Qt 6.12) — so the dialog is a sibling of PyRaya and the editor font
        # is passed explicitly to keep the two-font split (the parent's font
        # is no longer the editor's).
        parent = self.parentWidget()
        dialog = ProofreadDialog(
            phrases,
            host,
            parent=parent,
            contexts=contexts,
            positions=positions,
            commitOnAccept=commitOnAccept,
            editorFont=self.font(),
        )
        self._proofreadItems = list(items)
        self._activeProofreadDialog = dialog
        self._proofreadWasEnabled = self.isEnabled()
        dialog.finished.connect(self._onProofreadDialogFinished)
        dialog.phraseShown.connect(self._onProofreadPhraseShown)
        # Place the editor cursor on the first phrase's start before showing
        # the dialog (the dialog's own initial emit predates the connection).
        self._onProofreadPhraseShown(0)
        # Disable PyRaya *after* the dialog is built and connected: the dialog
        # is a sibling, so it stays enabled while PyRaya is disabled.
        self.setEnabled(False)
        dialog.show()

    def _proofreadPositionLabel(self, position: int) -> str:
        """The one-based ``row:column`` label of a document *position*.

        Computed from the live document at dialog-open time, one label per
        candidate phrase, parallel to the phrases — the dialog never sees
        document positions, it only displays the label.
        """
        block = self.document().findBlock(position)
        if not block.isValid():
            return ""
        return f"{block.blockNumber() + 1}:{position - block.position() + 1}"

    def _onProofreadPhraseShown(self, index: int) -> None:
        """Move the editor cursor to the shown phrase's start and scroll to it.

        Connected to the proofread dialog's ``phraseShown``: the dialog hides
        the document while it is open, so the cursor (collapsed, no selection)
        is placed at the current phrase's start and kept visible — following
        Prev/Next and Accept Phrase's advance. The overlay sync is already
        inert while ``_activeProofreadDialog`` is set.
        """
        items = self._proofreadItems
        if items is None or not 0 <= index < len(items):
            return
        start = items[index][0]
        cursor = self.textCursor()
        cursor.setPosition(start)
        self.setTextCursor(cursor)
        self.ensureCursorVisible()

    def _onProofreadDialogFinished(self, result: int) -> None:
        """The proofread dialog closed: commit the reviewed changes (Accepted)
        and restore PyRaya's pre-open enabled state.

        Runs the work the blocking ``exec()`` call used to do: on Accepted, the
        dialog's :meth:`~ProofreadDialog.results` map onto the stored candidate
        spans behind the stale-span tripwire, then :meth:`_applyProofreadChanges`
        applies the differences as one logical edit. Always clears the
        tracked dialog, schedules its deletion, and restores the widget's
        enabled state (the state it held before the dialog opened — enabled in
        the normal case).
        """
        dialog = self._activeProofreadDialog
        if dialog is None:
            return
        self._activeProofreadDialog = None
        items = self._proofreadItems
        self._proofreadItems = None
        try:
            if result == QDialog.DialogCode.Accepted and items is not None:
                changes: list[tuple[int, int, str]] = []
                stale = False
                for (start, end, original), output in zip(items, dialog.results(), strict=True):
                    if output != original:
                        if not self._spanStillHolds(start, end, original):
                            stale = True
                            break
                        changes.append((start, end, output))
                if stale:
                    # Stale spans: the document changed mid-cascade, so the
                    # candidate offsets no longer map to the reviewed words —
                    # drop the changes rather than corrupt the document. The
                    # host's own change re-highlighted, so ``hasErrors``
                    # already reflects the new content and stays untouched.
                    logger.warning(
                        "Proofread commit skipped: the document changed while "
                        "the dialog was open, so the candidate spans are stale "
                        "— the reviewed changes were not applied."
                    )
                else:
                    self._applyProofreadChanges(changes)
        finally:
            self.setEnabled(self._proofreadWasEnabled)
            # Parent-owned: schedule deletion so repeated opens do not
            # accumulate hidden dialog widget trees. The font-push path reads
            # the now-cleared field, so it never touches the dialog.
            dialog.deleteLater()

    # ==========================================================================
    def _applyProofreadChanges(self, changes: Sequence[tuple[int, int, str]]) -> None:
        """Apply queued proofreading replacements as one document edit block.

        ``hasErrors`` is cleared before the writes and recomputed from a
        document-wide scan after them: the writes re-highlight only the blocks
        they touch, so an unknown word in a block the commit does not edit
        would never re-raise the latch on its own. Changes are applied right-to-left
        (so earlier spans keep their offsets) inside one edit block (one undo);
        the intermediate signals stay inert to the overlay via the
        ``_committing`` guard.

        The widget cursor does not move with the commits: it stays where the
        dialog navigation left it (on the phrase the user was reviewing),
        mapped through the changes by :func:`_offsetAfterChanges`. Qt's own
        cursor tracking would drag it to the end of a replaced span; the
        re-position runs under the same ``_committing`` guard so the move
        cannot pop the roman-input overlay.
        """
        if changes:
            self._setHasErrors(False)
            cursorBefore = self.textCursor()
            anchorBefore = cursorBefore.anchor()
            positionBefore = cursorBefore.position()
            previous = self._committing
            self._committing = True
            try:
                document = self.document()
                blocker = QTextCursor(document)
                blocker.beginEditBlock()
                try:
                    for start, end, replacement in sorted(
                        changes, key=lambda change: change[0], reverse=True
                    ):
                        cursor = QTextCursor(document)
                        cursor.setPosition(start)
                        cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
                        cursor.insertText(replacement)
                finally:
                    blocker.endEditBlock()
                kept = self.textCursor()
                kept.setPosition(_offsetAfterChanges(anchorBefore, changes))
                kept.setPosition(
                    _offsetAfterChanges(positionBefore, changes),
                    QTextCursor.MoveMode.KeepAnchor,
                )
                self.setTextCursor(kept)
            finally:
                self._committing = previous
        # The writes re-highlight only the blocks they edited; recompute the
        # flag from a document-wide scan so unknown words in blocks the commit
        # did not touch still raise it. This also runs for an empty change
        # set, so the flag always reflects the live document.
        self._refreshHasErrorsFlag()

    # ==========================================================================
    def _syncOverlay(self, *, bypassMouse: bool = False) -> None:
        """Activate, reposition, or deactivate the overlay for the cursor.

        Returns early while the feature is disabled, assist mode is off
        (the user is left alone until Ctrl+Space), a commit is in
        progress, the context menu is placing the cursor at a click (that
        move must not open the overlay as the menu appears), the
        proofreading dialog's cascade is open (the menu-opening
        right-click parks the cursor on the proofread word, and the learn
        commit's re-highlight inside the cascade must not activate the
        overlay over it), or — unless ``bypassMouse`` — a mouse button is
        held down: a drag is moving the document cursor, and the overlay
        would reposition mid-drag, and, when it crosses the word boundary,
        deactivate and refocus the document. The explicit resync after a
        commit (:meth:`_onOverlayCommitted`) passes ``bypassMouse``: the
        commit has already reconciled the overlay state, and the button
        being held down is unrelated, so suppressing there would delay the
        reconciliation until the release.

        The activation is viewport-aware, like the rest of the off/on
        contract: a word the cursor is fully inside the viewport of is
        activated, while a cursor move or keyboard edit that lands the
        cursor on a word scrolled out of the viewport (e.g. a backspace
        inside a scrolled-out word) stays quiet — the cursor's position
        is not a view decision, and a popup over an invisible word would
        be. The same-word resync goes through
        :meth:`_repositionActiveOverlay`, so the word-rect hit test and
        its view-driven suspension apply to cursor moves as well.

        A keystroke that edits the document fires both
        ``contentsChanged`` and the widget-level
        ``cursorPositionChanged``; the second signal with an unchanged
        ``(cursor position, document revision)`` pair coalesces to an
        early exit (:attr:`_syncedOverlayInputs`), while a commit's
        ``bypassMouse`` resync always proceeds and any
        :meth:`_deactivateOverlay` invalidates the pair so the next
        signal re-examines the state.
        """
        if (
            not self._romanInputEnabled
            or not self._assistMode
            or self._committing
            or self._replacingText
            or self._menuOpening
            or self._activeProofreadDialog is not None
            or (self._mouseActive and not bypassMouse)
        ):
            return
        inputs = (self.textCursor().position(), self.document().revision())
        if not bypassMouse and inputs == self._syncedOverlayInputs:
            return
        self._syncedOverlayInputs = inputs
        word = self._wordUnderCursor()
        if word is None:
            self._deactivateOverlay()
            return
        if self._activeWord == word:
            self._repositionActiveOverlay()
            return
        if self.viewport().rect().intersects(self._wordRect(*word)):
            self._activateOverlay(word)

    # ==========================================================================
    def _wordUnderCursor(self) -> tuple[int, int] | None:
        """The maximal Arabic-script word run containing or ending at the document cursor.

        The cursor may sit at the start of the run, inside it, or at its end
        (``s <= p <= e`` with a non-empty run) — including the document's
        trailing terminator position, which clamps to the last real
        character. A cursor with no word run behind it belongs to no word.
        The run must entirely resolve to RomanUrdu — stored tag or the
        seed — otherwise no word is returned.

        A word run cannot cross a block (the block separator is not
        Arabic), so the scan reads the cursor's own block text instead of
        copying the whole document (A3).
        """
        document = self.document()
        limit = document.characterCount() - 1
        position = min(self.textCursor().position(), limit)
        block = document.findBlock(position)
        # The document-level ``contentsChanged`` fires while a document
        # replacement (``setPlainText``) is mid-flight, when the cursor
        # position can read -1 and no valid block exists yet; both the
        # negative position and the empty text would otherwise slip into
        # Python's negative indexing and crash the scan.
        if position < 0 or not block.isValid():
            return None
        text = block.text()
        base = block.position()
        local = position - base
        if local < 0 or local > len(text):
            return None
        word = _wordRunAround(text, local)
        if word is None:
            return None
        start, end = word
        if (
            self._regionKindAt(base + start) is not RegionType.RomanUrdu
            or self._regionKindAt(base + end - 1) is not RegionType.RomanUrdu
        ):
            return None
        return (base + start, base + end)

    # ==========================================================================
    def _lineGeometry(
        self, block: QTextBlock, localPosition: int
    ) -> tuple[QTextLine | None, QRectF, QPointF]:
        """The block's line at a block-local position, with its content translate.

        The one executable owner of the block-local line resolution (B3):
        ``lineForTextPosition`` resolves the position's line in the
        block's own layout — the position is block-local, and an absolute
        position overflows the block's own layout past block 0 into an
        invalid line whose geometry calls segfault — and an invalid line
        is reported as ``None`` (PySide6 wraps invalid lines as
        non-``None`` objects). ``geometry`` and ``offset`` carry the
        content-coordinate translate (``blockBoundingGeometry`` +
        ``contentOffset``) that callers add to the line's layout-local
        geometry; the callers keep their own invalid-line fallback
        policy.

        Args:
            block: The block whose layout resolves the line.
            localPosition: The block-local position, at most ``len(block.text())``.

        Returns:
            ``(line, geometry, offset)`` — the resolved valid line, or
            ``None`` when Qt cannot resolve it, with the translate
            populated either way.
        """
        geometry = self.blockBoundingGeometry(block)
        offset = self.contentOffset()
        line = block.layout().lineForTextPosition(localPosition)
        if line is None or not line.isValid():
            return None, geometry, offset
        return line, geometry, offset

    # ==========================================================================
    def _wordRect(self, start: int, end: int) -> QRect:
        """The word's rectangle in viewport coordinates.

        Uses the text layout's line geometry — ``cursorToX`` at the word's
        start and end (translated by ``contentOffset()``) — with a
        ``QFontMetrics`` advance fallback when the layout cannot resolve the
        line.
        """
        document = self.document()
        cursor = QTextCursor(document)
        cursor.setPosition(start)
        block = cursor.block()
        local = start - block.position()
        line, geometry, offset = self._lineGeometry(block, local)
        if line is None:
            rect = block.layout().boundingRect()
            metrics = QFontMetrics(self.font())
            # A word cannot span blocks, so the advance reads the word's
            # own block text (A3) instead of copying the whole document.
            width = metrics.horizontalAdvance(block.text()[local : end - block.position()])
            return QRect(
                round(rect.left() + geometry.x() + offset.x()),
                round(rect.top() + geometry.y() + offset.y()),
                max(1, width),
                int(rect.height()),
            )
        # PySide6 types cursorToX as returning an untyped point, which is a
        # plain (x, y) tuple at runtime; cast to the actual shape.
        pointStart = cast("tuple[float, float]", line.cursorToX(local))
        pointEnd = cast("tuple[float, float]", line.cursorToX(end - block.position()))
        left = min(pointStart[0], pointEnd[0])
        right = max(pointStart[0], pointEnd[0])
        return QRect(
            round(left + geometry.x() + offset.x()),
            round(line.rect().top() + geometry.y() + offset.y()),
            max(1, round(right - left)),
            int(line.rect().height()),
        )

    # ==========================================================================
    def _positionOverlay(self, word: tuple[int, int]) -> None:
        """Place and size the overlay over the word's rectangle.

        The overlay's right edge is anchored to the word's right edge (so the
        right-aligned line edit grows leftward, matching the document flow);
        the width floor is the word's rect width, so the overlay never
        narrows below the word it covers. The line edit stays over the word
        in both orientations: when the list does not fit below the word, it
        flips above the line edit (see :meth:`_placeOverlay`).
        """
        wordRect = self._wordRect(word[0], word[1])
        self._minOverlayWidth = wordRect.width()
        # QRect.right() is inclusive; the exclusive right edge is +1, so the
        # overlay's right border sits exactly on the word's right edge.
        self._placeOverlay(wordRect.right() + 1, wordRect.top())

    # ==========================================================================
    def _placeOverlay(self, rightX: int, top: int) -> None:
        """Place and size the overlay with its right edge at ``rightX``.

        The right-aligned line edit grows leftward from ``rightX``, matching
        the document flow; the width is the wider of the size hint and the
        activation width floor (``_minOverlayWidth``), so typed text that
        outgrows the anchor width still fits. The line edit is pinned to
        ``top`` in both orientations: the suggestion list flips above the
        line edit only when it does not fit below the anchor *and* the
        space above is the larger of the two, so the flipped list is
        clamped to strictly more room than the below orientation offered;
        on a tie — and for a word near the viewport's top, where the space
        above can never hold the list — the default (below) orientation
        wins and the list is truncated below instead of painting out of
        bounds at the viewport's top edge.
        """
        overlay = self._overlay
        if overlay is None:
            return
        hint = overlay.sizeHint()
        viewport = self.viewport()
        width = max(hint.width(), self._minOverlayWidth)
        # The line edit itself stays pinned to the anchor line in both
        # orientations; only the list's side is decided here. The space
        # budgets are the list's: below the line edit the list's bottom
        # edge is the overlay's bottom (``top + hint.height()``), and the
        # flipped list is clamped to the gap over the anchor
        # (``top - OverlayLayoutSpacing``).
        listHint = overlay.suggestionList().sizeHint().height()
        belowRoom = viewport.height() - top - hint.height() + listHint
        aboveRoom = top - OverlayLayoutSpacing
        # Flip above only when below cannot hold the list AND the space
        # above is strictly larger: ties favor the default orientation,
        # so a first-line word's overlay stays below (clamped) rather
        # than flipping into a space that can never fit the list.
        flip = belowRoom < listHint and aboveRoom > belowRoom
        overlay.setListAbove(flip)
        if flip:
            # The flipped list is clamped to the space above the line
            # edit, which the flip decision guarantees is larger than the
            # space below the anchor would have left it. A hidden list
            # occupies no slot, so the line edit pins to ``top`` exactly.
            listSlot = min(listHint, max(0, aboveRoom))
            height = overlay.lineEdit().sizeHint().height() + OverlayLayoutSpacing + listSlot
            y = top - OverlayLayoutSpacing - listSlot
        else:
            y = top
            height = hint.height()
            # A viewport shorter than the overlay is clamped so the
            # overlay still fits: the line edit leads the layout, so the
            # truncation only squeezes the list against the bottom edge.
            if y + height > viewport.height():
                height = max(0, viewport.height() - y)
        x = rightX - width
        # The right edge is pinned to the anchor in both orientations; a
        # viewport too narrow to show the whole overlay lets it clip on
        # the left — the overlay input stays over the trigger word, and a
        # viewport that cannot show the overlay is adjusted (resized or
        # scrolled) by the user, never worked around by moving the
        # overlay off the word.
        overlay.move(x, y)
        overlay.resize(width, height)
        # A QBoxLayout only re-runs for a visible parent, so a placement
        # on a hidden overlay — a click hides it before the release
        # re-activates it over the word — cannot read the line edit's
        # slot straight back: it answers with the previous word's slots
        # and drags the whole overlay off the word by the slot
        # difference. Force the layout to resolve for the size just set
        # (activation runs while hidden), then read the settled slot and
        # shift the overlay so the pinning is exact in the viewport:
        # ``lineY <= top`` always, since the flipped list's slot is
        # clamped to the gap over the anchor. This is a plain geometry
        # correction: it never touches the document or its undo stack.
        # The overlay's box layout is installed in its constructor, but
        # Qt types ``QWidget.layout`` as nullable, so cast to the
        # concrete shape.
        layout = cast("QLayout", overlay.layout())
        layout.invalidate()
        layout.activate()
        # Snap the overlay's height so the list's allocation is an exact
        # number of rows: a clamped or truncated placement hands the
        # layout an arbitrary pixel height, and the squeezed remainder
        # would paint as a blank strip of list background below the last
        # row. Shrinking by the remainder takes the surplus out of the
        # list (its Maximum size policy absorbs the deficit), leaving the
        # same visible rows on an exact panel.
        sugList = overlay.suggestionList()
        if sugList.rowCount() > 0 and sugList.rowHeight() > 0:
            snapped = sugList.quantizedHeight(sugList.height())
            slack = sugList.height() - snapped
            if slack:
                overlay.resize(width, overlay.height() - slack)
                layout.invalidate()
                layout.activate()
        lineY = overlay.lineEdit().y()
        if y + lineY != top:
            y = max(0, top - lineY)
            overlay.move(x, y)

    # ==========================================================================
    def _cursorAnchor(self, position: int) -> tuple[int, int]:
        """The cursor's (right x, line top) anchor in viewport coordinates.

        ``rightX`` is the exclusive right edge of the cursor position, so a
        right-aligned overlay anchored there grows leftward as the user
        types the new word. The line resolution is the shared
        :meth:`_lineGeometry`; this anchor's own fallback policy degrades
        to the block layout's bounding rect edge.
        """
        document = self.document()
        cursor = QTextCursor(document)
        cursor.setPosition(position)
        block = cursor.block()
        local = position - block.position()
        line, geometry, offset = self._lineGeometry(block, local)
        if line is None:
            rect = block.layout().boundingRect()
            return (
                round(rect.right() + geometry.x() + offset.x()),
                round(rect.top() + geometry.y() + offset.y()),
            )
        # PySide6 types cursorToX as returning an untyped point, which is a
        # plain (x, y) tuple at runtime; cast to the actual shape.
        point = cast("tuple[float, float]", line.cursorToX(local))
        return (
            round(point[0] + geometry.x() + offset.x()),
            round(line.rect().top() + geometry.y() + offset.y()),
        )

    # ==========================================================================
    def _ensureOverlay(self, engine: RomanInputEngine) -> RomanOverlay:
        """Return the overlay, creating and wiring it lazily on demand.

        The overlay is created at most once, as a child of the viewport:
        small scrolls shift it with Qt's viewport blit, and the scroll
        re-anchoring hook (:meth:`_onScrollChanged`) re-derives its
        placement after every scroll so it stays exactly over its word.
        Its ``canceled`` and ``committed`` signals, and the line edit's
        ``textChanged`` signal (the width re-placement hook), are wired
        at creation.
        """
        overlay = self._overlay
        if overlay is None:
            overlay = RomanOverlay(engine, self.font(), self.viewport())
            overlay.canceled.connect(self._onOverlayCanceled)
            overlay.committed.connect(self._onOverlayCommitted)
            overlay.lineEdit().textChanged.connect(self._onOverlayTextChanged)
            self._overlay = overlay
        return overlay

    # ==========================================================================
    def _activateOverlay(self, word: tuple[int, int]) -> None:
        """Show the overlay over the word with its romanization as text.

        Focus moves into the overlay's line edit, where all subsequent typing
        happens; the document is left untouched until a commit. The line
        edit's cursor is placed at the position that proportionally
        mirror-maps the document cursor position across the word
        (0..len(roman)) — the document cursor's fraction of the word's
        visual width, scaled to the roman word's length — so arrow keys start
        at the visually corresponding position in visual order.
        """
        engine = self.romanEngine()
        if engine is None:
            return
        overlay = self._ensureOverlay(engine)
        # An explicit activation is a user decision that outranks any
        # pending view suspension.
        self._suspendedOverlay = None
        document = self.document()
        wordBlock = document.findBlock(word[0])
        base = wordBlock.position()
        # A word cannot span blocks: the romanization reads the word's own
        # block text (A3) instead of copying the whole document.
        roman = engine.romanizeArabic(wordBlock.text()[word[0] - base : word[1] - base])
        overlay.setText(roman)
        # Place the line edit cursor at the position that proportionally
        # mirror-maps the document cursor across the word, so arrow keys
        # move in visual order from the visually corresponding position.
        docPos = self.textCursor().position()
        # Mirror-map docPos (in the document word) into the roman word, 0..len(roman),
        # rounded to the nearest character
        L = word[1] - word[0]
        overlayPos = ((word[1] - docPos) * len(roman) + L // 2) // L
        overlay.lineEdit().setCursorPosition(overlayPos)
        self._activeWord = word
        self._anchorPosition = word[0]
        self._positionOverlay(word)
        overlay.show()
        overlay.lineEdit().setFocus()

    # ==========================================================================
    def _activateOverlayAt(self, text: str, position: int) -> None:
        """Show the overlay at the cursor with ``text`` as its initial text.

        Scenario 1 (a new word): the typed character seeds the overlay and
        ``position`` is stored as the commit anchor; the character is never
        written to the document. If the cursor has a selection, the
        selection range is recorded so a commit replaces it; the selection
        is left visible while the user edits in the overlay.
        """
        engine = self.romanEngine()
        if engine is None:
            return
        overlay = self._ensureOverlay(engine)
        # An explicit activation is a user decision that outranks any
        # pending view suspension.
        self._suspendedOverlay = None
        cursor = self.textCursor()
        self._selectionRange = (
            (cursor.selectionStart(), cursor.selectionEnd()) if cursor.hasSelection() else None
        )
        overlay.setText(text)
        self._activeWord = None
        self._anchorPosition = position
        # No word to cover: the width floor is the advance of four roman
        # characters, so the overlay does not collapse as the seeded text is
        # edited.
        self._minOverlayWidth = 4 * overlay.lineEdit().fontMetrics().averageCharWidth()
        rightX, top = self._cursorAnchor(position)
        self._placeOverlay(rightX, top)
        overlay.show()
        overlay.lineEdit().setFocus()

    # ==========================================================================
    def _deactivateOverlay(self) -> None:
        """Hide the overlay, clear the overlay state, and refocus the document.

        The overlay's line-edit text and suggestion rows are cleared too, so
        a hidden overlay never carries a stale word or list into a later
        activation or document replacement.

        A view-caused suspension (:attr:`_suspendedOverlay`) is dropped with
        the rest of the state: the callers are user decisions (a mouse
        press, Esc, a programmatic feature or assist switch, an edge commit
        over a boundary word, a document replacement), explicit
        re-evaluations, or the word-rect view suspension in
        :meth:`_repositionActiveOverlay` — which immediately re-records the
        suspension, so the view's resumable state survives; every other
        caller drops it for good, because the user's active/inactive state
        outranks the view's suspension.
        """
        if self._overlay is not None:
            self._overlay.hide()
            # Emptying the line edit refreshes the suggestion rows (its
            # textChanged handler) and clears the list; the host hook sees
            # the overlay already hidden and stays inert.
            self._overlay.setText("")
        self._activeWord = None
        self._anchorPosition = None
        self._selectionRange = None
        self._minOverlayWidth = 0
        self._suspendedOverlay = None
        # The funnel deactivation is a state change the last sync did not
        # run for: invalidate the unchanged-inputs pair so the next
        # signal re-examines instead of coalescing to an early exit.
        self._syncedOverlayInputs = None
        self.setFocus()

    # ==========================================================================
    def _overlayActive(self) -> bool:
        """Whether the overlay is currently shown over the document."""
        return self._overlay is not None and self._overlay.isVisible()

    # ==========================================================================
    def _onOverlayCanceled(self, modifiers: int) -> None:
        """Handle the overlay's Esc: the user wants to be left alone.

        The overlay is always dismissed. A plain Esc (no modifiers) is the
        double-tap candidate: a second plain Esc within
        :data:`EscDoubleTapInterval` turns assist mode off, irrespective of
        whether the overlay was shown — otherwise the single Esc leaves
        assist on, so typing and cursor movement re-trigger the overlay by
        the normal assist rules. Ctrl+Esc (the exact Ctrl mask, no
        Shift/Alt/Meta) turns assist mode off directly, balancing Ctrl+Space
        re-entry. Either way the user is left alone until Ctrl+Space in the
        document or :meth:`setAssistEnabled` turns the mode back on; commits
        and cursor-driven deactivation leave assist on.
        """
        if modifiers == 0:
            # A plain Esc is the double-tap candidate: a second plain Esc
            # within the interval turns assist mode off.
            now = monotonic()
            if self._lastEscAt is not None and now - self._lastEscAt <= EscDoubleTapInterval:
                self._setAssistMode(False)
                self._lastEscAt = None
            else:
                self._lastEscAt = now
        elif modifiers == Qt.KeyboardModifier.ControlModifier.value:
            # Ctrl+Esc (the exact Ctrl mask) turns assist mode off directly.
            self._setAssistMode(False)
        self._deactivateOverlay()

    # ==========================================================================
    def _onOverlayTextChanged(self, text: str) -> None:
        """Re-place the overlay so its width tracks the line edit's text.

        Typing in the overlay edits only the line edit (the document is
        untouched), so the overlay is re-placed from the activation anchor
        with the width floored at the activation minimum: over an existing
        word (scenario 2) the word rect, at a seeded cursor (scenario 1) the
        stored four-roman-character baseline. The suggestion rows were
        already refreshed by the overlay's own ``textChanged`` handler,
        which runs before this hook (connected in the overlay's
        constructor): the placement's width derives from the suggestion
        list's hint, so a placement on the previous keystroke's rows would
        size the overlay for the previous text (F-6: a cursor-only key fires
        no ``textChanged``, so it rebuilds neither). The signal also fires
        from the activation ``setText`` calls, which precede the initial
        placement; the visibility and commit guards skip those.
        """
        if not self._overlayActive() or self._committing:
            return
        self._repositionActiveOverlay()

    # ==========================================================================
    def _repositionActiveOverlay(self) -> None:
        """Re-place the active overlay over its stored anchor.

        The pinning invariant — the overlay input stays over the trigger
        word — holds everywhere and always: the placement is re-derived
        from the document's geometry (the word's rect, or at a seeded
        cursor the stored anchor) so document changes, resizes, and
        scrolls all leave the overlay exactly on its word. It is never
        moved off the word, and never clamped or squeezed out of the
        viewport: a viewport that cannot show the overlay is adjusted
        (resized or scrolled) by the user.

        The off/on-screen hit test is decided on the WORD's rect — the
        seeded anchor's cursor line in scenario 1 — never on the overlay
        widget: the overlay reaches further than its word (a flipped
        suggestion list hangs up into the viewport), so a box-based test
        would keep the popup alive after its word has already left. A
        word whose rect is fully outside the viewport suspends the
        overlay — a view event, remembered in ``_suspendedOverlay`` and
        resumed by the next view event that reveals the anchor — while a
        partially visible word keeps it pinned.
        """
        word = self._activeWord
        anchorPosition = self._anchorPosition
        anchorRect = self._anchorRect(word, anchorPosition)
        if anchorRect is None:
            return
        if not self.viewport().rect().intersects(anchorRect):
            # A view event (scroll, resize, reflow) hid the word — not a
            # user decision. Suspend the overlay so the resumption is
            # keyed on the anchor returning into view: a view event that
            # reveals it (a scroll back, a resize grant, a reflow) can
            # resume without a manual trigger. The seeded overlay's
            # typed text is carried across; a scenario 2 resumption
            # re-derives the word's romanization like any re-activation.
            typedText = (
                "" if word is not None or self._overlay is None else self._overlay.lineEdit().text()
            )
            self._deactivateOverlay()
            self._suspendedOverlay = (
                word,
                anchorPosition or 0,
                typedText,
                self.document().revision(),
            )
            return
        if word is not None:
            self._positionOverlay(word)
        elif anchorPosition is not None:
            rightX, top = self._cursorAnchor(anchorPosition)
            self._placeOverlay(rightX, top)

    # ==========================================================================
    def _onViewChanged(self) -> None:
        """One funnel for the view-event dispatch (B7): re-place or resume.

        A scroll or resize must decide what the view event means for the
        overlay: an active overlay is re-placed over its anchor
        (:meth:`_repositionActiveOverlay` — the word-rect hit test decides
        on/off-screen on the way), and with no active overlay a suspended
        one's remembered anchor is re-tested for resumption
        (:meth:`_restoreSuspendedOverlay`). The dispatch is owned once and
        shared by :meth:`_onScrollChanged` and :meth:`resizeEvent`, so the
        two view events cannot drift.
        """
        if self._committing:
            return
        if self._overlayActive():
            self._repositionActiveOverlay()
        else:
            self._restoreSuspendedOverlay()

    # ==========================================================================
    def _anchorRect(self, word: tuple[int, int] | None, anchorPosition: int | None) -> QRect | None:
        """The overlay's anchor rect in viewport coordinates.

        The one owner of the anchor-rect resolution shared by the
        re-place (:meth:`_repositionActiveOverlay`) and resume
        (:meth:`_restoreSuspendedOverlay`) paths: the active word's rect
        (scenario 2, never the overlay widget's own — a flipped
        suggestion list hangs up into the viewport, so a box-based test
        would keep the popup alive after its word has left), or the
        seeded anchor position's cursor rect (`QPlainTextEdit.cursorRect`,
        scenario 1).

        Args:
            word: The active word's document bounds, or ``None``.
            anchorPosition: The seeded anchor's document position,
                or ``None``.

        Returns:
            The anchor's viewport rect, or ``None`` when the activation
            carries neither anchor.
        """
        if word is not None:
            return self._wordRect(*word)
        if anchorPosition is not None:
            cursor = QTextCursor(self.document())
            cursor.setPosition(anchorPosition)
            return self.cursorRect(cursor)
        return None

    # ==========================================================================
    def _restoreSuspendedOverlay(self) -> None:
        """Resume the overlay suspended by its word leaving the viewport.

        The word-rect hit test's deactivation is a view event, not a user
        decision: :attr:`_suspendedOverlay` remembers the anchor, and a
        view event that reveals it — a scroll back, a resize grant, a
        reflow — resumes the overlay without a manual trigger. The
        resumption is the standard activation: scenario 2 re-activates
        over the (unchanged) word with its romanization, scenario 1
        resumes the seeded overlay at the anchor with its typed text.

        The suspension is dropped when it is no longer trustworthy: the
        user decided anything in between (a mouse press, Esc, a new
        activation, the feature or assist switch — all funnel
        :meth:`_deactivateOverlay`), or the document was edited while
        suspended (the remembered document revision no longer matches,
        so the anchor may no longer be the word it was). While a mouse
        button is down the resumption is deferred: starting a pop-up
        mid-drag would steal the gesture.
        """
        suspended = self._suspendedOverlay
        if suspended is None or self._overlayActive() or self._committing:
            return
        if not self._romanInputEnabled or not self._assistMode or self._mouseActive:
            self._suspendedOverlay = None
            return
        word, anchorPosition, typedText, revision = suspended
        if self.document().revision() != revision:
            self._suspendedOverlay = None
            return
        anchorRect = self._anchorRect(word, anchorPosition)
        if anchorRect is None:
            return  # unreachable: a suspension always carries one anchor
        if not self.viewport().rect().intersects(anchorRect):
            return  # still off-screen: stay suspended
        self._suspendedOverlay = None
        if word is not None:
            self._activateOverlay(word)
        else:
            self._activateOverlayAt(typedText, anchorPosition)

    # ==========================================================================
    def _onScrollChanged(self) -> None:
        """Re-place or resume the overlay after the document scrolled.

        The overlay follows its word on any scroll: small scrolls shift it
        through Qt's viewport blit (which moves viewport children with the
        painted content), but large jumps repaint without moving children
        — and incremental blits can still leave a drift of a whole line.
        Re-deriving the placement from the document's geometry after every
        scroll settles the overlay exactly on its word. The word's rect
        against the viewport also decides on/off-screen on every scroll,
        in both directions: a word scrolled fully out of the viewport
        suspends the overlay (the hit test is on the word rect, never the
        overlay widget, which reaches further than its word), and a
        suspended anchor scrolling back into the viewport resumes the
        overlay without a manual trigger. The dispatch itself is
        :meth:`_onViewChanged` (B7): the funnel shared with
        :meth:`resizeEvent`, so the two view events make the same
        decision.
        """
        self._onViewChanged()

    # ==========================================================================
    def _onOverlayCommitted(
        self, typedRoman: str, selected: object, key: int, keyText: str, modifiers: int
    ) -> None:
        """Handle the overlay's commit and write to the document.

        Everything is derived from the signal arguments (B6): the committed
        word from the dialog decision for the undefined-word (Learn) row —
        ``_learnDialog`` decides whether anything is written at all
        (accept: the chosen Arabic word, learned inside it; cancel: no edit
        — the commit aborts, the overlay is dismissed, nothing is written,
        no signal fires, and a Ctrl+Up / Ctrl+Down gesture does not move
        the caret either), and edge commits (Left/Right) stay dialog-free
        —, else from the selected row (:meth:`_committedWord`); the
        separator and resync decision from the committing keystroke
        (:meth:`_commitSeparator`), and then one of the three commit
        decisions — the cancel (nothing at all), the edge commit
        (:meth:`_edgeCommit`, writes nothing and moves in visual order) or
        the write (:meth:`_writeCommit`). One post-commit resync runs
        unless the decision suppressed it.

        ``romanWordCommitted`` is emitted for a non-empty committed word,
        and ``regionsChanged`` once for every writing commit (per the Q-2
        contract: :attr:`regionsChanged` means "a region-touching operation
        invoked through the widget has completed"). An edge commit and a
        cancelled learn commit write nothing and emit neither.

        A Ctrl+Up / Ctrl+Down commit (``Key_Up`` / ``Key_Down``) additionally
        moves the document cursor one line up or down, in the ``finally``
        block after ``_committing`` clears: a cursor move during the commit
        is swallowed by the :meth:`_syncOverlay` funnel's early exit, and
        the resync is suppressed, so the ``setTextCursor`` there is the
        funnel's only chance to observe the move — the document must behave
        exactly as if Up/Down had been pressed in it (a roman-urdu word
        under the landing cursor re-activates the overlay by the normal
        assist rules; a bare position stays quiet).
        """
        engine = self.romanEngine()
        overlay = self._overlay
        if engine is None or not engine.available or overlay is None:
            self._deactivateOverlay()
            return
        self._committing = True
        resync = True
        cancelled = False
        try:
            if (
                isinstance(selected, Suggestion)
                and selected.isUndefined()
                and key
                not in (
                    Qt.Key.Key_Left,
                    Qt.Key.Key_Right,
                )
            ):
                # The undefined-word (Learn) row: the dialog decides whether
                # anything is written at all. Accept commits the chosen
                # Arabic word (learned inside ``_learnDialog``); cancel is
                # no edit — the same outcome as a plain Esc on the overlay
                # (dismiss only, assist stays on): nothing is written, not
                # even the separator, because the box exists to produce
                # Arabic and the document must stay exactly as it was. The
                # resync is suppressed so the overlay does not re-open over
                # the word the user declined to teach. The dialog is seeded
                # with the word under the cursor — the row is reached while
                # romanizing an existing Arabic word, so that word is the
                # one to keep or learn. Edge commits (Left/Right) write
                # nothing and move in visual order, so they stay
                # dialog-free.
                arabic = self._learnDialog(typedRoman, prefill=self._wordTextAtCursor() or "")
                if arabic is None:
                    self._deactivateOverlay()
                    resync = False
                    cancelled = True
                    return
                word = arabic
            else:
                word = self._committedWord(typedRoman, selected)
            if key in (Qt.Key.Key_Left, Qt.Key.Key_Right):
                resync = self._edgeCommit(key == Qt.Key.Key_Left)
            else:
                separator, resync = self._commitSeparator(key, keyText, modifiers)
                self._writeCommit(word, separator, typedRoman)
        finally:
            self._committing = False
            if resync:
                # Explicit resync: bypasses the mouse flag, so the
                # reconciliation still runs even if a button happens to be
                # held down (see ``_syncOverlay``).
                self._syncOverlay(bypassMouse=True)
            if key in (Qt.Key.Key_Up, Qt.Key.Key_Down) and not cancelled:
                # The Ctrl+Up / Ctrl+Down line move, after ``_committing``
                # clears and the resync runs: ``setTextCursor`` is the
                # funnel's only chance to observe the move, and the
                # document must behave exactly as if Up/Down had been
                # pressed in it. A cancelled learn commit aborts the
                # navigation half as well (``cancelled``).
                cursor = self.textCursor()
                cursor.movePosition(
                    QTextCursor.MoveOperation.Up
                    if key == Qt.Key.Key_Up
                    else QTextCursor.MoveOperation.Down
                )
                self.setTextCursor(cursor)

    # ==========================================================================
    def _committedWord(self, typedRoman: str, selected: object) -> str:
        """The committed word, derived from the selected row's suggestion.

        ``""`` when no row is selected, the typed roman for the
        undefined-word row's blank :class:`Suggestion` (``isUndefined()``
        true — the dialog decision happens in :meth:`_onOverlayCommitted`,
        so this value only ever reaches an edge commit, which writes
        nothing), the row's ``arabic`` otherwise.

        Args:
            typedRoman: The roman text typed into the overlay line edit.
            selected: The committed row's suggestion, or ``None``.

        Returns:
            The committed word: the selected row's Arabic word, the typed
            roman for the undefined-word row, empty for a blank commit.
        """
        if isinstance(selected, Suggestion):
            if selected.isUndefined():
                return typedRoman
            return selected.arabic
        return ""

    # ==========================================================================
    def _commitSeparator(self, key: int, keyText: str, modifiers: int) -> tuple[str, bool]:
        """The separator a committing key delivers, and its resync decision.

        One place for the separator/edge/write decisions (B6). A plain
        ``Key_Return`` commits the empty separator — the cursor rests at
        the committed word's end, which is over the word, so the resync
        would only re-trigger the overlay the user just dismissed — and
        suppresses the resync; ``Key_Return`` with ``ControlModifier``
        commits the literal ``"\\n"`` (its ``keyText`` is
        platform-dependent) and resyncs; ``Key_Up`` / ``Key_Down`` (the
        Ctrl+Up / Ctrl+Down commit — the line edit's gate guarantees the
        exact Ctrl mask) commit the empty separator and suppress the
        resync, and the caller moves the document cursor one line
        (:meth:`_onOverlayCommitted`); every other committing key commits
        its ``keyText`` (``Key_Space``, typed punctuation — including the
        Arabic script's own separator marks) and resyncs. The edge keys
        (``Key_Left`` / ``Key_Right``) handle their own separator ("") and
        decision in :meth:`_edgeCommit`.

        Args:
            key: The committing Qt key.
            keyText: The key's text as Qt reports it.
            modifiers: The keyboard modifiers held with the key.

        Returns:
            ``(separator, resync)`` — the separator character committed
            with the word, and whether the caller may run the post-commit
            resync.
        """
        if key == Qt.Key.Key_Return:
            if modifiers & Qt.KeyboardModifier.ControlModifier.value:
                return "\n", True
            return "", False
        if key in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            return "", False
        if key in (
            Qt.Key.Key_0,
            Qt.Key.Key_1,
            Qt.Key.Key_2,
            Qt.Key.Key_3,
            Qt.Key.Key_4,
            Qt.Key.Key_5,
            Qt.Key.Key_6,
            Qt.Key.Key_7,
            Qt.Key.Key_8,
            Qt.Key.Key_9,
        ):
            # A digit commits like punctuation (its ``keyText`` is the
            # separator, substituted in :meth:`_writeCommit`), but
            # suppresses the resync: the digit is a boundary, not word
            # matter, so the cursor comes to rest just past the word's run
            # on the digit itself. A resync would find no word there and
            # deactivate the overlay anyway; suppressing it keeps the
            # commit quiet, exactly like a plain ``Key_Return`` commit,
            # whose resync is likewise suppressed.
            return keyText, False
        return keyText, True

    # ==========================================================================
    def _edgeCommit(self, moveLeft: bool) -> bool:
        """The edge decision: move in visual order, never write.

        Nothing is written to the document. Left at the visually left edge
        (the start of the overlay text) moves to the next Arabic word;
        Right at the visually right edge (the end) to the previous one.
        When that word exists, the cursor lands at its edge facing the
        active word — Left at its start, Right at its end — and the
        post-commit resync re-activates the overlay over the landed word
        (a cursor at the word's end is over the word). With no adjacent
        word — the commit landed on a boundary word, whose far side is
        only whitespace — the overlay is closed and the resync skipped, so
        the deactivation sticks and the cursor rests at the boundary edge
        (Left at the word's end, Right at its start) until the next
        trigger.

        Args:
            moveLeft: Whether the committing key was ``Key_Left``.

        Returns:
            Whether the caller may run the post-commit resync.
        """
        if self._activeWord is not None:
            reference = self._activeWord[1] if moveLeft else self._activeWord[0]
        else:
            reference = self._anchorPosition or 0
        adjacent = self._adjacentWord(reference, backwards=not moveLeft)
        if adjacent is None:
            # No adjacent word: the commit landed on a boundary word,
            # whose far side is only whitespace (the cursor has walked
            # off the paragraph's word run). The deactivation must stick,
            # so the resync is skipped — the landing edge is over the
            # active word and the resync would only re-trigger the
            # overlay the user is leaving, pinning the cursor on the
            # boundary word.
            if self._activeWord is not None:
                cursor = self.textCursor()
                cursor.setPosition(self._activeWord[1 if moveLeft else 0])
                self.setTextCursor(cursor)
            self._deactivateOverlay()
            return False
        cursor = self.textCursor()
        cursor.setPosition(adjacent[0 if moveLeft else 1])
        self.setTextCursor(cursor)
        return True

    # ==========================================================================
    def _writeCommit(self, word: str, separator: str, typedRoman: str) -> None:
        """The write: insert or replace the committed word, tagged RomanUrdu.

        A separator-key commit inserts the committed word plus the
        separator as a single undoable edit: over an existing word
        (scenario 2) the word's span is replaced, at a bare cursor
        (scenario 1) the text is inserted at the anchor position — or, if
        the cursor had a selection, that selection is replaced. The word
        and the separator both carry the stored
        :attr:`RegionType.RomanUrdu <pyraya.regions.RegionType>` tag (the
        text edit re-highlights the blocks for the tint).

        A commit whose word is the one already standing under the overlay
        is not a replacement: the word is the same text the document holds,
        so writing it back would cost an undo step and dirty the document
        for no visible change (the "learn the word that is already here"
        path). The word is then left exactly as it is — same text, same
        tags — the cursor moves to its end, and only the separator is
        written, if the committing key carried one. A bare commit over the
        identical word therefore writes nothing at all: no undo step, no
        revision change, and no :attr:`regionsChanged` (nothing
        region-touching happened). The comparison covers the word only, so
        a typed separator always lands — beside the document's own
        whitespace, not in place of it.

        A commit that writes signals :attr:`regionsChanged` once (word and
        separator land tagged RomanUrdu, replacing whatever tags the
        destination carried); a bare no-op commit emits none. A non-empty
        committed word also signals ``romanWordCommitted`` either way: it
        reports the gesture and its word, not the bytes written. The widget
        cursor follows the document-cursor edit, and the overlay is
        deactivated.
        """
        cursor = self.textCursor()
        fmt = QTextCharFormat()
        fmt.setProperty(RegionKindProperty, int(RegionType.RomanUrdu))
        identical = self._activeWord is not None and (
            self._activeSpanText(*self._activeWord) == word
        )
        if self._activeWord is not None:
            start, end = self._activeWord
            if identical:
                # The commit stands on the word it would write: keep the
                # word untouched and write only the separator.
                cursor.setPosition(end)
            else:
                cursor.setPosition(start)
                cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        elif self._selectionRange is not None:
            # Scenario 1 over a selection: replace the selection,
            # plain QPlainTextEdit typing semantics.
            start, end = self._selectionRange
            cursor.setPosition(start)
            cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        else:
            cursor.setPosition(self._anchorPosition or 0)
        # The committed string is run through the region-scoped substitution
        # before the write: the separator (punctuation or digit) and any
        # digit in an undefined-word commit land in their Urdu form; the
        # dictionary word is already Arabic and passes through.
        if identical:
            written = substituteText(separator, RegionType.RomanUrdu)
            if written:
                cursor.insertText(written, fmt)
                self.regionsChanged.emit()
        else:
            # A non-identical commit always edits — even a payload of ""
            # is the span-deleting write (an empty word replaces its span).
            cursor.insertText(substituteText(word + separator, RegionType.RomanUrdu), fmt)
            self.regionsChanged.emit()
        if word:
            self.romanWordCommitted.emit(word, typedRoman)
        self.setTextCursor(cursor)
        self._deactivateOverlay()

    # ==========================================================================
    def _activeSpanText(self, start: int, end: int) -> str:
        """The document text of the overlay's word span, read at commit time.

        Read fresh instead of trusting a remembered string: the document may
        have changed under the overlay, and a span that no longer holds what
        the overlay shows must fall through to the ordinary replacement. The
        slice is block-local (a word run cannot cross a block, A3); a stale
        or invalid span yields text that cannot equal the committed word, so
        the caller writes as usual.

        Args:
            start: The span's document start.
            end: The span's document end (exclusive).

        Returns:
            The span's current text, or ``""`` for a span the document no
            longer holds.
        """
        block = self.document().findBlock(start)
        base = block.position()
        return block.text()[start - base : end - base]

    # ==========================================================================
    def _insertSubstitutedChar(self, char: str, kind: RegionType) -> None:
        """Insert a substituted character at the cursor, tagged with ``kind``.

        The region-scoped substitution's direct-write site: the character
        lands in the document in its Urdu form, carrying the stored
        :attr:`RegionKindProperty <pyraya.regions.RegionKindProperty>`
        (the text edit re-highlights the block for the tint). It is a plain
        document edit — not a roman-input commit — so it emits neither
        ``regionsChanged`` nor ``romanWordCommitted`` (the contract keeps the
        signal cost-free during typing). The widget cursor follows the edit.

        The write runs with :attr:`_committing` set, so the ``contentsChanged``
        and ``cursorPositionChanged`` signals it fires funnel into
        :meth:`_syncOverlay`'s early exit: the freshly written character is
        now Arabic-script matter with the cursor resting at its end, which is
        over the word, so without the guard the sync would re-activate the
        overlay over the digit itself, contradicting the "direct write, no
        overlay" contract.

        Args:
            char: The substituted character to insert.
            kind: The region kind the character is tagged with.
        """
        self._committing = True
        try:
            cursor = self.textCursor()
            fmt = QTextCharFormat()
            fmt.setProperty(RegionKindProperty, int(kind))
            cursor.insertText(char, fmt)
            self.setTextCursor(cursor)
        finally:
            self._committing = False

    # ==========================================================================
    def _envelopSelection(self, pair: WrapPair) -> None:
        """Envelop the current selection with ``pair``'s opening/closing marks.

        The selection is never replaced — its text and character formats
        ride along — and the marks are inserted at its edges: the opening
        mark at the start, the closing mark at the end. Each mark is
        tagged with the region kind a character typed at its landing
        position would carry (:meth:`_typingKindAt`), read before any
        insertion shifts positions. The quote pairs are not BiDi-mirrored,
        so in a RomanUrdu region their opening and closing marks are
        swapped (the closing mark at the selection's start, the opening
        mark at its end); mirrored pairs and every other region write the
        marks as listed. The whole write runs inside one edit block, so it
        is one undo step, and it is a typing-like write: no
        ``regionsChanged`` and no other signal.

        The write runs with :attr:`_committing` set, so the intermediate
        ``contentsChanged`` signals funnel into :meth:`_syncOverlay`'s
        early exit; the landing cursor — placed after the closing mark,
        with no selection — is set after the guard clears, and the
        explicit resync that follows reproduces the standard sync
        behavior at that position: the inserts already shifted the
        widget cursor to the landing (each insert before it bumps the
        position), so the placement itself may fire no
        ``cursorPositionChanged`` at all (a forward selection leaves
        only the anchor to change), and the resync is the landing's only
        chance to be observed.

        Args:
            pair: The pair to envelop the selection with.
        """
        cursor = self.textCursor()
        start = cursor.selectionStart()
        end = cursor.selectionEnd()
        openKind = self._typingKindAt(start)
        closeKind = self._typingKindAt(end)
        # The quote pairs are not BiDi-mirrored, so in a RomanUrdu region
        # their opening and closing marks are swapped: the closing mark at
        # the selection's start, the opening mark at its end. Mirrored pairs
        # and every other region write the marks as listed.
        opening, closing = pair.opening, pair.closing
        if not pair.mirrored and openKind is RegionType.RomanUrdu:
            opening, closing = closing, opening
        document = self.document()
        self._committing = True
        # ``beginEditBlock`` lives on the cursor (PySide6 does not map it on
        # the document): one throwaway cursor owns the edit block, and the
        # marks are written through their own cursors inside it. The
        # closing mark is written first, so the opening mark's position is
        # unaffected by the shift.
        blocker = QTextCursor(document)
        blocker.beginEditBlock()
        try:
            for position, char, kind in (
                (end, closing, closeKind),
                (start, opening, openKind),
            ):
                writer = QTextCursor(document)
                writer.setPosition(position)
                fmt = QTextCharFormat()
                fmt.setProperty(RegionKindProperty, int(kind))
                writer.insertText(char, fmt)
        finally:
            blocker.endEditBlock()
            self._committing = False
        landing = QTextCursor(document)
        landing.setPosition(end + 2)
        self.setTextCursor(landing)
        # Explicit resync, like the commit path's: the inserts already
        # shifted the widget cursor to the landing, so a forward
        # selection's placement changes only the anchor and fires no
        # ``cursorPositionChanged`` — the resync is the landing's only
        # chance to activate (or stay closed at a boundary).
        self._syncOverlay(bypassMouse=True)

    # ==========================================================================
    def _adjacentWord(self, reference: int, backwards: bool) -> tuple[int, int] | None:
        """The nearest Arabic-script word run adjacent to ``reference``.

        When ``backwards`` is true the run is searched at lower index values of ``reference``
        (the previous word); otherwise greater index values (the next word). Non-Arabic
        characters — whitespace, digits, Latin letters — are skipped, so the walk
        crosses block separators the same way the whole-text walk did. The run found
        is returned whole (the containing run of the found character; B2) — whatever
        part of it the walk entered.

        A word run cannot cross a block (the block separator is not
        Arabic), so the walk runs block-local and moves to the neighbour
        block once a block's text is exhausted (A3: the whole-document
        copy is gone). A ``reference`` at the document's inclusive terminator
        end is clamped to the last real character.
        """
        document = self.document()
        limit = document.characterCount() - 1
        if backwards:
            index = min(reference - 1, limit - 1)
            position = index
            while position >= 0:
                block = document.findBlock(position)
                text = block.text()
                if text:
                    local = position - block.position()
                    if local >= len(text):
                        # The block's separator slot: the separator itself
                        # is non-Arabic, the walk resumes at the last real
                        # character of this block.
                        local = len(text) - 1
                    while local >= 0 and not _isArabicChar(text[local]):
                        local -= 1
                    if local >= 0:
                        # The run at the found character, whole (B2): the
                        # previous word, whatever part of it the walk
                        # entered.
                        word = _wordRunAround(text, local)
                        if word is None:
                            position = block.position() - 1
                            continue
                        return (block.position() + word[0], block.position() + word[1])
                position = block.position() - 1
            return None
        position = min(reference, limit)
        while position < limit:
            block = document.findBlock(position)
            text = block.text()
            if text:
                local = position - block.position()
                if local < len(text):
                    while local < len(text) and not _isArabicChar(text[local]):
                        local += 1
                    if local < len(text):
                        # The run at the found character, whole (B2): the
                        # next word, whatever part of it the walk entered.
                        word = _wordRunAround(text, local)
                        if word is None:
                            position = block.position() + block.length()
                            continue
                        return (block.position() + word[0], block.position() + word[1])
                # The separator slot or the block exhausted: skip past the
                # block's separator into the next block.
            position = block.position() + block.length()
        return None

    # ==========================================================================
    def createPopupMenu(self) -> QMenu:
        """Create the context menu with editing and region actions.

        Builds on Qt's standard text-editing context menu (Undo, Redo, Cut,
        Copy, Paste, Delete and Select All, with their usual enable states)
        and appends the region actions and, while spell check is on, the
        proofreading section — the "Add to dictionary" action (opens the
        learn dialog) and the "Proofread word" action when the cursor rests
        on an unknown RomanUrdu word, then the "Proofread document" action
        when :attr:`hasErrors` is True. A separator precedes the section
        whenever at least one of the entries is offered.

        Returns:
            The context menu with editing, region, and proofreading actions.
        """
        menu = self.createStandardContextMenu(QPoint())
        menu.addSeparator()

        cursor = self.textCursor()
        hasSelection = cursor.hasSelection()

        for kind, label in (
            (RegionType.Native, "Region: Native"),
            (RegionType.RomanUrdu, "Region: Roman Urdu"),
        ):
            action = QAction(label, self)
            action.setEnabled(hasSelection)
            action.triggered.connect(lambda _checked, k=kind: self.setRegionType(k))
            menu.addAction(action)

        region = self._regionUnderCursor()
        clearOne = QAction("Clear region under cursor", self)
        clearOne.setEnabled(region is not None)
        if region is not None:
            clearOne.triggered.connect(
                lambda _checked, s=region.start, e=region.end: self._clearTagsOver(s, e)
            )
        menu.addAction(clearOne)

        clearAll = QAction("Clear all regions", self)
        clearAll.setEnabled(bool(self._regionSpans()))
        clearAll.triggered.connect(self.clearRegions)
        menu.addAction(clearAll)

        if self.isSpellCheckEnabled():
            candidate = self._learnCandidateSpan()
            # The word-level and document-level entries form one section,
            # preceded by a separator — but only when the section is
            # non-empty, so a clean document leaves no dangling separator
            # trailing the menu. "Add to dictionary" and "Proofread word"
            # share the cursor-candidate gate; "Proofread document" needs the
            # latched document flag.
            if candidate is not None or self.hasErrors:
                menu.addSeparator()
            if candidate is not None:
                addWord = QAction("Add to dictionary", self)
                addWord.triggered.connect(lambda _checked, w=candidate[2]: self._addToDictionary(w))
                menu.addAction(addWord)
                action = QAction("Proofread word", self)
                action.triggered.connect(lambda _checked, item=candidate: self._proofreadWord(item))
                menu.addAction(action)
            if self.hasErrors:
                action = QAction("Proofread document", self)
                action.triggered.connect(self.proofreadDocument)
                menu.addAction(action)
        return menu

    # ==========================================================================
    def _onCustomContextMenuRequested(self, position: QPoint) -> None:
        """Show the context menu where it was requested.

        The menu resolves every positional decision — the word for "Add to
        dictionary", the region actions, the selection state — from the
        document cursor, and Qt does not move the cursor on a right-click.
        The request therefore places the cursor at the clicked position
        first (:meth:`_moveCursorToPoint`), so the menu describes what the
        user pointed at rather than wherever the cursor was last left.

        Args:
            position: The request position in viewport coordinates.
        """
        self._moveCursorToPoint(position)
        self._showPopup(self.createPopupMenu(), self.viewport().mapToGlobal(position))

    # ==========================================================================
    def _moveCursorToPoint(self, position: QPoint) -> None:
        """Place the document cursor at a viewport point for the context menu.

        A click inside the current selection keeps both the selection and the
        cursor (the Windows pattern), so the menu acts on what the user
        selected; any other click moves the cursor to the point, collapsing
        the selection.

        The overlay sync is suppressed while the move runs: the caret move is
        not a user decision to open the overlay, and activating it as the
        menu opens would steal the focus the menu needs.

        Args:
            position: The request position in viewport coordinates.
        """
        cursor = self.cursorForPosition(position)
        current = self.textCursor()
        if current.hasSelection() and (
            current.selectionStart() <= cursor.position() <= current.selectionEnd()
        ):
            return
        self._menuOpening = True
        try:
            self.setTextCursor(cursor)
        finally:
            self._menuOpening = False

    # ==========================================================================
    def _showPopup(self, menu: QMenu, position: QPoint) -> None:
        """Show the widget's context menu at the given global position."""
        menu.exec(position)

    # ==========================================================================
    def keyPressEvent(self, event: QKeyEvent) -> None:
        """Handle region shortcuts and intercept roman-input keystrokes.

        ``Ctrl+1`` tags the current selection Native and ``Ctrl+2`` tags
        it as Roman Urdu (the seed kind). ``Ctrl+Space`` turns assist mode
        back on and
        activates the overlay — over the RomanUrdu word under the cursor
        with its romanized text, or, with no such word, an empty overlay
        at the cursor — and never reaches the document. ``Ctrl+Esc`` (the
        exact Ctrl mask) turns assist mode off and deactivates the overlay
        — balancing ``Ctrl+Space``'s re-entry; the overlay is inactive
        here, since an active overlay holds focus in the line edit, so the
        key never reaches the document either. A plain ``Esc`` (no
        modifiers) is the double-tap candidate: a second plain ``Esc``
        within :data:`EscDoubleTapInterval` turns assist mode off,
        irrespective of whether the overlay is shown; a single press is a
        no-op here. While the
        roman-input feature is enabled, assist mode is on, and the
        overlay is inactive, an ASCII alphanumeric key pressed with the
        cursor inside a RomanUrdu region seeds the overlay with that
        character (scenario 1); the character never reaches the document.
        While selection enveloping (auto-wrap) is enabled, a trigger
        character of an enabled :class:`~pyraya.wrapping.WrapPair` pressed
        over a selection whose two ends resolve to the same region kind
        envelopes the selection with that pair — the key is consumed, the
        marks land at the selection's edges, and the cursor rests after the
        closing mark; a selection straddling a Native / RomanUrdu boundary
        does not envelope, and the trigger types as its plain character
        instead; without a selection every trigger types as usual.
        Plain Left/Right (no modifiers) move the cursor in visual (screen)
        order — Left to the next position, Right to the previous one —
        because Qt's default logical movement is flipped in this
        right-to-left document; modifier variants keep Qt's default logical
        behavior. Everything else falls through to the default handler.

        Args:
            event: The key-press event.
        """
        if not self._overlayActive() and not (
            event.modifiers() & Qt.KeyboardModifier.ControlModifier
        ):
            text = event.text()
            if len(text) == 1:
                if (
                    self._autoWrapEnabled
                    and text in self._wrapTriggers
                    and self._selectionEndsShareKind()
                ):
                    # Selection enveloping: the trigger key is consumed and
                    # the pair wraps the selection. The check precedes the
                    # substitution (brackets and quotes are unmapped, so
                    # they never collide) and accepts non-ASCII triggers,
                    # since the enabled pairs may carry typographic marks.
                    self._envelopSelection(_PairByTrigger[text])
                    event.accept()
                    return
                if text.isascii():
                    kind = self._regionKindForTyping()
                    if kind is not None:
                        substituted = substituteChar(text, kind)
                        if substituted is not None:
                            # A mapped character (punctuation or digit) lands in
                            # the document in its Urdu form, tagged with the
                            # region kind, written directly with no overlay. This
                            # is region-scoped: it holds regardless of the
                            # roman-input feature or assist mode.
                            self._insertSubstitutedChar(substituted, kind)
                            event.accept()
                            return
                        if (
                            self._romanInputEnabled
                            and self._assistMode
                            and text.isalpha()
                            and kind is RegionType.RomanUrdu
                        ):
                            # A letter seeds the overlay (scenario 1); the
                            # character never reaches the document. Digits no
                            # longer seed — they take the substitution path.
                            self._activateOverlayAt(text, self.textCursor().position())
                            return
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            if event.key() == Qt.Key.Key_Space:
                self._setAssistMode(True)
                word = self._wordUnderCursor()
                if word is not None:
                    self._activateOverlay(word)
                else:
                    self._activateOverlayAt("", self.textCursor().position())
                return
            if (
                event.key() == Qt.Key.Key_Escape
                and event.modifiers().value == Qt.KeyboardModifier.ControlModifier.value
            ):
                # Ctrl+Esc (the exact Ctrl mask, no Shift/Alt/Meta) turns
                # assist mode off and deactivates the overlay — balancing
                # Ctrl+Space's re-entry. An active overlay holds focus in
                # the line edit, so the document never sees an Esc while
                # the overlay is active; the deactivation drops any view
                # suspension, like every other user decision.
                self._setAssistMode(False)
                event.accept()
                return
            if event.key() == Qt.Key.Key_1 and self.textCursor().hasSelection():
                self.setRegionType(RegionType.Native)
                return
            if event.key() == Qt.Key.Key_2 and self.textCursor().hasSelection():
                self.setRegionType(RegionType.RomanUrdu)
                return
        if event.modifiers() == Qt.KeyboardModifier.NoModifier and event.key() in (
            Qt.Key.Key_Left,
            Qt.Key.Key_Right,
        ):
            # Plain arrow keys move in visual (screen) order, not Qt's
            # default logical character order, which is flipped in this
            # right-to-left document: Left advances the position, Right
            # retreats it.
            position = self.textCursor().position()
            if event.key() == Qt.Key.Key_Left:
                position = min(position + 1, self.document().characterCount() - 1)
            else:
                position = max(position - 1, 0)
            cursor = QTextCursor(self.document())
            cursor.setPosition(position)
            self.setTextCursor(cursor)
            event.accept()
            return
        if event.modifiers() == Qt.KeyboardModifier.NoModifier and (
            event.key() == Qt.Key.Key_Escape
        ):
            # A plain Esc in the document is the double-tap candidate: a
            # second plain Esc within the interval turns assist mode off,
            # irrespective of whether the overlay is shown; a single tap
            # only records the timestamp and falls through (a no-op here),
            # balancing Ctrl+Esc and Ctrl+Space.
            now = monotonic()
            if self._lastEscAt is not None and now - self._lastEscAt <= EscDoubleTapInterval:
                self._setAssistMode(False)
                self._lastEscAt = None
                event.accept()
                return
            self._lastEscAt = now
            super().keyPressEvent(event)
            return
        super().keyPressEvent(event)

    # ==========================================================================
    def _handleSuggestionRowPress(self, event: QMouseEvent) -> bool:
        """Whether a left press on the suggestion list commits the clicked row.

        The overlay is mouse-transparent, so a press over it reaches the
        document viewport; this hit-test intercepts the presses that land on
        a *visible* suggestion row and commits that row with Enter semantics
        (the clicked word alone, no separator, the overlay closes via the
        unchanged commit path), consuming the press so the document never
        sees it. The committed row is the one under the cursor — not the
        highlighted one — resolved through the list's live geometry: the
        scroll window (:meth:`SuggestionList.firstRow`) and the whole-row
        height snap, so a scrolled, truncated, or flipped list commits the
        row actually rendered at the press point.

        Only the left button is intercepted. Every other press — the word
        and line-edit area, the gap between the line edit and the list,
        anywhere outside the list, and every right button — returns
        ``False`` and falls through to the normal document path.

        Args:
            event: The mouse press event, in viewport coordinates.

        Returns:
            True when the press was consumed by a row commit.
        """
        overlay = self._overlay
        if not self._overlayActive() or overlay is None:
            return False
        if event.button() != Qt.MouseButton.LeftButton:
            return False
        suggestionList = overlay.suggestionList()
        if not suggestionList.isVisible() or suggestionList.rowCount() == 0:
            return False
        # The press point in the list's own coordinates (the viewport is an
        # ancestor: viewport -> overlay -> list), then the row under it.
        local = suggestionList.mapFrom(self.viewport(), event.position().toPoint())
        if not suggestionList.rect().contains(local):
            return False
        rowHeight = suggestionList.rowHeight()
        if rowHeight <= 0:
            return False
        offset = local.y() // rowHeight
        # The list's height snaps to whole rows, so an offset within the
        # visible-row count is a rendered row; anything past it (a
        # transiently un-snapped height) is not clickable.
        if offset >= suggestionList.visibleRowCount():
            return False
        index = suggestionList.firstRow() + offset
        if index >= suggestionList.rowCount():
            return False
        suggestionList.select(index)
        overlay.commit(Qt.Key.Key_Return, "", 0)
        return True

    # ==========================================================================
    def mousePressEvent(self, event: QMouseEvent) -> None:
        """Take ownership of a mouse press: deactivate a shown overlay.

        The overlay is mouse-transparent, so a press in the document area
        reaches the document even while the overlay is shown; this handler
        makes the press deactivate the overlay before the default handling
        (which places the cursor and starts any selection), and marks the
        mouse as active so ``_syncOverlay`` is suppressed until the button
        is released (:meth:`mouseReleaseEvent`). A view-caused suspension
        is dropped with it: the press is the user's explicit decision to
        walk away from the overlay, and scrolling the suspended anchor
        back must not resurrect it afterwards.

        The one exception is a left press on the visible suggestion list:
        :meth:`_handleSuggestionRowPress` commits the clicked row and the
        press is consumed here, so it never reaches the document (and the
        matching release is inert — the consumed press left ``_mouseActive``
        unset, so the release neither resyncs nor re-opens the overlay).

        Args:
            event: The mouse press event.
        """
        if self._handleSuggestionRowPress(event):
            event.accept()
            return
        if self._overlayActive() or self._suspendedOverlay is not None:
            self._deactivateOverlay()
        self._mouseActive = True
        super().mousePressEvent(event)

    # ==========================================================================
    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        """Clear the mouse-active flag and resync the overlay.

        The press that set ``_mouseActive`` is complete: the document
        cursor has settled, so the overlay state is reconciled — a release
        on a RomanUrdu word re-activates the overlay over it (scenario 2),
        with focus in the line edit.

        Args:
            event: The mouse release event.
        """
        super().mouseReleaseEvent(event)
        if self._mouseActive:
            self._mouseActive = False
            # Only the left button reconciles the overlay: a right-click is a
            # menu gesture, and reactivating the overlay over the cursor's
            # word while the menu is requested for a different word would
            # contradict the menu's own placement.
            if event.button() == Qt.MouseButton.LeftButton:
                self._syncOverlay()

    # ==========================================================================
    def resizeEvent(self, event: QResizeEvent) -> None:
        """Re-anchor the active overlay when the widget is resized.

        A resize reflows the right-aligned document, moving the word
        (scenario 2) and the seeded cursor anchor (scenario 1) in
        viewport coordinates, without a cursor move or document edit —
        so the overlay, placed in viewport coordinates at activation,
        would otherwise keep its stale location. The base handler runs
        first, since it updates the viewport and the text layout; the
        overlay is then re-placed from its stored anchor, exactly as
        :meth:`_onOverlayTextChanged` does on text edits. Only the
        active overlay is re-placed, and activation is never
        re-evaluated for the ACTIVE overlay: doing so would clobber the
        typed text (scenario 1) or deactivate the overlay when the
        cursor is not inside a word. The list's orientation follows the
        room the reflow leaves below the anchor: a taller resize can
        flip a flipped list back below the line edit.

        The reflow's word-rect hit test applies in both directions as a
        view decision (never a user one): the reflow pushing the word
        fully out of the viewport suspends the overlay, and a resize
        grant that reveals a suspended anchor resumes it. The dispatch is
        :meth:`_onViewChanged` (B7): the funnel shared with
        :meth:`_onScrollChanged`, so the two view events make the same
        decision.

        The gutter is repositioned on every resize when enabled: it is
        a sibling widget that does not track the edge on its own, so even
        a resize that leaves the digit count (and therefore the width)
        unchanged must move it to the new contents rect's right edge —
        the reposition is a no-op when the geometry already matches.

        The wide ``NoWrap`` line box is re-synced after the gutter: the
        base handler resets the box to the new viewport width on a width
        change, and the gutter's own margin change re-enters this handler
        (synchronously) with the narrowed viewport — the sync compares
        against the box's actual current width, so a resize that changes
        nothing writes nothing. It runs before :meth:`_onViewChanged` so
        the overlay re-placement reads the settled layout.

        Args:
            event: The resize event.
        """
        super().resizeEvent(event)
        if self._gutterEnabled:
            self._updateGutterWidth()
            self._repositionGutter()
        self._syncWideLineWidth()
        self._onViewChanged()

    # ==========================================================================
    def _applyRegionTags(self, start: int, end: int, kind: RegionType) -> None:
        """Store the region-kind property over a character range.

        The range is clamped to the document's real text offsets
        (:meth:`_clampRange` — the trailing terminator never participates,
        merges across it are silently dropped) and the kind is written as
        the :data:`~pyraya.regions.RegionKindProperty` custom property
        merged over the selection on a throwaway document cursor (a
        widget-cursor copy would also work — its position writes do not
        move the widget cursor — but the fresh cursor is the one
        convention the module owns). Format changes are undoable (one
        step) and survive edits, and nothing else stores region data.
        The tint is driven explicitly: the affected blocks are
        re-highlighted here (:meth:`_rehighlightTags`) and
        :attr:`_pendingTagRepaint` is raised for the undo/redo repair —
        Qt also auto-re-highlights the write and its undo/redo with its
        own pass, making the explicit one belt-and-braces on top.
        """
        start, end = self._clampRange(start, end)
        if start >= end:
            return
        cursor = QTextCursor(self.document())
        cursor.setPosition(start)
        cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        fmt = QTextCharFormat()
        fmt.setProperty(RegionKindProperty, int(kind))
        cursor.mergeCharFormat(fmt)
        self._rehighlightTags(start, end)
        self._pendingTagRepaint = True
        self.viewport().update()

    # ==========================================================================
    def _rehighlightTags(self, start: int, end: int) -> None:
        """Re-highlight the blocks a stored-tag write touched.

        One ``rehighlightBlock`` per block overlapping ``[start, end)``,
        bouncing over the same block span the property walk covers.
        Measured (probes): Qt auto-re-highlights a property-only
        ``mergeCharFormat`` write and its undo/redo on its own
        ``contentsChange`` reactions, so this explicit pass is
        belt-and-braces — kept because the widget's repair guarantee
        must not rest on an undocumented Qt reaction.
        """
        block = self.document().findBlock(start)
        while block.isValid() and block.position() < end:
            self._highlighter.rehighlightBlock(block)
            block = block.next()

    # ==========================================================================
    def _storedTagRuns(self) -> list[tuple[int, int, QTextCharFormat]]:
        """The document's stored-tag spans, one entry per format run.

        One read per format run — fragments partition the real text, and
        the block separators in between are read through
        :meth:`_charFormatAt` (a tag write carried over a selection
        reaches the separator too) — the same observable the resolved-kind
        walk (:meth:`_kindRuns`) uses. Only formats carrying the
        :data:`~pyraya.regions.RegionKindProperty` are reported; the
        trailing terminator never participates.

        Returns:
            ``(start, end, format)`` triples over the real text; the
            formats are value copies, free to mutate.
        """
        runs: list[tuple[int, int, QTextCharFormat]] = []
        document = self.document()
        limit = document.characterCount() - 1
        if limit <= 0:
            return runs
        block = document.firstBlock()
        while block.isValid():
            for it in cast("Iterable[QTextBlock.iterator]", block):
                fragment = it.fragment()
                start = fragment.position()
                end = min(start + fragment.length(), limit)
                if start < end:
                    fmt = fragment.charFormat()
                    if fmt.hasProperty(RegionKindProperty):
                        runs.append((start, end, fmt))
            separator = block.position() + block.length() - 1
            if separator < limit:
                fmt = self._charFormatAt(separator)
                if fmt.hasProperty(RegionKindProperty):
                    runs.append((separator, separator + 1, fmt))
            block = block.next()
        return runs

    # ==========================================================================
    def _batchRemoveTags(self, matches: list[tuple[int, int, QTextCharFormat]]) -> None:
        """Remove the property from the given stored-tag spans in one batch.

        Every span is replayed inside ONE edit block — the whole removal
        is one undo step. ``setCharFormat`` (not a merge) applies a copy
        of the span's own format minus the property, because a merge
        cannot remove a property. A format-only write does not re-highlight,
        so the whole document is re-highlighted and
        :attr:`_pendingTagRepaint` raised for the undo/redo repair.
        """
        document = self.document()
        # ``beginEditBlock`` lives on the cursor (PySide6 does not map it on
        # the document): one throwaway cursor owns the whole edit block, and
        # every span's ``setCharFormat`` runs through its own cursor inside
        # this block.
        blocker = QTextCursor(document)
        blocker.beginEditBlock()
        try:
            for start, end, fmt in matches:
                fmt.clearProperty(RegionKindProperty)
                cursor = QTextCursor(document)
                cursor.setPosition(start)
                cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
                cursor.setCharFormat(fmt)
        finally:
            blocker.endEditBlock()
        self._highlighter.rehighlight()
        self._pendingTagRepaint = True
        self.viewport().update()

    # ==========================================================================
    def _clearTagsOver(self, start: int, end: int) -> bool:
        """Remove the stored tags overlapping a character range.

        Args:
            start: The first character offset to clear.
            end: One past the last character offset to clear.

        Returns:
            True when any stored tag was removed; False when the range
            holds no stored tags (the removal then writes nothing).
        """
        start, end = self._clampRange(start, end)
        if start >= end:
            return False
        matches = [
            (runStart, runEnd, fmt)
            for runStart, runEnd, fmt in self._storedTagRuns()
            if runStart < end and start < runEnd
        ]
        if not matches:
            return False
        self._batchRemoveTags(matches)
        return True

    # ==========================================================================
    def _clampRange(self, start: int, end: int) -> tuple[int, int]:
        """Clamp a character range to the document's real text offsets.

        The document's trailing terminator character — which Qt keeps at the
        end of the last block and which ``characterCount()`` includes — must
        never be formatted: merges spanning it are silently dropped.
        """
        limit = self.document().characterCount() - 1
        return max(0, start), min(limit, end)

    # ==========================================================================
    def _regionSpans(self) -> list[TextRegion]:
        """Reconstruct region spans from the document's resolved kinds.

        Every character resolves to exactly one kind — a stored tag wins,
        untagged text takes the widget's seed — so the spans cover the
        real text. The walk reads whole format runs (one fragment
        carries one char format, hence one resolved kind) instead of one
        char-format read per character, which keeps large-document scans
        orders of magnitude cheaper; block separators are not fragments,
        so each separator's format is read through :meth:`_charFormatAt`
        over the same two-step resolution — the same observable a
        per-character scan sees. Adjacent runs of one kind merge into one
        span exactly as a per-character kind scan merges. The trailing
        terminator character of the last block is never part of a
        region, so the walk stops before it.
        """
        spans: list[TextRegion] = []
        for start, end, kind in self._kindRuns():
            previous = spans[-1] if spans else None
            if previous is not None and previous.kind == kind and previous.end == start:
                spans[-1] = TextRegion(previous.start, end, kind)
            else:
                spans.append(TextRegion(start, end, kind))
        return spans

    # ==========================================================================
    def _kindRuns(self) -> list[tuple[int, int, RegionType]]:
        """Maximal character runs sharing one resolved kind.

        Returns ``(start, end, kind)`` triples covering the real text
        (``[0, characterCount() - 1)``) in document order, adjacent runs
        merged when their resolved kinds are equal. Real characters are
        read as format runs — one fragment carries one char format,
        hence one kind, resolved through
        :func:`~pyraya.regions.resolveRegionKind` (stored tag first,
        then the widget's seed) — while block separators are not
        fragments: each separator's format is read through
        :meth:`_charFormatAt` over the same resolution, the observable a
        per-character scan sees. The trailing terminator is excluded.
        """
        runs: list[tuple[int, int, RegionType]] = []
        document = self.document()
        limit = document.characterCount() - 1
        if limit <= 0:
            return runs
        seed = self._seedRegionKind

        def appendRun(start: int, end: int, kind: RegionType) -> None:
            previous = runs[-1] if runs else None
            if previous is not None and previous[1] == start and previous[2] == kind:
                runs[-1] = (previous[0], end, kind)
            else:
                runs.append((start, end, kind))

        block = document.firstBlock()
        while block.isValid():
            # PySide6 has no iterator-increment API; forward iteration is the
            # only way to walk a block's fragments, but the bundled stubs do
            # not declare QTextBlock.__iter__ — hence the cast.
            for it in cast("Iterable[QTextBlock.iterator]", block):
                fragment = it.fragment()
                start = fragment.position()
                end = min(start + fragment.length(), limit)
                if start < end:
                    appendRun(start, end, resolveRegionKind(fragment.charFormat(), seed))
            separator = block.position() + block.length() - 1
            if separator < limit:
                appendRun(
                    separator,
                    separator + 1,
                    resolveRegionKind(self._charFormatAt(separator), seed),
                )
            block = block.next()
        return runs

    # ==========================================================================
    def _regionKindAt(self, position: int) -> RegionType:
        """Return the region kind resolved at a character offset.

        The stored character format's kind property, else the widget's
        seed — resolution is owned once in
        :func:`~pyraya.regions.resolveRegionKind`; the method only
        resolves the widget's document and seed there.
        """
        return resolveRegionKind(self._charFormatAt(position), self._seedRegionKind)

    # ==========================================================================
    def _regionAt(self, position: int) -> TextRegion | None:
        """Return the full region span containing a character offset, or None.

        The document's trailing terminator character is never part of a
        region, so offsets at or past it return None instead of reading the
        terminator's format (``_charFormatAt`` would otherwise place the
        cursor out of range).
        """
        if not 0 <= position < self.document().characterCount() - 1:
            return None
        for span in self._regionSpans():
            if span.start <= position < span.end:
                return span
        return None

    # ==========================================================================
    def _regionUnderCursor(self) -> TextRegion | None:
        """Return the region span under the cursor, accounting for selection.

        When the cursor has a selection, the region overlapping the selection
        is returned; otherwise the region containing the cursor position.
        """
        cursor = self.textCursor()
        if cursor.hasSelection():
            start = cursor.selectionStart()
            end = cursor.selectionEnd()
            for span in self._regionSpans():
                if span.start < end and start < span.end:
                    return span
        return self._regionAt(cursor.position())

    # ==========================================================================
    def _typingKindAt(self, position: int) -> RegionType:
        """The kind a character typed at ``position`` carries.

        The character format at or before the cursor governs the typed
        character. At a block start the block's own char format governs
        for blocks Qt seeded (``insertBlock`` inherits the creating
        cursor's char format, so an empty block types with it — the Enter
        continuation rides stored properties with no hook), but Qt never
        updates an existing block's char format when a later merge
        retags its characters, so a NON-empty block start answers the
        region-semantic kind of its first real character instead — the
        stretch the typing lands in. Past a block's real text (through
        the terminator slot) the last real character governs — block
        separators and the trailing terminator never belong to a region.

        Args:
            position: The document character offset to type at.

        Returns:
            The resolved :class:`~pyraya.regions.RegionType`.
        """
        document = self.document()
        block = document.findBlock(position)
        # The document-level ``contentsChanged`` fires while a document
        # replacement (``setPlainText``) is mid-flight, as in
        # ``_wordUnderCursor``: the invalid block resolves to the seed.
        if not block.isValid():
            return self._seedRegionKind
        local = position - block.position()
        if local <= 0:
            if block.text():
                # A non-empty block: its own char format is stale for the
                # kinds (never updated after creation), so the region the
                # typing lands in is its first real character's kind.
                return self._regionKindAt(position)
            return resolveRegionKind(block.charFormat(), self._seedRegionKind)
        # Inside or right after the block's real text: the character in
        # front of the cursor governs.
        return self._regionKindAt(min(position, block.position() + len(block.text())) - 1)

    # ==========================================================================
    def _selectionEndsShareKind(self) -> bool:
        """True iff the selection's two ends resolve to the same region kind.

        False without a selection. The gate for selection enveloping: a
        selection straddling a Native / RomanUrdu boundary (whose start and
        end resolve to different kinds) does not envelope.
        """
        cursor = self.textCursor()
        if not cursor.hasSelection():
            return False
        return self._typingKindAt(cursor.selectionStart()) == self._typingKindAt(
            cursor.selectionEnd()
        )

    # ==========================================================================
    def _regionKindForTyping(self) -> RegionType | None:
        """The region kind for the scenario-1 typing gate at the cursor.

        A cursor with a selection resolves at the selection start. A bare
        cursor resolves at its position: the stored tag, else the seed.
        Positions past the document end return None; an empty document
        resolves to the seed.

        Returns:
            The gate kind, or ``None`` past the document end.
        """
        cursor = self.textCursor()
        document = self.document()
        limit = document.characterCount() - 1
        if limit <= 0:
            return self._seedRegionKind
        if cursor.hasSelection():
            return self._typingKindAt(cursor.selectionStart())
        position = cursor.position()
        if not 0 <= position <= limit:
            return None
        return self._typingKindAt(position)

    # ==========================================================================
    def _charFormatAt(self, position: int) -> QTextCharFormat:
        """Return the character format stored at a document offset.

        The position-reading rule (cursor one offset past the target, a
        fresh document-bound cursor) is owned once at module level
        (:func:`_charFormatAt`); the method only resolves the widget's
        document there.
        """
        return _charFormatAt(self.document(), position)

    # ==========================================================================
    def _resolveDefaultFont(self) -> str:
        """Pick the first font in the stack that is installed on the system.

        Returns:
            The resolved font family; falls back to the default if none of the
            preferred fonts are installed.
        """
        available = set(QFontDatabase.families())
        for family in PyRayaFonts:
            if family in available:
                return family
        return PyRayaFonts[0]

    # ==========================================================================
    def _defaultEditorFont(self) -> QFont:
        """Build the default editor font from the PyRaya stack.

        Returns:
            The default font: the first installed preferred family (or the
            stack's first entry), with ``Noto Sans`` as fallback, at
            :data:`DefaultFontSize`, normal weight.
        """
        font = QFont()
        font.setFamilies([self._resolveDefaultFont(), "Noto Sans"])
        font.setPointSizeF(DefaultFontSize)
        font.setWeight(QFont.Weight.Normal)
        return font

    # ==========================================================================
    def _applyEditorFont(self, font: QFont) -> None:
        """Apply an accepted editor font and synchronize consumers.

        The single internal font path shared by the constructor and
        :meth:`setFont`. The base widget font is set inside the
        ``_applyingFont`` guard (so the resulting ``FontChange`` event is
        not diagnosed as external), then any existing overlay receives the
        same font on both its line edit and suggestion list, a seeded
        active overlay recomputes its four-character baseline, the tracked
        built-in learn dialog (:attr:`_activeLearnDialog`) and proofread
        dialog (:attr:`_activeProofreadDialog`), if open, receive the font
        on their content surfaces via their ``applyEditorFont`` (their
        chrome keeps the app/UI font), the gutter follows when it has no
        override, the wide ``NoWrap`` line box re-measures the reflowed
        document, and the view-event funnel re-places or resumes the
        overlay after the document reflow.

        Args:
            font: An already-validated font to apply.
        """
        previous = self._applyingFont
        self._applyingFont = True
        try:
            super().setFont(QFont(font))
        finally:
            self._applyingFont = previous
        overlay = self._overlay
        if overlay is not None:
            overlay.setFont(QFont(self.font()))
            if self._overlayActive() and self._activeWord is None:
                self._minOverlayWidth = 4 * overlay.lineEdit().fontMetrics().averageCharWidth()
        dialog = self._activeLearnDialog
        if dialog is not None:
            dialog.applyEditorFont(QFont(self.font()))
        proofreadDialog = self._activeProofreadDialog
        if proofreadDialog is not None:
            proofreadDialog.applyEditorFont(QFont(self.font()))
        if self._gutterFontOverride is None:
            self._syncGutterFont()
        # A font change reflows every line: re-measure the document for the
        # wide NoWrap line box before the view funnel re-places the overlay
        # (the write relayouts the blocks; NoWrap off: this is inert).
        self._syncWideLineWidth(full=True)
        if overlay is not None or self._suspendedOverlay is not None:
            self._onViewChanged()

    # ==========================================================================
    def _effectiveGutterFont(self) -> QFont:
        """Resolve the gutter font in effect: override, else editor font."""
        if self._gutterFontOverride is not None:
            return QFont(self._gutterFontOverride)
        return QFont(self.font())

    # ==========================================================================
    def _syncGutterFont(self) -> None:
        """Push the effective gutter font to an existing GutterArea.

        The font is always pushed — including to a hidden gutter created
        before the gutter was disabled — and the strip is marked dirty so
        a font change repaints even when the width is unchanged. When the
        gutter is enabled the width/margin recompute routes through the
        regular no-op-guarded width path.
        """
        font = self._effectiveGutterFont()
        gutter = self._findGutter()
        if gutter is not None:
            gutter.setGutterFont(font)
            gutter.update()
        if self._gutterEnabled:
            self._updateGutterWidth()

    # ==========================================================================
    def _findGutter(self) -> GutterArea | None:
        """Find the GutterArea child widget, or None if not created."""
        for child in self.findChildren(QWidget):
            if isinstance(child, GutterArea):
                return child
        return None

    # ==========================================================================
    def _ensureGutter(self) -> None:
        """Create or show the GutterArea with the current settings."""
        gutter = self._findGutter()
        if gutter is None:
            gutter = GutterArea(self)
        gutter.setDigitSet(self._gutterFormat)
        gutter.setGutterFont(self._effectiveGutterFont())
        gutter.show()

    # ==========================================================================
    def _removeGutter(self) -> None:
        """Hide the GutterArea and remove the right margin.

        Resets ``_gutterWidth`` to zero so that re-enabling the gutter
        recomputes the width from scratch instead of hitting the no-op
        guard in :meth:`_updateGutterWidth` — a stale width would leave
        the margin and the gutter placement stranded, and the opaque
        strip would paint over the rightmost column of text.
        """
        gutter = self._findGutter()
        if gutter is not None:
            gutter.hide()
        self._gutterWidth = 0
        self.setViewportMargins(0, 0, 0, 0)

    # ==========================================================================
    def _updateGutterWidth(self) -> None:
        """Recompute the gutter width from the largest visible line number.

        The width formula: ``max(3, digits of largest visible line number)
        x digit advance + padding split both sides``. The advance is
        measured with the gutter font's metrics. The result is applied
        only when it differs from the current width (no-op guard).

        The largest visible line number is found via
        ``cursorForPosition(QPoint(vp.width() // 2, vp.height() - 1))`` +
        ``findBlock(...).blockNumber() + 1`` (1-based).
        """
        vp = self.viewport()
        if vp is None or vp.height() == 0:
            return
        cursor = self.cursorForPosition(QPoint(vp.width() // 2, vp.height() - 1))
        block = self.document().findBlock(cursor.position())
        if not block.isValid():
            return
        largest = block.blockNumber() + 1  # 1-based
        digits = max(3, len(str(largest)))

        # Measure digit advance with the effective gutter font's metrics
        fontMetrics = QFontMetrics(self._effectiveGutterFont())
        advance = fontMetrics.horizontalAdvance(
            "۹" if self._gutterFormat is DigitSet.Eastern else "9"
        )
        em = fontMetrics.horizontalAdvance("M")
        padding = int(em * 1.5)
        width = digits * advance + padding

        if width == self._gutterWidth:
            return  # no-op guard

        self._gutterWidth = width
        self.setViewportMargins(0, 0, width, 0)
        self._repositionGutter()

    # ==========================================================================
    def _repositionGutter(self) -> None:
        """Re-position the GutterArea at the right edge of contentsRect."""
        gutter = self._findGutter()
        if gutter is None:
            return
        cr = self.contentsRect()
        gutter.setGeometry(
            cr.right() - self._gutterWidth,
            cr.top(),
            self._gutterWidth,
            cr.height(),
        )
        gutter.raise_()

    # ==========================================================================
    def _onGutterUpdateRequest(self, rect: QRect, dy: int) -> None:
        """Handle the viewport's updateRequest signal.

        ``dy != 0`` is the fast-path scroll (shifts the painted pixels);
        ``dy == 0`` is a partial repaint. The width recompute runs in the
        same handler, before the gutter repaints, so the strip tracks the
        largest visible line number as the view moves.

        Args:
            rect: The dirty rect in viewport coordinates.
            dy: The vertical scroll delta (0 for a repaint).
        """
        if not self._gutterEnabled:
            return
        gutter = self._findGutter()
        if gutter is None:
            return
        # Width recompute runs before the gutter repaints.
        self._updateGutterWidth()
        if dy != 0:
            gutter.scroll(0, dy)
        else:
            gutter.update(rect)

    # ==========================================================================
    def _syncBlockAlignment(self) -> None:
        """Apply the default alignment to the entire document.

        Uses the default block format alignment and ensures it is applied across
        the entire document, without triggering new signals. The merge runs on a
        throwaway document cursor: applying it through the widget's own cursor
        would leave the whole document selected and make the next typed
        character replace the text.
        """
        self.blockSignals(True)
        try:
            cursor = QTextCursor(self.document())
            # The selection carries the merge to every existing block
            # (:meth:`mergeBlockFormat` otherwise only reaches the block
            # under the cursor). It lives on the throwaway cursor, so the
            # widget's own cursor keeps its position and selection.
            cursor.select(QTextCursor.SelectionType.Document)

            to = self.document().defaultTextOption()

            blockFormat = QTextBlockFormat()
            blockFormat.setAlignment(to.alignment())

            cursor.mergeBlockFormat(blockFormat)
        finally:
            self.blockSignals(False)

    # ==========================================================================
    def _rememberContentChange(self, position: int, removed: int, added: int) -> None:
        """Accumulate one contentsChange range for the wide-line-box sync.

        A batched edit can emit several ``contentsChange`` before its
        ``contentsChanged``; the ranges accumulate here and are measured
        together once the layout has caught up. The accumulator is cleared
        on every ``contentsChanged`` — replacement writes are covered by
        their own post-write full sync, so their ranges need no measuring.

        Args:
            position: The document position where the change started.
            removed: The number of characters removed.
            added: The number of characters added.
        """
        self._pendingContentChanges.append((position, removed + added))

    # ==========================================================================
    def _syncWideLineWidthFromContent(self) -> None:
        """Sync the wide ``NoWrap`` line box after document content changes.

        ``QTextDocument`` notifies the document layout between
        ``contentsChange`` and ``contentsChanged``, so the changed blocks'
        layouts are settled here. A single range is measured directly (the
        common per-keystroke cost: the affected blocks alone); a batched
        edit (several ranges) falls back to a full walk — batching is rare,
        so the walk's cost stays off the typing path. Replacement windows
        are skipped: :meth:`setPlainText` / :meth:`clear` run their own
        full sync once the document settles.
        """
        pending = self._pendingContentChanges
        self._pendingContentChanges = []
        if self._replacingText or not pending:
            return
        if len(pending) == 1:
            self._updateWidestNaturalWidthFromRange(*pending[0])
            self._syncWideLineWidth()
        else:
            self._syncWideLineWidth(full=True)

    # ==========================================================================
    def _syncWideLineWidth(self, *, full: bool = False) -> None:
        """Recompute and apply the wide ``NoWrap`` line box. View/layout-only.

        Qt computes text alignment inside the document layout's private
        line-box width; under ``NoWrap`` a line's natural width can exceed
        the viewport, and right- or center-aligned overflow then lands left
        of the document origin (a negative line offset). The box is widened
        to ``max(viewportWidth, widestNaturalLine + 2 * documentMargin)`` —
        the widest natural line plus the document margin — so every
        alignment stays inside the document, and back to the viewport width
        when the text is narrower (the base box). The write goes through
        the guarded private-width bridge (:mod:`pyraya.wide_layout`); when
        the bridge is unavailable the base behaviour stands. The width
        never drops below the viewport, and natural widths are
        box-independent under ``NoWrap``, so the cached widest width stays
        valid across writes.

        Args:
            full: Re-measure every block instead of reusing the cached
                widest width — for the events that invalidate the cache as
                a whole (document replacement, font change, entering
                ``NoWrap``).
        """
        if self._replacingText:
            return
        if self.lineWrapMode() != QPlainTextEdit.LineWrapMode.NoWrap:
            return
        if not wide_layout_available():
            return
        layout = self.document().documentLayout()
        if full:
            self._widestNaturalWidth = self._measureWidestNaturalWidth()
        margin = self.document().documentMargin()
        target = max(float(self.viewport().width()), self._widestNaturalWidth + 2 * margin)
        current = layout_text_width(layout)
        if current is None or current == target:
            return
        set_layout_text_width(layout, target)

    # ==========================================================================
    def _anchorNoWrapScrollToRtlStart(self) -> None:
        """Park the horizontal scrollbar at the RTL start when entering NoWrap.

        Re-laying out under ``NoWrap`` makes Qt keep the cursor visible; with
        the caret at the text end (the RTL left edge) that scrolls the wide
        line's left side into view and rests the mirrored scrollbar at its
        maximum. An RTL editor opens at the start of the text instead — the
        right side — so the scrollbar is parked at its minimum (thumb at the
        right end). View-only: a scrollbar position never edits, re-highlights,
        or signals the document.
        """
        bar = self.horizontalScrollBar()
        if bar.maximum() > bar.minimum():
            bar.setValue(bar.minimum())

    # ==========================================================================
    def _measureWidestNaturalWidth(self) -> float:
        """Walk every block and return the widest first-line natural width."""
        widest = 0.0
        block = self.document().firstBlock()
        while block.isValid():
            widest = max(widest, self._naturalLineWidth(block))
            block = block.next()
        return widest

    # ==========================================================================
    def _naturalLineWidth(self, block: QTextBlock) -> float:
        """The block's first rendered line's natural width (0 when unlayoutable).

        ``NoWrap`` gives every block a single line, so the first line is
        the whole block. A cleared layout is re-established first —
        ``ensureBlockLayout`` is a no-op for a settled layout — through the
        ``QPlainTextDocumentLayout`` the call site type-checked.
        """
        layout = block.layout()
        if layout is None:
            return 0.0
        if layout.lineCount() == 0:
            document_layout = self.document().documentLayout()
            if not isinstance(document_layout, QPlainTextDocumentLayout):
                return 0.0
            document_layout.ensureBlockLayout(block)
            layout = block.layout()
            if layout is None or layout.lineCount() == 0:
                return 0.0
        return layout.lineAt(0).naturalTextWidth()

    # ==========================================================================
    def _updateWidestNaturalWidthFromRange(self, position: int, changed: int) -> None:
        """Refresh the widest-width cache from the blocks a change touched.

        Only the changed range can grow — deletions and untouched blocks
        never exceed the cache — so the common per-keystroke cost is the
        affected blocks alone. A block whose text shrank below the cache
        leaves the cache an over-estimate: harmless for alignment (the box
        only stays wider than needed, and the layout's own maximum-width
        bookkeeping tightens the scroll range) until a full walk re-seeds
        it at the next replacement, font change, or ``NoWrap`` entry.

        Args:
            position: The document position where the change started.
            changed: The number of characters the change touched.
        """
        if changed <= 0:
            return
        document = self.document()
        block = document.findBlock(position)
        end = document.findBlock(position + changed - 1)
        widest = self._widestNaturalWidth
        while block.isValid():
            widest = max(widest, self._naturalLineWidth(block))
            if end.isValid() and block.blockNumber() >= end.blockNumber():
                break
            block = block.next()
        self._widestNaturalWidth = widest


# ******************************************************************************
