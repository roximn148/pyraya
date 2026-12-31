# ******************************************************************************
# Copyright (c) 2026, RoXimn. All rights reserved.
# ******************************************************************************
"""The phrase-centric, two-step proofreading dialog.

The `ProofreadHost` protocol is the separation plane between the dialog and
everything it needs from the parent (document, engine, learn funnel); the
widget maps the seam onto the real engine and document with an engine-backed
adapter. The dialog is pure UI with respect to the document: it produces the
accepted corrections and the host applies them once. This module imports
nothing from the engine — only the seam.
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
    QSize,
    Qt,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFocusEvent,
    QFont,
    QFontMetrics,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPalette,
    QPen,
    QResizeEvent,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
    QTextLayout,
    QTextOption,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .theme import ThemeTokens, resolveTheme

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


# ******************************************************************************
class _PreviewBorderState(Enum):
    """The preview panel's border state (spec §5).

    Resolved per paint from the phrase's outcome — there is no dirty flag:
    PLAIN is an unchanged un-accepted phrase, IN_PROGRESS an un-accepted
    phrase whose working copy differs from the original, ACCEPTED a
    finalised phrase.
    """

    #: Unchanged and un-accepted: the plain thin border.
    PLAIN = "plain"
    #: Un-accepted, working copy differs from the original: the warning border.
    IN_PROGRESS = "in_progress"
    #: Accepted: the success outline.
    ACCEPTED = "accepted"


# ******************************************************************************
@dataclass
class SpaceToken:
    """One space token in the preview's token stream.

    Attributes:
        kind: the token kind.
        on: whether the token's suggestion is currently applied.
        text: the whitespace run this token contributes when it renders —
            LOCKED carries the original's whitespace verbatim; INSERTED
            carries the split outcome's.
    """

    kind: SpaceTokenKind
    on: bool
    text: str


# ******************************************************************************
@runtime_checkable
class ProofreadHost(Protocol):
    """The separation plane between the dialog and its parent.

    The widget serves it with the engine-backed adapter; the dialog talks only
    to this protocol — never to the engine or the document directly.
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
def gapRenders(gap: SpaceToken) -> bool:
    """Whether *gap*'s whitespace renders in the preview's text.

    Args:
        gap: the space token.

    Returns:
        True for LOCKED, and for INSERTED while on.
    """
    if gap.kind is SpaceTokenKind.LOCKED:
        return True
    return gap.on


# ******************************************************************************
@dataclass(frozen=True)
class GapSpan:
    """One gap's character span in the preview's rendered text.

    Attributes:
        start: the span's start character offset.
        end: the span's end character offset; ``start == end`` for an off gap
            (a zero-length span at the merge boundary between two words).
        kind: the gap's :class:`SpaceTokenKind` — it drives the marker shape
            the preview paints for the gap.
    """

    start: int
    end: int
    kind: SpaceTokenKind


# ******************************************************************************
def alignTokens(original: str, split: str | None) -> tuple[list[str], list[SpaceToken]]:
    """Derive the preview's token stream from the original and its split outcome.

    The word tokens are the split outcome's word runs; a whitespace run in the
    split outcome is classified against the original's whitespace at the same
    position (both non-empty → LOCKED rendering the original's whitespace
    verbatim; split-only → INSERTED). Segmentation is insert-only: the split
    outcome never removes original whitespace, so the word branch never meets
    original whitespace. Gaps commit only when a following word exists —
    leading/trailing whitespace runs are dropped (Phase 1 phrases carry no
    edge whitespace). All tokens default `on=True`.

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
        pending: SpaceToken | None = None
        i = 0
        n = len(original)
        while i < n:
            if original[i].isspace():
                start = i
                while i < n and original[i].isspace():
                    i += 1
                # Buffer the run; it commits only when a word follows, so a
                # trailing run is dropped (mirrors the split branch).
                pending = SpaceToken(SpaceTokenKind.LOCKED, True, original[start:i])
                continue
            start = i
            while i < n and not original[i].isspace():
                i += 1
            # A pending gap commits only when a word follows it; a leading
            # gap is dropped (Phase 1 phrases carry no edge whitespace).
            if pending is not None:
                if words:
                    lockedGaps.append(pending)
                pending = None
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
def renderedWordRuns(text: str) -> list[tuple[int, int, str]]:
    """The maximal non-space runs of *text* — Model A's word-runs.

    Args:
        text: the rendered phrase text.

    Returns:
        One ``(start, end, runText)`` triple per run, in text order, with
        ``end`` exclusive; whitespace separates runs. A run that straddles a
        toggled-off gap is one run (the words merged), which is exactly what
        Model A's dictionary lookup sees.
    """
    runs: list[tuple[int, int, str]] = []
    i = 0
    n = len(text)
    while i < n:
        if text[i].isspace():
            i += 1
            continue
        start = i
        while i < n and not text[i].isspace():
            i += 1
        runs.append((start, i, text[start:i]))
    return runs


# ******************************************************************************
def unknownWordRuns(text: str, host: ProofreadHost) -> list[tuple[int, int, str]]:
    """The unknown word-runs of *text*, in order.

    Args:
        text: the rendered phrase text.
        host: the separation plane; its :meth:`ProofreadHost.isKnown` decides
            each run.

    Returns:
        The subset of :func:`renderedWordRuns` whose run text is unknown.
    """
    return [run for run in renderedWordRuns(text) if not host.isKnown(run[2])]


# ******************************************************************************
# Pill shape tuning (the suggestion pills and the Word revert pill): the
# QSS-era geometry carried over — radius, padding, border widths. The size
# hint reserves the widest border state in every state, so the selection
# outline can never reflow the row.
_PILL_RADIUS = 9.0  # px: the shape's corner radius
_PILL_PADDING_H = 10  # px: the text's horizontal padding
_PILL_PADDING_V = 3  # px: the text's vertical padding
_PILL_BORDER_WIDTH = 1  # px: the resting border
_PILL_MAX_BORDER_WIDTH = 2  # px: the selected/checked border (the reservation)
_MUTED_ALPHA = 128  # the disabled primary button's colors mute to this alpha


def _paintPillShape(
    painter: QPainter,
    width: float,
    height: float,
    border_width: float,
    fill: QColor | None,
    border: QColor,
) -> None:
    """Paint the rounded pill shape: an optional tint fill and the border.

    The border stroke is centred on a path inset by half its width, so the
    whole stroke stays inside the widget rect at every width.

    Args:
        painter: the active painter.
        width: the widget's width.
        height: the widget's height.
        border_width: the border stroke width in px.
        fill: the fill colour, or ``None`` for an unfilled shape.
        border: the border colour.
    """
    rect = QRectF(
        border_width / 2.0,
        border_width / 2.0,
        width - border_width,
        height - border_width,
    )
    if fill is not None:
        painter.setBrush(fill)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawRoundedRect(rect, _PILL_RADIUS, _PILL_RADIUS)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(border, border_width))
    painter.drawRoundedRect(rect, _PILL_RADIUS, _PILL_RADIUS)


# ******************************************************************************
class _PillButton(QPushButton):
    """Base for the dialog's two pill widgets: painted, zero stylesheet.

    The rounded shape (optional tint fill + border), the centred text, and
    the state-independent size hint live here; the subclasses resolve the
    fill and border from the theme per paint. Every colour comes from the
    resolved stop at paint time, and with no stylesheet on the widget there
    is no ``WA_StyleSheet`` exclusion (probed on Qt 6.12), so a palette
    change repaints (equal-value swaps are silent). Fonts follow the
    dialog's split: the chrome subclasses inherit the app/UI base, while
    the content pills carry an explicit editor font (assigned at creation
    and re-pushed by :meth:`ProofreadDialog.applyEditorFont`). The
    size hint reserves the widest border state in every state, so a
    selection state change never reflows the row.
    """

    def _fillColour(self) -> QColor | None:
        """The shape's fill colour, or ``None`` for an unfilled shape."""
        return None

    def _borderColour(self) -> QColor:
        """The shape's border colour."""
        return resolveTheme(self.palette()).semantic.warning.foreground

    def _borderWidth(self) -> float:
        """The shape's border width in px."""
        return float(_PILL_BORDER_WIDTH)

    def _textColour(self) -> QColor:
        """The centred text's colour."""
        return self.palette().color(QPalette.ColorRole.ButtonText)

    def _hintText(self) -> str:
        """The text the size hint measures; subclasses widen it to reserve
        any state-dependent prefix (e.g. the suggestion tick)."""
        return self.text()

    def _muted(self, colour: QColor) -> QColor:
        """The colour at :data:`_MUTED_ALPHA` while disabled, else unchanged."""
        if self.isEnabled():
            return colour
        return QColor(colour.red(), colour.green(), colour.blue(), _MUTED_ALPHA)

    def paintEvent(self, _event: QPaintEvent) -> None:
        """Paint the pill shape and the centred text."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        _paintPillShape(
            painter,
            float(self.width()),
            float(self.height()),
            self._borderWidth(),
            self._fillColour(),
            self._borderColour(),
        )
        textRect = self.rect().adjusted(
            int(_PILL_PADDING_H),
            int(_PILL_PADDING_V),
            -int(_PILL_PADDING_H),
            -int(_PILL_PADDING_V),
        )
        painter.setPen(self._textColour())
        painter.drawText(textRect, Qt.AlignmentFlag.AlignCenter, self.text())

    def sizeHint(self) -> QSize:
        """The pill's size: the text plus the padding and the widest border.

        State-independent — the hint reserves :data:`_PILL_MAX_BORDER_WIDTH`
        in every state, so a selection state change never reflows the row.
        """
        metrics = QFontMetrics(self.font())
        width = (
            metrics.horizontalAdvance(self._hintText())
            + 2 * int(_PILL_PADDING_H)
            + 2 * _PILL_MAX_BORDER_WIDTH
        )
        height = metrics.height() + 2 * int(_PILL_PADDING_V) + 2 * _PILL_MAX_BORDER_WIDTH
        return QSize(width, height)


# ******************************************************************************
class _OriginalField(QLineEdit):
    """The read-only Original Text field: a recessed, theme-coloured surface.

    The background and the ink ride the palette (``Base`` and ``Text``,
    resolved from the theme stop) and the thin border is painted in the
    stop's border colour — no stylesheet. The field reads as a recessed,
    read-only surface per the reference; the outline is fixed: the phrase's
    computed border state lives on the preview panel
    (:meth:`PhrasePreviewWidget.setBorderStyle`), not here.

    The field shows the phrase inside a short snippet of its original
    surroundings (:meth:`setRuns`): the neighbouring words render greyed in
    the stop's context ink and the phrase in the stop's main ink, so the
    phrase reads as the focus while the modal dialog hides the document. The
    line is one shaped :class:`QTextDocument` run (the preview's pattern), so
    the greyed neighbours and the phrase bidi-order correctly; the QLineEdit
    itself keeps the phrase as its ``.text()``.

    The stop resolves from the *parent dialog's* palette: this field masks
    ``Base``, so self-resolution would mispick the stop (its own ``Base`` is
    the token, not the palette role :func:`~pyraya.theme.resolveTheme`
    reads). The masked ``Base`` has one blind spot (probed on Qt 6.12): a
    parent palette change that alters *only* ``Base`` across the stop
    threshold leaves the field's resolved palette unchanged, so no
    ``PaletteChange`` reaches it. The dialog's :meth:`changeEvent` covers
    the blind spot — it always receives its own ``PaletteChange`` and pushes
    the scheme — while this class's own handler covers the propagated
    changes; the equal-value checks keep the overlap silent.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        """Build the field with its scheme resolved from the parent's stop.

        Args:
            parent: the dialog (the palette source); optional for tests.
        """
        super().__init__(parent)
        self.setObjectName("originalEdit")
        self.setFrame(False)
        self._applyingPalette = False
        self._prefix = ""
        self._phrase = ""
        self._postfix = ""
        # The context line is one shaped run — the same QTextDocument pattern
        # the preview rests on — so the greyed neighbours and the darker
        # phrase bidi-order as a single RTL line. The QLineEdit's own text
        # stays the phrase (``.text()`` is the phrase contract); this document
        # is what paints.
        self._doc = QTextDocument(self)
        options = QTextOption(Qt.AlignmentFlag.AlignHCenter)
        options.setWrapMode(QTextOption.WrapMode.NoWrap)
        self._doc.setDefaultTextOption(options)
        self._doc.setDocumentMargin(0.0)
        self._applyThemePalette()

    def setRuns(self, prefix: str, phrase: str, postfix: str) -> None:
        """Set the three-run Original line: greyed prefix, phrase, greyed postfix.

        The line reads the three runs in logical order, separated by single
        spaces (an empty side collapses), so the document's bidi layout places
        the sides around the phrase correctly; the prefix and postfix render in
        the stop's context ink and the phrase in the stop's main ink. The QLineEdit's
        own text stays the *phrase* (the ``.text()`` contract), while this
        three-run line is what paints.

        Args:
            prefix: the words before the phrase (logical order), ``""`` at a
                paragraph edge or when no neighbour fits the budget.
            phrase: the phrase's own text — the field's ``.text()``.
            postfix: the words after the phrase (logical order), ``""`` at a
                paragraph edge or when no neighbour fits the budget.
        """
        self._prefix = prefix
        self._phrase = phrase
        self._postfix = postfix
        self.setText(phrase)
        self._rebuildDoc()
        self.update()

    def _rebuildDoc(self) -> None:
        """Re-shape the context line and colour its runs from the stop.

        The display line separates the phrase from its context with single
        spaces (an empty side collapses, so no stray edge space appears); the
        prefix and postfix runs take the stop's context ink and the phrase run
        the stop's main ink. The run bounds are computed over the spaced composition,
        so the colour ranges track the logical offsets exactly.
        """
        theme = resolveTheme(self._stopPalette())
        proofread = theme.proofread
        pre, phrase, post = self._prefix, self._phrase, self._postfix
        full = (pre + " ") if pre else ""
        full += phrase
        full += (" " + post) if post else ""
        preEnd = len(pre)
        phrStart = preEnd + (1 if pre else 0)
        phrEnd = phrStart + len(phrase)
        postStart = phrEnd + (1 if post else 0)
        self._doc.setDefaultFont(self.font())
        self._doc.setTextWidth(float(max(1, self.width())))
        self._doc.setPlainText(full)
        if pre:
            self._mergeRange(0, preEnd, proofread.originalFieldContextText)
        self._mergeRange(phrStart, phrEnd, theme.ink)
        if post:
            self._mergeRange(postStart, postStart + len(post), proofread.originalFieldContextText)
        self._doc.size()  # force the layout so block.layout() is ready

    def _mergeRange(self, start: int, end: int, color: QColor) -> None:
        """Paint *color* over the document's ``[start, end)`` logical range."""
        if start < 0 or end <= start or end > len(self._doc.toPlainText()):
            return
        cursor = QTextCursor(self._doc)
        cursor.setPosition(start)
        cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        fmt = QTextCharFormat()
        fmt.setForeground(color)
        cursor.mergeCharFormat(fmt)

    def _stopPalette(self) -> QPalette:
        """The palette the stop resolves from: the parent dialog's.

        Returns:
            The parent's palette, or this widget's when parentless.
        """
        parent = self.parentWidget()
        return parent.palette() if parent is not None else self.palette()

    def _applyThemePalette(self) -> None:
        """Re-resolve the background/ink from the parent's stop; equal is a no-op."""
        theme = resolveTheme(self._stopPalette())
        proofread = theme.proofread
        palette = self.palette()
        if (
            palette.color(QPalette.ColorRole.Base) == proofread.originalFieldBackground
            and palette.color(QPalette.ColorRole.Text) == theme.ink
        ):
            return
        # The setPalette below re-fires this widget's PaletteChange
        # synchronously (probed), so the guard keeps the recursion at one
        # level and the equal-value check keeps no-op swaps silent.
        self._applyingPalette = True
        try:
            palette.setColor(QPalette.ColorRole.Base, proofread.originalFieldBackground)
            palette.setColor(QPalette.ColorRole.Text, theme.ink)
            self.setPalette(palette)
        finally:
            self._applyingPalette = False
        # The stop changed, so the phrase and context inks ride it too.
        self._rebuildDoc()
        self.update()

    def changeEvent(self, event: QEvent) -> None:
        """Re-resolve the scheme on a palette change; re-shape on a font change.

        Args:
            event: The event to handle.
        """
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange and not self._applyingPalette:
            self._applyThemePalette()
        elif event.type() == QEvent.Type.FontChange:
            # The run's metrics (and its centring) ride the editor font.
            self._rebuildDoc()
            self.update()

    def resizeEvent(self, event: QResizeEvent) -> None:
        """Refresh the run's centring width when the field resizes.

        Args:
            event: The resize event.
        """
        super().resizeEvent(event)
        self._doc.setTextWidth(float(max(1, self.width())))
        self._doc.size()
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        """Draw the recessed surface, the context run, then the thin border.

        The base ``QLineEdit`` paints neither the surface nor the text here:
        the field is a read-only display surface, so the paint is fully owned
        — the background is a flat fill of the stop's recessed colour, the
        three-run line (greyed neighbours, darker phrase) draws centred from
        the backing document, and the thin border traces the edges. The
        colours resolve from the parent dialog's stop per paint (the overlay's
        precedent — no paint hook), so a palette change repoints the surface
        on the next repaint.

        Args:
            event: The paint event.
        """
        theme = resolveTheme(self._stopPalette())
        proofread = theme.proofread
        painter = QPainter(self)
        painter.fillRect(self.rect(), proofread.originalFieldBackground)
        block = self._doc.firstBlock()
        layout = block.layout() if block.isValid() else None
        if layout is not None:
            # Horizontal centring rides the document's AlignHCenter; the line
            # is centred vertically in the field by hand. The pen is a fallback
            # for any glyph whose run carries no foreground (the separator
            # spaces), so it rests on the phrase ink rather than a stale colour.
            painter.setPen(QPen(theme.ink))
            height = layout.boundingRect().height()
            layout.draw(painter, QPointF(0.0, (self.height() - height) / 2.0))
        painter.setPen(QPen(proofread.originalFieldBorder))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0))


# ******************************************************************************
class SuggestionPill(_PillButton):
    """A checkable, tier-coloured suggestion pill.

    Clicking emits :attr:`chosen` with the option's text; the dialog owns
    selection exclusivity and Manual Edit population (spec §7). A checked
    (selected) pill shows a tick prefix and a thickened border. The tier
    colour and tint resolve from the pill's own palette per paint, so a
    palette change repaints at the new stop with no hook.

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
        self.toggled.connect(lambda _on: self._syncLabel())

    def _emitChosen(self, _checked: bool) -> None:
        """Emit :attr:`chosen` with the option's text on a click."""
        self.chosen.emit(self.option.text)

    def _syncLabel(self) -> None:
        """The tick prefix tracks the checked state; the shape repaints."""
        self.setText(("✓ " if self.isChecked() else "") + self.option.text)
        self.update()

    def _hintText(self) -> str:
        """Reserve the tick prefix's advance in every state, so checking the
        pill never reflows the row (the base hint would measure the plain text)."""
        return "✓ " + self.option.text

    def _tierColour(self) -> QColor:
        """The tier's colour at the resolved stop."""
        semantic = resolveTheme(self.palette()).semantic
        if self.option.tier == 0:
            return semantic.success.foreground
        if self.option.tier == 1:
            return semantic.warning.foreground
        return semantic.danger.foreground

    def _fillColour(self) -> QColor | None:
        """The tier colour at the tint alpha."""
        colour = self._tierColour()
        alpha = resolveTheme(self.palette()).proofread.tierTintAlpha
        return QColor(colour.red(), colour.green(), colour.blue(), alpha)

    def _borderColour(self) -> QColor:
        """The tier colour at full strength."""
        return self._tierColour()

    def _borderWidth(self) -> float:
        """The thickened border while checked."""
        return 2.0 if self.isChecked() else float(_PILL_BORDER_WIDTH)


# ******************************************************************************
class _WordPillButton(_PillButton):
    """The Word row's revert pill: the click selection's first option.

    Selected, it carries the highlighted outline in the danger role's
    foreground (the unknown word's underline colour); unselected, the plain
    warning-orange border (the shape is otherwise unfilled). The selection
    is exclusive across the Word pill and the suggestion pills; the dialog
    drives it through :meth:`setSelectedState`, and the colours resolve per
    paint from the resolved stop, so a palette change repaints at the new
    stop with no hook.
    """

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        """Build an unselected Word pill.

        Args:
            text: the button's initial text.
            parent: the optional parent widget.
        """
        super().__init__(text, parent)
        self._selected = False
        self.setObjectName("wordRevertButton")

    def setSelectedState(self, selected: bool) -> None:
        """Pin the selection state and repaint the outline.

        Args:
            selected: whether the pill carries the click selection.
        """
        self._selected = selected
        self.update()

    def _borderColour(self) -> QColor:
        """The selection's highlight colour, or the plain warning-orange,
        muted while disabled."""
        theme = resolveTheme(self.palette())
        colour = (
            theme.semantic.danger.foreground
            if self._selected
            else theme.semantic.warning.foreground
        )
        return self._muted(colour)

    def _textColour(self) -> QColor:
        """The centred text, muted while disabled."""
        return self._muted(super()._textColour())

    def _borderWidth(self) -> float:
        """The thickened outline while selected."""
        return 2.0 if self._selected else float(_PILL_BORDER_WIDTH)


# ******************************************************************************
class _PrimaryActionButton(_PillButton):
    """An action button carrying the primary semantic role, tonally.

    The surface is the role's subtle background tint; the border and the
    centred text the role's accent ink — resolved per paint from the
    resolved stop, like the pills (the sheet ban stands). Disabled — the
    commit gate, an empty document — mutes all three at
    :data:`_MUTED_ALPHA`, the computed alpha-copy idiom the suggestion
    pills use.
    """

    def _fillColour(self) -> QColor | None:
        """The primary tint, muted while disabled."""
        return self._muted(resolveTheme(self.palette()).semantic.primary.background)

    def _borderColour(self) -> QColor:
        """The primary ink, muted while disabled."""
        return self._muted(resolveTheme(self.palette()).semantic.primary.foreground)

    def _textColour(self) -> QColor:
        """The primary ink, muted while disabled."""
        return self._muted(resolveTheme(self.palette()).semantic.primary.foreground)


# ******************************************************************************
# Toggle switch (the auto-segmentation control) — fixed switch geometry; the
# track and knob inks come from the theme tokens per paint (the semantic
# roles + ProofreadTokens.toggleKnob).
_TOGGLE_WIDTH = 44  # px
_TOGGLE_HEIGHT = 24  # px
_TOGGLE_KNOB_MARGIN = 3  # px: the knob's gap from the track's ends


class ToggleSwitch(QAbstractButton):
    """A pill-shaped on/off toggle switch, drawn in place of a checkbox.

    The auto-segmentation control: a rounded track with a sliding knob.
    Checked = the knob sits right on the accent-coloured track; unchecked =
    the knob sits left on a neutral track. The whole widget is the hit area.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        """Build an unchecked toggle of the fixed switch size.

        Args:
            parent: the optional parent widget.
        """
        super().__init__(parent)
        self.setCheckable(True)
        self.setFixedSize(_TOGGLE_WIDTH, _TOGGLE_HEIGHT)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setObjectName("toggleSwitch")

    def hitButton(self, pos: QPoint) -> bool:
        """The whole switch is the hit area (there is no separate indicator)."""
        return self.rect().contains(pos)

    def paintEvent(self, _event: QPaintEvent) -> None:
        """Draw the track and the sliding knob in the resolved stop's inks."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        theme = resolveTheme(self.palette())
        width = float(self.width())
        height = float(self.height())
        # Track: a rounded pill filling the widget.
        track = QRectF(0.5, 0.5, width - 1.0, height - 1.0)
        radius = track.height() / 2.0
        painter.setPen(Qt.PenStyle.NoPen)
        trackColor = (
            theme.semantic.primary.foreground
            if self.isChecked()
            else theme.semantic.secondary.foreground
        )
        painter.setBrush(trackColor)
        painter.drawRoundedRect(track, radius, radius)
        # Knob: a circle sliding between the track's ends.
        knob = height - 2.0 * _TOGGLE_KNOB_MARGIN
        knobY = (height - knob) / 2.0
        if self.isChecked():
            knobX = width - _TOGGLE_KNOB_MARGIN - knob
        else:
            knobX = float(_TOGGLE_KNOB_MARGIN)
        painter.setBrush(theme.proofread.toggleKnob)
        painter.drawEllipse(QPointF(knobX + knob / 2.0, knobY + knob / 2.0), knob / 2.0, knob / 2.0)


# ******************************************************************************
# Preview tuning for the phrase preview (spec §7: build-time tunable — the
# committed pins are structural): hit-test tolerances, the scroll step, the
# render-font scale, and the space-glyph geometry. The x tolerance is
# generous on purpose — the marker glyphs are thin bars and clicks arrive as
# integer pixels, so the hit zone around a gap's visual extent (or around a
# zero-length boundary) is widened well past the glyph itself; when dense
# scripts pack zones on top of each other, the nearest glyph wins
# (:meth:`PhrasePreviewWidget.tokenAt`).
_TOKEN_HIT_X_TOLERANCE = 12  # px: a gap hits within its zone ± this
_TOKEN_Y_TOLERANCE = 6  # px: a click's y must be within this of a line's band
_WHEEL_SCROLL_DIVISOR = 3  # angleDelta units per px of horizontal scroll
_PREVIEW_FONT_SCALE = 1.7  # the preview run renders at this multiple of the editor font
_GOLDEN_RATIO = (1.0 + 5.0**0.5) / 2  # the panel's display height anchors to this multiple
_GLYPH_V_INSET = 3  # px: the space glyph's inset from the line band's top/bottom
_GLYPH_MIN_WIDTH = 6  # px: kept for the _drawSpaceGlyph signature; width sizes no shape
_GLYPH_DOT_RADIUS = 2.5  # px: the locked-space dot's radius


# ******************************************************************************
def _drawSpaceGlyph(
    painter: QPainter,
    kind: SpaceTokenKind,
    on: bool,
    center: QPointF,
    height: float,
    width: float,
    theme: ThemeTokens,
    color: QColor | None = None,
) -> None:
    """Draw one space kind's marker glyph centred on *center*.

    The glyphs read at a glance: LOCKED a small orange dot, INSERTED on
    (accepted) a green solid vertical line, INSERTED off (rejected) a red
    dashed vertical line. Both inserted bars carry **rounded caps**, and the
    cap's outward reach (``width / 2`` past each endpoint) is compensated by
    insetting the drawn ends, so the two bars share the same visual extent:
    *height* is the glyph's vertical extent — the lines draw at
    ``center.x()`` across it; *width* no longer sizes any shape (the lines are
    vertical at the centre) and is kept for the legend's fixed glyph; the
    LOCKED dot ignores both and draws at a fixed radius.

    Args:
        painter: the painter to draw with.
        kind: the space kind whose shape to draw.
        on: the inserted marker's state — True the accepted green line, False
            the rejected red line; LOCKED ignores it.
        center: the glyph's centre point.
        height: the glyph's vertical extent in pixels.
        width: the glyph's horizontal extent in pixels (unused by the shapes).
        theme: the resolved theme stop the marker colours come from.
        color: an explicit foreground override — the armed marker's glyph
            paints in the primary role instead of its kind's colour. The
            shape never changes.
    """
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    if kind is SpaceTokenKind.LOCKED:
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color if color is not None else theme.semantic.warning.foreground)
        painter.drawEllipse(center, _GLYPH_DOT_RADIUS, _GLYPH_DOT_RADIUS)
    elif on:  # INSERTED, accepted: a green solid line, rounded caps
        # The drawn ends are inset by half the pen width so the round cap's
        # reach lands the bar's visual extent exactly on *height* — the same
        # extent the red bar paints at.
        barWidth = 4.0
        pen = QPen(color if color is not None else theme.semantic.success.foreground, barWidth)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        half = max(0.5, (height - barWidth) / 2)
        painter.drawLine(
            QPointF(center.x(), center.y() - half),
            QPointF(center.x(), center.y() + half),
        )
    else:  # INSERTED, rejected: a red dashed line, rounded caps
        barWidth = 2.0
        pen = QPen(color if color is not None else theme.semantic.danger.foreground, barWidth)
        pen.setStyle(Qt.PenStyle.DashLine)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        half = max(0.5, (height - barWidth) / 2)
        painter.drawLine(
            QPointF(center.x(), center.y() - half),
            QPointF(center.x(), center.y() + half),
        )


# ******************************************************************************
class PhrasePreviewWidget(QWidget):
    """The phrase's proofreading preview: one shaped text run.

    The preview is a single-block :class:`QTextDocument` whose block's
    ``layout()`` *is* the one ``QTextLayout`` run (spec §7): the whole
    phrase shapes as one centred run, wrapping at word boundaries when the
    widget is too narrow. A word wider than the widget stays on one
    overflowing line — the horizontal-scroll fallback covers it.

    The widget follows the editor font: :meth:`setFont` and the Qt font
    cascade (``QEvent.Type.FontChange``) both re-lay out the run, because
    font metrics drive wrapping, centring, and marker positions. The
    document margin is zeroed so the wrap width equals the widget width
    and layout-local coordinates map straight onto widget coordinates
    (hit-testing).
    """

    tokenToggled = Signal(int)
    tokenArmRequested = Signal(object)  # int | None: the hit gap index, or None
    tokenDisarmRequested = Signal()
    boundaryStep = Signal(int)  # -1 visual left, +1 visual right
    wordDoubleClicked = Signal(int, int, str)  # the hit word run's (start, end, text)

    def __init__(self, parent: QWidget | None = None) -> None:
        """Build an empty preview.

        Args:
            parent: the optional parent widget.
        """
        super().__init__(parent)
        self.setObjectName("phrasePreview")
        self._text = ""
        self._gapSpans: list[GapSpan] = []
        self._unknownSpans: list[tuple[int, int]] = []
        self._borderState: _PreviewBorderState = _PreviewBorderState.PLAIN
        self._currentSpan: tuple[int, int] | None = None
        self._armedGap: int | None = None
        self._scrollOffset = 0
        self._doc = QTextDocument(self)
        options = QTextOption(Qt.AlignmentFlag.AlignHCenter)
        options.setWrapMode(QTextOption.WrapMode.WordWrap)
        self._doc.setDefaultTextOption(options)
        self._doc.setDocumentMargin(0.0)
        self._applyFont()

    # ------------------------------------------------------------------ state

    def setRender(
        self,
        text: str,
        gapSpans: Sequence[GapSpan],
        unknownSpans: Sequence[tuple[int, int]],
    ) -> None:
        """Render *text* as the phrase's preview.

        Args:
            text: the rendered phrase text.
            gapSpans: one :class:`GapSpan` per gap in the rendered text — a
                rendering gap's whitespace span (``start < end``); an off gap
                is zero-length at its boundary (``start == end``). Each span's
                ``kind`` drives the marker shape drawn for the gap.
            unknownSpans: the character spans of the unknown words; each gets a
                wavy spell-check underline in the danger role's foreground.
        """
        self._text = text
        self._gapSpans = list(gapSpans)
        self._unknownSpans = list(unknownSpans)
        self._doc.setPlainText(text)
        if self._unknownSpans:
            fmt = QTextCharFormat()
            fmt.setUnderlineStyle(QTextCharFormat.UnderlineStyle.SpellCheckUnderline)
            fmt.setUnderlineColor(resolveTheme(self.palette()).semantic.danger.foreground)
            for start, end in self._unknownSpans:
                if start == end or start < 0 or end > len(text):
                    continue
                c = QTextCursor(self._doc)
                c.setPosition(start)
                c.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
                c.mergeCharFormat(fmt)
        self._relayout()
        self.update()

    def setBorderStyle(self, state: _PreviewBorderState) -> None:
        """The panel's border state.

        The border is the phrase's computed outcome marker (it lives on the
        preview panel, not on the Original Text field): PLAIN draws the thin
        border, IN_PROGRESS the 2px warning, ACCEPTED the 2px success
        outline. The swap is paint-only — the frame draws inside the widget's
        rect — so it never reflows the form.

        Args:
            state: the border state to resolve per paint.
        """
        if self._borderState != state:
            self._borderState = state
            self.update()

    def setCurrentWordSpan(self, span: tuple[int, int] | None) -> None:
        """Mark the current review target's word run with the focus tint.

        The wash paints beneath the glyphs over the target's character span
        in the rendered text. Paint-only — the wash resolves from the theme
        per paint, so a palette swap re-colours it with no re-shape.

        Args:
            span: the target's ``(start, end)`` character span in the
                rendered text, or ``None`` for no target.
        """
        self._currentSpan = span
        self.update()

    def setArmedGap(self, index: int | None) -> None:
        """Arm (or disarm) the gap whose marker is highlighted.

        Arming gives the preview keyboard focus (StrongFocus) so the step
        keys reach it; disarming restores NoFocus and drops focus (an
        already-focused preview would otherwise keep keyboard focus even
        with NoFocus). The highlight is paint-only; a no-change call is
        silent (it must not re-trigger FocusOut on disarm).

        Args:
            index: the armed gap's index, or ``None`` to disarm.
        """
        if self._armedGap == index:
            return
        self._armedGap = index
        if index is not None:
            self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            self.setFocus()
        else:
            self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self.clearFocus()
        self.update()

    def renderedText(self) -> str:
        """The text last passed to :meth:`setRender`."""
        return self._text

    def unknownSpans(self) -> list[tuple[int, int]]:
        """The unknown-word spans last passed to :meth:`setRender`."""
        return list(self._unknownSpans)

    def currentWordSpan(self) -> tuple[int, int] | None:
        """The current review target's span last passed to :meth:`setCurrentWordSpan`
        (test surface)."""
        return self._currentSpan

    def gapSpans(self) -> list[GapSpan]:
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
        span = self._gapSpans[gapIndex]
        cursor = layout.lineForTextPosition(span.start)
        if cursor is None or not cursor.isValid():
            return QPointF(0.0, 0.0)
        # The glyph centres on the gap: across its rendered whitespace when the
        # gap renders, at the merge boundary when it is off.
        x1, _y1 = cast("tuple[float, float]", cursor.cursorToX(span.start))
        if span.start < span.end:
            x2, _y2 = cast("tuple[float, float]", cursor.cursorToX(span.end))
            x = (x1 + x2) / 2
        else:
            x = x1
        y = cursor.position().y() + cursor.height() / 2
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
        """Follow the Qt font cascade and palette changes.

        A font change re-lays out the run; a palette change re-applies the
        render so the unknown-word underline re-resolves from the new
        palette (the per-paint colours — surface, border, markers — track it
        on their own), and repaints.
        """
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:
            self._applyFont()
        elif event.type() == QEvent.Type.PaletteChange:
            self.setRender(self._text, self._gapSpans, self._unknownSpans)

    def focusOutEvent(self, event: QFocusEvent) -> None:
        """Losing focus while armed ends the boundary mode (spec §2.1).

        Qt delivers focus events here — ``changeEvent`` receives only the
        font/palette/activation family and **never** ``FocusOut`` (probed on
        PySide6 6.12: a FocusOut event routes to this method, not to
        ``changeEvent``). Arming gives the preview keyboard focus
        (StrongFocus), so any focus move (Tab, a click on a dialog control)
        must drop the arm — a stale arm would otherwise survive navigation
        and step a boundary in a phrase the user never armed.

        Args:
            event: the focus-out event.
        """
        super().focusOutEvent(event)
        if self._armedGap is not None:
            self.tokenDisarmRequested.emit()

    def _renderFont(self) -> QFont:
        """The document's render font: the widget font scaled up for the preview.

        Returns:
            A copy of the widget's font at :data:`_PREVIEW_FONT_SCALE` times
            its size (point or pixel), so the preview run reads larger than the
            editor while the widget's own font stays the editor's base.
        """
        base = self.font()
        scaled = QFont(base)
        if base.pointSizeF() > 0:
            scaled.setPointSizeF(base.pointSizeF() * _PREVIEW_FONT_SCALE)
        elif base.pixelSize() > 0:
            scaled.setPixelSize(max(1, round(base.pixelSize() * _PREVIEW_FONT_SCALE)))
        return scaled

    def _applyFont(self) -> None:
        """Push the scaled render font into the document, guard a
        golden-ratio-tall panel, and re-lay out."""
        renderFont = self._renderFont()
        self._doc.setDefaultFont(renderFont)
        self._relayout()
        self.setMinimumHeight(round(_GOLDEN_RATIO * QFontMetrics(renderFont).height()))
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
        """Left press: Ctrl arms the hit painted marker, a plain click while
        armed disarms (swallowing the toggle), otherwise it toggles the hit
        marker."""
        if event.button() == Qt.MouseButton.LeftButton:
            ctrl = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
            index = self.tokenAt(event.position().toPoint())
            if ctrl:
                self.tokenArmRequested.emit(index)
                event.accept()
                return
            if self._armedGap is not None:
                self.tokenDisarmRequested.emit()
                event.accept()
                return
            if index is not None:
                self.tokenToggled.emit(index)
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        """Double-click: select the word run under the point for known-word
        editing — unless it lands in a painted gap marker's hit zone (marker
        territory stays a marker gesture). Does not
        call ``super()`` for the left button: the default forwards the
        ``MouseButtonDblClick`` event into ``mousePressEvent``, which would
        re-toggle the marker (probed on PySide6 6.12).

        While armed, a double-click carries two effects: the press takes the
        plain-click disarm path (the toggle is swallowed) and the trailing
        double-click then selects the word — the gesture has moved from the
        marker to the word, and the resulting state (arm cleared, word
        selected) is coherent.
        """
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.position().toPoint()
            if self.tokenAt(pos) is None:  # not painted-marker territory
                run = self.wordAt(pos)
                if run is not None:
                    self.wordDoubleClicked.emit(*run)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        """While armed: Left/Right step the boundary in the visual direction,
        Esc disarms, and Return/Enter accepts the moved position and disarms —
        the gesture ends here, so the key never propagates to the dialog's
        Enter-to-advance path (the autoDefault Accept Phrase button). The
        step keys and Esc take unmodified presses only; Enter mirrors
        QDialog's own condition (plain, or the keypad modifier). Everything
        else passes through."""
        if self._armedGap is not None:
            key = event.key()
            mods = event.modifiers()
            plain = mods == Qt.KeyboardModifier.NoModifier
            if plain and key == Qt.Key.Key_Left:
                self.boundaryStep.emit(-1)
                event.accept()
                return
            if plain and key == Qt.Key.Key_Right:
                self.boundaryStep.emit(1)
                event.accept()
                return
            if plain and key == Qt.Key.Key_Escape:
                self.tokenDisarmRequested.emit()
                event.accept()
                return
            if (key == Qt.Key.Key_Return and plain) or (
                key == Qt.Key.Key_Enter
                and (plain or bool(mods & Qt.KeyboardModifier.KeypadModifier))
            ):
                self.tokenDisarmRequested.emit()
                event.accept()
                return
        super().keyPressEvent(event)

    def tokenAt(self, pos: QPoint) -> int | None:
        """The gap index whose marker covers widget point *pos*.

        Args:
            pos: the point in widget coordinates.

        Returns:
            the gap index, or ``None`` when no marker covers *pos*. The hit
            zone is direction-independent — RTL text runs right-to-left, so a
            rendered span's end x is smaller than its start x — and spans the
            gap's visual extent (``min..max`` of the two ends' x) ± the x
            tolerance; a zero-length (off) gap hits around its boundary x ±
            the same tolerance. The y band is the gap's line ± the y
            tolerance, so a click a few pixels off the line still lands. When
            several zones cover the point — dense scripts pack boundaries
            closer than their zones — the zone whose glyph centre is nearest
            the click wins, never the first index that happens to cover it.
            Every gap is reported — the hit test covers exactly the painted
            markers, which is every existing gap (spec §2); inertness has one
            owner, the dialog: locked gaps (an original space is never
            removable).
        """
        layout = self._doc.firstBlock().layout()
        if layout is None:
            return None
        clickX = float(pos.x()) + self._scrollOffset
        clickY = float(pos.y())
        best: int | None = None
        bestCentreDist = float("inf")
        for gapIndex in range(len(self._gapSpans)):
            span = self._gapSpans[gapIndex]
            start, end = span.start, span.end
            cursor = layout.lineForTextPosition(start)
            if cursor is None or not cursor.isValid():
                continue
            lineY = cursor.position().y()
            if not (
                lineY - _TOKEN_Y_TOLERANCE <= clickY <= lineY + cursor.height() + _TOKEN_Y_TOLERANCE
            ):
                continue
            x1, _y1 = cast("tuple[float, float]", cursor.cursorToX(start))
            if start < end:
                x2, _y2 = cast("tuple[float, float]", cursor.cursorToX(end))
            else:
                x2 = x1
            # The visual extent is direction-independent: in RTL text the
            # span's end x is smaller than its start x, so an interval built
            # as [start..end] would be inverted — empty for any span wider
            # than twice the tolerance — while min..max always brackets it.
            lo = min(x1, x2)
            hi = max(x1, x2)
            if not lo - _TOKEN_HIT_X_TOLERANCE <= clickX <= hi + _TOKEN_HIT_X_TOLERANCE:
                continue
            centreDist = abs(clickX - (lo + hi) / 2.0)
            if centreDist < bestCentreDist:
                bestCentreDist = centreDist
                best = gapIndex
        return best

    def stepEdgeChar(self, gapIndex: int, direction: int) -> int | None:
        """The logical position in the rendered text of the character the armed
        boundary swaps with when stepping *direction* (-1 left, +1 right).

        The boundary's visual extent is the gap span's ``min..max`` of the
        two ends' ``cursorToX`` (RTL-safe). The two flanking characters — the
        one ending at the gap's start (logical ``start - 1``, touching the
        boundary at ``x1``) and the one starting at the gap's end (logical
        ``end``, touching at ``x2``) — are read off the layout; the one whose
        span touches the edge the boundary moves toward crosses over.
        ``None`` when the layout cannot answer (no layout, an off gap, an
        out-of-range index, or the flanking character does not exist).

        Args:
            gapIndex: the armed gap's index.
            direction: -1 (visual left) or +1 (visual right).

        Returns:
            the crossing character's logical position in the rendered text,
            or ``None`` when no character can cross.
        """
        if not 0 <= gapIndex < len(self._gapSpans):
            return None
        span = self._gapSpans[gapIndex]
        if span.start == span.end:
            return None  # off gap: no whitespace to step
        layout = self._doc.firstBlock().layout()
        if layout is None:
            return None
        # Single-line assumption: both ends are read off the line containing
        # ``span.start``. A gap straddling a wrap point (its ``end`` on the
        # following line) would clamp ``cursorToX(span.end)`` to this line
        # and misplace the crossing — narrow reachability (a one-space gap
        # must land exactly on a wrap point, and phrases are short), noted
        # rather than engineered around.
        line = layout.lineForTextPosition(span.start)
        if line is None or not line.isValid():
            return None
        x1, _ = cast("tuple[float, float]", line.cursorToX(span.start))
        x2, _ = cast("tuple[float, float]", line.cursorToX(span.end))
        # pA touches the boundary at x1, pB at x2; the boundary moves toward lo
        # (left) or hi (right), and the character touching that edge crosses.
        if direction < 0:
            pos = span.start - 1 if x1 <= x2 else span.end
        else:
            pos = span.start - 1 if x1 >= x2 else span.end
        if not 0 <= pos < len(self._text):
            return None
        return pos

    def wordAt(self, pos: QPoint) -> tuple[int, int, str] | None:
        """The word run whose visual extent covers widget point *pos*.

        Args:
            pos: the point in widget coordinates.

        Returns:
            the run's ``(start, end, text)`` in the rendered text, or ``None``
            when no run covers *pos*. The zone is direction-independent (the
            ``tokenAt`` idiom): ``min..max`` of the run's two ends' x ± the x
            tolerance, the line ± the y tolerance; when several zones cover
            the point, the nearest run centre wins.
        """
        layout = self._doc.firstBlock().layout()
        if layout is None:
            return None
        clickX = float(pos.x()) + self._scrollOffset
        clickY = float(pos.y())
        best: tuple[int, int, str] | None = None
        bestCentreDist = float("inf")
        for start, end, runText in renderedWordRuns(self._text):
            line = layout.lineForTextPosition(start)
            if line is None or not line.isValid():
                continue
            lineY = line.position().y()
            if not (
                lineY - _TOKEN_Y_TOLERANCE <= clickY <= lineY + line.height() + _TOKEN_Y_TOLERANCE
            ):
                continue
            x1, _ = cast("tuple[float, float]", line.cursorToX(start))
            x2, _ = cast("tuple[float, float]", line.cursorToX(end))
            lo, hi = min(x1, x2), max(x1, x2)
            if not lo - _TOKEN_HIT_X_TOLERANCE <= clickX <= hi + _TOKEN_HIT_X_TOLERANCE:
                continue
            centreDist = abs(clickX - (lo + hi) / 2.0)
            if centreDist < bestCentreDist:
                bestCentreDist = centreDist
                best = (start, end, runText)
        return best

    def wheelEvent(self, event: QWheelEvent) -> None:
        """Scroll the run horizontally when a line overflows the width.

        A zero delta carries no scroll direction: it passes through to the
        base handler rather than nudging the offset — the step floor would
        otherwise invent a 1px move from a directionless event.
        """
        delta = event.angleDelta().y()
        if delta == 0 or self._maxScrollOffset() <= 0:
            super().wheelEvent(event)
            return
        step = max(1, abs(delta) // _WHEEL_SCROLL_DIVISOR)
        if delta < 0:
            self._scrollOffset = min(self._maxScrollOffset(), self._scrollOffset + step)
        else:
            self._scrollOffset = max(0, self._scrollOffset - step)
        self.update()
        event.accept()

    # --------------------------------------------------------------- painting

    def paintEvent(self, _event: QPaintEvent) -> None:
        """Draw the surface, then the run: the gap markers, then the text.

        The surface is the input-surface contract the main editor shares:
        the palette's ``Base`` role carries the panel, with the stop's
        visible border around it (the Original Text field reads as the
        recessed read-only one). The run's ink is the stop's ``ink`` token
        — the main editor's main-script ink. The frame paints on the
        widget's outermost pixels as a fillRect frame — crisp at any scroll
        offset.

        The zero-margin, single-block document places the run at the origin,
        so the layout draws at ``(0, 0)`` shifted left by the horizontal
        scroll offset; the markers follow the same shift. The colours
        resolve from the widget's palette per paint (the overlay's
        precedent — no paint hook), so a palette change repoints the
        surface on the next repaint.
        """
        theme = resolveTheme(self.palette())
        painter = QPainter(self)
        rect = self.rect()
        painter.fillRect(rect, self.palette().color(QPalette.ColorRole.Base))
        # The border, resolved per paint from the border state: ACCEPTED the
        # 2px success outline, IN_PROGRESS the 2px warning, PLAIN the thin
        # border. Paint-only — the frame draws inside the widget's rect, so
        # the swap never reflows the form.
        if self._borderState is _PreviewBorderState.ACCEPTED:
            border = theme.semantic.success.foreground
            thickness = 2
        elif self._borderState is _PreviewBorderState.IN_PROGRESS:
            border = theme.semantic.warning.foreground
            thickness = 2
        else:
            border = theme.proofread.previewBorder
            thickness = 1
        width, height = rect.width(), rect.height()
        painter.fillRect(0, 0, width, thickness, border)
        painter.fillRect(0, height - thickness, width, thickness, border)
        painter.fillRect(0, 0, thickness, height, border)
        painter.fillRect(width - thickness, 0, thickness, height, border)
        offset = QPointF(-float(self._scrollOffset), 0.0)
        y = 0.0
        block = self._doc.firstBlock()
        while block.isValid():
            layout = block.layout()
            if layout is not None:
                self._paintCurrentTint(painter, layout, y, offset)
                self._paintGapMarkers(painter, layout, y, offset)
                # ``QTextLayout.draw`` paints the run in the painter's current
                # pen colour, so reset it to the stop's ink — the main editor's
                # main-script ink — the last space glyph may have left the pen
                # as ``NoPen`` (the locked dot) or a kind colour, which would
                # swallow or tint the text.
                painter.setPen(QPen(theme.ink))
                layout.draw(painter, QPointF(0.0, y) + offset)
                y += layout.boundingRect().height()
            block = block.next()

    def _paintCurrentTint(
        self, painter: QPainter, layout: QTextLayout, y: float, offset: QPointF
    ) -> None:
        """Paint the current target's wash: one rect per line the span touches.

        The span's character range is intersected with each line's range
        (``QTextLine.textStart``; the next line's ``textStart`` is the
        boundary, the last line ends at the text length — ``textEnd`` is not
        in the stubs). The x extent is ``min..max`` of the line's
        ``cursorToX`` at the clipped ends (RTL-safe, the ``tokenAt`` idiom);
        the y band is the line's full height. The colour is the stop's
        ``currentWordTint``, resolved per paint.
        """
        if self._currentSpan is None:
            return
        start, end = self._currentSpan
        text = self._text
        theme = resolveTheme(self.palette())
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(theme.proofread.currentWordTint)
        lineCount = layout.lineCount()
        for i in range(lineCount):
            line = layout.lineAt(i)
            lineStart = line.textStart()
            lineEnd = layout.lineAt(i + 1).textStart() if i + 1 < lineCount else len(text)
            lo = max(start, lineStart)
            hi = min(end, lineEnd)
            if lo >= hi:
                continue
            x1, _ = cast("tuple[float, float]", line.cursorToX(lo))
            x2, _ = cast("tuple[float, float]", line.cursorToX(hi))
            rectX = min(x1, x2) + offset.x()
            rectW = abs(x2 - x1)
            painter.drawRect(QRectF(rectX, y + line.y(), rectW, line.height()))

    def _paintGapMarkers(
        self,
        painter: QPainter,
        layout: QTextLayout,
        y: float,
        offset: QPointF,
    ) -> None:
        """Draw each gap's space-kind glyph on this layout.

        The glyph reads by the gap's kind and state: LOCKED an orange dot,
        INSERTED on a green solid line, INSERTED off a red dashed line. The
        inserted marker's state is whether the gap's whitespace renders
        (``start < end``); LOCKED ignores it. Every existing gap draws its
        marker — existence is the only gate, there is no visual hiding
        (spec §2). The armed gap's glyph paints in the primary role's
        foreground instead of its kind's colour — the boundary-shift
        selection signal — and reverts on the repaint after disarming.

        Args:
            painter: the painter to draw with.
            layout: the block's layout (the line geometry source).
            y: the layout's top in widget coordinates.
            offset: the horizontal-scroll shift applied to the run.
        """
        theme = resolveTheme(self.palette())
        for gapIndex, span in enumerate(self._gapSpans):
            cursor = layout.lineForTextPosition(span.start)
            if cursor is None or not cursor.isValid():
                continue
            x1, _lineY = cast("tuple[float, float]", cursor.cursorToX(span.start))
            bandTop = y + cursor.position().y()
            bandHeight = cursor.height()
            if span.start < span.end:
                x2, _lineY2 = cast("tuple[float, float]", cursor.cursorToX(span.end))
                centerX = (x1 + x2) / 2
                glyphWidth = max(x2 - x1, float(_GLYPH_MIN_WIDTH))
            else:
                centerX = x1
                glyphWidth = float(_GLYPH_MIN_WIDTH)
            centerY = bandTop + bandHeight / 2
            glyphHeight = max(1.0, bandHeight - 2 * _GLYPH_V_INSET)
            _drawSpaceGlyph(
                painter,
                span.kind,
                span.start < span.end,
                QPointF(centerX + offset.x(), centerY),
                glyphHeight,
                glyphWidth,
                theme,
                # The armed marker's glyph paints in the primary role — the
                # "this boundary is selected" signal — and reverts to its
                # kind's colour on the repaint after disarming.
                theme.semantic.primary.foreground if gapIndex == self._armedGap else None,
            )


# ******************************************************************************
class _LegendGlyph(QWidget):
    """A small custom-painted glyph showing one space marker's shape.

    The legend pairs each glyph with its label so the three markers read
    at a glance, mirroring the shapes the preview paints over the gaps.
    """

    def __init__(self, kind: SpaceTokenKind, on: bool, parent: QWidget | None = None) -> None:
        """Build a glyph for *kind* in the *on* inserted state.

        Args:
            kind: the space kind whose shape to draw.
            on: the inserted marker's state — True the accepted green line,
                False the rejected red line; LOCKED ignores it.
            parent: the optional parent widget.
        """
        super().__init__(parent)
        self._kind = kind
        self._on = on
        # 12 px wide (was 18): the marker shape is thin (~4 px) and centred, so
        # the box's dead padding is the larger half of the text-to-marker gap —
        # narrowing it (paired with the legend row's 1 px spacing) halves the
        # visible gap. The height stays 18; the row's height is label-driven.
        self.setFixedSize(12, 18)

    def paintEvent(self, _event: QPaintEvent) -> None:
        """Paint the kind's glyph centred in the widget."""
        painter = QPainter(self)
        _drawSpaceGlyph(
            painter,
            self._kind,
            self._on,
            QPointF(self.width() / 2, self.height() / 2),
            float(self.height()) - 2 * _GLYPH_V_INSET,
            8.0,
            resolveTheme(self.palette()),
        )


# ******************************************************************************
@dataclass
class ProofreadPhrase:
    """One phrase's editable state, kept intact across navigation.

    The working-copy model (spec §3): the phrase carries a **working copy** —
    what the Preview renders and the spell checker edits — seeded from the
    original verbatim and reshaped by segmentation and spell review. The
    segmentation baseline is narrowed to the Word-revert restore source.

    Attributes:
        original: the phrase's text as loaded, verbatim. Revert re-seeds from it.
        workingWords: the working copy's word tokens, corrections applied —
            what the preview renders and the spell checker reads.
        gaps: the working copy's space tokens (LOCKED / INSERTED, each on/off).
        segmentedWords: the Word-revert restore source — the words as the
            current segmentation last produced them, before corrections applied
            since; re-derived at every segmentation change — landing and
            Revert rebuild it (``_rebuildSegmentation``); Clear and
            Re-segment reshape it in place.
        accepted: whether this phrase's outcome is finalised for the output.
        wordIndex: the current word's index into the unknown-word list.
    """

    original: str
    workingWords: list[str]
    gaps: list[SpaceToken]
    segmentedWords: list[str]
    accepted: bool = False
    wordIndex: int = 0


# ******************************************************************************
# Dialog tuning: the legend's text renders at this fraction of the dialog's
# font — the three descriptions beside the marker glyphs read as quiet
# chrome. The pins reference the constant, never the value: tweak here.
_LEGEND_FONT_SCALE = 0.8


# ******************************************************************************
@dataclass(frozen=True)
class _KnownTarget:
    """A selected known word's review target (spec §3).

    The target is identified by its covered word-token indices — stable
    through spell edits (a spell edit never changes the token structure) —
    so its commit reads rendered coordinates regardless of corrections
    already applied (Review Focus 3).

    Attributes:
        covered: the covered word-token indices, in token order.
        word: the run's text at selection — the word's canonical form for
            this edit session (the revert pill and the suggestion keys).
        values: the covered tokens' values at selection — Word-revert
            restores them per token.
    """

    covered: tuple[int, ...]
    word: str
    values: tuple[str, ...]


# ******************************************************************************
class ProofreadDialog(QDialog):
    """The phrase-centric, two-step proofreading dialog (str-in, str-out).

    The dialog takes a plain :class:`~collections.abc.Sequence` of phrase
    texts and produces one output text per input phrase (:meth:`results`) —
    it never sees document positions. Applying the output to a document is
    the host's job.

    Each phrase is reviewed in two steps: **segmentation** (the preview's space
    tokens decide where words split) and then **dictionary-based word
    correction** (the unknown words of the *segmented* text — Model A: the list
    is stable across spell edits; a space toggle re-derives it and resets the
    spell layer). The dialog talks only to its :class:`ProofreadHost` seam —
    never to the engine or a document.

    The layout is all box layouts (spec §7), left-to-right throughout: the
    dialog resolves LTR even under an RTL parent (a QDialog does not
    inherit a parent's direction), the Spell Check form group flows
    left-to-right with every row inside, the Manual Edit box pins
    absolute-left alignment so script text lands physically left, the
    Original Text field centers its text, and the Accept Phrase button
    rides the Segmentation group's legend row — whose text renders at
    :data:`_LEGEND_FONT_SCALE` of the app/UI font. The dialog splits its
    fonts: the base font is the app/UI font (every chrome widget inherits
    it), and the content surfaces — the preview, the Original field, the
    pills, the Manual Edit box — carry an explicit editor font, captured
    from the parent at creation and re-pushed by :meth:`applyEditorFont`
    on live editor font changes; nothing hard-codes a font.
    """

    #: Emitted with the current phrase index each time a phrase is shown
    #: (initial display, Prev/Next, and Accept Phrase's advance).
    phraseShown = Signal(int)

    def __init__(
        self,
        items: Sequence[str],
        host: ProofreadHost,
        parent: QWidget | None = None,
        contexts: Sequence[tuple[str, str]] | None = None,
        *,
        positions: Sequence[str] | None = None,
        commitOnAccept: bool = False,
        editorFont: QFont | None = None,
    ) -> None:
        """Build the dialog over *items*.

        Args:
            items: the original phrase texts, in document order; the dialog
                never sees document positions. An empty sequence opens
                gracefully (Review Focus 1): no phrases, nav and Commit
                disabled.
            host: the separation-plane instance, required — the dialog
                reviews through it (splitting, lookups, suggestions, learn).
            parent: the optional parent widget — the editor. When given,
                the dialog captures the parent's font for its content
                surfaces (the chrome takes the app font); parentless, the
                content falls back to the app font too.
            editorFont: optional editor font override for the content
                surfaces (the preview, the Original field, the Word revert
                pill, the suggestion pills, the Manual Edit box). When
                given, it wins over the parent's font — the widget uses it
                to keep the two-font split when it parents the dialog to a
                sibling of the editor (a sibling, so the editor can be
                disabled while the dialog stays usable). ``None`` (the
                default) keeps the historic capture: the parent's font, or
                the app font when parentless.
            contexts: optional per-phrase ``(prefix, postfix)`` context
                snippets, positionally parallel to *items* — the words
                surrounding each phrase in its document, computed by the
                widget (which holds the spans) and passed as plain text. The
                Original field greys the snippets around the phrase. A missing
                or short sequence leaves every side empty (phrase-only, the
                historic render); each side is independently optional.
            positions: optional per-phrase location labels (e.g. ``"2:5"``
                — one-based row and column), positionally parallel to
                *items*, computed by the widget from its document spans. The
                Original Text label appends the current phrase's label in
                brackets (``Original Text [2:5]``); a missing or short
                sequence leaves the plain ``Original Text:`` label.
            commitOnAccept: the word trigger's commit mode — Accept Phrase
                commits: it sets the flag and closes the dialog Accepted (the
                host writes the reviewed changes from :meth:`results`), and
                Commit All stays disabled because it is redundant. The
                default (the document trigger) keeps the historic flow:
                Accept Phrase advances and Commit All commits.
        """
        super().__init__(parent)
        self.setWindowTitle("Proofread Text")
        # Font split: the dialog's base font is the app/UI font — every
        # chrome widget (the labels, the buttons, the legend, the toggle)
        # inherits it — while the content surfaces (the preview, the
        # Original field, the Word revert pill, the suggestion pills, the
        # Manual Edit box) carry an explicit editor font instead: captured
        # from the parent (the editor) at creation — the app font when
        # parentless — and re-pushed by :meth:`applyEditorFont` on live
        # editor font changes. An explicit font on a child survives the
        # parent's font propagation (probed on Qt 6.12), which is the
        # mechanism the split rides. An explicit *editorFont* argument wins
        # over the parent's font (the widget parents the dialog to a
        # sibling of the editor, so the editor's font is passed in).
        if editorFont is not None:
            self._editorFont = QFont(editorFont)
        else:
            self._editorFont = parent.font() if parent is not None else QApplication.font()
        self.setFont(QApplication.font())
        self.host = host
        self._commitOnAccept = commitOnAccept
        self._phraseStates: list[ProofreadPhrase] = [
            self._buildState(original) for original in items
        ]
        # Pad (or trim) the context snippets to one per phrase; a missing side
        # is the empty string, so a short sequence degrades to phrase-only.
        given = list(contexts) if contexts is not None else []
        self._contexts: list[tuple[str, str]] = [
            given[i] if i < len(given) else ("", "") for i in range(len(items))
        ]
        givenPositions = list(positions) if positions is not None else []
        self._positions: list[str] = [
            givenPositions[i] if i < len(givenPositions) else "" for i in range(len(items))
        ]
        self._currentIndex = 0
        self._unknownRuns: list[tuple[int, int, str]] = []
        # The covered word-token indices per unknown run, captured at
        # derivation (parallel to ``_unknownRuns``): spell edits never change
        # the token count, order, or gaps, so the indices stay valid across
        # them — re-walking at use time would read a stale span (a correction
        # shifts the tokens it precedes).
        self._unknownRunTokens: list[list[int]] = []
        self._settingBox = False
        self._wordPillSelected = False
        self._armedGap: int | None = None
        self._knownTarget: _KnownTarget | None = None
        self._buildUi()
        self._showPhrase()

    # ----------------------------------------------------------------- events

    def changeEvent(self, event: QEvent) -> None:
        """Keep the Original field's palette and the legend's scaled text in step.

        The field masks ``Base``/``Text`` (its scheme rides the palette), and
        a parent palette change that alters *only* ``Base`` never reaches a
        masked child (probed on Qt 6.12: the field's resolved palette is
        unchanged, so Qt sends no event) — the very role ``resolveTheme``
        reads. The dialog always receives its own ``PaletteChange``, so this
        push covers the masked-role blind spot; the field's own
        ``changeEvent`` handler covers the propagated changes (equal-value
        checks keep the overlap silent). No other widget needs a push: the
        pills, the preview, and the legend glyphs mask nothing and resolve
        per paint, so the propagated repaint carries them (probed on Qt
        6.12: an app-level ``setPalette`` swap leaves no widget in the
        dialog's tree stale — every one receives its ``PaletteChange``
        followed by a repaint).

        The legend's text labels carry an explicit scaled font, and an
        explicit font on a child survives the parent's font propagation
        (probed on Qt 6.12), so every ``FontChange`` re-scales them through
        :meth:`_applyLegendFonts` — the dialog receives its own event when
        its font is set.

        Args:
            event: The event to handle.
        """
        if event.type() == QEvent.Type.PaletteChange and hasattr(self, "_originalEdit"):
            self._originalEdit._applyThemePalette()
        elif event.type() == QEvent.Type.FontChange and hasattr(self, "_legendLabels"):
            self._applyLegendFonts()
        super().changeEvent(event)

    def _applyLegendFonts(self) -> None:
        """Scale the legend's text labels to :data:`_LEGEND_FONT_SCALE` of the
        dialog's app/UI font (its base — the chrome's source).

        The point size rides the base font with a pixel-size fallback for
        pixel-based fonts (the preview's ``_renderFont`` idiom). An explicit
        font on a child survives the parent's propagation, so the re-scale
        runs here — called at build and on every ``FontChange``.
        """
        for label in self._legendLabels:
            base = self.font()
            scaled = QFont(base)
            if base.pointSizeF() > 0:
                scaled.setPointSizeF(base.pointSizeF() * _LEGEND_FONT_SCALE)
            elif base.pixelSize() > 0:
                scaled.setPixelSize(max(1, round(base.pixelSize() * _LEGEND_FONT_SCALE)))
            label.setFont(scaled)

    def applyEditorFont(self, font: QFont) -> None:
        """Push the editor font into the content surfaces.

        The font split: the dialog's base font is the app/UI font (the
        chrome inherits it), and the content surfaces — the preview, the
        Original field, the Word revert pill, every suggestion pill, and
        the Manual Edit box — carry an explicit editor font instead. The
        widget calls this on every live editor font change; at creation the
        constructor assigns the captured font widget-by-widget instead, so
        the row-height reservations measure against it.

        Args:
            font: The editor's font to apply to the content surfaces.
        """
        self._editorFont = QFont(font)
        self._preview.setFont(self._editorFont)
        self._originalEdit.setFont(self._editorFont)
        self._wordRevertButton.setFont(self._editorFont)
        self._manualEdit.setFont(self._editorFont)
        for pill in self._pills():
            pill.setFont(self._editorFont)

    # ------------------------------------------------------------------ state

    def _buildState(self, original: str) -> ProofreadPhrase:
        """Build one phrase's state from the host's segmentation outcome."""
        split = self.host.splitPhrase(original)
        words, gaps = alignTokens(original, split)
        return ProofreadPhrase(
            original=original,
            workingWords=list(words),
            gaps=gaps,
            segmentedWords=list(words),
        )

    def _rebuildSegmentation(self, state: ProofreadPhrase) -> None:
        """Re-derive *state*'s token structure from the live dictionary, in place.

        The segmentation structure is established — never snapshotted once —
        at every point that (re-)builds it: phrase entry (for an
        **unaccepted** phrase — an accepted phrase is kept intact on entry)
        and Revert. A word learned during the session mutates the shared
        dictionary (the engine's index delta keeps segmentation in sync), so
        the structure built at load can be stale by the time the user
        touches segmentation again; the rebuild re-runs :meth:`_buildState`
        over the phrase's unchanged original text and replaces the tokens —
        the fresh words/gaps become the new baseline (``segmentedWords``),
        and the working state and the word index reset with them. The
        ``accepted`` flag is never touched here: this method only re-derives
        the structure (Revert clears the flag itself; landing never touches
        an accepted phrase's flag).
        """
        fresh = self._buildState(state.original)
        state.workingWords = fresh.workingWords
        state.gaps = fresh.gaps
        state.segmentedWords = fresh.segmentedWords
        state.wordIndex = 0

    def itemCount(self) -> int:
        """The number of phrases in the dialog."""
        return len(self._phraseStates)

    def currentIndex(self) -> int:
        """The index of the phrase currently shown."""
        return self._currentIndex

    # ------------------------------------------------------------------- ui

    def _buildUi(self) -> None:
        """Lay out the dialog per spec §7 — all box layouts, pinned names."""
        root = QVBoxLayout(self)
        # Compact chrome: tight outer margins and spacing so the dialog does not
        # sprawl vertically (the row-height reservations below are independent
        # of these, so the anti-reflow pins hold).
        root.setContentsMargins(9, 6, 9, 6)
        root.setSpacing(4)

        # Nav bar: the phrase counter + Prev/Next (end-stop at each end).
        navBar = QHBoxLayout()
        self._phraseCounterLabel = QLabel(self)
        self._phraseCounterLabel.setObjectName("phraseCounterLabel")
        navBar.addWidget(self._phraseCounterLabel)
        navBar.addStretch()
        self._navPrev = QPushButton("Prev", self)
        self._navPrev.setObjectName("navPrev")
        self._navPrev.clicked.connect(self._prevPhrase)
        navBar.addWidget(self._navPrev)
        self._navNext = QPushButton("Next", self)
        self._navNext.setObjectName("navNext")
        self._navNext.clicked.connect(self._nextPhrase)
        navBar.addWidget(self._navNext)
        root.addLayout(navBar)

        # Original Text: the label with the read-only original text beneath it.
        originalSection = QVBoxLayout()
        originalSection.setContentsMargins(0, 0, 0, 0)
        originalSection.setSpacing(2)
        self._originalLabel = QLabel("Original Text:", self)
        self._originalLabel.setObjectName("originalLabel")
        originalSection.addWidget(self._originalLabel)
        self._originalEdit = _OriginalField(self)
        self._originalEdit.setReadOnly(True)
        # A content surface: the explicit editor font (the field's own
        # FontChange handler re-shapes the run with its metrics).
        self._originalEdit.setFont(self._editorFont)
        # Centered reads RTL/LTR agnostic, like the preview's run.
        self._originalEdit.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        # The read-only surface scheme per the reference: a grey-tinted
        # recessed field — the background/ink ride the palette and the thin
        # border is painted (no stylesheet), both resolved from the dialog's
        # stop. The outline is fixed — the accepted border lives on the
        # preview panel now, so no height reservation is needed here.
        originalSection.addWidget(self._originalEdit)
        # Revert and the auto-segmentation switch sit with the original field:
        # Revert re-seeds the working copy from the original (D8), and the
        # switch is the landing-time preference Revert and every unaccepted
        # landing read (D4) — so both belong beside the text they act on.
        originalActions = QHBoxLayout()
        originalActions.setContentsMargins(0, 0, 0, 0)
        originalActions.setSpacing(3)
        self._revertButton = QPushButton("Revert", self)
        self._revertButton.setObjectName("revertButton")
        self._revertButton.clicked.connect(self._revertPhrase)
        originalActions.addWidget(self._revertButton)
        originalActions.addStretch()
        originalActions.addWidget(QLabel("Auto-Segmentation:", self))
        self._autoSegCheck = ToggleSwitch(self)
        self._autoSegCheck.setObjectName("autoSegCheck")
        self._autoSegCheck.setChecked(True)  # default on; landing-time intent (D4)
        originalActions.addWidget(self._autoSegCheck)
        originalSection.addLayout(originalActions)
        root.addLayout(originalSection)

        # 1. Segmentation: the preview section — the 'Preview' label with the
        # segmentation ops (Re-segment, Clear) on its right, the one shaped
        # text run, and the legend — grouped under the step-1 label (the
        # stepper row is gone; the two group-box labels now carry the step
        # numbering).
        self._segmentGroup = QGroupBox("1. Segmentation", self)
        self._segmentGroup.setObjectName("segmentGroup")
        segLayout = QVBoxLayout()
        segLayout.setContentsMargins(8, 4, 8, 6)
        segLayout.setSpacing(3)
        self._segmentGroup.setLayout(segLayout)

        # Preview row: the 'Preview' label with the segmentation ops —
        # Re-segment and Clear — riding on the right end.
        previewRow = QHBoxLayout()
        previewRow.addWidget(QLabel("Preview", self._segmentGroup))
        previewRow.addStretch()
        self._resegmentButton = QPushButton("Re-segment", self._segmentGroup)
        self._resegmentButton.setObjectName("resegmentButton")
        self._resegmentButton.clicked.connect(self._resegmentPhrase)
        previewRow.addWidget(self._resegmentButton)
        self._clearButton = QPushButton("Clear", self._segmentGroup)
        self._clearButton.setObjectName("clearButton")
        self._clearButton.clicked.connect(self._clearPhrase)
        previewRow.addWidget(self._clearButton)
        segLayout.addLayout(previewRow)

        # Preview: the one shaped text run (takes the extra vertical space).
        # A content surface: the explicit editor font (the labels and the
        # buttons on this row are chrome — they keep the base).
        self._preview = PhrasePreviewWidget(self._segmentGroup)
        self._preview.setFont(self._editorFont)
        segLayout.addWidget(self._preview, 1)

        # Legend: one short line — a "Spaces:" prefix, then each word keeps its
        # own glyph marker (the shapes the preview paints over the gaps) —
        # with the Accept Phrase button riding the row's right end (a spacer
        # between). The legend's text renders at _LEGEND_FONT_SCALE of the
        # app/UI font (the dialog's base).
        legendRow = QHBoxLayout()
        # Tightened text-to-marker spacing: an explicit 1 px item spacing (a
        # nested row would otherwise follow the Segmentation group's 3 px) —
        # paired with the narrowed glyph box (_LegendGlyph) it halves the
        # visible gap between each label and its marker shape.
        legendRow.setSpacing(1)
        self._legendLabels: list[QLabel] = []
        prefix = QLabel("Spaces:", self._segmentGroup)
        self._legendLabels.append(prefix)
        legendRow.addWidget(prefix)
        for kind, on, text in (
            (SpaceTokenKind.LOCKED, True, "Original,"),
            (SpaceTokenKind.INSERTED, True, "On,"),
            (SpaceTokenKind.INSERTED, False, "Off,"),
        ):
            legendRow.addWidget(_LegendGlyph(kind, on, self._segmentGroup))
            label = QLabel(text, self._segmentGroup)
            self._legendLabels.append(label)
            legendRow.addWidget(label)
        legendRow.addStretch()
        # Accept Phrase rides the legend row's right end — moved here from the
        # Spell Check group's former full-width action row. It carries the
        # primary role's tonal tint (_PrimaryActionButton).
        self._acceptButton = _PrimaryActionButton("Accept Phrase", self._segmentGroup)
        self._acceptButton.setObjectName("acceptButton")
        self._acceptButton.clicked.connect(self._acceptPhrase)
        legendRow.addWidget(self._acceptButton)
        self._applyLegendFonts()
        segLayout.addLayout(legendRow)
        root.addWidget(self._segmentGroup)

        # 2. Spell Check: the word-review group — the current word as a revert
        # pill, the suggestion pills, and the Manual Edit / Learn row.
        # A form layout aligns the row labels ("Word:", "Suggestion(s):",
        # "Manual Edit:") in a column; the group flows left-to-right (the
        # dialog's own direction — a QDialog does not inherit an RTL parent's)
        # with the labels left and their fields right.
        self._unknownGroup = QGroupBox("2. Spell Check", self)
        self._unknownGroup.setObjectName("unknownGroup")
        formLayout = QFormLayout()
        # Compact chrome (see the root layout): tight margins and row spacing.
        # The group-box title is reserved by the style's contentsRect, so the
        # small top margin cannot collide with it.
        formLayout.setContentsMargins(8, 4, 8, 6)
        formLayout.setVerticalSpacing(3)
        self._unknownGroup.setLayout(formLayout)
        root.addWidget(self._unknownGroup)

        # Footer: Cancel / Commit (right) — Commit carries the primary
        # role's tonal tint (_PrimaryActionButton); its label mirrors the
        # accepted count ('Commit (N)') via _refreshCommitGate.
        footer = QHBoxLayout()
        footer.addStretch()
        self._cancelButton = QPushButton("Cancel", self)
        self._cancelButton.setObjectName("cancelButton")
        self._cancelButton.clicked.connect(self.reject)
        footer.addWidget(self._cancelButton)
        self._commitButton = _PrimaryActionButton("Commit", self)
        self._commitButton.setObjectName("commitButton")
        self._commitButton.clicked.connect(self.accept)
        self._commitButton.setEnabled(False)  # _refreshCommitGate drives it
        footer.addWidget(self._commitButton)
        root.addLayout(footer)

        # Word-review surface: current-word display + word nav inside
        # the unknown group, plus the preview's token/boundary wiring and
        # the Manual Edit box.
        self._buildWordReview()

    # ----------------------------------------------------------- navigation

    def _prevPhrase(self) -> None:
        """Move to the previous phrase (end-stop at phrase 0)."""
        self._goToPhrase(self._currentIndex - 1)

    def _nextPhrase(self) -> None:
        """Move to the next phrase (end-stop at the last)."""
        self._goToPhrase(self._currentIndex + 1)

    def _goToPhrase(self, index: int) -> None:
        """Clamp *index* into range and show that phrase."""
        if not self._phraseStates:
            return
        self._currentIndex = max(0, min(index, len(self._phraseStates) - 1))
        self._showPhrase()

    def _showPhrase(self) -> None:
        """Refresh the counter, Original edit, nav enablement, and preview.

        Entering an **unaccepted** phrase re-derives its segmentation from
        the live dictionary (the structure tracks dictionary changes made
        during the session — see :meth:`_rebuildSegmentation`) and applies
        the auto-seg switch's current state to its gaps; entering an
        **accepted** phrase keeps it untouched (words, gaps, and word index)
        but still resets its review inputs and re-derives its word list over
        the kept working copy. Navigation never moves the switch
        widget itself — its state carries globally.
        """
        self._clearKnownTarget()  # navigation wins (spec §3.1)
        self._dropArm()  # a phrase change ends the boundary mode
        count = len(self._phraseStates)
        if count:
            state = self._phraseStates[self._currentIndex]
            if not state.accepted:
                self._rebuildSegmentation(state)
                self._applySwitchToGaps(state, self._autoSegCheck.isChecked())
            self._deriveWordList(state)
            prefix, postfix = self._contexts[self._currentIndex]
            self._originalEdit.setRuns(prefix, state.original, postfix)
        else:
            self._originalEdit.setRuns("", "", "")
        position = self._positions[self._currentIndex] if count else ""
        self._originalLabel.setText(f"Original Text [{position}]" if position else "Original Text:")
        self._navPrev.setEnabled(self._currentIndex > 0)
        self._navNext.setEnabled(self._currentIndex < count - 1)
        self._rederive()
        if count:
            self.phraseShown.emit(self._currentIndex)

    def _refreshCounter(self) -> None:
        """Push the nav counter's text (D5) — recomputed on every surface
        refresh, so it follows acceptance changes wherever they happen (the
        Accept gesture, an invalidating edit, the segmentation ops).
        """
        self._phraseCounterLabel.setText(self._counterText())

    def _acceptedCount(self) -> int:
        """The number of accepted phrases — the single source behind both the
        nav counter (D5) and the Commit All gate, so the two cannot drift."""
        return sum(1 for state in self._phraseStates if state.accepted)

    def _counterText(self) -> str:
        """The nav counter's text: position, total, and the accepted count
        (D5 — ``Document Phrase {i} of {n} ({k} accepted)``, shown whenever
        the dialog holds at least one phrase; the empty dialog keeps the
        plain ``Document Phrase 0 of 0``).
        """
        count = len(self._phraseStates)
        if not count:
            return "Document Phrase 0 of 0"
        accepted = self._acceptedCount()
        return f"Document Phrase {self._currentIndex + 1} of {count} ({accepted} accepted)"

    # -------------------------------------------------------------- preview

    def _refreshPreview(self) -> None:
        """Re-derive the rendered text, gap spans, and unknown-word spans.

        The preview's unknown spans are derived from the **spell-checked**
        text (:attr:`ProofreadPhrase.workingWords` under the current gap states) on
        every render — independent of the stored word list, so a corrected
        (now known) word loses its underline without the list moving. Every
        existing gap draws its marker (spec §2) — there is no visual hiding.
        The panel's border is the phrase's computed outcome state
        (:meth:`PhrasePreviewWidget.setBorderStyle`): accepted, in progress
        (the outcome differs from the original), or plain. The nav counter
        (D5) rides along at the top — it is cheap and every acceptance
        change refreshes the preview.
        """
        self._refreshCounter()
        if not self._phraseStates:
            self._preview.setRender("", [], [])
            self._preview.setBorderStyle(_PreviewBorderState.PLAIN)
            self._refreshTint()
            return
        state = self._phraseStates[self._currentIndex]
        text = previewText(state.workingWords, state.gaps)
        unknownSpans = [(run[0], run[1]) for run in unknownWordRuns(text, self.host)]
        self._preview.setRender(text, self._gapSpans(state), unknownSpans)
        if state.accepted:
            border = _PreviewBorderState.ACCEPTED
        elif text != state.original:
            border = _PreviewBorderState.IN_PROGRESS
        else:
            border = _PreviewBorderState.PLAIN
        self._preview.setBorderStyle(border)
        self._refreshTint()

    def _renderedSpanOfTokens(
        self, state: ProofreadPhrase, covered: Sequence[int]
    ) -> tuple[int, int] | None:
        """The rendered-text span the word tokens *covered* occupy.

        The span accumulates over the working ``workingWords`` plus each rendering
        gap's text — the rendered text's own coordinates — so the tint rides
        the slot through corrections that shift word lengths (Review Focus 3).
        Covered tokens are contiguous in the rendered text (a word run never
        spans a rendering gap), so the span runs from the first covered
        token's start to the last covered token's end. ``None`` when
        *covered* is empty.

        Args:
            state: the phrase's state.
            covered: the covered word-token indices.

        Returns:
            the rendered-text ``(start, end)`` span, or ``None``.
        """
        if not covered:
            return None
        coveredSet = set(covered)
        pos = 0
        start: int | None = None
        end: int | None = None
        for i, word in enumerate(state.workingWords):
            if i in coveredSet:
                if start is None:
                    start = pos
                end = pos + len(word)
            pos += len(word)
            if i < len(state.gaps) and gapRenders(state.gaps[i]):
                pos += len(state.gaps[i].text)
        if start is None or end is None:
            return None
        return start, end

    def _refreshTint(self) -> None:
        """Mark the current review target with the focus tint (spec §4).

        One target at a time: a known target marks its covered tokens'
        current rendered span; otherwise the current unknown word's covered
        tokens mark theirs; no target means no tint. The span is read off
        the working ``workingWords`` (rendered coordinates), so the tint rides the
        slot through corrections that shift word lengths (Review Focus 3).
        Paint-only — it runs at the end of every surface refresh.
        """
        state = self._currentState()
        if state is None:
            self._preview.setCurrentWordSpan(None)
            return
        if self._knownTarget is not None:
            self._preview.setCurrentWordSpan(
                self._renderedSpanOfTokens(state, self._knownTarget.covered)
            )
            return
        run = self._currentRun()
        if run is None:
            self._preview.setCurrentWordSpan(None)
            return
        self._preview.setCurrentWordSpan(
            self._renderedSpanOfTokens(state, self._coveredTokens(run))
        )

    def _gapSpans(self, state: ProofreadPhrase) -> list[GapSpan]:
        """One :class:`GapSpan` per gap in the rendered text.

        A rendering gap's span is its whitespace run; an off gap is a
        zero-length span at the boundary between its two words. Each span
        carries the gap's :class:`SpaceTokenKind` so the preview draws the
        matching shape.

        Args:
            state: the current phrase's state.

        Returns:
            the gap spans in gap order.
        """
        spans: list[GapSpan] = []
        pos = 0
        for i, word in enumerate(state.workingWords):
            pos += len(word)
            if i < len(state.gaps):
                gap = state.gaps[i]
                if gapRenders(gap):
                    spans.append(GapSpan(pos, pos + len(gap.text), gap.kind))
                    pos += len(gap.text)
                else:
                    spans.append(GapSpan(pos, pos, gap.kind))  # zero-length boundary
        return spans

    # ----------------------------------------------------- revert & ops

    def _revertPhrase(self) -> None:
        """Re-seed the working copy from the original, honouring the switch.

        Revert is the phrase's undo-everything gesture (it replaces the old
        Reset Phrase): the segmentation re-derives from the live dictionary
        over the unchanged original (:meth:`_rebuildSegmentation` — a fresh
        baseline, not the load-time snapshot), the switch's current state is
        applied to the gaps (D4 — Revert reads the switch), every correction
        is discarded with the rebuild, the ``accepted`` flag clears
        unconditionally (D8 — Revert invalidates; it inherits Reset's
        flag-clear rather than D1's outcome rule), the word index resets,
        and the learn feedback clears. The word list re-derives over the
        restored structure and everything refreshes — the refresh reseeds
        the Manual Edit box with the first word and clears the pill
        selection.
        """
        state = self._currentState()
        if state is None:
            return
        self._clearKnownTarget()  # a revert wins (spec §3.1)
        self._dropArm()  # a revert ends the boundary mode
        self._rebuildSegmentation(state)
        self._applySwitchToGaps(state, self._autoSegCheck.isChecked())
        state.accepted = False  # D8: Revert invalidates unconditionally
        state.wordIndex = 0
        self._learnFeedback.setText("")
        self._deriveWordList(state)
        self._rederive()

    def _collapseInsertedGaps(self, state: ProofreadPhrase) -> None:
        """Remove every INSERTED gap, merging the word tokens it separated.

        Clear and Re-segment share the collapse: the INSERTED gaps leave the
        token stream regardless of their on/off state, the words they
        separated concatenate — the corrections in ``workingWords`` ride
        along, and ``segmentedWords`` merges the same way so the Word-revert
        baseline tracks the new structure — while the LOCKED gaps keep their
        positions and text.

        Args:
            state: the phrase's state.
        """

        def merge(words: Sequence[str]) -> list[str]:
            """Concatenate the words each removed INSERTED gap separated."""
            merged: list[str] = []
            for i, word in enumerate(words):
                if i and state.gaps[i - 1].kind is SpaceTokenKind.INSERTED:
                    merged[-1] += word
                else:
                    merged.append(word)
            return merged

        state.workingWords = merge(state.workingWords)
        state.segmentedWords = merge(state.segmentedWords)
        state.gaps = [g for g in state.gaps if g.kind is SpaceTokenKind.LOCKED]

    def _clearPhrase(self) -> None:
        """Clear: remove every INSERTED gap from the working copy.

        The suggested spaces leave the token stream regardless of their
        on/off state and the words they separated merge
        (:meth:`_collapseInsertedGaps`); the corrections ride along — Clear
        is not a spell reset (spec §4). The acceptance follows D1's outcome
        rule: a clear that changes the outcome invalidates, a no-op clear
        (nothing INSERTED, or only off gaps) leaves it standing. The word
        list re-derives over the new structure and the surface refreshes.
        """
        state = self._currentState()
        if state is None:
            return
        before = previewText(state.workingWords, state.gaps)
        self._clearKnownTarget()  # a segmentation change wins (spec §3.1)
        self._dropArm()  # a segmentation change ends the boundary mode
        self._collapseInsertedGaps(state)
        self._invalidateAcceptanceIfOutcomeChanged(state, before)
        self._deriveWordList(state)
        self._rederive()

    def _resegmentPhrase(self) -> None:
        """Re-segment: collapse the INSERTED gaps, then re-run the algorithm.

        The collapse (Clear's merge) runs over the working copy first, then
        the segmentation algorithm re-runs over the cleared text: every
        space it produces is a new INSERTED gap, on. The algorithm is
        insert-only over the corrected text, so the corrections stay — and
        they bake into the baseline (``segmentedWords`` equals
        ``workingWords`` after the re-run), making the corrected form the
        Word-revert restore source. The acceptance follows D1's outcome rule
        like Clear.
        """
        state = self._currentState()
        if state is None:
            return
        before = previewText(state.workingWords, state.gaps)
        self._clearKnownTarget()  # a segmentation change wins (spec §3.1)
        self._dropArm()  # a segmentation change ends the boundary mode
        self._collapseInsertedGaps(state)
        cleared = previewText(state.workingWords, state.gaps)
        words, gaps = alignTokens(cleared, self.host.splitPhrase(cleared))
        state.workingWords = words
        state.segmentedWords = list(words)  # corrections bake into the baseline
        state.gaps = gaps
        self._invalidateAcceptanceIfOutcomeChanged(state, before)
        self._deriveWordList(state)
        self._rederive()

    # -------------------------------------------------------- word review

    def _currentState(self) -> ProofreadPhrase | None:
        """The currently shown phrase's state, or `None` when there are none."""
        if not self._phraseStates:
            return None
        return self._phraseStates[self._currentIndex]

    def _buildWordReview(self) -> None:
        """Build the whole word-review surface inside the Spell Check group.

        The group is a :class:`QFormLayout` flowing left-to-right (the
        dialog's direction; no RTL directive): a 'Word:' row (the current word
        as a revert pill with the word counter and Prev/Next nav riding on its
        right), a 'Suggestion(s):' row holding the compact pill row, a
        'Manual Edit:' row (box + the Learn Word button on its right), and
        the (initially empty) learn-feedback label — the Accept Phrase
        button rides the Segmentation group's legend row (built in
        :meth:`_buildUi`); then wires the preview's token toggles, the
        boundary-shift signals, and the Manual Edit box.
        """
        groupLayout = self._unknownGroup.layout()
        assert isinstance(groupLayout, QFormLayout)

        # Row 1 — Word: the current word as a pill-styled revert button, with
        # the word counter and the Prev/Next nav riding on the right. The pill
        # is the selection's first option: it takes the click selection like
        # the suggestion pills and carries the highlighted outline while it is
        # selected (:meth:`_refreshWordRevertStyle`).
        wordField = QWidget(self._unknownGroup)
        wordField.setObjectName("wordRow")
        wordFieldLayout = QHBoxLayout(wordField)
        wordFieldLayout.setContentsMargins(0, 0, 0, 0)
        self._wordRevertButton = _WordPillButton("", self._unknownGroup)
        # A content surface: the explicit editor font, assigned before the
        # row-height reservation below measures the pill's size hint.
        self._wordRevertButton.setFont(self._editorFont)
        self._refreshWordRevertStyle()
        # Reserve the row's height so the highlighted pill's growth does not
        # reflow the form: the pill's size hint is state-independent (it
        # reserves the 2px selected border in every state), so one
        # measurement holds — measured against the content font assigned
        # above.
        wordField.setMinimumHeight(self._wordRevertButton.sizeHint().height())
        self._wordRevertButton.clicked.connect(self._onWordRevert)
        wordFieldLayout.addWidget(self._wordRevertButton)
        wordFieldLayout.addStretch()
        self._wordCounterLabel = QLabel("", self._unknownGroup)
        self._wordCounterLabel.setObjectName("wordCounterLabel")
        wordFieldLayout.addWidget(self._wordCounterLabel)
        self._wordPrev = QPushButton("Prev", self._unknownGroup)
        self._wordPrev.setObjectName("wordPrev")
        # The Word row's height is driven by the revert pill (content, editor
        # font); an Expanding button fills the row instead of sitting at the
        # app-font chrome height, so Prev/Next match the pill.
        self._wordPrev.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Expanding)
        self._wordPrev.clicked.connect(self._prevWord)
        wordFieldLayout.addWidget(self._wordPrev)
        self._wordNext = QPushButton("Next", self._unknownGroup)
        self._wordNext.setObjectName("wordNext")
        self._wordNext.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Expanding)
        self._wordNext.clicked.connect(self._nextWord)
        wordFieldLayout.addWidget(self._wordNext)
        # The form label fills its row's height (Expanding vertically) so
        # QLabel's default AlignVCenter centres it beside the field; Preferred
        # (the baseline) parks it at the row's top, drifting above the field's
        # centre in any row taller than the label's text.
        wordLabel = QLabel("Word:", self._unknownGroup)
        wordLabel.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        groupLayout.addRow(wordLabel, wordField)

        # Row 2 — Suggestions (N): the compact pill row; under the group's LTR
        # the stretch trails on the right and the pills pack left — first pill
        # leftmost (Learn Word sits on the Manual Edit row instead). The row
        # lives inside a frameless horizontal scroll area so the pills scroll
        # instead of resizing the dialog: the area's size policy ignores the
        # row's own width (the dialog is laid out by the other rows), the
        # scrollbar is AsNeeded, and its extent is reserved in the row's height
        # so the bar's appearance never changes the dialog's height. The label
        # carries the live pill count ('Suggestions (N):', refreshed on every
        # pill rebuild).
        self._suggestionScroll = QScrollArea(self._unknownGroup)
        self._suggestionScroll.setObjectName("suggestionScroll")
        self._suggestionScroll.setFrameShape(QFrame.Shape.NoFrame)
        # The area manages the row's size (it fills the viewport), but the row
        # keeps a minimum width equal to its content so the scrollbar appears
        # when the pills overflow — set explicitly on every rebuild (see
        # :meth:`_rebuildSuggestions`), because the area does not honour the
        # row's layout minimum on its own.
        self._suggestionScroll.setWidgetResizable(True)
        self._suggestionScroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._suggestionScroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        # The area never demands the content's width: the dialog width comes
        # from the other rows, and the pills scroll inside the area. Ignored
        # (not Preferred/Expanding) so the layout never stretches the area to
        # fit the pills — the pills would then never overflow.
        self._suggestionScroll.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        self._pillRow = QWidget()
        self._pillRow.setObjectName("suggestionRow")
        self._pillRowLayout = QHBoxLayout(self._pillRow)
        self._pillRowLayout.setContentsMargins(0, 0, 0, 0)
        self._pillRowLayout.addStretch()  # under LTR: trails right, pills pack left
        # Reserve the row's height so it never reflows the form: an empty row
        # (no unknown words, a word with no suggestions) would otherwise
        # collapse below the pills, and the horizontal scrollbar's appearance
        # (AsNeeded) would re-grow the dialog. The probe's size hint reserves
        # the widest border state in every state, measured against the editor
        # font the real pills carry (assigned at creation and by
        # :meth:`applyEditorFont`), plus the scrollbar's extent, so one
        # measurement holds for both.
        probe = SuggestionPill(SuggestionOption("", 0))
        probe.setFont(self._editorFont)
        pillHeight = probe.sizeHint().height()
        probe.deleteLater()
        extent = self._suggestionScroll.horizontalScrollBar().sizeHint().height()
        # The scrollbar's extent is reserved in the area's height (not just the
        # row's) so the reserved strip belongs to the row — the bar's
        # appearance never re-grows the dialog.
        self._suggestionScroll.setMinimumHeight(pillHeight + extent)
        self._pillRow.setMinimumHeight(pillHeight + extent)
        self._suggestionScroll.setWidget(self._pillRow)
        self._suggestionRowLabel = QLabel("Suggestions (0):", self._unknownGroup)
        self._suggestionRowLabel.setObjectName("suggestionRowLabel")
        self._suggestionRowLabel.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding
        )
        groupLayout.addRow(self._suggestionRowLabel, self._suggestionScroll)

        # Row 3 — Manual Edit: the box, with the Learn Word button on the
        # right. The box is fully LTR: it inherits the group's direction and
        # pins absolute-left alignment — no RTL directive.
        manualField = QWidget(self._unknownGroup)
        manualFieldLayout = QHBoxLayout(manualField)
        manualFieldLayout.setContentsMargins(0, 0, 0, 0)
        self._manualEdit = QLineEdit(self._unknownGroup)
        self._manualEdit.setObjectName("manualEdit")
        # A content surface: the explicit editor font (the box types the
        # reviewed word — Urdu or roman — in the editor's font).
        self._manualEdit.setFont(self._editorFont)
        # Absolute-left alignment: the alignment ignores the paragraph's
        # direction, so pure Urdu content — which Qt would otherwise mirror
        # to the right edge of the LTR field (an RTL paragraph placed with
        # plain AlignLeft renders right, probed) — lands at the box's left
        # edge. The accepted trade-off: while typing pure RTL content the
        # caret pins at the clipped left edge; a click repositions it.
        # AlignVCenter rides along because setAlignment replaces the whole
        # flag set.
        self._manualEdit.setAlignment(
            Qt.AlignmentFlag.AlignLeft
            | Qt.AlignmentFlag.AlignAbsolute
            | Qt.AlignmentFlag.AlignVCenter
        )
        manualFieldLayout.addWidget(self._manualEdit)
        self._learnButton = QPushButton("+ Learn Word", self._unknownGroup)
        self._learnButton.setObjectName("learnButton")
        # Expanding vertically: the Learn button fills the Manual Edit row's
        # height (driven by the line-edit) instead of the app-font chrome
        # height, so it matches the box.
        self._learnButton.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Expanding)
        self._learnButton.setEnabled(False)  # gated on a non-blank box
        self._learnButton.clicked.connect(self._learnCurrentWord)
        manualFieldLayout.addWidget(self._learnButton)
        manualLabel = QLabel("Manual Edit:", self._unknownGroup)
        manualLabel.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        groupLayout.addRow(manualLabel, manualField)

        # Row 4 — learn feedback: the inline failure surface.
        self._learnFeedback = QLabel("", self._unknownGroup)
        self._learnFeedback.setObjectName("learnFeedback")
        groupLayout.addRow(self._learnFeedback)

        self._preview.tokenToggled.connect(self._onTokenToggled)
        self._preview.tokenArmRequested.connect(self._onTokenArmRequested)
        self._preview.tokenDisarmRequested.connect(self._onTokenDisarmRequested)
        self._preview.boundaryStep.connect(self._onBoundaryStep)
        self._preview.wordDoubleClicked.connect(self._onWordDoubleClicked)
        self._manualEdit.textChanged.connect(self._onManualTextChanged)

    def _rederive(self) -> None:
        """Refresh the whole review surface from the stored word list.

        Resets the review inputs, then refreshes the word review, the
        preview (including its border state and the nav counter), and the
        Commit gate — in that order.
        The unknown-word list is *not* touched here: it is stable across
        spell edits and re-derives only on a segmentation change
        (:meth:`_deriveWordList`). The auto-seg switch is landing-time
        intent (D4) and is never read or re-derived here.
        """
        self._resetWordReviewInputs()
        self._refreshWordReview()
        self._refreshPreview()
        self._refreshCommitGate()

    def _refreshWordSurface(self) -> None:
        """Refresh only the word-review surface: the inputs reset, then the
        word review (display, nav, and the suggestion row).

        The preview and the Commit gate are skipped: both read the
        phrase's words, gaps, and accepted flag — never the word index —
        so a word-only navigation leaves them unchanged, and the
        preview's unknown-span derivation (a host pass per word) does
        not run.
        """
        self._resetWordReviewInputs()
        self._refreshWordReview()
        self._refreshTint()  # the tint is host-free string arithmetic: it rides along

    def _onTokenToggled(self, index: int) -> None:
        """A preview token was clicked: flip it and reset the spell layer.

        LOCKED gaps are inert — an original space is never removable. An
        INSERTED gap is clickable whenever it exists (spec §2 — markers
        track existence, there is no visual hiding). A real flip is a
        segmentation change: the spell layer resets (substitutions revert,
        the word index returns to 0), the word list re-derives over the new
        boundaries, the review inputs reset with the refresh, and the
        boundary mode ends (a pending arm drops). An accepted phrase whose
        outcome the flip changes loses its acceptance (D1).
        """
        state = self._currentState()
        if state is None or not 0 <= index < len(state.gaps):
            return
        gap = state.gaps[index]
        if gap.kind is SpaceTokenKind.LOCKED:
            return
        before = previewText(state.workingWords, state.gaps)
        gap.on = not gap.on
        self._clearKnownTarget()  # a segmentation change wins (spec §3.1)
        self._dropArm()  # a segmentation change ends the boundary mode
        self._resetSpellLayer(state)
        self._deriveWordList(state)
        self._invalidateAcceptanceIfOutcomeChanged(state, before)
        self._rederive()

    def _applySwitchToGaps(self, state: ProofreadPhrase, checked: bool) -> None:
        """Snap every non-LOCKED gap's ``on`` to *checked*.

        LOCKED gaps keep their state. Shared by phrase entry and Revert,
        which apply the switch's landing-time intent (D4) to the gaps.
        """
        for gap in state.gaps:
            if gap.kind is not SpaceTokenKind.LOCKED:
                gap.on = checked

    def _isArmable(self, state: ProofreadPhrase, index: int) -> bool:
        """Whether gap *index* is armable for a boundary shift.

        Only a rendering INSERTED marker: the gap on (an off gap has no
        whitespace to move — its re-enable path is the plain-click toggle),
        and not LOCKED (an original space is fixed). Markers track existence
        (spec §2), so there is no visibility clause.

        Args:
            state: the current phrase's state.
            index: the gap index to check.

        Returns:
            whether the gap can be armed for a boundary shift.
        """
        if not 0 <= index < len(state.gaps):
            return False
        gap = state.gaps[index]
        return gap.kind is SpaceTokenKind.INSERTED and gap.on

    def _onTokenArmRequested(self, index: int | None) -> None:
        """A Ctrl+left-click on the preview: arm the hit marker, or disarm.

        A Ctrl+click that lands on no armable marker (a LOCKED gap, an off
        gap, a hidden INSERTED boundary, or empty space — the preview reports
        every hit gap, inertness is the dialog's gate) disarms instead of
        arming. One gap is armed at a time.

        Args:
            index: the hit gap index, or ``None`` (Ctrl+click on no marker).
        """
        state = self._currentState()
        if index is not None and state is not None and self._isArmable(state, index):
            self._armedGap = index
        else:
            self._armedGap = None
        self._preview.setArmedGap(self._armedGap)

    def _onTokenDisarmRequested(self) -> None:
        """Esc, Enter/Return (which keeps the moved boundary), a plain click
        while armed, or a focus loss: the mode ends."""
        self._dropArm()

    def _dropArm(self) -> None:
        """Clear the armed gap and the preview's highlight — the disarm funnel.

        Shared by the disarm signal handler and the navigation / segmentation
        drop points: focus loss disarms in real use (the preview holds focus
        while armed), but a programmatic gesture must never leave a stale arm
        that steps a boundary in a phrase the user never armed.
        """
        self._armedGap = None
        self._preview.setArmedGap(None)

    def _onBoundaryStep(self, direction: int) -> None:
        """A Left/Right key while armed: shift the boundary one character.

        Args:
            direction: -1 (visual left) or +1 (visual right).
        """
        if self._armedGap is None:
            return
        self._shiftBoundary(self._armedGap, direction)

    def _shiftBoundary(self, gapIndex: int, direction: int) -> None:
        """Shift the armed boundary one character in the visual direction.

        The crossing character's position is read off the rendered geometry
        (:meth:`PhrasePreviewWidget.stepEdgeChar`) — never a naive index
        increment. The geometry reads the segmented baseline's rendering: a
        correction that shifted word lengths would misplace the crossing
        position (Review Focus 3), so the spell layer reverts first when one
        was applied — an accepted step reverts it anyway (spec §2.3), and a
        refused step restores it (the early revert is geometry-only).

        Refusals are silent (the marker simply does not move, the arm is
        kept, and the pre-step surface — corrections included — is restored):
        the layout cannot answer, either flanking token is empty (the
        geometry is unreliable across an empty token), or the step would
        collapse a word to zero characters.

        Args:
            gapIndex: the armed gap's index.
            direction: -1 (visual left) or +1 (visual right).
        """
        state = self._currentState()
        if state is None or self._armedGap is None:
            return
        # The geometry below reads the segmented baseline's rendering, so an
        # applied correction reverts first — but a refused step changes
        # nothing (spec §2.2), so the corrections and the word index are
        # snapshotted and restored on every refusal path.
        snapshot: tuple[list[str], int] | None = None
        if state.workingWords != state.segmentedWords:
            snapshot = (list(state.workingWords), state.wordIndex)
            self._resetSpellLayer(state)
            self._refreshPreview()

        def restoreIfRolledBack() -> None:
            """Undo the early revert: a refusal leaves the surface untouched."""
            if snapshot is not None:
                state.workingWords = snapshot[0]
                state.wordIndex = snapshot[1]
                self._refreshPreview()
                self._refreshWordDisplay()

        pos = self._preview.stepEdgeChar(gapIndex, direction)
        if pos is None:
            restoreIfRolledBack()
            return
        span = self._preview.gapSpans()[gapIndex]
        if not state.segmentedWords[gapIndex] or not state.segmentedWords[gapIndex + 1]:
            restoreIfRolledBack()  # an empty flanking token: refused, not guessed
            return
        text = self._preview.renderedText()
        if pos == span.start - 1:
            donor = gapIndex  # the left token's last char migrates right
        elif pos == span.end:
            donor = gapIndex + 1  # the right token's first char migrates left
        else:
            restoreIfRolledBack()
            return
        if len(state.segmentedWords[donor]) <= 1:
            restoreIfRolledBack()  # the collapse hard stop: zero characters is never reached
            return
        ch = text[pos]
        if donor == gapIndex:
            state.segmentedWords[gapIndex] = state.segmentedWords[gapIndex][:-1]
            state.segmentedWords[gapIndex + 1] = ch + state.segmentedWords[gapIndex + 1]
        else:
            state.segmentedWords[gapIndex] += ch
            state.segmentedWords[gapIndex + 1] = state.segmentedWords[gapIndex + 1][1:]
        # The boundaries changed: the acceptance is stale (spec §2.3) — the
        # user must explicitly re-accept the new split.
        state.accepted = False
        self._resetSpellLayer(state)
        self._deriveWordList(state)
        self._clearKnownTarget()  # a boundary shift is a segmentation change (spec §2.3)
        self._rederive()
        # The arm survives the step (the gap index is stable and the gap is
        # still a rendering INSERTED marker); the re-check is defensive.
        if not self._isArmable(state, gapIndex):
            self._armedGap = None
            self._preview.setArmedGap(None)

    def _resetSpellLayer(self, state: ProofreadPhrase) -> None:
        """Revert the phrase's spell layer to its segmented state.

        The word tokens go back to the baseline (segmented) texts and the
        word index resets — the substitutions a pill or Learn applied are
        undone. The gap states are untouched: the caller just changed them
        (a segmentation change is what triggers the reset). Shared by the
        gap toggle and the boundary shift.
        """
        state.workingWords = list(state.segmentedWords)
        state.wordIndex = 0

    def _deriveWordList(self, state: ProofreadPhrase) -> None:
        """Re-derive the unknown-word list from the phrase's WORKING COPY.

        The list is the unknown runs of ``previewText(state.workingWords,
        state.gaps)`` — the working copy the preview renders and the spell
        checker edits (spec §7, D3) — so a corrected word leaves the list at
        the next segmentation change and stays reachable meanwhile through
        Word-revert and the known-word double-click. Spell edits never
        re-derive the list, so navigation does not shift mid-review. Each
        run's covered token indices are captured with it (the walk is exact
        against the derivation-time working copy; see :meth:`_coveredTokens`).
        The word index clamps into the new list (``min(wordIndex, count -
        1)``, 0 when the list is empty). Call it only on a segmentation
        change: a gap toggle, the segmentation ops (Revert / Clear /
        Re-segment), phrase navigation, or a boundary shift.
        """
        text = previewText(state.workingWords, state.gaps)
        self._unknownRuns = unknownWordRuns(text, self.host)
        # The covered token indices are captured HERE, while the runs' spans
        # are fresh: the walk below is exact against the derivation-time
        # working copy. Spell edits never change the token count, order, or
        # gaps, so the indices stay valid across them (D3); re-walking at use
        # time would read a stale span against shifted tokens.
        self._unknownRunTokens = [
            self._coveredTokensIn(state, run, state.workingWords) for run in self._unknownRuns
        ]
        count = len(self._unknownRuns)
        state.wordIndex = min(state.wordIndex, count - 1) if count else 0

    def _refreshWordReview(self) -> None:
        """Refresh the display, nav, and highlight from the stored list, then
        rebuild the suggestion row.

        The list itself is owned by :meth:`_deriveWordList` (segmentation
        changes only); a refresh never re-derives it and never drops a word.
        """
        self._refreshWordDisplay()
        self._rebuildSuggestions(self.currentWord())

    def _refreshWordDisplay(self) -> None:
        """Everything :meth:`_refreshWordReview` does except rebuilding the
        suggestion row.

        Reads the stored word list (:meth:`_deriveWordList` owns its
        derivation) and refreshes the Word row (the revert pill's text —
        the list entry's ORIGINAL word — and its enablement), the counter,
        the nav, and the action enablement. The pill-click path calls this
        alone so a clicked pill keeps its tick — the row rebuilds on word
        navigation or a segmentation change, never on a pill click.
        """
        state = self._currentState()
        if self._knownTarget is not None:
            # Known target active: the Word pill shows the target's word; the
            # counter and nav stay bound to the unknown list (spec §3.3 — the
            # tint is the primary "what am I editing" signal).
            self._wordRevertButton.setText(self._knownTarget.word)
            self._wordRevertButton.setEnabled(True)
            count = len(self._unknownRuns)
            if state is not None and count:
                self._wordCounterLabel.setText(f"Word {state.wordIndex + 1} of {count}")
            else:
                self._wordCounterLabel.setText("")
            self._wordPrev.setEnabled(state is not None and state.wordIndex > 0)
            self._wordNext.setEnabled(state is not None and state.wordIndex < count - 1)
            self._refreshActionEnablement()
            return
        if state is None:
            self._unknownRuns = []
            self._unknownRunTokens = []
            self._wordRevertButton.setText("No unknown words")
            self._wordRevertButton.setEnabled(False)
            self._wordCounterLabel.setText("")
            self._wordPrev.setEnabled(False)
            self._wordNext.setEnabled(False)
            self._refreshActionEnablement()
            return
        count = len(self._unknownRuns)
        if count:
            run = self._unknownRuns[state.wordIndex]
            self._wordRevertButton.setText(run[2])
            self._wordRevertButton.setEnabled(True)
            self._wordCounterLabel.setText(f"Word {state.wordIndex + 1} of {count}")
        else:
            self._wordRevertButton.setText("No unknown words")
            self._wordRevertButton.setEnabled(False)
            self._wordCounterLabel.setText("")
        self._wordPrev.setEnabled(state.wordIndex > 0)
        self._wordNext.setEnabled(state.wordIndex < count - 1)
        self._refreshActionEnablement()

    def _prevWord(self) -> None:
        """Move to the previous unknown word (end-stop at the first)."""
        state = self._currentState()
        if state is None or state.wordIndex <= 0:
            return
        self._clearKnownTarget()  # navigation wins (spec §3.1)
        state.wordIndex -= 1
        self._refreshWordSurface()

    def _nextWord(self) -> None:
        """Move to the next unknown word (end-stop at the last)."""
        state = self._currentState()
        if state is None or state.wordIndex >= len(self._unknownRuns) - 1:
            return
        self._clearKnownTarget()  # navigation wins (spec §3.1)
        state.wordIndex += 1
        self._refreshWordSurface()

    def currentWord(self) -> str | None:
        """The current unknown word's text, or `None` when there are none.

        The list entry's text is the word as the working copy held it at the
        last derivation — never a substitution applied since (the Word row
        holds it stable under pill applies). A ``wordIndex`` past the list's
        end reads as `None`. The clamp in :meth:`_deriveWordList` keeps the
        index in range, so this is a defensive guard against a read inside a
        rebuild window indexing a stale, shorter list.
        """
        state = self._currentState()
        if state is None or not self._unknownRuns:
            return None
        if state.wordIndex >= len(self._unknownRuns):
            return None
        return self._unknownRuns[state.wordIndex][2]

    def unknownWordCount(self) -> int:
        """The number of unknown words in the current phrase's working-copy list (spell-stable)."""
        return len(self._unknownRuns)

    def _resetWordReviewInputs(self) -> None:
        """Reset the current word's review inputs and seed the box.

        Seeds the Manual Edit box with the current word under the
        ``_settingBox`` guard (so the seed does not read as a user edit) —
        the box arrives populated with the word the review is about, and
        stays empty only when there is no current word — unchecks every
        pill, and clears the Word pill's selection. Called on word
        navigation, phrase navigation, and token toggles — every
        :meth:`_rederive` refresh resets the inputs — so no stale box
        survives a boundary shift.
        """
        self._settingBox = True
        try:
            word = self.currentWord()
            self._manualEdit.setText(word if word is not None else "")
        finally:
            self._settingBox = False
        for pill in self._pills():
            pill.setChecked(False)
        self._wordPillSelected = False
        self._refreshWordRevertStyle()

    def _refreshWordRevertStyle(self) -> None:
        """Repaint the Word pill's outline for its selection state.

        The Word pill is the selection's first option: selected, it carries
        the highlighted 2px outline in the danger role's foreground (the
        unknown word's underline colour); unselected, the plain
        warning-orange border. The selection is exclusive across
        the Word pill and the suggestion pills. The pill resolves its
        colours per paint from the resolved stop, so a palette change
        repaints at the new stop with no hook.
        """
        self._wordRevertButton.setSelectedState(self._wordPillSelected)

    def _pills(self) -> list[SuggestionPill]:
        """The suggestion pills currently in the row, in row order."""
        return self._pillRow.findChildren(SuggestionPill, "suggestionPill")

    def _rebuildSuggestions(self, word: str | None) -> None:
        """Refill the pill row from the host for *word*.

        Drops the previous pills first — reparenting them out so ``findChildren``
        stops seeing them at once, then scheduling their deletion — and fills the
        row from :meth:`ProofreadHost.suggestions` for *word*. With ``None`` or no
        suggestions the row is left empty. The known-target flow keys the row on
        the target's word (and, on a live box edit, the box text) instead of the
        unknown word. The row label carries the live pill count
        (``'Suggestions (N):'``), refreshed on every rebuild.

        Args:
            word: the word the suggestions key on, or ``None`` for an empty row.
        """
        for pill in self._pills():
            self._pillRowLayout.removeWidget(pill)
            pill.setParent(None)
            pill.deleteLater()
        count = 0
        if word is not None:
            for option in self.host.suggestions(word):
                pill = SuggestionPill(option, self._pillRow)
                # A content surface: the explicit editor font — the same font
                # the probe measured the row reservation against.
                pill.setFont(self._editorFont)
                # Insert before the trailing stretch so the pills stay compact
                # (the stretch must remain the row's last item); under the
                # group's LTR the first pill lands leftmost.
                self._pillRowLayout.insertWidget(self._pillRowLayout.count() - 1, pill)
                pill.chosen.connect(self._onPillChosen)
                count += 1
        # The scroll area resizes the row to the viewport, so the row's
        # minimum width must carry the content's width explicitly for the
        # horizontal scrollbar to appear when the pills overflow (the area
        # does not honour the row's layout minimum on its own).
        self._pillRow.setMinimumWidth(self._pillRow.sizeHint().width())
        self._suggestionRowLabel.setText(f"Suggestions ({count}):")

    def _onPillChosen(self, text: str) -> None:
        """A pill was clicked: apply its text to the current word at once.

        The apply is a spell edit: the stored word list never moves (no
        drop-out, no re-derivation), and the suggestion row is *not* rebuilt
        — the suggestions key off the original word, which the stable list
        never changes — so the clicked pill keeps its exclusive tick, the
        Word row keeps showing the original word, and the Word pill's
        selection clears (the selection moved to the clicked pill). The box
        is seeded with the applied text under the ``_settingBox`` guard.
        """
        state = self._currentState()
        if state is None:
            return
        if self._knownTarget is not None:
            # Known target: apply to the target's covered tokens; the target
            # persists and the row is NOT rebuilt (the clicked pill keeps its
            # exclusive tick — spec §3.2).
            self._applyBoxTextToTokens(state, self._knownTarget.covered, text)
            self._refreshWordDisplay()
            self._refreshPreview()
            self._refreshCommitGate()
            sender = self.sender()
            for pill in self._pills():
                pill.setChecked(pill is sender)
            self._wordPillSelected = False  # the selection moved to the suggestion pill
            self._refreshWordRevertStyle()
            self._settingBox = True
            try:
                self._manualEdit.setText(text)
            finally:
                self._settingBox = False
            return
        run = self._currentRun()
        if run is None:
            return
        self._applyBoxTextToRun(state, run, text)
        self._refreshWordDisplay()
        self._refreshPreview()
        self._refreshCommitGate()
        sender = self.sender()
        for pill in self._pills():
            pill.setChecked(pill is sender)
        self._wordPillSelected = False  # the selection moved to the suggestion pill
        self._refreshWordRevertStyle()
        self._settingBox = True
        try:
            self._manualEdit.setText(text)
        finally:
            self._settingBox = False

    def _onWordRevert(self) -> None:
        """Revert the current word to its baseline (pre-correction) tokens.

        The revert group is the run's covered tokens: the spans intersect
        over the working structure (rendered coordinates), so the remnants
        a prior correction collapsed — emptied covered tokens of this same
        run — are already in the group, and a multi-token merged run reverts
        as a unit. Each covered token is restored from the baseline
        (``segmentedWords``). The click always seeds the
        box (:meth:`_revertSeed` — under the current rendering gaps, so a
        merged run seeds the merged form (Reading A), never the split form):
        an uncorrected word has nothing to restore, but the seed still
        happens. The revert is a spell edit: it writes the baseline tokens
        directly (there is no box text to route through the apply
        chokepoint), so it runs the D1 outcome rule itself — an
        outcome-changing restore drops the acceptance, a no-op one leaves
        it standing. The stored word list is unchanged and the refresh never
        re-derives it. The click also takes the selection: the Word pill
        highlights while it is the selected option, exclusively across the
        Word pill and the suggestion pills — the suggestion pills release
        their ticks here too (an identical-text suggestion click leaves one
        checked over an uncorrected word).
        """
        state = self._currentState()
        if state is None:
            return
        before = previewText(state.workingWords, state.gaps)
        if self._knownTarget is not None:
            # Known target: restore the covered tokens to their
            # selection-time values, reseed the box and the suggestion row,
            # and take the selection; the target persists (spec §3.2).
            target = self._knownTarget
            for k, i in enumerate(target.covered):
                state.workingWords[i] = target.values[k]
            self._invalidateAcceptanceIfOutcomeChanged(state, before)
            self._refreshWordDisplay()
            self._refreshPreview()
            self._refreshCommitGate()
            self._rebuildSuggestions(target.word)
            self._settingBox = True
            try:
                self._manualEdit.setText(target.word)
            finally:
                self._settingBox = False
            for pill in self._pills():
                pill.setChecked(False)  # the selection is exclusive across both rows
            self._wordPillSelected = True  # the click takes the selection
            self._refreshWordRevertStyle()
            return
        run = self._currentRun()
        if run is None:
            return
        covered = self._coveredTokens(run)
        if not covered:
            return
        if not all(state.workingWords[i] == state.segmentedWords[i] for i in covered):
            for i in covered:
                state.workingWords[i] = state.segmentedWords[i]
            self._invalidateAcceptanceIfOutcomeChanged(state, before)
            self._rederive()
        seed = self._revertSeed(state, covered)
        self._settingBox = True
        try:
            self._manualEdit.setText(seed)
        finally:
            self._settingBox = False
        for pill in self._pills():
            pill.setChecked(False)  # the selection is exclusive across both rows
        self._wordPillSelected = True  # the click takes the selection
        self._refreshWordRevertStyle()

    def _revertSeed(self, state: ProofreadPhrase, group: list[int]) -> str:
        """The seed the Word revert writes into the box: the covered tokens
        joined under the current rendering gaps.

        A rendering gap contributes its whitespace; an off gap contributes
        nothing, so a merged run seeds the merged form (Reading A), never the
        split form.
        """
        seed = state.workingWords[group[0]]
        for i in group[1:]:
            gap = state.gaps[i - 1]
            if gapRenders(gap):
                seed += gap.text
            seed += state.workingWords[i]
        return seed

    def _clearKnownTarget(self) -> None:
        """Drop any pending known-word target (navigation / segmentation wins).

        The callers refresh the surface afterwards: the Word row reverts to the
        unknown pill, the suggestions re-key on the unknown word, and the tint
        clears (Task 7).
        """
        self._knownTarget = None

    def _onWordDoubleClicked(self, start: int, end: int, text: str) -> None:
        """A double-click on a known word: make it the review target.

        Known-only (spec §3.1): an unknown word's double-click is inert —
        unknown words are reached by the Word row / Prev/Next navigation. The
        covered tokens are walked over the working ``workingWords`` (rendered
        coordinates — Review Focus 3); the target stores their indices
        (stable through spell edits) and their selection-time values (for
        revert). Seeding: the revert pill and the box take the word, the
        suggestion row keys on it, and the selection clears.

        Args:
            start: the hit word run's start in the rendered text.
            end: the hit word run's end (exclusive).
            text: the hit word run's text.
        """
        state = self._currentState()
        if state is None or not self.host.isKnown(text):
            return
        covered = self._coveredTokensIn(state, (start, end, text), state.workingWords)
        if not covered:
            return
        self._knownTarget = _KnownTarget(
            tuple(covered), text, tuple(state.workingWords[i] for i in covered)
        )
        self._refreshTint()  # the tint marks the new target
        self._refreshWordDisplay()  # the Word pill shows the target's word
        self._rebuildSuggestions(text)
        self._settingBox = True
        try:
            self._manualEdit.setText(text)
        finally:
            self._settingBox = False
        for pill in self._pills():
            pill.setChecked(False)
        self._wordPillSelected = False
        self._refreshWordRevertStyle()

    def _onManualTextChanged(self, text: str) -> None:
        """The Manual Edit box changed: a real edit clears the pill selection
        and the Word pill's selection.

        The box holds a single space-free word (spec §6.3): whitespace typed
        or pasted is stripped at input, and the box is re-seeded with the
        stripped text under the ``_settingBox`` guard so the nested change
        does not read as a user edit — a real edit always clears the tick
        first, so the nested call skips the clearing the outer call already
        did. A pill-driven write runs under the guard and leaves the
        selection intact. The action buttons' enablement (Learn gates on the
        non-blank box) is refreshed from the shared helper.
        """
        if not self._settingBox:
            for pill in self._pills():
                pill.setChecked(False)
            self._wordPillSelected = False  # the selection moved to the box
            self._refreshWordRevertStyle()
            stripped = "".join(text.split())
            if stripped != text:
                self._settingBox = True
                try:
                    self._manualEdit.setText(stripped)
                finally:
                    self._settingBox = False
            if self._knownTarget is not None:
                # Live re-run (known target only — the unknown flow keeps its
                # stable-list contract): the row follows the box text.
                self._rebuildSuggestions(self._manualEdit.text())
        self._refreshActionEnablement()

    def _refreshActionEnablement(self) -> None:
        """Set the action buttons' enabled state.

        Accept Phrase is enabled whenever the dialog holds at least one phrase.
        Learn is enabled iff the Manual Edit box is non-blank (spec §6.3) — with
        no current word the write half is a no-op, but the learn still happens.
        """
        self._acceptButton.setEnabled(bool(self._phraseStates))
        self._learnButton.setEnabled(bool(self._manualEdit.text().strip()))

    # -------------------------------------------------------- review actions

    def _currentRun(self) -> tuple[int, int, str] | None:
        """The current unknown word's ``(start, end, text)`` run, or `None`.

        The span is in the WORKING copy's character coordinates at derivation
        time — :meth:`_coveredTokens` answers with the token indices captured
        for the run then; `None` when there is no
        current word (including a transient index past the list's end during
        re-derivation — see :meth:`currentWord`).
        """
        state = self._currentState()
        if state is None or not self._unknownRuns:
            return None
        if state.wordIndex >= len(self._unknownRuns):
            return None
        return self._unknownRuns[state.wordIndex]

    def _coveredTokensIn(
        self, state: ProofreadPhrase, run: tuple[int, int, str], tokens: Sequence[str]
    ) -> list[int]:
        """The token indices the run's span intersects, walking *tokens*.

        The run's span is in *tokens*' rendered coordinates (the same token
        list, plus each rendering gap's text, builds the rendered text), so
        the accumulation walks *tokens*. Both flows walk the working
        ``workingWords`` (rendered coordinates — Review Focus 3, D3): the
        known-target selection and the unknown-word run alike. Each word
        token's ``(start, end)`` span is computed by accumulating the word
        length plus each rendering gap's length; a token is covered when
        its span intersects the run's span; covered tokens are contiguous
        (a run only merges across off gaps).

        Args:
            state: the phrase's state (its gaps drive the accumulation).
            run: the ``(start, end, text)`` span in *tokens*' coordinates.
            tokens: the token list to walk.

        Returns:
            the covered token indices, in token order.
        """
        runStart, runEnd, _ = run
        pos = 0
        covered: list[int] = []
        for i, word in enumerate(tokens):
            wordStart = pos
            pos += len(word)
            wordEnd = pos
            if wordStart < runEnd and runStart < wordEnd:
                covered.append(i)
            if i < len(state.gaps) and gapRenders(state.gaps[i]):
                pos += len(state.gaps[i].text)
        return covered

    def _coveredTokens(self, run: tuple[int, int, str]) -> list[int]:
        """The word-token indices the unknown run covers, in token order.

        The indices were captured at derivation time (:meth:`_deriveWordList`
        walks ``workingWords`` over the run's span while it is fresh) and stay
        valid across spell edits: those edits never change the token count,
        order, or gaps, so a list entry's covered tokens never move (D3 — the
        list and its covered tokens are the working copy's, exactly as the
        known-word double-click captures its target's covered tokens at
        selection). Re-walking at use time would instead intersect the run's
        stale derivation-time span against tokens a correction has shifted —
        a shortened word drags the span's end into its neighbour. Shared by
        the apply and revert paths.
        """
        return list(self._unknownRunTokens[self._unknownRuns.index(run)])

    def _invalidateAcceptanceIfOutcomeChanged(self, state: ProofreadPhrase, before: str) -> None:
        """Drop *state*'s acceptance iff the edit changed its outcome (D1).

        *before* is the outcome (:func:`previewText` of the working copy)
        captured before the edit; this compares it against the outcome now and
        clears the ``accepted`` flag only when the two differ and the phrase
        was accepted. A no-op edit — an identical suggestion, Clear with nothing
        to clear — leaves the flag standing, honouring spec §5's
        "any edit that leaves ``previewText`` equal to its pre-edit value
        raises no flag". The caller refreshes the surface afterwards, so the
        preview border recomputes from the cleared flag.

        Args:
            state: the phrase's state.
            before: the outcome captured before the edit.
        """
        if state.accepted and previewText(state.workingWords, state.gaps) != before:
            state.accepted = False

    def _applyBoxTextToTokens(
        self, state: ProofreadPhrase, covered: Sequence[int], boxText: str
    ) -> None:
        """Write *boxText* into the word tokens *covered* (the first takes the
        text, the rest are emptied — the tokens a correction collapses).

        This is the spell-write chokepoint of the apply paths: the pill,
        Learn, and known-word commit all route through it (the run-based
        wrapper :meth:`_applyBoxTextToRun` delegates here), so the
        acceptance invalidation (D1) lives here for them. The Word-revert
        restore (:meth:`_onWordRevert`) writes baseline tokens directly —
        there is no box text — and runs the same rule itself.

        Args:
            state: the phrase's state.
            covered: the covered token indices.
            boxText: the text to write.
        """
        if not covered:
            return
        before = previewText(state.workingWords, state.gaps)
        state.workingWords[covered[0]] = boxText
        for i in covered[1:]:
            state.workingWords[i] = ""
        self._invalidateAcceptanceIfOutcomeChanged(state, before)

    def _applyBoxTextToRun(
        self, state: ProofreadPhrase, run: tuple[int, int, str], boxText: str
    ) -> None:
        """Write *boxText* into the word tokens the current run covers.

        The box text lands in the first covered token and the rest are emptied
        (the tokens a correction collapses).
        """
        self._applyBoxTextToTokens(state, self._coveredTokens(run), boxText)

    def _acceptPhrase(self) -> None:
        """Accept Phrase: commit the current phrase's outcome and advance.

        Sets the phrase's ``accepted`` flag — the Commit gate recomputes from
        the accepted count on the next refresh — and advances to the next
        phrase, end-stop at the last (the clamp stays). It does not write any
        text: the phrase's rendered outcome *is* its change.

        In commit-on-accept mode (the word trigger) the gesture ends there:
        setting the flag and closing the dialog Accepted — the host writes
        the reviewed changes from :meth:`results`. Advancing is meaningless
        over the single phrase, and Commit All stays disabled as the
        redundant path.
        """
        state = self._currentState()
        if state is None:
            return
        state.accepted = True
        if self._commitOnAccept:
            self.accept()
            return
        self._goToPhrase(self._currentIndex + 1)

    def _learnCurrentWord(self) -> None:
        """Learn Word: the dual action — teach the host AND write the word.

        The stripped box text goes to the host dictionary (no dialog) and
        into the current word's slot via the same slot-write path the pill
        path uses — Learn is the only path a manually typed word takes into
        the phrase. Success clears the feedback, refreshes the review
        surface from the stored list (the learned word stays in the list — a
        spell edit never re-derives it, no drop-out), and advances to the
        next unknown word in the phrase when one exists: the refresh reseeds
        the box with the next word (navigation semantics). At the phrase's
        last unknown word the gesture end-stops — the word stays and the box
        keeps the applied text — the spec's reset list is navigation, a
        segmentation change, and accept only (§6.3), and Learn is not a word
        change (the pill tick was already cleared by the edit that typed the
        text). The write half is a no-op when there is no current word — the
        learn still happens. Failure shows inline feedback and changes
        nothing — no advance, no reseed.
        """
        boxText = "".join(self._manualEdit.text().split())
        if not boxText:
            return  # the button is gated on a non-blank box anyway
        if self.host.learn(boxText):
            self._learnFeedback.setText("")
            state = self._currentState()
            if state is not None and self._knownTarget is not None:
                # Known target: write to the covered tokens; the target
                # persists (end-stop — no advance) and the box keeps the
                # text (spec §3.2).
                self._applyBoxTextToTokens(state, self._knownTarget.covered, boxText)
                self._refreshWordDisplay()
                self._refreshPreview()
                self._refreshCommitGate()
                return
            run = self._currentRun()
            if state is not None and run is not None:
                self._applyBoxTextToRun(state, run, boxText)
            advanced = False
            if state is not None and state.wordIndex < len(self._unknownRuns) - 1:
                # A next unknown word exists: advance to it — the refresh
                # reseeds the box with the next word.
                state.wordIndex += 1
                advanced = True
            self._rederive()
            if not advanced:
                # End-stop (or no state): the box keeps the applied text —
                # re-seed after the refresh seeded the original word (the
                # `_onWordRevert` / `_onPillChosen` pattern).
                self._settingBox = True
                try:
                    self._manualEdit.setText(boxText)
                finally:
                    self._settingBox = False
        else:
            self._learnFeedback.setText("Could not learn word")

    # ------------------------------------------------------- results & commit

    def results(self) -> list[str]:
        """One output per input phrase, parallel to the constructor's *items*.

        An accepted phrase yields its rendered text (:func:`previewText`); an
        unaccepted (skipped) phrase — or an accepted one whose render equals its
        original — yields its original verbatim, so the list is always full and
        the widget's difference-filter never misaligns.
        """
        return [
            previewText(state.workingWords, state.gaps) if state.accepted else state.original
            for state in self._phraseStates
        ]

    def _refreshCommitGate(self) -> None:
        """Drive the Commit button's label and enablement from the accepted
        count.

        The gate keys on the accepted-phrase count — the same count the nav
        counter reports (:meth:`_acceptedCount`) — not on a text difference:
        accepting a phrase marks it for commit even if its rendered text
        equals the original. The label mirrors the count ('Commit' at rest,
        'Commit (N)' with N accepted), and the no-op accepts (input ==
        output) are absorbed silently at commit time (the widget's
        difference-filter drops them), so the button means "you have
        accepted phrases", never "a write is guaranteed".

        Commit-on-accept mode (the word trigger) keeps the button disabled:
        Accept Phrase is the commit path there, and a redundant commit
        affordance would only confuse the gesture. The label still mirrors
        the count there — unreachable above zero through the UI, since
        Accept closes the dialog.
        """
        accepted = self._acceptedCount()
        self._commitButton.setText(f"Commit ({accepted})" if accepted else "Commit")
        if self._commitOnAccept:
            return
        self._commitButton.setEnabled(accepted > 0)
