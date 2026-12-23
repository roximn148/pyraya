# ******************************************************************************
# Copyright (c) 2026, RoXimn. All rights reserved.
# ******************************************************************************
"""The phrase-centric, two-step proofreading segment dialog.

Phase 1 builds the dialog's UI and interaction model against an embedded mock
host (`MockProofreadHost`) carrying fake data. The `ProofreadHost` protocol is
the separation plane between the dialog and everything Phase 2 will need from
the parent (document, engine, learn funnel); Phase 2 maps the seam onto the
real engine and document. The dialog is pure UI with respect to the document:
it queues accepted corrections and the host applies them once. This module
imports nothing from the engine — only the seam.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum
from typing import Protocol, cast, runtime_checkable

from PySide6.QtCore import (
    QEvent,
    QPoint,
    QPointF,
    QRectF,
    Qt,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPen,
    QResizeEvent,
    QTextDocument,
    QTextLayout,
    QTextOption,
    QWheelEvent,
)
from PySide6.QtWidgets import QPushButton, QWidget

# ******************************************************************************


@dataclass(frozen=True)
class SuggestionOption:
    """One dictionary suggestion, shown as a pill.

    Attributes:
        text: the suggested word.
        tier: the edit-distance tier (0 = exact, 1 = distance 1, 2 = distance 2).
    """

    text: str
    tier: int


# ******************************************************************************
class SpaceTokenKind(Enum):
    """The kind of a space token in the preview's token stream."""

    #: An original space, never clickable.
    LOCKED = "locked"
    #: A suggested space; default on (the space is present).
    INSERTED = "inserted"
    #: A suggested removal of an original space; default on (the space is gone).
    REMOVED = "removed"


# ******************************************************************************
@dataclass
class SpaceToken:
    """One space token in the preview's token stream.

    Attributes:
        kind: the token kind.
        on: whether the token's suggestion is currently applied.
        text: the whitespace run this token contributes when it renders —
            LOCKED/REMOVED carry the original's whitespace verbatim;
            INSERTED carries the split outcome's.
    """

    kind: SpaceTokenKind
    on: bool
    text: str


# ******************************************************************************
@runtime_checkable
class ProofreadHost(Protocol):
    """The separation plane between the dialog and its parent.

    Phase 1 is served by `MockProofreadHost`; Phase 2 replaces it with the
    engine-backed adapter. The dialog talks only to this protocol — never to
    the engine or the document directly.
    """

    def splitPhrase(self, text: str) -> str | None:
        """Return the segmentation outcome for *text*.

        Args:
            text: the phrase's original text.

        Returns:
            The split outcome (spaces inserted where missing), or `None` when
            there is nothing to insert.
        """
        ...

    def isKnown(self, word: str) -> bool:
        """Whether *word* is a known word in the dictionary.

        Args:
            word: the word to look up.

        Returns:
            True when the dictionary knows *word*.
        """
        ...

    def suggestions(self, word: str) -> Sequence[SuggestionOption]:
        """The tiered suggestions for *word*.

        Args:
            word: the unknown word to look up.

        Returns:
            The suggestions in ascending tier order (empty when none).
        """
        ...

    def learn(self, text: str) -> bool:
        """Add *text* straight into the vocabulary.

        Args:
            text: the word to learn.

        Returns:
            True when the word was learned, False otherwise.
        """
        ...


# ******************************************************************************
_MOCK_KNOWN = frozenset({"dogs", "loudly", "mail", "email", "run", "fox"})
_MOCK_SUGGESTIONS: dict[str, tuple[SuggestionOption, ...]] = {
    "bark": (
        SuggestionOption("bark", 0),
        SuggestionOption("barked", 1),
        SuggestionOption("barge", 2),
    ),
}
_MOCK_SPLITS: dict[str, str] = {
    "dogsbark loudly": "dogs bark loudly",  # inserted space between dogs/bark
    "e mail": "email",  # removed space between e/mail
}


class MockProofreadHost:
    """A :class:`ProofreadHost` over fixture data — Phase 1's fake parent.

    Attributes:
        learned: every word passed to :meth:`learn`, in order.
    """

    def __init__(self) -> None:
        """Start from a private copy of the fixture's known words."""
        self._known = set(_MOCK_KNOWN)
        self.learned: list[str] = []

    def splitPhrase(self, text: str) -> str | None:
        """Return the fixture's hard-coded split outcome, or `None`."""
        return _MOCK_SPLITS.get(text)

    def isKnown(self, word: str) -> bool:
        """Whether *word* is in this host's known set."""
        return word in self._known

    def suggestions(self, word: str) -> Sequence[SuggestionOption]:
        """Return the fixture's suggestions for *word* (empty when unmapped)."""
        return _MOCK_SUGGESTIONS.get(word, ())

    def learn(self, text: str) -> bool:
        """Record *text*, mark it known (instance-level), and succeed."""
        self.learned.append(text)
        self._known.add(text)
        return True


# ******************************************************************************
def gapRenders(gap: SpaceToken) -> bool:
    """Whether *gap*'s whitespace renders in the preview's text.

    Args:
        gap: the space token.

    Returns:
        True for LOCKED, for INSERTED while on, and for REMOVED while off
        (the original space restored).
    """
    if gap.kind is SpaceTokenKind.LOCKED:
        return True
    if gap.kind is SpaceTokenKind.INSERTED:
        return gap.on
    return not gap.on


# ******************************************************************************
def alignTokens(original: str, split: str | None) -> tuple[list[str], list[SpaceToken]]:
    """Derive the preview's token stream from the original and its split outcome.

    The word tokens are the split outcome's word runs; a whitespace run in the
    split outcome is classified against the original's whitespace at the same
    position (both non-empty → LOCKED rendering the original's whitespace
    verbatim; split-only → INSERTED). Wherever the split outcome removed
    original whitespace mid-word, the current word token closes there and a
    REMOVED token plus a new word token take its place. Gaps commit only when
    a following word exists — leading/trailing whitespace runs are dropped
    (Phase 1 phrases carry no edge whitespace). All tokens default `on=True`.

    Args:
        original: the phrase's original text.
        split: the segmentation outcome, or `None` when there is nothing to
            insert (every gap then becomes LOCKED).

    Returns:
        The word tokens and the gap tokens, with `len(gaps) == len(words) - 1`.
    """
    if split is None:
        words: list[str] = []
        lockedGaps: list[SpaceToken] = []
        i = 0
        n = len(original)
        while i < n:
            if original[i].isspace():
                start = i
                while i < n and original[i].isspace():
                    i += 1
                if words:
                    lockedGaps.append(SpaceToken(SpaceTokenKind.LOCKED, True, original[start:i]))
                continue
            start = i
            while i < n and not original[i].isspace():
                i += 1
            words.append(original[start:i])
        return words, lockedGaps

    words = []
    gaps: list[SpaceToken] = []
    pending: SpaceToken | None = None
    oi = 0
    si = 0
    n = len(split)
    m = len(original)
    while si < n:
        if split[si].isspace():
            start = si
            while si < n and split[si].isspace():
                si += 1
            ws = split[start:si]
            ostart = oi
            while oi < m and original[oi].isspace():
                oi += 1
            wo = original[ostart:oi]
            if wo and ws:
                pending = SpaceToken(SpaceTokenKind.LOCKED, True, wo)
            elif ws:
                pending = SpaceToken(SpaceTokenKind.INSERTED, True, ws)
            continue
        start = si
        while si < n and not split[si].isspace():
            si += 1
        word = split[start:si]
        # A pending gap commits only when a word follows it; a leading gap is
        # dropped (Phase 1 phrases carry no edge whitespace).
        if pending is not None:
            if words:
                gaps.append(pending)
            pending = None
        cur: list[str] = []
        for ch in word:
            if oi < m and original[oi].isspace():
                # Original whitespace the split outcome removed: close the
                # current word token, emit a REMOVED gap, start a new token.
                ostart = oi
                while oi < m and original[oi].isspace():
                    oi += 1
                if cur:
                    words.append("".join(cur))
                    gaps.append(SpaceToken(SpaceTokenKind.REMOVED, True, original[ostart:oi]))
                cur = []
            if oi < m:
                cur.append(original[oi])
                oi += 1
            else:
                cur.append(ch)  # mock leniency: the original is exhausted
        if cur:
            words.append("".join(cur))
    return words, gaps


# ******************************************************************************
def previewText(words: Sequence[str], gaps: Sequence[SpaceToken]) -> str:
    """Derive the rendered phrase text from the word tokens and space tokens.

    Args:
        words: the current text for each word token.
        gaps: one space token per gap between consecutive word tokens.

    Returns:
        The concatenation of word tokens and each rendering gap's text.

    Raises:
        ValueError: when *gaps* does not hold exactly one token per gap.
    """
    if len(gaps) != max(len(words) - 1, 0):
        raise ValueError("gaps must hold exactly one token per gap between words")
    parts: list[str] = []
    for i, word in enumerate(words):
        parts.append(word)
        if i < len(gaps) and gapRenders(gaps[i]):
            parts.append(gaps[i].text)
    return "".join(parts)


# ******************************************************************************
# Phase 1 palette — migrates to `theme.py` tokens in Phase 2.
@dataclass(frozen=True)
class _Phase1Palette:
    """The Phase 1 colour set — first-guess values, tuned to the mock during
    the build (spec §12). The tier hues are the light stop's (theme.py).

    The values live at the `_PALETTE` construction site: dataclasses reject
    unhashable (mutable-by-contract) `QColor` defaults.
    """

    tierExact: QColor
    tierNear: QColor
    tierFar: QColor
    tierTintAlpha: int
    tokenLocked: QColor
    tokenInserted: QColor
    tokenRemoved: QColor
    currentWord: QColor
    stepDone: QColor
    stepActive: QColor
    stepPending: QColor


_PALETTE = _Phase1Palette(
    tierExact=QColor(0x4F, 0x9D, 0x4F),
    tierNear=QColor(0xE8, 0x8A, 0x1A),
    tierFar=QColor(0xC4, 0x3B, 0x3B),
    tierTintAlpha=40,
    tokenLocked=QColor(0x9C, 0xA3, 0xAF),
    tokenInserted=QColor(0x4F, 0x9D, 0x4F),
    tokenRemoved=QColor(0xE8, 0x8A, 0x1A),
    currentWord=QColor(0x3B, 0x82, 0xF6, 60),
    stepDone=QColor(0x6B, 0x72, 0x80),
    stepActive=QColor(0x1D, 0x4E, 0x89),
    stepPending=QColor(0x9C, 0xA3, 0xAF),
)


# ******************************************************************************
def tierColor(tier: int) -> QColor:
    """The palette colour for a suggestion tier.

    Args:
        tier: the edit-distance tier (0 = exact, 1 = distance 1).

    Returns:
        The exact green for tier 0, the near orange for tier 1, the far red
        for anything else.
    """
    if tier == 0:
        return _PALETTE.tierExact
    if tier == 1:
        return _PALETTE.tierNear
    return _PALETTE.tierFar


# ******************************************************************************
class SuggestionPill(QPushButton):
    """A checkable, tier-coloured suggestion pill.

    Clicking emits :attr:`chosen` with the option's text; the dialog owns
    selection exclusivity and Manual Edit population (spec §7). A checked
    (selected) pill shows a tick prefix and a thickened border.

    Attributes:
        option: the suggestion this pill offers.
    """

    chosen = Signal(str)

    def __init__(self, option: SuggestionOption, parent: QWidget | None = None) -> None:
        """Build a pill for *option*.

        Args:
            option: the suggestion to offer.
            parent: the optional parent widget.
        """
        super().__init__(option.text, parent)
        self.option = option
        self.setObjectName("suggestionPill")
        self.setCheckable(True)
        self.clicked.connect(self._emitChosen)
        self.toggled.connect(lambda _on: self._refreshStyle())
        self._refreshStyle()

    def _emitChosen(self, _checked: bool) -> None:
        """Emit :attr:`chosen` with the option's text on a click."""
        self.chosen.emit(self.option.text)

    def _refreshStyle(self) -> None:
        """Keep the tick prefix and the tier stylesheet in sync with the state."""
        colour = tierColor(self.option.tier)
        width = 2 if self.isChecked() else 1
        self.setText(("✓ " if self.isChecked() else "") + self.option.text)
        self.setStyleSheet(
            "background-color: rgba("
            f"{colour.red()}, {colour.green()}, {colour.blue()},"
            f" {_PALETTE.tierTintAlpha / 255.0:.2f});"
            f" border: {width}px solid {colour.name()};"
            " border-radius: 9px; padding: 3px 10px;"
        )


# ******************************************************************************
# Hit-test / scroll tuning for the segment preview (spec §7: build-time
# tunable — the committed pins are structural).
_TOKEN_HIT_X_TOLERANCE = 4  # px: a rendered gap hits within its span ± this
_ZERO_GAP_HIT_X_TOLERANCE = 6  # px: a zero-length (off) gap hits within ± this
_TOKEN_Y_TOLERANCE = 6  # px: a click's y must be within this of a line's band
_WHEEL_SCROLL_DIVISOR = 3  # angleDelta units per px of horizontal scroll
_MARKER_INSET = 2  # px: the marker's inset from the line's bottom edge
_MARKER_RADIUS = 3  # px: the zero-length gap's hollow-marker radius


# ******************************************************************************
class SegmentPreviewWidget(QWidget):
    """The phrase's segmentation preview: one shaped text run.

    The preview is a single-block :class:`QTextDocument` whose block's
    ``layout()`` *is* the one ``QTextLayout`` run (spec §7): the whole
    phrase shapes as one centred run, wrapping at word boundaries when the
    widget is too narrow. A word wider than the widget stays on one
    overflowing line — Task 4's horizontal-scroll fallback covers it.

    The widget follows the editor font: :meth:`setFont` and the Qt font
    cascade (``QEvent.Type.FontChange``) both re-lay out the run, because
    font metrics drive wrapping, centring, marker positions, and the
    highlight rect (spec §7). The document margin is zeroed so the wrap
    width equals the widget width and layout-local coordinates map straight
    onto widget coordinates (Task 4's hit-testing).
    """

    tokenToggled = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        """Build an empty preview.

        Args:
            parent: the optional parent widget.
        """
        super().__init__(parent)
        self.setObjectName("segmentPreview")
        self._text = ""
        self._gapSpans: list[tuple[int, int]] = []
        self._currentWord: tuple[int, int] | None = None
        self._scrollOffset = 0
        self._doc = QTextDocument(self)
        options = QTextOption(Qt.AlignmentFlag.AlignHCenter)
        options.setWrapMode(QTextOption.WrapMode.WordWrap)
        self._doc.setDefaultTextOption(options)
        self._doc.setDocumentMargin(0.0)
        self._doc.setDefaultFont(self.font())
        self._doc.setTextWidth(float(self.width()))

    # ------------------------------------------------------------------ state

    def setRender(
        self,
        text: str,
        gapSpans: Sequence[tuple[int, int]],
        currentWord: tuple[int, int] | None,
    ) -> None:
        """Render *text* as the phrase's preview.

        Args:
            text: the rendered phrase text.
            gapSpans: one ``(start, end)`` character span per gap in the
                rendered text — a rendering gap's whitespace span
                (``start < end``); an off gap is zero-length at its boundary
                (``start == end``).
            currentWord: the character span to highlight, or `None`.
        """
        self._text = text
        self._gapSpans = list(gapSpans)
        self._currentWord = currentWord
        self._doc.setPlainText(text)
        self._relayout()
        self.update()

    def renderedText(self) -> str:
        """The text last passed to :meth:`setRender`."""
        return self._text

    def currentWordSpan(self) -> tuple[int, int] | None:
        """The current-word span last passed to :meth:`setRender`."""
        return self._currentWord

    def gapSpans(self) -> list[tuple[int, int]]:
        """The gap spans last passed to :meth:`setRender`."""
        return list(self._gapSpans)

    def gapPos(self, gapIndex: int) -> QPointF:
        """The widget-space centre of gap *gapIndex*'s marker.

        Args:
            gapIndex: the gap index (the span's index in ``setRender``).

        Returns:
            the marker's centre point in widget coordinates. An out-of-range
            index reports the layout's origin (never raises — the dialog may
            hold a stale index across a segmentation change).
        """
        layout = self._doc.firstBlock().layout()
        if layout is None or not 0 <= gapIndex < len(self._gapSpans):
            return QPointF(0.0, 0.0)
        start, _end = self._gapSpans[gapIndex]
        # The gap's first character sits at ``start`` (an off gap at the
        # boundary just before ``start``); its marker centres under it.
        cursor = layout.lineForTextPosition(start)
        if cursor is None or not cursor.isValid():
            return QPointF(0.0, 0.0)
        x, _y = cast("tuple[float, float]", cursor.cursorToX(start))
        y = cursor.position().y() + cursor.height() - _MARKER_INSET
        return QPointF(x - self._scrollOffset, y)

    def horizontalScrollOffset(self) -> int:
        """The horizontal scroll offset applied by :meth:`wheelEvent`.

        Returns:
            the offset in pixels (0 when nothing overflows).
        """
        return self._scrollOffset

    def document(self) -> QTextDocument:
        """The preview's backing document (test surface)."""
        return self._doc

    # ------------------------------------------------------------------- font

    def setFont(self, font: QFont) -> None:  # pyrefly: ignore [bad-override]
        """Set the preview font and re-lay out the run with its metrics."""
        super().setFont(font)
        self._applyFont()

    def changeEvent(self, event: QEvent) -> None:
        """Follow the Qt font cascade: a parent font change re-lays out."""
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:
            self._applyFont()

    def _applyFont(self) -> None:
        """Push the widget's font into the document and re-lay out."""
        self._doc.setDefaultFont(self.font())
        self._relayout()
        self.update()

    def resizeEvent(self, event: QResizeEvent) -> None:
        """Refresh the wrap width and re-lay out when resized."""
        super().resizeEvent(event)
        self._relayout()
        self.update()

    def _relayout(self) -> None:
        """Refresh the wrap width, clamp the scroll offset, re-lay out."""
        self._doc.setTextWidth(float(self.width()))
        self._doc.size()  # force the layout so block.layout() is ready
        self._scrollOffset = min(self._scrollOffset, self._maxScrollOffset())

    def _maxScrollOffset(self) -> int:
        """The largest scroll offset that keeps the widest line's tail in view.

        Returns:
            ``0`` when every line fits the wrap width, otherwise the widest
            line's overflow in pixels (its natural width minus the widget's).
        """
        layout = self._doc.firstBlock().layout()
        if layout is None:
            return 0
        widest = 0.0
        for index in range(layout.lineCount()):
            line = layout.lineAt(index)
            widest = max(widest, line.naturalTextWidth())
        return max(0, int(widest) - self.width())

    # ------------------------------------------------------------ interaction

    def mousePressEvent(self, event: QMouseEvent) -> None:
        """Toggle the token under a left press; swallow the press."""
        if event.button() == Qt.MouseButton.LeftButton:
            index = self.tokenAt(event.position().toPoint())
            if index is not None:
                self.tokenToggled.emit(index)
                event.accept()
                return
        super().mousePressEvent(event)

    def tokenAt(self, pos: QPoint) -> int | None:
        """The gap index whose marker covers widget point *pos*.

        Args:
            pos: the point in widget coordinates.

        Returns:
            the gap index, or ``None`` when no marker covers *pos*. A
            rendered span hits within its span ± the x tolerance; a
            zero-length (off) gap hits within the boundary x ± the zero-gap
            tolerance. Every gap is reported — the dialog owns the inertness
            of locked gaps (Task 6).
        """
        layout = self._doc.firstBlock().layout()
        if layout is None:
            return None
        for gapIndex in range(len(self._gapSpans)):
            start, end = self._gapSpans[gapIndex]
            cursor = layout.lineForTextPosition(start)
            if cursor is None or not cursor.isValid():
                continue
            band = QRectF(
                0.0,
                cursor.position().y(),
                float(self.width()),
                cursor.height(),
            )
            if not band.contains(QPointF(pos)):
                continue
            if start == end:
                # Off gap: the boundary x between the two merged words.
                x, _y = cast("tuple[float, float]", cursor.cursorToX(start))
                if abs(pos.x() + self._scrollOffset - x) <= _ZERO_GAP_HIT_X_TOLERANCE:
                    return gapIndex
                continue
            # Rendered gap: hit within the rendered span, shifted by scroll.
            first, _y1 = cast("tuple[float, float]", cursor.cursorToX(start))
            last, _y2 = cast("tuple[float, float]", cursor.cursorToX(end))
            if (
                first - _TOKEN_HIT_X_TOLERANCE
                <= pos.x() + self._scrollOffset
                <= last + _TOKEN_HIT_X_TOLERANCE
            ):
                return gapIndex
        return None

    def wheelEvent(self, event: QWheelEvent) -> None:
        """Scroll the run horizontally when a line overflows the width."""
        if self._maxScrollOffset() <= 0:
            super().wheelEvent(event)
            return
        delta = event.angleDelta().y()
        step = max(1, abs(delta) // _WHEEL_SCROLL_DIVISOR)
        if delta < 0:
            self._scrollOffset = min(self._maxScrollOffset(), self._scrollOffset + step)
        else:
            self._scrollOffset = max(0, self._scrollOffset - step)
        self.update()
        event.accept()

    # --------------------------------------------------------------- painting

    def paintEvent(self, _event: QPaintEvent) -> None:
        """Draw the run: the current-word wash, the gap markers, the text.

        The zero-margin, single-block document places the run at the origin,
        so the layout draws at ``(0, 0)`` shifted left by the horizontal
        scroll offset; the markers follow the same shift.
        """
        painter = QPainter(self)
        offset = QPointF(-float(self._scrollOffset), 0.0)
        self._paintCurrentWord(painter, offset)
        y = 0.0
        block = self._doc.firstBlock()
        while block.isValid():
            layout = block.layout()
            if layout is not None:
                self._paintGapMarkers(painter, layout, y, offset)
                layout.draw(painter, QPointF(0.0, y) + offset)
                y += layout.boundingRect().height()
            block = block.next()

    def _paintCurrentWord(self, painter: QPainter, offset: QPointF) -> None:
        """Wash the current-word span behind the text (spec §7)."""
        span = self._currentWord
        layout = self._doc.firstBlock().layout()
        if span is None or layout is None or span[0] == span[1]:
            return
        start, end = span
        first = layout.lineForTextPosition(start)
        last = layout.lineForTextPosition(end)
        if first is None or last is None or not first.isValid() or not last.isValid():
            return
        x1, y1 = cast("tuple[float, float]", first.cursorToX(start))
        x2, y2 = cast("tuple[float, float]", last.cursorToX(end))
        rect = QRectF(
            x1 + offset.x(),
            y1 + first.position().y(),
            x2 - x1,
            y2 - y1 + first.height(),
        )
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(_PALETTE.currentWord)
        painter.drawRect(rect)

    def _paintGapMarkers(
        self,
        painter: QPainter,
        layout: QTextLayout,
        y: float,
        offset: QPointF,
    ) -> None:
        """Draw the rendered/off marker for every gap on this layout.

        Args:
            painter: the painter to draw with.
            layout: the block's layout (the line geometry source).
            y: the layout's top in widget coordinates.
            offset: the horizontal-scroll shift applied to the run.
        """
        for start, end in self._gapSpans:
            cursor = layout.lineForTextPosition(start)
            if cursor is None or not cursor.isValid():
                continue
            x, _lineY = cast("tuple[float, float]", cursor.cursorToX(start))
            bandBottom = y + cursor.position().y() + cursor.height()
            if start == end:
                # Off gap: a hollow marker at the boundary.
                pen = QPen(_PALETTE.tokenRemoved)
                radius = _MARKER_RADIUS
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(pen)
                painter.drawEllipse(
                    QPointF(x + offset.x(), bandBottom - _MARKER_INSET - radius),
                    2 * radius,
                    2 * radius,
                )
            else:
                # Rendered gap: an underline across the span.
                pen = QPen(_PALETTE.tokenInserted)
                last, _lineY2 = cast("tuple[float, float]", cursor.cursorToX(end))
                painter.setPen(pen)
                painter.drawLine(
                    QPointF(x + offset.x(), bandBottom - _MARKER_INSET),
                    QPointF(last + offset.x(), bandBottom - _MARKER_INSET),
                )
