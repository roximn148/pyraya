# ******************************************************************************
# Copyright (c) 2026, RoXimn. All rights reserved.
# ******************************************************************************
"""Tests for the proofread segment dialog (Phase 1: the mock-data phase).

Runs headless via the offscreen Qt platform so no window is opened.
"""

import os
from collections.abc import Generator

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent, QWheelEvent
from PySide6.QtWidgets import QApplication, QWidget

from pyraya.segment_dialog import (
    MockProofreadHost,
    ProofreadHost,
    SegmentPreviewWidget,
    SpaceToken,
    SpaceTokenKind,
    SuggestionOption,
    SuggestionPill,
    alignTokens,
    gapRenders,
    previewText,
)


# ******************************************************************************
@pytest.fixture()
def app() -> Generator[QCoreApplication | QApplication]:
    """Provide a single offscreen QApplication for the tests."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    yield app
    app.quit()


# ******************************************************************************
def testAlignTokensInsertsAndLocks() -> None:
    """An inserted space becomes an INSERTED token; an original space stays LOCKED."""
    words, gaps = alignTokens("dogsbark loudly", "dogs bark loudly")
    assert words == ["dogs", "bark", "loudly"]
    assert [g.kind for g in gaps] == [SpaceTokenKind.INSERTED, SpaceTokenKind.LOCKED]
    assert all(g.on for g in gaps)
    assert previewText(words, gaps) == "dogs bark loudly"


# ******************************************************************************
def testAlignTokensRemovedSpaceInsideOneSplitWord() -> None:
    """A removed space splits the word token pair around one REMOVED token."""
    words, gaps = alignTokens("e mail", "email")
    assert words == ["e", "mail"]
    assert [g.kind for g in gaps] == [SpaceTokenKind.REMOVED]
    # default on = the space is gone; toggled off restores the original text
    assert previewText(words, gaps) == "email"
    gaps[0].on = False
    assert previewText(words, gaps) == "e mail"


# ******************************************************************************
def testAlignTokensNoneSplitIsAllLocked() -> None:
    """No split outcome: the original's words, every gap LOCKED and rendering."""
    words, gaps = alignTokens("run fox", None)
    assert words == ["run", "fox"]
    assert [g.kind for g in gaps] == [SpaceTokenKind.LOCKED]
    assert previewText(words, gaps) == "run fox"


# ******************************************************************************
def testPreviewTextHonoursEveryState() -> None:
    """INSERTED renders when on; REMOVED renders when off; locked always renders."""
    locked = SpaceToken(SpaceTokenKind.LOCKED, False, " ")  # on is irrelevant
    insertedOn = SpaceToken(SpaceTokenKind.INSERTED, True, " ")
    insertedOff = SpaceToken(SpaceTokenKind.INSERTED, False, " ")
    removedOn = SpaceToken(SpaceTokenKind.REMOVED, True, " ")  # space gone
    removedOff = SpaceToken(SpaceTokenKind.REMOVED, False, " ")  # space restored
    assert previewText(["a", "b"], [locked]) == "a b"
    assert previewText(["a", "b"], [insertedOn]) == "a b"
    assert previewText(["a", "b"], [insertedOff]) == "ab"
    assert previewText(["a", "b"], [removedOn]) == "ab"
    assert previewText(["a", "b"], [removedOff]) == "a b"
    assert gapRenders(locked) is True
    with pytest.raises(ValueError):
        previewText(["a", "b"], [])


# ******************************************************************************
def testMockHostSatisfiesTheProtocol() -> None:
    """The mock implements the seam: splits, lookups, tiered suggestions, learn."""
    host = MockProofreadHost()
    assert isinstance(host, ProofreadHost)
    assert host.splitPhrase("dogsbark loudly") == "dogs bark loudly"
    assert host.splitPhrase("run fox") is None
    assert host.isKnown("dogs") is True
    assert host.isKnown("bark") is False
    tiers = [s.tier for s in host.suggestions("bark")]
    assert tiers == [0, 1, 2]
    assert [s.text for s in host.suggestions("bark")] == ["bark", "barked", "barge"]
    assert host.suggestions("run") == ()
    # learn records, succeeds, and re-evaluates as known (instance-level)
    assert host.learn("bark") is True
    assert host.learned == ["bark"]
    assert host.isKnown("bark") is True
    other = MockProofreadHost()
    assert other.isKnown("bark") is False  # no cross-instance leak


# ******************************************************************************
def testDialogModuleImportsNothingFromTheEngine() -> None:
    """The seam is the only dependency: no engine imports anywhere in the module."""
    import inspect

    import pyraya.segment_dialog as seg

    source = inspect.getsource(seg)
    for banned in ("romanalfaz", "roman_input", "RomanInputEngine", "pyraya.proofread"):
        assert banned not in source


# ******************************************************************************
def testSuggestionPillIsCheckableAndEmitsItsText(app: QApplication) -> None:
    """A pill is checkable, shows its text, and emits chosen on click."""
    pill = SuggestionPill(SuggestionOption("barked", 1))
    assert pill.isCheckable() is True
    assert pill.text() == "barked"
    fired: list[str] = []
    pill.chosen.connect(fired.append)
    pill.click()
    assert fired == ["barked"]
    assert pill.isChecked() is True


# ******************************************************************************
def testSuggestionPillSelectedShowsTick(app: QApplication) -> None:
    """Selection shows a tick prefix; unchecking restores the plain text."""
    pill = SuggestionPill(SuggestionOption("barge", 2))
    pill.click()
    assert pill.text().endswith("barge")
    assert pill.text().startswith("✓")
    pill.setChecked(False)
    assert pill.text() == "barge"


# ******************************************************************************
def testSuggestionPillTierColoursDiffer(app: QApplication) -> None:
    """The three tiers carry distinct colours (green / orange / red)."""
    styles = [SuggestionPill(SuggestionOption(f"w{t}", t)).styleSheet() for t in (0, 1, 2)]
    assert len(set(styles)) == 3
    assert all(styles)


# ******************************************************************************
def testPreviewIsOneShapedRun(app: QApplication) -> None:
    """The whole phrase is one block whose layout is one QTextLayout run."""
    preview = SegmentPreviewWidget()
    preview.resize(400, 100)
    preview.setRender("dogs bark loudly", [(4, 5), (9, 10)], (5, 9))
    doc = preview.document()
    blocks = []
    blk = doc.firstBlock()
    while blk.isValid():
        blocks.append(blk)
        blk = blk.next()
    assert len(blocks) == 1
    layout = blocks[0].layout()
    assert layout is not None
    # QTextDocument never populates QTextLayout.text() for a block's layout
    # (probed on PySide6 6.12); the block's text is what the run renders.
    assert blocks[0].text() == "dogs bark loudly"
    assert preview.renderedText() == "dogs bark loudly"
    assert preview.currentWordSpan() == (5, 9)
    assert preview.gapSpans() == [(4, 5), (9, 10)]


# ******************************************************************************
def testPreviewWrapsAtWordBoundaries(app: QApplication) -> None:
    """A narrow widget wraps the phrase into multiple centred lines."""
    preview = SegmentPreviewWidget()
    preview.resize(120, 200)
    spans = [(4, 5), (9, 10), (16, 17), (20, 21), (25, 26), (31, 32), (34, 35)]
    preview.setRender("dogs bark loudly and more words to wrap", spans, None)
    doc = preview.document()
    doc.size()  # force layout
    layout = doc.firstBlock().layout()
    assert layout is not None
    assert layout.lineCount() > 1


# ******************************************************************************
def testPreviewFontChangeRelayouts(app: QApplication) -> None:
    """A font change re-lays out the run with the new metrics."""
    from PySide6.QtGui import QFont

    preview = SegmentPreviewWidget()
    preview.resize(120, 400)
    preview.setFont(QFont("Arial", 8))
    spans = [(4, 5), (9, 10), (16, 17), (20, 21), (25, 26), (31, 32), (34, 35)]
    preview.setRender("dogs bark loudly and more words to wrap", spans, None)
    doc = preview.document()
    doc.size()
    linesSmall = doc.firstBlock().layout().lineCount()
    preview.setFont(QFont("Arial", 24))
    doc.size()
    linesBig = doc.firstBlock().layout().lineCount()
    assert linesBig > linesSmall  # bigger font, more wrapped lines


# ******************************************************************************
def _click(widget: QWidget, pos: QPoint) -> None:
    """Send a left-button press at ``pos`` (widget coordinates)."""
    event = QMouseEvent(
        QEvent.Type.MouseButtonPress,
        QPointF(pos),
        widget.mapToGlobal(pos),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    QApplication.sendEvent(widget, event)


# ******************************************************************************
def testPreviewHitTestFindsTheGapAndClickTogglesIt(app: QApplication) -> None:
    """A click at a gap's marker hit-tests that gap and emits tokenToggled."""
    preview = SegmentPreviewWidget()
    preview.resize(400, 100)
    preview.setRender("dogs bark loudly", [(4, 5), (9, 10)], None)
    fired: list[int] = []
    preview.tokenToggled.connect(fired.append)
    for index in (0, 1):
        pos = preview.gapPos(index)
        assert preview.tokenAt(pos.toPoint()) == index
        _click(preview, pos.toPoint())
    assert fired == [0, 1]


# ******************************************************************************
def testPreviewHitTestFindsZeroLengthGap(app: QApplication) -> None:
    """An off gap (zero-length span) is still hit-testable at its boundary."""
    preview = SegmentPreviewWidget()
    preview.resize(400, 100)
    # gap 0 is off: zero-length span at the dogs|bark merge boundary;
    # gap 1 is the rendered whitespace of 'dogsbark loudly'
    preview.setRender("dogsbark loudly", [(4, 4), (8, 9)], None)
    pos = preview.gapPos(0)
    assert preview.tokenAt(pos.toPoint()) == 0
    assert preview.tokenAt(QPoint(5, 500)) is None  # far outside: no token


# ******************************************************************************
def testPreviewScrollsOnExtremeOverflow(app: QApplication) -> None:
    """A word wider than the widget scrolls horizontally instead of wrapping."""
    preview = SegmentPreviewWidget()
    preview.resize(100, 60)
    preview.setRender("supercalifragilisticexpealidocious", [], None)
    event = QWheelEvent(
        QPointF(50, 30),
        QPointF(50, 30),
        QPoint(0, 0),
        QPoint(0, -120),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    QApplication.sendEvent(preview, event)
    assert preview.horizontalScrollOffset() > 0  # test surface accessor
