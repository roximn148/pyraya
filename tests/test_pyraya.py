# ******************************************************************************
# Copyright (c) 2026, RoXimn. All rights reserved.
# ******************************************************************************
"""Smoke test for the PyRaya widget.

Runs headless via the offscreen Qt platform so no window is opened.
"""

import json
import os
import subprocess
import sys
from collections.abc import Generator, Sequence
from pathlib import Path
from typing import cast

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QPoint, Qt
from PySide6.QtGui import (
    QColor,
    QContextMenuEvent,
    QKeyEvent,
    QKeySequence,
    QMouseEvent,
    QShortcut,
    QTextCharFormat,
    QTextCursor,
    QTextFormat,
    QTextOption,
)
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTextEdit,
)

from pyraya import (
    EditorStyle,
    PyRaya,
    PyRayaFonts,
    PyRayaHighlighter,
    RegionColors,
    RegionKindProperty,
    RegionType,
    SeedRegionKind,
    TextRegion,
)
from pyraya._demo import _buildDemoWindow
from pyraya.theme import LightStop
from pyraya.wide_layout import layout_text_width


# ******************************************************************************
@pytest.fixture()
def app() -> Generator[QCoreApplication | QApplication]:
    """Provide a single offscreen QApplication for the tests."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    yield app
    app.quit()


# ******************************************************************************
def testPyrayaInstantiates(app: QApplication) -> None:
    """A PyRaya widget can be created under an offscreen QApplication."""
    widget = PyRaya()
    assert isinstance(widget, PyRaya)


# ******************************************************************************
def testPyrayaIsPlainTextEdit(app: QApplication) -> None:
    """PyRaya derives from QPlainTextEdit."""
    widget = PyRaya()
    assert isinstance(widget, QPlainTextEdit)


# ******************************************************************************
def testFontStackLeadsWithJalebiMono(app: QApplication) -> None:
    """The font stack leads with the preferred families, in order."""
    assert PyRayaFonts[:4] == (
        "Jalebi Mono",
        "Kawkab Mono",
        "Mehr Nastaliq Web",
        "Jameel Noori Nastaleeq",
    )


# ******************************************************************************
def testPyrayaRtlDirection(app: QApplication) -> None:
    """PyRaya sets the widget layout direction to right-to-left."""
    widget = PyRaya()
    assert widget.layoutDirection() == Qt.LayoutDirection.RightToLeft


# ******************************************************************************
def testPyrayaRightAlignment(app: QApplication) -> None:
    """PyRaya right-aligns its text blocks by default."""
    widget = PyRaya()
    block = widget.document().begin()
    assert block.blockFormat().alignment() == Qt.AlignmentFlag.AlignRight


# ******************************************************************************
@pytest.mark.engine
def testSetAlignmentLeavesTheCursorAlone(app: QApplication) -> None:
    """setAlignment applies alignment without touching the cursor or text.

    A populated document plus ``setAlignment`` must not leave a
    document-wide selection behind: the next typed character would
    replace the whole document.
    """
    widget = PyRaya()
    widget.setPlainText("سلام دنیا")
    cursor = widget.textCursor()
    cursor.setPosition(len("سلام دنیا"))
    widget.setTextCursor(cursor)
    widget.setAlignment(Qt.AlignmentFlag.AlignRight)
    after = widget.textCursor()
    assert not after.hasSelection()
    assert after.position() == cursor.position()
    after.insertText("x")
    assert widget.toPlainText() == "سلام دنیاx"


# ******************************************************************************
@pytest.mark.engine
def testSetAlignmentPreservesASelection(app: QApplication) -> None:
    """setAlignment keeps the user's own selection intact."""
    widget = PyRaya()
    widget.setPlainText("سلام دنیا")
    cursor = widget.textCursor()
    cursor.setPosition(0)
    cursor.setPosition(4, QTextCursor.MoveMode.KeepAnchor)
    widget.setTextCursor(cursor)
    widget.setAlignment(Qt.AlignmentFlag.AlignRight)
    after = widget.textCursor()
    assert after.hasSelection()
    assert (after.selectionStart(), after.selectionEnd()) == (0, 4)


# ******************************************************************************
def testSetAlignmentReachesEveryParagraph(app: QApplication) -> None:
    """setAlignment applies the alignment to all existing paragraphs.

    The throwaway cursor selects the whole document before the block-format
    merge: without the selection the merge only touches the block under the
    cursor (block 0) and later paragraphs keep their old alignment.
    """
    widget = PyRaya()
    widget.setPlainText("alpha\nbeta\ngamma")
    widget.setAlignment(Qt.AlignmentFlag.AlignCenter)
    block = widget.document().begin()
    while block.isValid():
        assert block.blockFormat().alignment() == Qt.AlignmentFlag.AlignCenter
        block = block.next()


# ******************************************************************************
def _firstBlockLayout(app: QApplication, widget: PyRaya):
    """Settle layout and return the first block's text layout."""
    app.processEvents()
    block = widget.document().firstBlock()
    layout = block.layout()
    if layout is None or layout.lineCount() == 0:
        widget.document().documentLayout().ensureBlockLayout(block)
        layout = block.layout()
    assert layout is not None
    assert layout.lineCount() > 0
    return layout


def _widestNaturalLineWidth(widget: PyRaya) -> float:
    """Return the widest natural line width across the document."""
    widths: list[float] = []
    block = widget.document().firstBlock()
    while block.isValid():
        layout = block.layout()
        if layout is not None:
            for index in range(layout.lineCount()):
                widths.append(layout.lineAt(index).naturalTextWidth())
        block = block.next()
    assert widths
    return max(widths)


# ******************************************************************************
@pytest.mark.parametrize(
    "alignment",
    [Qt.AlignmentFlag.AlignRight, Qt.AlignmentFlag.AlignHCenter],
    ids=["right", "center"],
)
def testNoWrapNonLeftAlignmentIsNotCrammedLeft(
    app: QApplication, alignment: Qt.AlignmentFlag
) -> None:
    """NoWrap lays non-left-aligned overflow inside the document, not left of it.

    ``NoWrap`` gives every paragraph one line whose natural width can exceed
    the viewport. Qt computes alignment inside the layout's line box; when that
    box stays at the viewport width, right and center alignment can produce a
    negative offset and place the line left of the document origin.
    """
    widget = PyRaya()
    widget.setSpellCheckEnabled(False)
    widget.setRomanInputEnabled(False)
    widget.resize(400, 100)
    widget.show()
    widget.setPlainText("ا" * 400)
    widget.setAlignment(alignment)
    app.processEvents()
    widget.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
    layout = _firstBlockLayout(app, widget)
    line = layout.lineAt(0)

    margin = widget.document().documentMargin()
    assert line.naturalTextWidth() > widget.viewport().width() - 2 * margin
    assert line.naturalTextRect().x() >= margin


def testNoWrapLineBoxTracksTheWidestNaturalLine(app: QApplication) -> None:
    """The wide line box follows the widest natural line under NoWrap."""
    widget = PyRaya()
    widget.setSpellCheckEnabled(False)
    widget.setRomanInputEnabled(False)
    widget.resize(400, 100)
    widget.show()
    widget.setPlainText("ا" * 400)
    app.processEvents()
    widget.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
    app.processEvents()

    before = _widestNaturalLineWidth(widget)
    assert before > widget.viewport().width() - 2 * widget.document().documentMargin()

    cursor = widget.textCursor()
    cursor.movePosition(QTextCursor.MoveOperation.End)
    cursor.insertText("ا" * 400)
    app.processEvents()

    widest = _widestNaturalLineWidth(widget)
    assert widest > before
    assert _firstBlockLayout(app, widget).lineAt(0).naturalTextRect().x() >= (
        widget.document().documentMargin()
    )


def testNoWrapRightAlignmentRestoresWidgetWidthWrapping(app: QApplication) -> None:
    """Leaving NoWrap restores normal wrapping instead of retaining the wide box."""
    widget = PyRaya()
    widget.setSpellCheckEnabled(False)
    widget.setRomanInputEnabled(False)
    widget.resize(400, 100)
    widget.show()
    widget.setPlainText("ا" * 400)
    app.processEvents()
    widget.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
    app.processEvents()
    assert _firstBlockLayout(app, widget).lineCount() == 1

    widget.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
    layout = _firstBlockLayout(app, widget)

    assert layout.lineCount() > 1
    assert layout.lineAt(0).naturalTextRect().x() >= widget.document().documentMargin()


def testNoWrapWideLineBoxSyncIsViewOnly(app: QApplication) -> None:
    """The wide NoWrap line-box sync never touches the document.

    Entering ``NoWrap`` on a document wider than the viewport is where the
    sync first performs a real width write: the base handler narrows the
    line box to the viewport and the sync re-widens it to the widest natural
    line (through the private layout width, :mod:`pyraya.wide_layout`). That
    write is view/layout only — it must not record an undo step, flip the
    modified flag, bump the document revision, or emit ``regionsChanged``.
    """
    widget = PyRaya()
    widget.setSpellCheckEnabled(False)
    widget.setRomanInputEnabled(False)
    widget.resize(400, 100)
    widget.show()
    widget.setPlainText("ا" * 400)
    app.processEvents()
    # Still WidgetWidth, so the sync is inert and the document is untouched:
    # the snapshot below is the clean baseline.
    revision = widget.document().revision()
    undo_steps = widget.document().availableUndoSteps()
    modified = widget.document().isModified()
    fired: list[int] = []
    # Connect after setPlainText: a non-empty setPlainText emits
    # regionsChanged in its own right, which is not the box sync's doing.
    widget.regionsChanged.connect(lambda: fired.append(1))

    # Entering NoWrap re-widens the box to the 400-char line — a real width
    # write (the base handler had narrowed it to the viewport).
    widget.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
    app.processEvents()

    assert widget.document().revision() == revision
    assert widget.document().availableUndoSteps() == undo_steps
    assert widget.document().isModified() is modified
    assert not fired


def testNoWrapWideLineBoxReseedsOnDocumentReplacement(app: QApplication) -> None:
    """Replacing the document re-measures the wide box back toward the viewport.

    The per-keystroke sync only ever grows the cached widest width — a
    deletion can shrink a line, but the cache stays an over-estimate until a
    full walk runs. A whole-document replacement runs exactly that full
    walk, so the box returns to ``max(viewport, widest + 2 * margin)``. For a
    short replacement that is the viewport width: the box shrinks back from
    its over-wide value and never drops below the viewport.
    """
    widget = PyRaya()
    widget.setSpellCheckEnabled(False)
    widget.setRomanInputEnabled(False)
    widget.resize(400, 100)
    widget.show()
    widget.setPlainText("ا" * 400)
    app.processEvents()
    widget.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
    app.processEvents()

    layout = widget.document().documentLayout()
    wide_box = layout_text_width(layout)
    if wide_box is None:
        pytest.skip("private line-box width bridge unavailable")
    assert wide_box > widget.viewport().width()

    widget.setPlainText("ا" * 5)
    app.processEvents()

    layout = widget.document().documentLayout()
    box = layout_text_width(layout)
    assert box is not None
    assert box < wide_box  # re-measured downward: the cache was re-walked
    assert box >= widget.viewport().width()  # never below the viewport


def testNoWrapWideLineBoxDegradesGracefullyWithoutTheBridge(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without the private-width bridge the widget keeps Qt's base behaviour.

    The guarded symbol lookup must not crash when the private accessors are
    unavailable (a 32-bit build, or a platform whose Qt build does not
    export them): the line box stays at the viewport width and the
    right-aligned overflow lands left of the document origin exactly as a
    plain ``QPlainTextEdit`` does.
    """
    widget = PyRaya()
    widget.setSpellCheckEnabled(False)
    widget.setRomanInputEnabled(False)
    widget.resize(400, 100)
    widget.show()
    monkeypatch.setattr("pyraya.pyraya_widget.wide_layout_available", lambda: False)
    widget.setPlainText("ا" * 400)
    widget.setAlignment(Qt.AlignmentFlag.AlignRight)
    app.processEvents()
    widget.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
    app.processEvents()

    layout = _firstBlockLayout(app, widget)
    line = layout.lineAt(0)
    # Precondition: the line really overflows the viewport, so it is the base
    # box (not the wide box) that crams it left of the margin.
    assert line.naturalTextWidth() > widget.viewport().width()
    assert line.naturalTextRect().x() < widget.document().documentMargin()


def testNoWrapAnchorsHorizontalScrollToTheRtlStart(app: QApplication) -> None:
    """Entering NoWrap anchors the view to the RTL start — the right side.

    When ``NoWrap`` re-lays out a document wider than the viewport, Qt keeps
    the cursor visible: with the caret at the text end (the RTL *left* edge)
    that scrolls the line's left side into view and parks the mirrored
    horizontal scrollbar at its maximum. An RTL editor should instead open at
    the start of the text — the *right* side — so the scrollbar rests at its
    minimum (thumb at the right end) and the first characters are on screen.
    """
    widget = PyRaya()
    widget.setSpellCheckEnabled(False)
    widget.setRomanInputEnabled(False)
    widget.resize(400, 100)
    widget.show()
    widget.setPlainText("ا" * 400)
    # Caret at the text end (the RTL left edge) — the position Qt would keep
    # visible if left to its own cursor anchoring.
    cursor = widget.textCursor()
    cursor.movePosition(QTextCursor.MoveOperation.End)
    widget.setTextCursor(cursor)
    app.processEvents()

    widget.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
    app.processEvents()

    hb = widget.horizontalScrollBar()
    # Precondition: the wide line overflows, so a horizontal scrollbar exists.
    assert hb.maximum() > hb.minimum()
    # Anchored to the RTL start: the scrollbar rests at its minimum, not Qt's
    # cursor-driven maximum.
    assert hb.value() == hb.minimum()
    # The text start (position 0, the RTL right edge) is inside the viewport.
    start = widget.textCursor()
    start.movePosition(QTextCursor.MoveOperation.Start)
    assert 0 <= widget.cursorRect(start).x() <= widget.viewport().width()


# ******************************************************************************
def testLineWrapIsEnabledByDefault(app: QApplication) -> None:
    """A fresh widget wraps long lines at the widget width."""
    widget = PyRaya()
    assert widget.isLineWrapEnabled() is True


# ******************************************************************************
def testSetLineWrapEnabledMapsToLineWrapMode(app: QApplication) -> None:
    """The boolean facade drives the underlying LineWrapMode."""
    widget = PyRaya()
    widget.setLineWrapEnabled(False)
    assert widget.lineWrapMode() is QPlainTextEdit.LineWrapMode.NoWrap
    assert widget.isLineWrapEnabled() is False
    widget.setLineWrapEnabled(True)
    assert widget.lineWrapMode() is QPlainTextEdit.LineWrapMode.WidgetWidth
    assert widget.isLineWrapEnabled() is True


# ******************************************************************************
def testIsLineWrapEnabledTracksDirectModeChanges(app: QApplication) -> None:
    """The getter reads the live mode, even when set via the raw enum."""
    widget = PyRaya()
    widget.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
    assert widget.isLineWrapEnabled() is False
    widget.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
    assert widget.isLineWrapEnabled() is True


# ******************************************************************************
def testLineWrapChangedFiresOnChangeOnly(app: QApplication) -> None:
    """lineWrapChanged reports real flips and stays silent on repeats."""
    widget = PyRaya()
    seen: list[bool] = []
    widget.lineWrapChanged.connect(seen.append)
    widget.setLineWrapEnabled(False)
    assert seen == [False]
    # A repeated call holding the current mode emits nothing.
    widget.setLineWrapEnabled(False)
    assert seen == [False]
    widget.setLineWrapEnabled(True)
    assert seen == [False, True]


# ******************************************************************************
def testLineWrapChangedFiresFromTheRawEnumPath(app: QApplication) -> None:
    """The signal fires from the setLineWrapMode chokepoint, not just the facade."""
    widget = PyRaya()
    seen: list[bool] = []
    widget.lineWrapChanged.connect(seen.append)
    widget.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
    assert seen == [False]
    widget.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
    assert seen == [False, True]


# ******************************************************************************
def testPyrayaShowWhitespace(app: QApplication) -> None:
    """PyRaya enables the ShowTabsAndSpaces text option by default."""
    widget = PyRaya()
    option = widget.document().defaultTextOption()
    assert option.flags() & QTextOption.Flag.ShowTabsAndSpaces


# ******************************************************************************
def testShowWhitespaceIsEnabledByDefault(app: QApplication) -> None:
    """A fresh widget reports visible whitespace on through the getter."""
    widget = PyRaya()
    assert widget.isShowWhitespace() is True


# ******************************************************************************
def testSetShowWhitespaceMapsToTextOption(app: QApplication) -> None:
    """The setter drives the ShowTabsAndSpaces flag and the getter follows."""
    widget = PyRaya()
    widget.setShowWhitespace(False)
    option = widget.document().defaultTextOption()
    assert not (option.flags() & QTextOption.Flag.ShowTabsAndSpaces)
    assert widget.isShowWhitespace() is False
    widget.setShowWhitespace(True)
    option = widget.document().defaultTextOption()
    assert option.flags() & QTextOption.Flag.ShowTabsAndSpaces
    assert widget.isShowWhitespace() is True


# ******************************************************************************
def testIsShowWhitespaceTracksDirectOptionChanges(app: QApplication) -> None:
    """The getter reads the live flag even when the document option is set raw."""
    widget = PyRaya()
    option = widget.document().defaultTextOption()
    option.setFlags(option.flags() & ~QTextOption.Flag.ShowTabsAndSpaces)
    widget.document().setDefaultTextOption(option)
    assert widget.isShowWhitespace() is False
    option.setFlags(option.flags() | QTextOption.Flag.ShowTabsAndSpaces)
    widget.document().setDefaultTextOption(option)
    assert widget.isShowWhitespace() is True


# ******************************************************************************
def testWhitespaceChangedFiresOnChangeOnly(app: QApplication) -> None:
    """whitespaceChanged reports real flips and stays silent on repeats."""
    widget = PyRaya()
    seen: list[bool] = []
    widget.whitespaceChanged.connect(seen.append)
    widget.setShowWhitespace(False)
    assert seen == [False]
    # A repeated call holding the current state emits nothing.
    widget.setShowWhitespace(False)
    assert seen == [False]
    widget.setShowWhitespace(True)
    assert seen == [False, True]


# ******************************************************************************
def testShowWhitespaceToggleIsViewOnly(app: QApplication) -> None:
    """Toggling visible whitespace changes no document state and no region signal."""
    widget = PyRaya()
    widget.setPlainText("ab c")
    revision = widget.document().revision()
    undoSteps = widget.document().availableUndoSteps()
    modified = widget.document().isModified()
    contentsFired: list[int] = []
    regionsFired: list[int] = []
    widget.document().contentsChanged.connect(lambda: contentsFired.append(1))
    widget.regionsChanged.connect(lambda: regionsFired.append(1))

    widget.setShowWhitespace(False)
    assert widget.document().revision() == revision
    assert widget.document().availableUndoSteps() == undoSteps
    assert widget.document().isModified() is modified
    assert contentsFired == []
    assert regionsFired == []

    widget.setShowWhitespace(True)
    assert widget.document().revision() == revision
    assert widget.document().availableUndoSteps() == undoSteps
    assert widget.document().isModified() is modified
    assert contentsFired == []
    assert regionsFired == []


# ******************************************************************************
def testPyrayaHighlighterAttached(app: QApplication) -> None:
    """PyRaya owns a dedicated formatting highlighter with default rules."""
    widget = PyRaya()
    assert isinstance(widget.highlighter, PyRayaHighlighter)
    assert len(widget.highlighter.rules) > 0


# ******************************************************************************
def _layoutColorRanges(widget: PyRaya) -> list[tuple[int, int, QColor | None, QColor | None]]:
    """Per-character layout colors as ``(start, end, fg, bg)`` ranges.

    fg/bg are the range's foreground/background colors, or ``None`` when
    the property is not set in the layout format. Read from the
    per-block text layouts' format ranges — the authoritative observation
    point for layout-only formats — with each attribute cast to its
    documented runtime type and copied to plain values immediately (the
    format borrows its C++ object, deleted with the range wrapper).
    """
    ranges: list[tuple[int, int, QColor | None, QColor | None]] = []
    block = widget.document().begin()
    while block.isValid():
        base = block.position()
        for r in block.layout().formats():
            # The venv stub declares FormatRange's attributes as `...` with
            # `# type:` comments pyrefly does not read; the runtime types are
            # the ones the comments name, so cast them here.
            rformat = cast(QTextCharFormat, r.format)
            fg = (
                rformat.foreground().color()
                if rformat.hasProperty(QTextCharFormat.Property.ForegroundBrush)
                else None
            )
            bg = (
                rformat.background().color()
                if rformat.hasProperty(QTextCharFormat.Property.BackgroundBrush)
                else None
            )
            ranges.append(
                (
                    base + cast(int, r.start),
                    base + cast(int, r.start) + cast(int, r.length),
                    fg,
                    bg,
                )
            )
        block = block.next()
    return ranges


# ******************************************************************************
def testUntaggedLatinKeepsRuleForegroundUnderKindTint(app: QApplication) -> None:
    """The kind tint merges over the rules, never replaces them.

    ``QSyntaxHighlighter.setFormat`` replaces the whole per-character
    layout format, so painting a background-only kind format over the
    runs would wipe the rule-set foregrounds: untagged Latin letters
    (which resolve to the seed) fall back to the default black ink
    instead of the Latin rule blue, and with visible whitespace the
    space's designed light-gray dot (#d9d9d9) renders as a heavy black
    mark at whitespace.
    """
    widget = PyRaya()
    widget.setPlainText("ab c")
    latin = QColor("#1d4ed8")  # the default rules' Latin foreground
    wash = widget.regionColors()[RegionType.RomanUrdu]
    for start, end, fg, bg in _layoutColorRanges(widget):
        assert bg is not None and bg == wash  # untagged resolves to the seed tint
        for idx in range(start, end):
            char = widget.document().characterAt(idx)
            if char.isspace():
                continue
            assert fg is not None and fg == latin, f"char {char!r} fg {fg}"


# ******************************************************************************
def testUntaggedWhitespaceKeepsDesignedDotColor(app: QApplication) -> None:
    """The visible-space dot keeps its light gray over the seed tint.

    Spaces of untagged runs render through the whitespace rule's
    ``#D9D9D9`` foreground; the seed tint must not erase it —
    otherwise the space shows the default (black) ink instead of the
    light gray the widget's visible-whitespace design intends.
    """
    widget = PyRaya()
    widget.setPlainText("ab c")
    gray = QColor("#D9D9D9")  # the default rules' whitespace foreground
    wash = widget.regionColors()[RegionType.RomanUrdu]
    seen = False
    for start, end, fg, bg in _layoutColorRanges(widget):
        chars = [widget.document().characterAt(idx) for idx in range(start, end)]
        if not all(c.isspace() for c in chars):
            continue
        seen = True
        assert fg is not None and fg == gray, f"space range [{start},{end}) fg {fg}"
        assert bg is not None and bg == wash
    assert seen  # the single space was actually rendered somewhere


# ******************************************************************************
def _select(widget: PyRaya, start: int, end: int) -> None:
    """Select a character range on the widget's text cursor."""
    cursor = widget.textCursor()
    cursor.setPosition(start)
    cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
    widget.setTextCursor(cursor)


# ******************************************************************************
def _keyPress(widget: PyRaya, key: int, modifiers: Qt.KeyboardModifier, text: str = "") -> None:
    """Send a key-press event to the widget."""
    QCoreApplication.sendEvent(widget, QKeyEvent(QEvent.Type.KeyPress, key, modifiers, text))


# ******************************************************************************
def testRegionTypesDefined(app: QApplication) -> None:  # noqa: ARG001
    """Exactly the two closed region kinds exist."""
    assert set(RegionType) == {RegionType.Native, RegionType.RomanUrdu}


# ******************************************************************************
def testRegionColorsAreDistinctAndSubtle(app: QApplication) -> None:  # noqa: ARG001
    """The module default palette colours the one colourable kind and is
    semi-transparent."""
    assert set(RegionColors) == {RegionType.RomanUrdu}
    roman = RegionColors[RegionType.RomanUrdu]
    assert 0 < roman.alpha() < 255


# ******************************************************************************
def testRegionsStartEmpty(app: QApplication) -> None:
    """A fresh PyRaya widget has no text regions."""
    widget = PyRaya()
    assert widget.regions() == []


# ******************************************************************************
def testSetRegionTypeFromSelection(app: QApplication) -> None:
    """Tagging the current selection retags it; the surrounding untagged
    text resolves to the seed."""
    widget = PyRaya()
    widget.setPlainText("abcd")
    _select(widget, 1, 3)
    widget.setRegionType(RegionType.Native)
    assert widget.regions() == [
        TextRegion(0, 1, RegionType.RomanUrdu),
        TextRegion(1, 3, RegionType.Native),
        TextRegion(3, 4, RegionType.RomanUrdu),
    ]


# ******************************************************************************
def testSetRegionTypeExplicitRange(app: QApplication) -> None:
    """Tagging an explicit range with the seed kind leaves one seed span
    covering the whole text: untagged text already resolves to the seed,
    and adjacent spans of one kind merge."""
    widget = PyRaya()
    widget.setPlainText("abcdefghij")
    widget.setRegionType(RegionType.RomanUrdu, 2, 5)
    assert widget.regions() == [TextRegion(0, 10, RegionType.RomanUrdu)]


# ******************************************************************************
def testSetRegionTypeNoSelectionIsNoop(app: QApplication) -> None:
    """Tagging without a selection or explicit range is a no-op; the text
    still resolves to the seed."""
    widget = PyRaya()
    widget.setPlainText("abcd")
    widget.setRegionType(RegionType.Native)
    assert widget.regions() == [TextRegion(0, 4, RegionType.RomanUrdu)]


# ******************************************************************************
def testSetRegionTypeSplitsAndRetags(app: QApplication) -> None:
    """Retagging part of the text splits it; the surrounding untagged text
    resolves to the seed."""
    widget = PyRaya()
    widget.setPlainText("abcdefghij")
    widget.setRegionType(RegionType.Native, 2, 7)
    assert widget.regions() == [
        TextRegion(0, 2, RegionType.RomanUrdu),
        TextRegion(2, 7, RegionType.Native),
        TextRegion(7, 10, RegionType.RomanUrdu),
    ]


# ******************************************************************************
def testSetRegionTypeMergesAdjacent(app: QApplication) -> None:
    """Adjacent same-kind spans merge into one region; the surrounding
    untagged text resolves to the seed."""
    widget = PyRaya()
    widget.setPlainText("abcdefghij")
    widget.setRegionType(RegionType.Native, 0, 3)
    widget.setRegionType(RegionType.Native, 3, 6)
    assert widget.regions() == [
        TextRegion(0, 6, RegionType.Native),
        TextRegion(6, 10, RegionType.RomanUrdu),
    ]


# ******************************************************************************
def testRegionSpansBlocks(app: QApplication) -> None:
    """A region may span multiple text blocks; the surrounding untagged
    text resolves to the seed."""
    widget = PyRaya()
    widget.setPlainText("ab\ncd")
    widget.setRegionType(RegionType.Native, 1, 4)
    assert widget.regions() == [
        TextRegion(0, 1, RegionType.RomanUrdu),
        TextRegion(1, 4, RegionType.Native),
        TextRegion(4, 5, RegionType.RomanUrdu),
    ]


# ******************************************************************************
def testRegionPersistsThroughInsertion(app: QApplication) -> None:
    """Inserting text before a region shifts the span; the inserted text
    resolves to the seed."""
    widget = PyRaya()
    widget.setPlainText("abcd")
    widget.setRegionType(RegionType.Native, 1, 3)
    cursor = widget.textCursor()
    cursor.setPosition(0)
    cursor.insertText("X")
    assert widget.regions() == [
        TextRegion(0, 2, RegionType.RomanUrdu),
        TextRegion(2, 4, RegionType.Native),
        TextRegion(4, 5, RegionType.RomanUrdu),
    ]


# ******************************************************************************
def testRegionPersistsThroughDeletion(app: QApplication) -> None:
    """Deleting text before a region shifts the span; the remaining text
    resolves to the seed."""
    widget = PyRaya()
    widget.setPlainText("abcd")
    widget.setRegionType(RegionType.Native, 1, 3)
    cursor = widget.textCursor()
    cursor.setPosition(0)
    cursor.deleteChar()
    assert widget.regions() == [
        TextRegion(0, 2, RegionType.Native),
        TextRegion(2, 3, RegionType.RomanUrdu),
    ]


# ******************************************************************************
def testRegionPersistsThroughUndoRedo(app: QApplication) -> None:
    """Region state survives undo and redo because it lives in the
    document."""
    widget = PyRaya()
    widget.setPlainText("abcd")
    widget.setRegionType(RegionType.Native, 1, 3)
    cursor = widget.textCursor()
    cursor.setPosition(4)
    cursor.insertText("e")
    assert widget.regions() == [
        TextRegion(0, 1, RegionType.RomanUrdu),
        TextRegion(1, 3, RegionType.Native),
        TextRegion(3, 5, RegionType.RomanUrdu),
    ]
    widget.undo()
    assert widget.regions() == [
        TextRegion(0, 1, RegionType.RomanUrdu),
        TextRegion(1, 3, RegionType.Native),
        TextRegion(3, 4, RegionType.RomanUrdu),
    ]
    widget.redo()
    assert widget.regions() == [
        TextRegion(0, 1, RegionType.RomanUrdu),
        TextRegion(1, 3, RegionType.Native),
        TextRegion(3, 5, RegionType.RomanUrdu),
    ]


# ******************************************************************************
def testSetTextResolvesToSeed(app: QApplication) -> None:
    """Replacing the document text leaves no stored tags: the fresh text
    resolves to the seed."""
    widget = PyRaya()
    widget.setPlainText("abcd")
    widget.setRegionType(RegionType.RomanUrdu, 0, 4)
    widget.setPlainText("efgh")
    assert widget.regions() == [TextRegion(0, 4, RegionType.RomanUrdu)]


# ******************************************************************************
def testRegionTypeAt(app: QApplication) -> None:
    """regionTypeAt reports the resolved kind at each offset: a stored
    Native tag wins inside its range, and the untagged text around it
    resolves to the seed."""
    widget = PyRaya()
    widget.setPlainText("abcd")
    widget.setRegionType(RegionType.Native, 1, 3)
    assert widget.regionTypeAt(0) is RegionType.RomanUrdu
    assert widget.regionTypeAt(1) is RegionType.Native
    assert widget.regionTypeAt(2) is RegionType.Native
    assert widget.regionTypeAt(3) is RegionType.RomanUrdu


# ******************************************************************************
def testClearRegionsRemovesTagIntent(app: QApplication) -> None:
    """clearRegions removes the stored tag intent: no character format
    keeps the kind property afterwards, and the resolved map shows the
    seed partition."""
    widget = PyRaya()
    widget.setPlainText("abcd")
    widget.setRegionType(RegionType.RomanUrdu, 1, 3)
    widget.clearRegions()
    for position in range(widget.document().characterCount() - 1):
        assert not widget._charFormatAt(position).hasProperty(RegionKindProperty)
    assert widget.regions() == [TextRegion(0, 4, RegionType.RomanUrdu)]


# ******************************************************************************
def testSetRegionColorRecolours(app: QApplication) -> None:
    """setRegionColor updates the widget's palette only.

    The module-level default palette stays untouched: the recolour is a
    widget-local change, and the region map is not re-derived from the
    palette, so it stays untouched too.
    """
    widget = PyRaya()
    widget.setPlainText("abcd")
    widget.setRegionType(RegionType.RomanUrdu, 0, 4)
    newColor = QColor("#34D399")
    assert widget.setRegionColor(RegionType.RomanUrdu, newColor) is True
    assert widget.regionColors()[RegionType.RomanUrdu].name() == "#34d399"
    assert RegionColors[RegionType.RomanUrdu].name() == "#3b82f6"
    assert widget.regions() == [TextRegion(0, 4, RegionType.RomanUrdu)]


# ******************************************************************************
def testRegionColorPaletteIsPerWidget(app: QApplication) -> None:
    """Each widget owns its palette: recolouring one leaves another alone.

    The palette is a view-only map, so a recolour in one widget cannot
    break another widget's document or its own palette copy.
    """
    w1 = PyRaya()
    w1.setPlainText("abcd")
    w2 = PyRaya()
    w2.setPlainText("abcd")
    w2.setRegionType(RegionType.RomanUrdu, 0, 4)

    assert w1.setRegionColor(RegionType.RomanUrdu, QColor("#34D399")) is True

    assert w2.regionColors()[RegionType.RomanUrdu].name() == "#3b82f6"
    assert w2.regions() == [TextRegion(0, 4, RegionType.RomanUrdu)]


# ******************************************************************************
def testRegionColorsReturnsAnIndependentCopy(app: QApplication) -> None:
    """A returned palette copy is deep: mutating a returned QColor cannot
    leak into the module default palette or any widget (the cross-instance
    corruption class the per-widget palette exists to close)."""
    w1 = PyRaya()
    palette = w1.regionColors()
    palette[RegionType.RomanUrdu].setGreen(1)
    assert RegionColors[RegionType.RomanUrdu].green() != 1
    w2 = PyRaya()
    assert (
        w2.regionColors()[RegionType.RomanUrdu].green()
        == RegionColors[RegionType.RomanUrdu].green()
    )


# ******************************************************************************
def testPopupMenuRegionActions(app: QApplication) -> None:
    """The context menu exposes enabled region actions and clears regions."""
    widget = PyRaya()
    widget.setPlainText("abcd")
    _select(widget, 1, 3)
    widget.setRegionType(RegionType.Native)

    menu = widget.createPopupMenu()
    byText = {action.text(): action for action in menu.actions()}
    assert "Region: Native" in byText
    assert "Region: Roman Urdu" in byText
    assert "Clear region under cursor" in byText
    assert "Clear all regions" in byText
    assert byText["Region: Native"].isEnabled()
    assert byText["Clear region under cursor"].isEnabled()
    assert byText["Clear all regions"].isEnabled()

    byText["Clear region under cursor"].trigger()
    assert widget.regions() == [TextRegion(0, 4, RegionType.RomanUrdu)]


# ******************************************************************************
def testPopupMenuDisabledWithoutSelection(app: QApplication) -> None:
    """Region actions are disabled without a selection; clearing removes
    tag intent, so clear-all stays enabled for non-empty text."""
    widget = PyRaya()
    widget.setPlainText("abcd")
    widget.setRegionType(RegionType.RomanUrdu, 1, 3)

    menu = widget.createPopupMenu()
    byText = {action.text(): action for action in menu.actions()}
    assert not byText["Region: Native"].isEnabled()
    assert not byText["Region: Roman Urdu"].isEnabled()
    assert byText["Clear all regions"].isEnabled()

    widget.clearRegions()
    assert widget.regions() == [TextRegion(0, 4, RegionType.RomanUrdu)]
    menu2 = widget.createPopupMenu()
    byText2 = {action.text(): action for action in menu2.actions()}
    assert byText2["Clear all regions"].isEnabled()


# ******************************************************************************
@pytest.mark.engine
def testSetRegionColorRehighlightsTheTint(app: QApplication) -> None:
    """Recolouring repaints the layout tint immediately and touches no
    document state.

    The kind tint lives in the text layout, which only refreshes at a
    re-highlight; without one the screen keeps the old color until an
    unrelated event repaints the layout. The recolour is view-only: the
    document revision never moves.
    """
    widget = PyRaya()
    widget.setPlainText("عربي")
    roman = widget.regionColors()[RegionType.RomanUrdu]
    oldAtom = roman.name(QColor.NameFormat.HexArgb)
    formats = widget.document().firstBlock().layout().formats()
    assert oldAtom in [
        cast(QTextCharFormat, r.format).background().color().name(QColor.NameFormat.HexArgb)
        for r in formats
    ]

    newColor = QColor(0xAB, 0xCD, 0xEF, 30)
    revision = widget.document().revision()
    assert widget.setRegionColor(RegionType.RomanUrdu, newColor) is True
    assert widget.document().revision() == revision
    newAtom = newColor.name(QColor.NameFormat.HexArgb)
    formats = widget.document().firstBlock().layout().formats()
    assert newAtom in [
        cast(QTextCharFormat, r.format).background().color().name(QColor.NameFormat.HexArgb)
        for r in formats
    ]


# ******************************************************************************
def testRegionWashIsOnByDefaultAndOffClearsTheWash(app: QApplication) -> None:
    """The region wash is on by default; off clears backgrounds, not ink.

    Region identity lives in the stored tags, so turning the wash off is
    paint-only: every layout background disappears while the foreground
    inks stay exactly as they were. Turning it back on restores the
    current tint.
    """
    widget = PyRaya()
    widget.setPlainText("ab\nعربي")
    assert widget.isRegionWashEnabled() is True
    before = _layoutColorRanges(widget)
    assert before and all(bg is not None for _, _, _, bg in before)

    widget.setRegionWashEnabled(False)
    assert widget.isRegionWashEnabled() is False
    off = _layoutColorRanges(widget)
    assert off and all(bg is None for _, _, _, bg in off)
    assert [(s, e, fg) for s, e, fg, _ in off] == [(s, e, fg) for s, e, fg, _ in before]

    widget.setRegionWashEnabled(True)
    tint = widget.regionColors()[RegionType.RomanUrdu]
    on = _layoutColorRanges(widget)
    assert on and all(bg == tint for _, _, _, bg in on)
    assert [(s, e, fg) for s, e, fg, _ in on] == [(s, e, fg) for s, e, fg, _ in before]


# ******************************************************************************
def testRegionWashReturnsOnlyForTintedKindsAfterToggle(app: QApplication) -> None:
    """Enabling the wash clears Native stretches and tints RomanUrdu ones."""
    widget = PyRaya()
    widget.setPlainText("کلام")
    widget.setRegionType(RegionType.Native, 0, 2)
    widget.setRegionWashEnabled(False)
    widget.setRegionWashEnabled(True)
    tint = widget.regionColors()[RegionType.RomanUrdu]
    covered: dict[int, QColor | None] = {}
    for start, end, _, bg in _layoutColorRanges(widget):
        for position in range(start, end):
            covered[position] = bg
    assert covered == {0: None, 1: None, 2: tint, 3: tint}


# ******************************************************************************
def testRegionWashToggleIsViewOnly(app: QApplication) -> None:
    """Toggling the wash changes no document state and emits no region signal."""
    widget = PyRaya()
    widget.setPlainText("عربي")
    revision = widget.document().revision()
    undoSteps = widget.document().availableUndoSteps()
    modified = widget.document().isModified()
    fired: list[int] = []
    widget.regionsChanged.connect(lambda: fired.append(1))

    widget.setRegionWashEnabled(False)
    assert widget.document().revision() == revision
    assert widget.document().availableUndoSteps() == undoSteps
    assert widget.document().isModified() is modified
    assert fired == []

    widget.setRegionWashEnabled(True)
    assert widget.document().revision() == revision
    assert widget.document().availableUndoSteps() == undoSteps
    assert widget.document().isModified() is modified
    assert fired == []


# ******************************************************************************
def testRegionWashOffPersistsThroughRehighlight(app: QApplication) -> None:
    """A re-highlight while the wash is off does not repaint backgrounds."""
    widget = PyRaya()
    widget.setPlainText("abc")
    widget.setRegionWashEnabled(False)
    widget.setPlainText("xyz")
    assert widget.isRegionWashEnabled() is False
    assert all(bg is None for _, _, _, bg in _layoutColorRanges(widget))
    widget.highlighter.rehighlight()
    assert all(bg is None for _, _, _, bg in _layoutColorRanges(widget))


# ******************************************************************************
def testSetRegionColorWhileWashOffDoesNotPaintUntilEnabled(app: QApplication) -> None:
    """setRegionColor updates the stored tint while off, but paints nothing."""
    widget = PyRaya()
    widget.setPlainText("عربي")
    widget.setRegionWashEnabled(False)
    pinned = QColor("#34D399")
    assert widget.setRegionColor(RegionType.RomanUrdu, pinned) is True
    assert widget.regionColors()[RegionType.RomanUrdu] == pinned
    assert all(bg is None for _, _, _, bg in _layoutColorRanges(widget))

    revision = widget.document().revision()
    later = QColor("#112233")
    assert widget.setRegionColor(RegionType.RomanUrdu, later) is True
    assert widget.regionColors()[RegionType.RomanUrdu] == later
    assert widget.document().revision() == revision
    assert all(bg is None for _, _, _, bg in _layoutColorRanges(widget))

    widget.setRegionWashEnabled(True)
    ranges = _layoutColorRanges(widget)
    assert ranges and all(bg == later for _, _, _, bg in ranges)


# ******************************************************************************
def testRegionsChangedSignal(app: QApplication) -> None:
    """regionsChanged emits when a region write is made or cleared."""
    widget = PyRaya()
    widget.setPlainText("abcd")
    fired: list[int] = []
    widget.regionsChanged.connect(lambda: fired.append(1))
    widget.setRegionType(RegionType.Native, 0, 4)
    widget.clearRegions()
    assert len(fired) == 2


# ******************************************************************************
def testContextMenuPolicyIsCustom(app: QApplication) -> None:
    """PyRaya suppresses Qt's automatic popup via CustomContextMenu."""
    widget = PyRaya()
    assert widget.contextMenuPolicy() == Qt.ContextMenuPolicy.CustomContextMenu


# ******************************************************************************
class _MenuProbe(PyRaya):
    """A widget that records the popups its context-menu path builds."""

    def __init__(self) -> None:
        super().__init__()
        self.menus: list[QMenu] = []
        self.positions: list[QPoint] = []

    def _showPopup(self, menu: QMenu, position: QPoint) -> None:
        self.menus.append(menu)
        self.positions.append(position)


# ******************************************************************************
def _menuRequestPoint(widget: PyRaya, position: int) -> QPoint:
    """A viewport point on the character boundary pair around ``position``."""
    cursor = widget.textCursor()
    cursor.setPosition(position)
    first = widget.cursorRect(cursor)
    cursor.setPosition(position + 1)
    second = widget.cursorRect(cursor)
    return QPoint((first.center().x() + second.center().x()) // 2, first.center().y())


# ******************************************************************************
def _requestContextMenu(widget: PyRaya, point: QPoint) -> None:
    """Deliver a context-menu request at a viewport point."""
    QCoreApplication.sendEvent(
        widget.viewport(),
        QContextMenuEvent(
            QContextMenuEvent.Reason.Mouse, point, widget.viewport().mapToGlobal(point)
        ),
    )


# ******************************************************************************
@pytest.mark.filterwarnings("ignore::DeprecationWarning")
def testContextMenuRequestMovesCaretToTheClick(app: QApplication) -> None:
    """A context-menu request places the caret where the user pointed.

    The menu resolves everything from the caret, so the request must move
    the caret to the clicked position first — otherwise the menu describes
    wherever the caret happened to be left.
    """
    widget = _MenuProbe()
    widget.resize(400, 120)
    widget.show()
    widget.setPlainText("abcdefghij")
    cursor = widget.textCursor()
    cursor.setPosition(1)
    widget.setTextCursor(cursor)
    point = _menuRequestPoint(widget, 7)
    expected = widget.cursorForPosition(point).position()
    assert expected != 1

    _requestContextMenu(widget, point)

    assert len(widget.menus) == 1
    assert widget.textCursor().position() == expected
    assert widget.textCursor().hasSelection() is False


# ******************************************************************************
@pytest.mark.filterwarnings("ignore::DeprecationWarning")
def testContextMenuRequestInsideSelectionKeepsIt(app: QApplication) -> None:
    """A click inside the selection keeps the selection and the caret.

    The Windows pattern: right-clicking within a selection leaves it intact
    so the menu acts on the selection the user made.
    """
    widget = _MenuProbe()
    widget.resize(400, 120)
    widget.show()
    widget.setPlainText("abcdefghij")
    cursor = widget.textCursor()
    cursor.setPosition(2)
    cursor.setPosition(6, QTextCursor.MoveMode.KeepAnchor)
    widget.setTextCursor(cursor)

    _requestContextMenu(widget, _menuRequestPoint(widget, 4))

    assert len(widget.menus) == 1
    after = widget.textCursor()
    assert after.hasSelection()
    assert (after.selectionStart(), after.selectionEnd()) == (2, 6)
    assert after.position() == 6


# ******************************************************************************
@pytest.mark.filterwarnings("ignore::DeprecationWarning")
def testContextMenuRequestOutsideSelectionCollapsesIt(app: QApplication) -> None:
    """A click outside the selection collapses it and moves the caret there."""
    widget = _MenuProbe()
    widget.resize(400, 120)
    widget.show()
    widget.setPlainText("abcdefghij")
    cursor = widget.textCursor()
    cursor.setPosition(2)
    cursor.setPosition(6, QTextCursor.MoveMode.KeepAnchor)
    widget.setTextCursor(cursor)
    point = _menuRequestPoint(widget, 8)
    expected = widget.cursorForPosition(point).position()
    assert not 2 <= expected <= 6

    _requestContextMenu(widget, point)

    assert len(widget.menus) == 1
    after = widget.textCursor()
    assert after.hasSelection() is False
    assert after.position() == expected


# ******************************************************************************
@pytest.mark.filterwarnings("ignore::DeprecationWarning")
def testContextMenuRequestPastTheTextEndClampsTheCaret(app: QApplication, capfd) -> None:
    """A request past the last character lands on the document's last slot."""
    widget = _MenuProbe()
    widget.resize(400, 120)
    widget.show()
    widget.setPlainText("abc")

    viewport = widget.viewport().rect()
    _requestContextMenu(widget, QPoint(2, viewport.height() - 2))

    assert len(widget.menus) == 1
    assert 0 <= widget.textCursor().position() < widget.document().characterCount()
    assert "out of range" not in capfd.readouterr().err.lower()


# ******************************************************************************
@pytest.mark.filterwarnings("ignore::DeprecationWarning")
def testCustomContextMenuRequestedShowsPopup(app: QApplication) -> None:
    """A context menu request received by the widget shows the popup menu.

    The platform delivers the context menu event to the widget's viewport
    (the scroll area's viewport event filter then emits
    ``customContextMenuRequested``), so the test sends it there. The
    synthetic ``QContextMenuEvent`` constructor is deprecated in Qt 6 and
    only exists for tests like this one.
    """
    shown: list[tuple[QMenu, QPoint]] = []

    class Probe(PyRaya):
        def _showPopup(self, menu: QMenu, position: QPoint) -> None:
            shown.append((menu, position))

    widget = Probe()
    widget.setPlainText("abcd")
    event = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, QPoint(10, 10))
    QCoreApplication.sendEvent(widget.viewport(), event)
    assert len(shown) == 1
    assert shown[0][1] == widget.viewport().mapToGlobal(QPoint(10, 10))

    # A mouse event does not trigger the popup.
    move = QMouseEvent(
        QEvent.Type.MouseMove,
        QPoint(5, 5),
        widget.mapToGlobal(QPoint(5, 5)),
        Qt.MouseButton.NoButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    QCoreApplication.sendEvent(widget, move)
    assert len(shown) == 1


# ******************************************************************************
@pytest.mark.filterwarnings("ignore::DeprecationWarning")
def testContextMenuAtTextEdgesNoOutOfRangeCursor(app: QApplication, capfd) -> None:
    """Right-clicking an empty widget, or with the cursor at the end of the
    text, builds the popup without requesting an out-of-range cursor.

    The document keeps an implicit trailing terminator character, so a
    cursor at the end of the text sits at ``characterCount() - 1``. Region
    lookups from the popup must guard that offset; Qt builds that warn on
    out-of-range ``QTextCursor::setPosition`` calls report
    ``Position 'N' out of range``.
    """
    shown: list[QMenu] = []

    class Probe(PyRaya):
        def _showPopup(self, menu: QMenu, position: QPoint) -> None:
            shown.append(menu)

    widget = Probe()
    event = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, QPoint(10, 10))
    QCoreApplication.sendEvent(widget.viewport(), event)
    assert len(shown) == 1

    widget.setPlainText("0123456789abcdef")
    widget.setRegionType(RegionType.Native, 14, 16)
    cursor = widget.textCursor()
    cursor.setPosition(widget.document().characterCount() - 1)
    widget.setTextCursor(cursor)
    QCoreApplication.sendEvent(widget.viewport(), event)
    assert len(shown) == 2
    assert "out of range" not in capfd.readouterr().err.lower()


# ******************************************************************************
def testRegionTypeAtTerminatorOffsetIsNone(app: QApplication) -> None:
    """regionTypeAt returns None at the trailing terminator offset."""
    widget = PyRaya()
    widget.setPlainText("abcd")
    widget.setRegionType(RegionType.Native, 0, 4)
    assert widget.regionTypeAt(4) is None


# ******************************************************************************
def testKeyboardShortcutsAssignRegions(app: QApplication) -> None:
    """Ctrl+1 tags the selection Native and Ctrl+2 Roman Urdu (the seed
    kind), so Ctrl+2 over a Native region resets the resolution to the
    seed everywhere."""
    widget = PyRaya()
    widget.setPlainText("abcdefghij")
    _select(widget, 1, 3)
    _keyPress(widget, Qt.Key.Key_1, Qt.KeyboardModifier.ControlModifier)
    assert widget.regions() == [
        TextRegion(0, 1, RegionType.RomanUrdu),
        TextRegion(1, 3, RegionType.Native),
        TextRegion(3, 10, RegionType.RomanUrdu),
    ]
    assert widget.toPlainText() == "abcdefghij"

    _keyPress(widget, Qt.Key.Key_2, Qt.KeyboardModifier.ControlModifier)
    assert widget.regions() == [TextRegion(0, 10, RegionType.RomanUrdu)]
    assert widget.toPlainText() == "abcdefghij"


# ******************************************************************************
def testKeyboardShortcutsIgnoredWithoutSelection(app: QApplication) -> None:
    """Ctrl+1 / Ctrl+2 do nothing without a selection; typing a
    non-roman character is unaffected and resolves to the seed."""
    widget = PyRaya()
    widget.setPlainText("abcd")
    _keyPress(widget, Qt.Key.Key_1, Qt.KeyboardModifier.ControlModifier)
    assert widget.regions() == [TextRegion(0, 4, RegionType.RomanUrdu)]

    _keyPress(widget, Qt.Key.Key_Space, Qt.KeyboardModifier.NoModifier, " ")
    assert widget.toPlainText() == " abcd"
    assert widget.regions() == [TextRegion(0, 5, RegionType.RomanUrdu)]


# ******************************************************************************
def testSetPlainTextResolvesToSeed(app: QApplication) -> None:
    """Text set on the widget resolves to the seed immediately."""
    widget = PyRaya()
    widget.setPlainText("abcd")
    assert widget.regions() == [TextRegion(0, 4, RegionType.RomanUrdu)]
    assert all(widget.regionTypeAt(p) is RegionType.RomanUrdu for p in range(4))


# ******************************************************************************
def testFirstTypedCharacterResolvesToSeed(app: QApplication) -> None:
    """A first character typed into an empty document resolves to the
    seed."""
    widget = PyRaya()
    cursor = widget.textCursor()
    cursor.insertText("a")
    assert widget.regions() == [TextRegion(0, 1, RegionType.RomanUrdu)]


# ******************************************************************************
def testRegionsChangedFiresForDefaultRepaint(app: QApplication) -> None:
    """regionsChanged fires for a non-empty setPlainText (a document-wide
    write that retags the text), and not for an empty replacement."""
    widget = PyRaya()
    fired: list[int] = []
    widget.regionsChanged.connect(lambda: fired.append(1))
    widget.setPlainText("abcd")
    assert len(fired) == 1
    widget.setPlainText("efgh")
    assert len(fired) == 2


# ******************************************************************************
def testFreshWidgetHasNoUndoHistory(app: QApplication) -> None:
    """A fresh PyRaya widget has no undoable commands behind it."""
    widget = PyRaya()
    assert not widget.document().isUndoAvailable()


# ******************************************************************************
def testFreshWidgetIsNotModified(app: QApplication) -> None:
    """A fresh PyRaya widget starts clean despite its alignment setup."""
    widget = PyRaya()
    assert widget.document().isModified() is False


# ******************************************************************************
def testUndoOfTypedTextIsClean(app: QApplication) -> None:
    """Undoing a typed character restores the previous text; the
    maintenance repaint does not leave an undo command that buries the edit
    (undo/redo ping-pong)."""
    widget = PyRaya()
    widget.setPlainText("abcd")
    cursor = widget.textCursor()
    cursor.setPosition(4)
    cursor.insertText("e")
    assert widget.document().isUndoAvailable()
    widget.undo()
    assert widget.toPlainText() == "abcd"
    assert not widget.document().isUndoAvailable()
    widget.redo()
    assert widget.toPlainText() == "abcde"


# ******************************************************************************
def testUndoOfFirstTypedCharacterDeletesIt(app: QApplication) -> None:
    """Undoing the first character typed into an empty document deletes it."""
    widget = PyRaya()
    cursor = widget.textCursor()
    cursor.insertText("a")
    widget.undo()
    assert widget.toPlainText() == ""
    assert not widget.document().isUndoAvailable()
    widget.redo()
    assert widget.toPlainText() == "a"


# ******************************************************************************
@pytest.mark.engine
def testEnterAtEndOfTaggedParagraphContinuesItsKind(app: QApplication) -> None:
    """Enter at a tagged paragraph's end continues its kind with no hook
    and no write — provided the tag covers the paragraph's trailing
    whitespace.

    The new block's block format carries the stored kind, so the first
    character typed there inherits it; a Native tag makes that typing go
    straight through the roman-input gate with no overlay.
    """
    widget = PyRaya()
    widget.setPlainText("سلام ")
    widget.setRegionType(RegionType.Native, 0, len("سلام "))
    cursor = widget.textCursor()
    cursor.setPosition(len("سلام "))
    widget.setTextCursor(cursor)
    _keyPress(widget, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier)
    newBlock = widget.document().begin().next()
    assert newBlock.isValid()
    blockFormat = newBlock.charFormat()
    assert blockFormat.hasProperty(RegionKindProperty)
    assert blockFormat.intProperty(RegionKindProperty) == int(RegionType.Native)

    _keyPress(widget, Qt.Key.Key_A, Qt.KeyboardModifier.NoModifier, "a")
    assert widget.toPlainText() == "سلام \na"
    assert widget.regionTypeAt(widget.document().characterCount() - 2) is RegionType.Native
    assert widget._overlay is None


# ******************************************************************************
def testStoredTagWinsOverIdenticalSeed(app: QApplication) -> None:
    """A stored tag that equals the seed is still stored, and still wins.

    Tags record intent: the write stores it and admission reads it back
    from the property. Storage is verified through the character format,
    not through resolution — here the two are identical by construction.
    """
    widget = PyRaya()
    widget.setPlainText("abcd")
    widget.setRegionType(RegionType.RomanUrdu, 0, 4)
    for position in range(4):
        fmt = widget._charFormatAt(position)
        assert fmt.hasProperty(RegionKindProperty)
        assert fmt.intProperty(RegionKindProperty) == int(RegionType.RomanUrdu)
    assert widget.regions() == [TextRegion(0, 4, RegionType.RomanUrdu)]


# ******************************************************************************
def testRegionColorTouchesNoDocument(app: QApplication) -> None:
    """Recolouring the palette touches no document state and signals
    nothing: the palette is view-only."""
    widget = PyRaya()
    widget.setPlainText("abcd")
    widget.setRegionType(RegionType.RomanUrdu, 0, 4)
    revision = widget.document().revision()
    fired: list[int] = []
    widget.regionsChanged.connect(lambda: fired.append(1))
    assert widget.setRegionColor(RegionType.RomanUrdu, QColor("#34D399")) is True
    assert widget.document().revision() == revision
    assert fired == []
    assert widget.regions() == [TextRegion(0, 4, RegionType.RomanUrdu)]


# ******************************************************************************
def testBatchClearIsOneUndoStepAndUndoRestoresEverySpan(app: QApplication) -> None:
    """clearRegions replays every stored span as one batch apply: no
    stored property survives, and one undo restores all of them."""
    widget = PyRaya()
    widget.setPlainText("abcdefghij")
    widget.setRegionType(RegionType.Native, 0, 2)
    widget.setRegionType(RegionType.Native, 4, 6)
    widget.setRegionType(RegionType.RomanUrdu, 8, 10)
    widget.clearRegions()
    for position in range(widget.document().characterCount() - 1):
        assert not widget._charFormatAt(position).hasProperty(RegionKindProperty)
    assert widget.regions() == [TextRegion(0, 10, RegionType.RomanUrdu)]

    widget.undo()
    assert widget.regions() == [
        TextRegion(0, 2, RegionType.Native),
        TextRegion(2, 4, RegionType.RomanUrdu),
        TextRegion(4, 6, RegionType.Native),
        TextRegion(6, 10, RegionType.RomanUrdu),
    ]
    assert widget.regionTypeAt(0) is RegionType.Native
    assert widget.regionTypeAt(4) is RegionType.Native
    assert widget.regionTypeAt(8) is RegionType.RomanUrdu


# ******************************************************************************
def testUndoOfRegionWriteRepaintsTheLayout(app: QApplication) -> None:
    """Undoing a region write repaints the layout tint immediately.

    Undoing a format-only tag write must present the resolved kinds
    without any other event: while the Native tag stands its (colourless)
    stretch shows no background, and the undo restores the seed tint over
    it within the same call.
    """
    widget = PyRaya()
    widget.setPlainText("abcd")
    wash = widget.regionColors()[RegionType.RomanUrdu]

    def readBackgrounds() -> dict[int, QColor | None]:
        read: dict[int, QColor | None] = {}
        for start, end, _, bg in _layoutColorRanges(widget):
            for idx in range(start, end):
                read[idx] = bg
        return read

    widget.setRegionType(RegionType.Native, 1, 3)
    assert readBackgrounds() == {0: wash, 1: None, 2: None, 3: wash}

    widget.undo()
    backgrounds = readBackgrounds()
    assert set(backgrounds) == {0, 1, 2, 3}
    assert all(bg == wash for bg in backgrounds.values())

    # The redo restores both the property and the tint in the same call.
    widget.redo()
    assert readBackgrounds() == {0: wash, 1: None, 2: None, 3: wash}
    for position in (1, 2):
        assert widget._charFormatAt(position).hasProperty(RegionKindProperty)
        assert widget.regionTypeAt(position) is RegionType.Native


# ******************************************************************************
def testSeedIsReadOnlyAfterConstruction(app: QApplication) -> None:
    """The widget's seed is a fixed construction-time copy with no setter."""
    widget = PyRaya()
    assert widget.seedRegionKind() is SeedRegionKind
    seedNames = [n for n in dir(PyRaya) if "seed" in n.lower()]
    assert all(not n.startswith("set") for n in seedNames)


# ******************************************************************************
def testNativeKeystrokesTypeThroughTheGate(app: QApplication) -> None:
    """ASCII typing inside a Native span types through the roman-input
    gate: the character lands in the document and no overlay is created."""
    widget = PyRaya()
    widget.setPlainText("abcd")
    widget.setRegionType(RegionType.Native, 0, 4)
    cursor = widget.textCursor()
    cursor.setPosition(2)
    widget.setTextCursor(cursor)
    _keyPress(widget, Qt.Key.Key_A, Qt.KeyboardModifier.NoModifier, "a")
    assert widget.toPlainText() == "abacd"
    assert widget.regionTypeAt(2) is RegionType.Native
    assert widget._overlay is None


# ******************************************************************************
def testNativeHoleInsideTintedParagraph(app: QApplication) -> None:
    """Native is colourless: a Native tag inside untagged (seed-tinted)
    text leaves its stretch without a background while the surrounding
    text keeps the seed tint and the rule foregrounds."""
    widget = PyRaya()
    widget.setPlainText("abcdefghij")
    wash = widget.regionColors()[RegionType.RomanUrdu]
    widget.setRegionType(RegionType.Native, 2, 5)
    assert widget.regions() == [
        TextRegion(0, 2, RegionType.RomanUrdu),
        TextRegion(2, 5, RegionType.Native),
        TextRegion(5, 10, RegionType.RomanUrdu),
    ]
    backgrounds: dict[int, QColor | None] = {}
    foregrounds: dict[int, QColor | None] = {}
    for start, end, fg, bg in _layoutColorRanges(widget):
        for idx in range(start, end):
            backgrounds[idx] = bg
            foregrounds[idx] = fg
    for idx in range(2, 5):
        assert backgrounds[idx] is None, idx
        assert foregrounds[idx] == QColor("#1d4ed8"), idx
    for idx in (0, 1, 5, 6, 7, 8, 9):
        assert backgrounds[idx] == wash, idx
        assert foregrounds[idx] == QColor("#1d4ed8"), idx


# ******************************************************************************
def testDemoFontButtonsApplyTheirFonts(app: QApplication) -> None:
    """The demo window's bottom buttons apply their fixed fonts via setFont."""
    window, editor = _buildDemoWindow(app)
    buttons = window.findChildren(QPushButton)
    # Three font buttons plus the Save / Load pair.
    assert len(buttons) == 5
    for family, size in (("Arial", 12), ("Jalebi Mono", 14), ("Calibri", 10)):
        matches = [button for button in buttons if button.text() == f"{family} {size}"]
        assert len(matches) == 1
        matches[0].click()
        assert editor.font().family() == family
        assert editor.font().pointSize() == size


# ******************************************************************************
def testDemoSaveButtonWritesJsonSnapshot(
    app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The demo Save button writes the document's JSON snapshot to disk."""
    window, editor = _buildDemoWindow(app)
    editor.setPlainText("hello world")
    editor.setRegionType(RegionType.Native, 0, 5)
    target = tmp_path / "doc.json"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args, **kwargs: (str(target), ""))
    save = next(b for b in window.findChildren(QPushButton) if b.text() == "Save")
    save.click()
    assert target.exists()
    snapshot = json.loads(target.read_text(encoding="utf-8"))
    assert snapshot["version"] == 1
    assert snapshot["text"] == "hello world"
    assert snapshot["regions"] == {"docCharCount": 11, "kind": "Native", "starts": [0, 5]}


# ******************************************************************************
def testDemoLoadButtonRestoresJsonSnapshot(
    app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The demo Load button restores a JSON snapshot into the editor."""
    source = tmp_path / "doc.json"
    source.write_text(
        json.dumps(
            {
                "version": 1,
                "text": "hello world",
                "regions": {"docCharCount": 11, "kind": "Native", "starts": [0, 5]},
            }
        ),
        encoding="utf-8",
    )
    window, editor = _buildDemoWindow(app)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args, **kwargs: (str(source), ""))
    load = next(b for b in window.findChildren(QPushButton) if b.text() == "Load")
    load.click()
    assert editor.toPlainText() == "hello world"
    assert editor.regions() == [
        TextRegion(0, 5, RegionType.Native),
        TextRegion(5, 11, RegionType.RomanUrdu),
    ]


# ******************************************************************************
def testDemoLoadButtonReportsAMalformedFile(
    app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A malformed file is reported in a message box; the document is untouched."""
    bad = tmp_path / "bad.json"
    bad.write_text("not json", encoding="utf-8")
    window, editor = _buildDemoWindow(app)
    editor.setPlainText("keep me")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args, **kwargs: (str(bad), ""))
    warnings: list[str] = []
    monkeypatch.setattr(QMessageBox, "warning", lambda parent, title, text: warnings.append(title))
    load = next(b for b in window.findChildren(QPushButton) if b.text() == "Load")
    load.click()
    assert editor.toPlainText() == "keep me"
    assert warnings == ["Load Failed"]


# ******************************************************************************
def _packageImportEnv() -> dict[str, str]:
    """Environment letting a subprocess import the working-tree package.

    pytest resolves ``pyraya`` through the ``pythonpath`` ini setting, which a
    subprocess does not inherit, so the source tree is passed explicitly.
    """
    src = Path(__file__).resolve().parents[1] / "src"
    return {**os.environ, "PYTHONPATH": str(src)}


# ******************************************************************************
def testDemoLivesInThePrivateDemoModule() -> None:
    """``import pyraya`` stays library-only: the demo helpers are absent from
    the package namespace and the private demo module is not imported until
    ``main()`` runs. Checked in a subprocess so the package imports fresh."""
    code = (
        "import sys\n"
        "import pyraya\n"
        "assert not hasattr(pyraya, '_buildDemoWindow')\n"
        "assert not hasattr(pyraya, '_darkDemoPalette')\n"
        "assert not hasattr(pyraya, '_DemoFonts')\n"
        "assert 'pyraya._demo' not in sys.modules\n"
        "assert callable(pyraya.main)\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=False,
        env=_packageImportEnv(),
    )
    assert result.returncode == 0, result.stderr


# ******************************************************************************
def testPackageMainModuleDelegatesToTheDemoMain() -> None:
    """``python -m pyraya`` executes the package's ``__main__`` module, which
    reaches the demo through the package entry point. Checked in a subprocess
    with the demo's ``main`` patched out, so the whole chain runs without a
    QApplication or an event loop."""
    code = (
        "import runpy\n"
        "from unittest import mock\n"
        "import pyraya._demo\n"
        "with mock.patch.object(pyraya._demo, 'main') as demoMain:\n"
        "    runpy.run_module('pyraya', run_name='__main__')\n"
        "    demoMain.assert_called_once_with()\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=False,
        env=_packageImportEnv(),
    )
    assert result.returncode == 0, result.stderr


# ******************************************************************************
def testDemoStyleShortcutCyclesThroughStyles(app: QApplication) -> None:
    """Ctrl+T cycles Plain -> Notebook -> Plain in the demo window."""
    _window, editor = _buildDemoWindow(app)
    shortcuts = [
        shortcut
        for shortcut in editor.findChildren(QShortcut)
        if shortcut.key() == QKeySequence("Ctrl+T")
    ]
    assert len(shortcuts) == 1
    assert editor.editorStyle() is EditorStyle.Plain
    shortcuts[0].activated.emit()
    assert editor.editorStyle() is EditorStyle.Notebook
    shortcuts[0].activated.emit()
    assert editor.editorStyle() is EditorStyle.Plain


# ******************************************************************************
def testCurrentLineHighlightIsAFullWidthExtraSelection(app: QApplication) -> None:
    """The caret's visual line is one full-width, collapsed-cursor extra selection."""
    widget = PyRaya()
    widget.setRomanInputEnabled(False)
    widget.setPlainText("first\nsecond\nthird")
    widget.show()
    QCoreApplication.processEvents()
    cursor = widget.textCursor()
    cursor.setPosition(7)
    widget.setTextCursor(cursor)
    QCoreApplication.processEvents()

    selections = widget.extraSelections()
    assert len(selections) == 1
    selection = selections[0]
    # The stubs type ExtraSelection's attributes as ``...``: cast the reads.
    selectionFormat = cast(QTextCharFormat, selection.format)
    selectionCursor = cast(QTextCursor, selection.cursor)
    assert selectionFormat.background().color() == LightStop.currentLineTint
    assert selectionFormat.property(QTextFormat.Property.FullWidthSelection) is True
    assert selectionCursor.selectionStart() == selectionCursor.selectionEnd()
    assert selectionCursor.position() == 7

    cursor.setPosition(12)
    widget.setTextCursor(cursor)
    QCoreApplication.processEvents()
    selections = widget.extraSelections()
    assert len(selections) == 1
    assert cast(QTextCursor, selections[0].cursor).position() == 12


# ******************************************************************************
class _WashSpy(PyRaya):
    """A :class:`PyRaya` recording the ``_replacingText`` state at every write.

    Each ``setExtraSelections`` call appends the guard's value, so a test can
    assert the current-line wash never writes while a document replacement is
    in flight. ``clear()`` bypasses the ``setPlainText`` override, so its own
    guard has to arm ``_replacingText`` for the same protection to apply.
    """

    def __init__(self) -> None:
        self._wash_writes: list[bool] = []
        super().__init__()
        self.setSpellCheckEnabled(False)

    def setExtraSelections(self, selections: Sequence[QTextEdit.ExtraSelection], /) -> None:
        self._wash_writes.append(self._replacingText)
        super().setExtraSelections(selections)


# ******************************************************************************
def testCurrentLineWashSkipsTheReplacementWindow(app: QApplication) -> None:
    """The wash never writes an extra selection while the document is replaced.

    Regression pin for the a21 heap corruption: the wash slot was connected to
    ``contentsChanged`` / ``cursorPositionChanged`` without the ``_replacingText``
    guard :meth:`PyRaya._syncOverlay` carries, so during ``setPlainText`` it
    re-entered ``setExtraSelections`` while the widget cursor was transiently
    invalid. Both replacement paths are pinned — ``setPlainText`` (through the
    override) and ``clear()`` (which bypasses the override, so its guard must
    arm separately).
    """
    widget = _WashSpy()
    # setPlainText: no write may carry the replacement guard set.
    widget.setPlainText("first line")
    widget._wash_writes.clear()
    widget.setPlainText("second line, longer than the first")
    assert all(state is False for state in widget._wash_writes), widget._wash_writes
    # clear(): with the guard plus a re-arm, the only write is the re-arm after
    # the cleared document; unguarded, clear()'s document signals rebuild the
    # wash in-window (two writes) instead.
    widget._wash_writes.clear()
    widget.clear()
    assert len(widget._wash_writes) == 1, widget._wash_writes


# ******************************************************************************
def testCurrentLineWashRearmsAfterReplacement(app: QApplication) -> None:
    """After a replacement the wash re-arms on the new document, not the old caret."""
    widget = PyRaya()
    widget.setSpellCheckEnabled(False)
    widget.setPlainText("the old document has plenty of text in it")
    cursor = widget.textCursor()
    cursor.setPosition(30)
    widget.setTextCursor(cursor)
    QCoreApplication.processEvents()
    widget.setPlainText("new")
    QCoreApplication.processEvents()
    selections = widget.extraSelections()
    assert len(selections) == 1
    wash_cursor = cast(QTextCursor, selections[0].cursor)
    # Re-armed at the new document's start, not the stale position 30 (which is
    # past the end of the three-character replacement).
    assert wash_cursor.position() == 0


# ******************************************************************************
def testDemoWShortcutTogglesRegionWash(app: QApplication) -> None:
    """Ctrl+W toggles the demo window's region background wash."""
    _window, editor = _buildDemoWindow(app)
    shortcuts = [
        shortcut
        for shortcut in editor.findChildren(QShortcut)
        if shortcut.key() == QKeySequence("Ctrl+W")
    ]
    assert len(shortcuts) == 1
    assert editor.isRegionWashEnabled() is True
    shortcuts[0].activated.emit()
    assert editor.isRegionWashEnabled() is False
    shortcuts[0].activated.emit()
    assert editor.isRegionWashEnabled() is True


# ******************************************************************************
def testDemoF6ShortcutTogglesWordWrap(app: QApplication) -> None:
    """F6 toggles the demo window's line-wrap mode."""
    _window, editor = _buildDemoWindow(app)
    shortcuts = [
        shortcut
        for shortcut in editor.findChildren(QShortcut)
        if shortcut.key() == QKeySequence("F6")
    ]
    assert len(shortcuts) == 1
    assert editor.lineWrapMode() is QPlainTextEdit.LineWrapMode.WidgetWidth
    shortcuts[0].activated.emit()
    assert editor.lineWrapMode() is QPlainTextEdit.LineWrapMode.NoWrap
    shortcuts[0].activated.emit()
    assert editor.lineWrapMode() is QPlainTextEdit.LineWrapMode.WidgetWidth


# ******************************************************************************
def testDemoF7ShortcutTogglesWhitespace(app: QApplication) -> None:
    """F7 toggles the demo window's visible whitespace."""
    _window, editor = _buildDemoWindow(app)
    shortcuts = [
        shortcut
        for shortcut in editor.findChildren(QShortcut)
        if shortcut.key() == QKeySequence("F7")
    ]
    assert len(shortcuts) == 1
    assert editor.isShowWhitespace() is True
    shortcuts[0].activated.emit()
    assert editor.isShowWhitespace() is False
    shortcuts[0].activated.emit()
    assert editor.isShowWhitespace() is True


# ******************************************************************************
def _demoShortcut(editor: PyRaya, key: str) -> QShortcut:
    """Return the single demo shortcut bound to ``key``."""
    shortcuts = [
        shortcut
        for shortcut in editor.findChildren(QShortcut)
        if shortcut.key() == QKeySequence(key)
    ]
    assert len(shortcuts) == 1
    return shortcuts[0]


# ******************************************************************************
def _placeCursor(editor: PyRaya, position: int) -> None:
    """Place a collapsed cursor at ``position``."""
    cursor = editor.textCursor()
    cursor.setPosition(position)
    editor.setTextCursor(cursor)


# ******************************************************************************
@pytest.mark.engine
def testDemoF4ShortcutLandsOnNextErrorAndPrintsBounds(
    app: QApplication, capsys: pytest.CaptureFixture[str]
) -> None:
    """F4 moves the cursor to the next error's start and prints it."""
    _window, editor = _buildDemoWindow(app)
    editor.setPlainText("کتاب خلمق کتاب خلمق")
    _placeCursor(editor, 0)
    nextShortcut = _demoShortcut(editor, "F4")

    nextShortcut.activated.emit()
    cursor = editor.textCursor()
    assert cursor.position() == 5
    assert not cursor.hasSelection()
    assert "error 5..9: خلمق" in capsys.readouterr().out

    nextShortcut.activated.emit()
    cursor = editor.textCursor()
    assert cursor.position() == 15
    assert "error 15..19: خلمق" in capsys.readouterr().out


# ******************************************************************************
@pytest.mark.engine
def testDemoF3ShortcutLandsOnPreviousErrorAndPrintsBounds(
    app: QApplication, capsys: pytest.CaptureFixture[str]
) -> None:
    """F3 moves the cursor to the previous error's start and prints it."""
    _window, editor = _buildDemoWindow(app)
    editor.setPlainText("کتاب خلمق کتاب خلمق")
    _placeCursor(editor, 15)
    previousShortcut = _demoShortcut(editor, "F3")

    previousShortcut.activated.emit()
    cursor = editor.textCursor()
    assert cursor.position() == 5
    assert not cursor.hasSelection()
    assert "error 5..9: خلمق" in capsys.readouterr().out


# ******************************************************************************
@pytest.mark.engine
def testDemoErrorShortcutsWrapAroundAtTheDocumentEnds(app: QApplication) -> None:
    """F4 wraps past the last error to the first; F3 wraps back to the last."""
    _window, editor = _buildDemoWindow(app)
    editor.setPlainText("کتاب خلمق کتاب خلمق")
    nextShortcut = _demoShortcut(editor, "F4")
    previousShortcut = _demoShortcut(editor, "F3")

    _placeCursor(editor, 0)
    nextShortcut.activated.emit()
    assert editor.textCursor().position() == 5
    nextShortcut.activated.emit()
    assert editor.textCursor().position() == 15
    # Wrap to the first error.
    nextShortcut.activated.emit()
    assert editor.textCursor().position() == 5

    # Wrap back to the last error.
    previousShortcut.activated.emit()
    assert editor.textCursor().position() == 15


# ******************************************************************************
@pytest.mark.engine
def testDemoErrorShortcutsAreRelativeToCursorBetweenErrors(app: QApplication) -> None:
    """A cursor between errors picks the following error for F4 and the prior for F3."""
    _window, editor = _buildDemoWindow(app)
    editor.setPlainText("کتاب خلمق کتاب خلمق")
    nextShortcut = _demoShortcut(editor, "F4")
    previousShortcut = _demoShortcut(editor, "F3")

    _placeCursor(editor, 10)
    nextShortcut.activated.emit()
    assert editor.textCursor().position() == 15

    _placeCursor(editor, 10)
    previousShortcut.activated.emit()
    assert editor.textCursor().position() == 5


# ******************************************************************************
@pytest.mark.engine
def testDemoErrorShortcutsSkipTheErrorUnderTheCursor(app: QApplication) -> None:
    """A cursor inside an error span navigates past it in either direction."""
    _window, editor = _buildDemoWindow(app)
    editor.setPlainText("کتاب خلمق کتاب خلمق کتاب خلمق")
    nextShortcut = _demoShortcut(editor, "F4")
    previousShortcut = _demoShortcut(editor, "F3")

    _placeCursor(editor, 7)
    nextShortcut.activated.emit()
    assert editor.textCursor().position() == 15

    _placeCursor(editor, 17)
    previousShortcut.activated.emit()
    assert editor.textCursor().position() == 5


# ******************************************************************************
@pytest.mark.engine
def testDemoErrorShortcutsReportAMissWhenThereAreNoErrors(
    app: QApplication, capsys: pytest.CaptureFixture[str]
) -> None:
    """With no errors the shortcuts print a miss and leave the cursor alone."""
    _window, editor = _buildDemoWindow(app)
    editor.setPlainText("کتاب")
    editor.setSpellCheckEnabled(False)
    _placeCursor(editor, 2)
    nextShortcut = _demoShortcut(editor, "F4")
    previousShortcut = _demoShortcut(editor, "F3")

    nextShortcut.activated.emit()
    assert editor.textCursor().position() == 2
    assert "no next error" in capsys.readouterr().out

    previousShortcut.activated.emit()
    assert editor.textCursor().position() == 2
    assert "no previous error" in capsys.readouterr().out


# ******************************************************************************
@pytest.mark.engine
def testDemoErrorShortcutsScrollToTheLandingCursor(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Landing on an error asks the editor to scroll the cursor into view."""
    _window, editor = _buildDemoWindow(app)
    editor.setPlainText("کتاب خلمق کتاب خلمق")
    _placeCursor(editor, 0)
    scrolled: list[int] = []
    monkeypatch.setattr(
        editor, "ensureCursorVisible", lambda: scrolled.append(editor.textCursor().position())
    )
    nextShortcut = _demoShortcut(editor, "F4")

    nextShortcut.activated.emit()
    assert scrolled == [5]


# ******************************************************************************
@pytest.mark.engine
def testDemoErrorShortcutsStopWalkingOnceTheyHitTheTarget(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F4 stops at the first matching run; F3 stops once the cursor is reached."""
    _window, editor = _buildDemoWindow(app)
    editor.setPlainText("کتاب خلمق کتاب خلمق")
    nextShortcut = _demoShortcut(editor, "F4")
    previousShortcut = _demoShortcut(editor, "F3")

    def fakeNextRuns():
        yield (5, 9)
        raise AssertionError("walked past the first matching error")

    _placeCursor(editor, 0)
    monkeypatch.setattr(editor, "errorRuns", fakeNextRuns)
    nextShortcut.activated.emit()
    assert editor.textCursor().position() == 5

    def fakePreviousRuns():
        yield (5, 9)
        yield (15, 19)
        raise AssertionError("walked past the cursor position")

    _placeCursor(editor, 10)
    monkeypatch.setattr(editor, "errorRuns", fakePreviousRuns)
    previousShortcut.activated.emit()
    assert editor.textCursor().position() == 5
