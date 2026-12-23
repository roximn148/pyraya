# ******************************************************************************
# Copyright (c) 2026, RoXimn. All rights reserved.
# ******************************************************************************
"""Tests for the proofread segment dialog (Phase 1: the mock-data phase).

Runs headless via the offscreen Qt platform so no window is opened.
"""

import os
from collections.abc import Generator, Sequence

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QMouseEvent, QPalette, QWheelEvent
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QLabel,
    QLineEdit,
    QPushButton,
    QWidget,
)

from pyraya.segment_dialog import (
    _PALETTE,
    _PREVIEW_FONT_SCALE,
    GapSpan,
    MockProofreadHost,
    ProofreadHost,
    ProofreadSegmentDialog,
    SegmentPreviewWidget,
    SpaceToken,
    SpaceTokenKind,
    SuggestionOption,
    SuggestionPill,
    ToggleSwitch,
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
    spans = [GapSpan(4, 5, SpaceTokenKind.INSERTED), GapSpan(9, 10, SpaceTokenKind.LOCKED)]
    preview.setRender("dogs bark loudly", spans, (5, 9))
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
    assert preview.gapSpans() == spans


# ******************************************************************************
def testPreviewWrapsAtWordBoundaries(app: QApplication) -> None:
    """A narrow widget wraps the phrase into multiple centred lines."""
    preview = SegmentPreviewWidget()
    preview.resize(120, 200)
    spans = [
        GapSpan(s, e, SpaceTokenKind.INSERTED)
        for s, e in [(4, 5), (9, 10), (16, 17), (20, 21), (25, 26), (31, 32), (34, 35)]
    ]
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
    # Width chosen so the two (scaled) font sizes wrap to different line
    # counts; at the old 120px both saturated at the same count.
    preview.resize(200, 400)
    preview.setFont(QFont("Arial", 8))
    spans = [
        GapSpan(s, e, SpaceTokenKind.INSERTED)
        for s, e in [(4, 5), (9, 10), (16, 17), (20, 21), (25, 26), (31, 32), (34, 35)]
    ]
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
    preview.setRender(
        "dogs bark loudly",
        [GapSpan(4, 5, SpaceTokenKind.INSERTED), GapSpan(9, 10, SpaceTokenKind.LOCKED)],
        None,
    )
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
    preview.setRender(
        "dogsbark loudly",
        [GapSpan(4, 4, SpaceTokenKind.INSERTED), GapSpan(8, 9, SpaceTokenKind.LOCKED)],
        None,
    )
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


# ******************************************************************************
def testPreviewRendersAtScaledFont(app: QApplication) -> None:
    """The preview run renders larger than the widget's base font."""
    preview = SegmentPreviewWidget()
    preview.setFont(QFont("Arial", 16))
    docFont = preview.document().defaultFont()
    assert docFont.pointSizeF() == pytest.approx(16 * _PREVIEW_FONT_SCALE, rel=0.01)
    assert preview.font().pointSize() == 16  # the widget font stays the base


# ******************************************************************************
def testPreviewMinimumHeightGuardsOneLine(app: QApplication) -> None:
    """The preview reserves at least one line of height; a bigger font raises it."""
    preview = SegmentPreviewWidget()
    preview.setFont(QFont("Arial", 16))
    guard = preview.minimumHeight()
    assert guard > 0
    preview.setFont(QFont("Arial", 30))
    assert preview.minimumHeight() > guard


# ******************************************************************************
def _imageHasColor(image: QImage, color: QColor, tolerance: int = 48) -> bool:
    """Whether *image* holds at least one pixel close to *color*."""
    for y in range(image.height()):
        for x in range(image.width()):
            px = image.pixelColor(x, y)
            if (
                abs(px.red() - color.red()) <= tolerance
                and abs(px.green() - color.green()) <= tolerance
                and abs(px.blue() - color.blue()) <= tolerance
            ):
                return True
    return False


# ******************************************************************************
def testPreviewDrawsAllThreeSpaceShapes(app: QApplication) -> None:
    """Each space kind paints its own colour: green / pink-red / grey."""
    preview = SegmentPreviewWidget()
    preview.resize(400, 100)
    spans = [
        GapSpan(3, 4, SpaceTokenKind.INSERTED),
        GapSpan(7, 8, SpaceTokenKind.REMOVED),
        GapSpan(11, 12, SpaceTokenKind.LOCKED),
    ]
    preview.setRender("aaa bbb ccc ddd", spans, None)
    image = preview.grab().toImage()
    assert _imageHasColor(image, _PALETTE.tokenInserted), "inserted (green) missing"
    assert _imageHasColor(image, _PALETTE.tokenRemoved), "removed (pink/red) missing"
    assert _imageHasColor(image, _PALETTE.tokenLocked), "locked (grey) missing"


# ******************************************************************************
def testPreviewRendersTheTextItself(app: QApplication) -> None:
    """The phrase text is actually painted — the space glyphs' pens must not
    swallow it (``QTextLayout.draw`` paints in the painter's current pen, and
    the locked dot leaves it as ``NoPen``)."""
    preview = SegmentPreviewWidget()
    preview.resize(400, 100)
    # The LOCKED gap is drawn last, leaving the pen as NoPen; the text must
    # still render because the paint pass resets the pen before drawing it.
    preview.setRender(
        "dogs bark loudly",
        [GapSpan(4, 5, SpaceTokenKind.INSERTED), GapSpan(9, 10, SpaceTokenKind.LOCKED)],
        None,
    )
    image = preview.grab().toImage()
    text_color = preview.palette().color(QPalette.ColorRole.WindowText)
    assert _imageHasColor(image, text_color), "preview text not rendered"


# ******************************************************************************
def testDialogPassesGapKindsToThePreview(app: QApplication) -> None:
    """The dialog's space-token kinds reach the preview's gap spans."""
    dialog = _dialog(SAMPLE)  # phrase 0: INSERTED (dogs|bark) + LOCKED (bark|loudly)
    preview = _preview(dialog)
    spans = preview.gapSpans()
    assert [s.kind for s in spans] == [SpaceTokenKind.INSERTED, SpaceTokenKind.LOCKED]
    assert all(s.start < s.end for s in spans)  # both render


# ******************************************************************************
def testDialogRemovedGapIsZeroLengthInPreview(app: QApplication) -> None:
    """A REMOVED token (space gone) reaches the preview as a zero-length span."""
    dialog = _dialog([(0, 5, "ab cd")], _MergeHost())
    preview = _preview(dialog)
    spans = preview.gapSpans()
    assert len(spans) == 1
    assert spans[0].kind is SpaceTokenKind.REMOVED
    assert spans[0].start == spans[0].end  # space gone -> boundary span


# ******************************************************************************
def _child[T: QWidget](parent: QWidget, type_: type[T], name: str) -> T:
    """`findChild` with the house None-assertion (narrowed for pyrefly)."""
    widget = parent.findChild(type_, name)
    assert widget is not None
    return widget


# ******************************************************************************
def _dialog(
    items: list[tuple[int, int, str]], host: ProofreadHost | None = None
) -> ProofreadSegmentDialog:
    """Build a segment dialog over the mock host (house helper pattern)."""
    return ProofreadSegmentDialog(items, host)


SAMPLE: list[tuple[int, int, str]] = [
    (0, 15, "dogsbark loudly"),
    (15, 21, "e mail"),
    (21, 28, "run fox"),
]


# ******************************************************************************
def testDialogTitleDefaultsAndCounter(app: QApplication) -> None:
    """Title 'Proofread Text'; the mock host is the default; the counter reads."""
    dialog = _dialog(SAMPLE)
    assert dialog.windowTitle() == "Proofread Text"
    assert isinstance(dialog.host, MockProofreadHost)
    assert dialog.itemCount() == 3
    assert dialog.currentIndex() == 0
    counter = _child(dialog, QLabel, "phraseCounterLabel")
    assert counter.text() == "Document Phrase 1 of 3"


# ******************************************************************************
def testPhraseNavigationEndStop(app: QApplication) -> None:
    """Prev/Next move through the phrases and disable at each end."""
    dialog = _dialog(SAMPLE)
    prev = _child(dialog, QPushButton, "navPrev")
    nxt = _child(dialog, QPushButton, "navNext")
    assert prev.isEnabled() is False  # at phrase 0
    nxt.click()
    assert dialog.currentIndex() == 1
    nxt.click()
    assert dialog.currentIndex() == 2
    assert nxt.isEnabled() is False  # at the last phrase
    prev.click()
    assert dialog.currentIndex() == 1
    assert prev.isEnabled() is True


# ******************************************************************************
def testOriginalEditShowsThePhraseVerbatim(app: QApplication) -> None:
    """The read-only Original line edit carries the phrase's original text."""
    dialog = _dialog(SAMPLE)
    original = _child(dialog, QLineEdit, "originalEdit")
    assert original.isReadOnly() is True
    assert original.text() == "dogsbark loudly"
    _child(dialog, QPushButton, "navNext").click()
    assert original.text() == "e mail"


# ******************************************************************************
def testEmptyItemsOpensGracefully(app: QApplication) -> None:
    """Review Focus 1: zero phrases open without crashing; nav/Commit disabled."""
    dialog = _dialog([])
    assert dialog.itemCount() == 0
    assert _child(dialog, QPushButton, "navPrev").isEnabled() is False
    assert _child(dialog, QPushButton, "navNext").isEnabled() is False
    assert _child(dialog, QPushButton, "commitButton").isEnabled() is False
    counter = _child(dialog, QLabel, "phraseCounterLabel")
    assert counter.text() == "Document Phrase 0 of 0"


# ******************************************************************************
def testPhraseStatePersistsAcrossNavigation(app: QApplication) -> None:
    """An unedited phrase survives navigation unchanged.

    Accepted-phrase durability is pinned by
    ``testEnteringAcceptedPhraseKeepsItUntouched``.
    """
    dialog = _dialog(SAMPLE)
    nxt = _child(dialog, QPushButton, "navNext")
    nxt.click()
    nxt.click()
    nxt.click()  # end-stop: stays at the last phrase
    assert dialog.currentIndex() == 2
    _child(dialog, QPushButton, "navPrev").click()
    _child(dialog, QPushButton, "navPrev").click()
    assert dialog.currentIndex() == 0
    state = dialog._phraseStates[2]
    assert state.words == ["run", "fox"]  # untouched by the trip


# ******************************************************************************
def testDialogFontPropagatesToThePreview(app: QApplication) -> None:
    """Pin 12 at the dialog level: the dialog's font reaches the preview widget."""
    dialog = _dialog(SAMPLE)
    dialog.setFont(QFont("Arial", 16))
    preview = _child(dialog, SegmentPreviewWidget, "segmentPreview")
    assert preview.font().pointSize() == 16


# ******************************************************************************
class _MergeHost(MockProofreadHost):
    """'ab cd' splits to 'abcd' (a REMOVED token); every word is unknown."""

    def splitPhrase(self, text: str) -> str | None:
        return "abcd" if text == "ab cd" else None

    def isKnown(self, word: str) -> bool:
        return False


class _UnknownHeavyHost(MockProofreadHost):
    """No splits; every word unknown; one suggestion per word."""

    def splitPhrase(self, text: str) -> str | None:
        return None

    def isKnown(self, word: str) -> bool:
        return False

    def suggestions(self, word: str) -> Sequence[SuggestionOption]:
        return (SuggestionOption(word + "!", 1),)


# ******************************************************************************
def _preview(dialog: ProofreadSegmentDialog) -> SegmentPreviewWidget:
    """The dialog's segment preview widget."""
    return _child(dialog, SegmentPreviewWidget, "segmentPreview")


# ******************************************************************************
def testSwitchSnapsAllNonLockedGaps(app: QApplication) -> None:
    """Unchecking snaps every suggestion token off (original text); checking re-applies."""
    dialog = _dialog(SAMPLE)  # phrase 1: INSERTED + LOCKED
    check = _child(dialog, ToggleSwitch, "autoSegCheck")
    assert check.isChecked() is True
    check.setChecked(False)
    assert _preview(dialog).renderedText() == "dogsbark loudly"  # inserted space gone
    assert check.isChecked() is False
    check.setChecked(True)
    assert _preview(dialog).renderedText() == "dogs bark loudly"


# ******************************************************************************
def testTokenToggleMergesAndSplitsTheWordList(app: QApplication) -> None:
    """Model A: a space off merges the words; the unknown list follows the display."""
    dialog = _dialog(SAMPLE)
    preview = _preview(dialog)
    assert dialog.unknownWordCount() == 1
    assert dialog.currentWord() == "bark"
    preview.tokenToggled.emit(0)  # the INSERTED space between dogs/bark, off
    assert preview.renderedText() == "dogsbark loudly"
    assert dialog.unknownWordCount() == 1
    assert dialog.currentWord() == "dogsbark"  # the merged run is the reviewable word
    preview.tokenToggled.emit(0)  # back on
    assert dialog.currentWord() == "bark"


# ******************************************************************************
def testLockedGapToggleIsInert(app: QApplication) -> None:
    """A LOCKED space is never clickable: toggling it changes nothing."""
    dialog = _dialog(SAMPLE)
    before = _preview(dialog).renderedText()
    _preview(dialog).tokenToggled.emit(1)  # the LOCKED gap
    assert _preview(dialog).renderedText() == before
    assert _child(dialog, ToggleSwitch, "autoSegCheck").isChecked() is True


# ******************************************************************************
def testSwitchIsNotDerivedFromGaps(app: QApplication) -> None:
    """A manual gap tweak does not move the switch — it is not derived."""
    dialog = _dialog(SAMPLE)
    assert dialog._autoSegCheck.isChecked() is True  # default ON
    _preview(dialog).tokenToggled.emit(0)  # flip gap 0 off (the house tweak pattern)
    assert _preview(dialog).renderedText() == "dogsbark loudly"  # the tweak took effect
    assert dialog._autoSegCheck.isChecked() is True  # switch stays ON — not derived


# ******************************************************************************
def testSwitchToggleOnAcceptedPhraseResegments(app: QApplication) -> None:
    """Toggling the switch on an accepted phrase re-segments; the flag is unchanged."""
    dialog = _dialog(SAMPLE)
    dialog._phraseStates[0].accepted = True
    dialog._autoSegCheck.setChecked(False)  # explicit toggle on an accepted phrase
    gaps = dialog._phraseStates[0].gaps
    assert all(not g.on for g in gaps if g.kind is not SpaceTokenKind.LOCKED)
    assert dialog._phraseStates[0].accepted is True  # the flag is unchanged


# ******************************************************************************
def testSwitchStateCarriesAcrossNavigation(app: QApplication) -> None:
    """The switch widget holds its state across phrase navigation."""
    dialog = _dialog(SAMPLE)
    dialog._autoSegCheck.setChecked(False)
    _child(dialog, QPushButton, "navNext").click()
    assert dialog._autoSegCheck.isChecked() is False  # the widget holds its state


# ******************************************************************************
def testLeavingUnacceptedPhraseDiscardsEdits(app: QApplication) -> None:
    """Leaving an unaccepted phrase and coming back discards its edits."""
    dialog = _dialog(SAMPLE)
    _preview(dialog).tokenToggled.emit(0)  # gap 0 off -> merged 'dogsbark' (switch stays ON)
    assert _preview(dialog).renderedText() == "dogsbark loudly"
    dialog._goToPhrase(1)  # navigate away
    dialog._goToPhrase(0)  # come back (unaccepted)
    assert _preview(dialog).renderedText() == "dogs bark loudly"  # discarded + switch re-applied
    assert dialog._autoSegCheck.isChecked() is True  # switch state carried
    assert _box(dialog).text() == ""  # review inputs reset


# ******************************************************************************
def testEnteringAcceptedPhraseKeepsItUntouched(app: QApplication) -> None:
    """An accepted phrase is shown as-is on entry — no discard, no re-apply."""
    dialog = _dialog(SAMPLE)
    dialog._autoSegCheck.setChecked(False)  # switch OFF -> snaps phrase 0's gaps off
    dialog._phraseStates[0].accepted = True  # ...but phrase 0 is accepted
    dialog._goToPhrase(1)
    dialog._goToPhrase(0)
    assert dialog._autoSegCheck.isChecked() is False  # switch untouched
    gaps = dialog._phraseStates[0].gaps
    assert all(not g.on for g in gaps if g.kind is not SpaceTokenKind.LOCKED)  # kept off


# ******************************************************************************
def testEnteringUnacceptedPhraseAppliesTheSwitchState(app: QApplication) -> None:
    """Re-entering an unaccepted phrase applies the switch's current state (OFF)."""
    dialog = _dialog(SAMPLE)
    dialog._autoSegCheck.setChecked(False)  # switch OFF
    dialog._goToPhrase(1)  # leave phrase 0 (unaccepted)
    dialog._goToPhrase(0)  # re-enter: discard + apply the switch (OFF)
    gaps = dialog._phraseStates[0].gaps
    assert all(not g.on for g in gaps if g.kind is not SpaceTokenKind.LOCKED)
    assert dialog._autoSegCheck.isChecked() is False  # navigation never moves the switch


# ******************************************************************************
def testWordNavigationEndStopAndDropOutClamp(app: QApplication) -> None:
    """Word Prev/Next move with end-stop; a dropped current word moves to nearest."""
    dialog = _dialog([(0, 5, "ab cd")], _MergeHost())
    counter = _child(dialog, QLabel, "wordCounterLabel")
    assert dialog.unknownWordCount() == 1  # rendered 'abcd' is one unknown run
    assert counter.text() == "Word 1 of 1"
    wprev = _child(dialog, QPushButton, "wordPrev")
    wnext = _child(dialog, QPushButton, "wordNext")
    assert wprev.isEnabled() is False
    assert wnext.isEnabled() is False
    # space off -> two unknown words; nav to the second
    _preview(dialog).tokenToggled.emit(0)
    assert dialog.unknownWordCount() == 2
    assert dialog.currentWord() == "ab"
    wnext.click()
    assert dialog.currentWord() == "cd"
    assert wnext.isEnabled() is False  # end-stop at the last word
    # space back on -> the list shrinks to one; the current word clamps to nearest
    _preview(dialog).tokenToggled.emit(0)
    assert dialog.unknownWordCount() == 1
    assert dialog.currentWord() == "abcd"  # index 1 clamped to 0


# ******************************************************************************
def testPhraseWithoutUnknownWordsDisablesWordReview(app: QApplication) -> None:
    """Review Focus 2: a phrase with no unknown words disables the review inputs."""
    dialog = _dialog([(0, 7, "run fox")])
    assert dialog.unknownWordCount() == 0
    assert dialog.currentWord() is None
    assert _child(dialog, QLabel, "currentWordLabel").text() == "No unknown words"
    assert _child(dialog, QPushButton, "wordPrev").isEnabled() is False
    assert _child(dialog, QPushButton, "wordNext").isEnabled() is False


# ******************************************************************************
def testCurrentWordDisplayAndHighlight(app: QApplication) -> None:
    """Pin 6: the word text shows prominently and the preview highlights its span."""
    dialog = _dialog(SAMPLE)
    assert _child(dialog, QLabel, "currentWordLabel").text() == "bark"
    assert _child(dialog, QLabel, "wordCounterLabel").text() == "Word 1 of 1"
    # 'bark' occupies characters 5..9 of 'dogs bark loudly'
    assert _preview(dialog).currentWordSpan() == (5, 9)


# ******************************************************************************
def _pills(dialog: ProofreadSegmentDialog) -> list[SuggestionPill]:
    """The dialog's suggestion pills, in row order."""
    return dialog.findChildren(SuggestionPill, "suggestionPill")


# ******************************************************************************
def _box(dialog: ProofreadSegmentDialog) -> QLineEdit:
    """The dialog's Manual Edit box."""
    return _child(dialog, QLineEdit, "manualEdit")


# ******************************************************************************
def testPillRowRebuildsPerCurrentWord(app: QApplication) -> None:
    """Pills come from the host for the current word; empty state clears the row."""
    dialog = _dialog(SAMPLE)
    assert [p.option.text for p in _pills(dialog)] == ["bark", "barked", "barge"]
    _child(dialog, QPushButton, "navNext").click()  # 'e mail' -> rendered 'email', known
    assert _pills(dialog) == []  # no unknown words: no pills


# ******************************************************************************
def testPillSelectionIsExclusiveAndPopulatesTheBox(app: QApplication) -> None:
    """Clicking a pill selects it exclusively and writes its text to Manual Edit."""
    dialog = _dialog(SAMPLE)
    pills = _pills(dialog)
    pills[1].click()
    assert _box(dialog).text() == "barked"
    assert pills[1].isChecked() is True
    assert pills[0].isChecked() is False
    pills[2].click()
    assert _box(dialog).text() == "barge"
    assert pills[2].isChecked() is True
    assert pills[1].isChecked() is False
    # clicking the already-checked pill keeps it checked (choosing means selecting)
    pills[2].click()
    assert pills[2].isChecked() is True
    assert _box(dialog).text() == "barge"


# ******************************************************************************
def testManualEditClearsPillSelection(app: QApplication) -> None:
    """A real user edit clears the selection; a pill-driven write does not."""
    dialog = _dialog(SAMPLE)
    pills = _pills(dialog)
    pills[0].click()
    assert pills[0].isChecked() is True
    _box(dialog).setText("typed")  # user edit
    assert pills[0].isChecked() is False
    pills[1].click()  # pill-driven write keeps the selection
    assert pills[1].isChecked() is True


# ******************************************************************************
def testLearnButtonGatesOnNonBlankBox(app: QApplication) -> None:
    """Learn Word is enabled only while the box holds a non-blank word."""
    dialog = _dialog(SAMPLE)
    learn = _child(dialog, QPushButton, "learnButton")
    assert learn.isEnabled() is False
    _box(dialog).setText("   ")
    assert learn.isEnabled() is False
    _box(dialog).setText("bark")
    assert learn.isEnabled() is True


# ******************************************************************************
class _RejectingLearnHost(MockProofreadHost):
    """Records learns but refuses them (Review Focus 5)."""

    def learn(self, text: str) -> bool:
        self.learned.append(text)
        return False


# ******************************************************************************
def testAcceptChangeAppliesBoxTextAndAdvances(app: QApplication) -> None:
    """Accept writes the box text into the current run and moves to the next word."""
    dialog = _dialog([(0, 5, "ab cd")], _MergeHost())
    _preview(dialog).tokenToggled.emit(0)  # space off -> two unknown words
    assert dialog.currentWord() == "ab"
    _box(dialog).setText("zz")
    _child(dialog, QPushButton, "acceptButton").click()
    assert _preview(dialog).renderedText() == "zz cd"
    assert dialog.currentWord() == "cd"  # advanced
    assert dialog.reviewedCount() == 1
    assert _box(dialog).text() == ""  # reset


# ******************************************************************************
def testAcceptChangeIsPositionalWithDuplicateWords(app: QApplication) -> None:
    """Review Focus 3: the correction lands on the current occurrence, not an identical twin."""
    dialog = _dialog([(0, 8, "ab ab cd")], _UnknownHeavyHost())
    assert dialog.currentWord() == "ab"
    assert _preview(dialog).currentWordSpan() == (0, 2)  # the FIRST 'ab'
    _box(dialog).setText("zz")
    _child(dialog, QPushButton, "acceptButton").click()
    assert _preview(dialog).renderedText() == "zz ab cd"
    assert dialog.currentWord() == "ab"  # advanced to the second 'ab'
    assert _preview(dialog).currentWordSpan() == (3, 5)


# ******************************************************************************
def testAcceptChangeWithSpacesInBoxText(app: QApplication) -> None:
    """Review Focus 4: a free-form multi-word box text re-derives cleanly."""
    dialog = _dialog([(0, 5, "ab cd")], _UnknownHeavyHost())
    _box(dialog).setText("x y")
    _child(dialog, QPushButton, "acceptButton").click()
    assert _preview(dialog).renderedText() == "x y cd"  # the run split at the space
    assert dialog.currentWord() == "y"  # advanced within the re-derived list
    assert dialog.reviewedCount() == 1


# ******************************************************************************
def testEmptyBoxAcceptCountsAsReviewedWithNoChange(app: QApplication) -> None:
    """Spec §12 proposal: blank-box Accept = reviewed, no change, advance."""
    dialog = _dialog([(0, 5, "ab cd")], _UnknownHeavyHost())
    assert dialog.currentWord() == "ab"
    _child(dialog, QPushButton, "acceptButton").click()  # box untouched (blank)
    assert _preview(dialog).renderedText() == "ab cd"  # unchanged
    assert dialog.currentWord() == "cd"  # advanced
    assert dialog.reviewedCount() == 1


# ******************************************************************************
def testSkipAdvancesAndStaysAtTheEnd(app: QApplication) -> None:
    """Skip marks reviewed and advances; at the last word it stays (end-stop)."""
    dialog = _dialog([(0, 5, "ab cd")], _MergeHost())
    _preview(dialog).tokenToggled.emit(0)  # two unknown words
    skip = _child(dialog, QPushButton, "skipButton")
    skip.click()
    assert dialog.currentWord() == "cd"
    assert dialog.reviewedCount() == 1
    skip.click()
    assert dialog.currentWord() == "cd"  # end-stop: stays
    assert dialog.reviewedCount() == 2


# ******************************************************************************
def testLearnWordAddsDirectlyAndReEvaluates(app: QApplication) -> None:
    """Learn grabs the box text, bypasses dialogs, and may drop the current word."""
    host = MockProofreadHost()
    dialog = _dialog([(14, 20, "e mail")], host)
    _preview(dialog).tokenToggled.emit(0)  # REMOVED off -> 'e mail': 'e' unknown
    assert dialog.currentWord() == "e"
    _box(dialog).setText("e")
    _child(dialog, QPushButton, "learnButton").click()
    assert host.learned == ["e"]
    assert dialog.unknownWordCount() == 0  # 'e' now known: list empty
    assert dialog.currentWord() is None
    assert dialog.reviewedCount() == 0  # learn is not a review
    assert _box(dialog).text() == ""


# ******************************************************************************
def testLearnFailureShowsInlineFeedback(app: QApplication) -> None:
    """Review Focus 5: a refused learn shows inline feedback and changes nothing."""
    host = _RejectingLearnHost()
    dialog = _dialog(SAMPLE, host)
    assert dialog.currentWord() == "bark"
    _box(dialog).setText("bark")
    _child(dialog, QPushButton, "learnButton").click()
    assert host.learned == ["bark"]  # recorded, refused
    assert _child(dialog, QLabel, "learnFeedback").text() != ""
    assert dialog.currentWord() == "bark"  # unchanged
    assert dialog.unknownWordCount() == 1


# ******************************************************************************
def testResetPhraseRestoresInitialState(app: QApplication) -> None:
    """Reset restores tokens, corrections, review flags — per phrase."""
    dialog = _dialog(SAMPLE)
    _preview(dialog).tokenToggled.emit(0)  # INSERTED off -> the run merges to 'dogsbark'
    _box(dialog).setText("barked")
    _child(dialog, QPushButton, "acceptButton").click()  # a correction + review
    assert _preview(dialog).renderedText() == "barked loudly"  # the merged run corrected
    assert dialog.reviewedCount() == 1
    _child(dialog, QPushButton, "navNext").click()  # phrase 2
    _child(dialog, QPushButton, "navPrev").click()  # back to phrase 1
    _child(dialog, QPushButton, "resetButton").click()
    assert _preview(dialog).renderedText() == "dogs bark loudly"  # tokens restored
    assert dialog.reviewedCount() == 0
    assert dialog.currentWord() == "bark"  # word index reset
    assert _box(dialog).text() == ""
    assert _child(dialog, ToggleSwitch, "autoSegCheck").isChecked() is True
    # phrase 2 kept its own state through the trip
    _child(dialog, QPushButton, "navNext").click()
    assert _child(dialog, QLineEdit, "originalEdit").text() == "e mail"


# ******************************************************************************
def testQueuedChangesFiltersByAccepted(app: QApplication) -> None:
    """The queue holds only accepted phrases whose rendered text differs."""
    dialog = _dialog(SAMPLE)
    assert dialog.queuedChanges() == []  # nothing accepted yet
    dialog._phraseStates[0].accepted = True  # renders as "dogs bark loudly"
    assert dialog.queuedChanges() == [(0, 15, "dogs bark loudly")]


# ******************************************************************************
def testAcceptedPhraseWithoutChangesIsNotQueued(app: QApplication) -> None:
    """An accepted phrase whose rendered text equals its original is not queued."""
    dialog = _dialog(SAMPLE)
    dialog._phraseStates[2].accepted = True  # "run fox": known, rendered == original
    assert dialog.queuedChanges() == []


# ******************************************************************************
def testQueuedChangesDerivesAcrossPhrases(app: QApplication) -> None:
    """Accepted phrases contribute entries where their final text differs."""
    dialog = _dialog(SAMPLE)
    # phrase 0: applied segmentation changes the text; phrase 1: 'e mail' -> 'email';
    # phrase 2: 'run fox' renders unchanged and is not accepted
    dialog._phraseStates[0].accepted = True
    dialog._phraseStates[1].accepted = True
    assert dialog.queuedChanges() == [
        (0, 15, "dogs bark loudly"),
        (15, 21, "email"),
    ]


# ******************************************************************************
def testCommitEnabledOnlyWhenTheQueueIsNonEmpty(app: QApplication) -> None:
    """Commit gates on the accepted queue's non-emptiness."""
    dialog = _dialog([(0, 7, "run fox")])  # renders unchanged: empty queue
    assert _child(dialog, QPushButton, "commitButton").isEnabled() is False
    assert dialog.queuedChanges() == []
    dialog2 = _dialog(SAMPLE)
    assert _child(dialog2, QPushButton, "commitButton").isEnabled() is False  # none accepted
    dialog2._phraseStates[0].accepted = True
    dialog2._rederive()  # the gate refreshes there
    assert _child(dialog2, QPushButton, "commitButton").isEnabled() is True


# ******************************************************************************
def testCommitAcceptsAndCancelRejects(app: QApplication) -> None:
    """Commit All closes Accepted; Cancel closes Rejected and discards."""
    host = MockProofreadHost()
    dialog = _dialog(SAMPLE, host)
    assert _child(dialog, QPushButton, "commitButton").isEnabled() is False  # none accepted
    dialog._phraseStates[0].accepted = True
    dialog._rederive()
    _child(dialog, QPushButton, "commitButton").click()
    assert dialog.result() == QDialog.DialogCode.Accepted
    assert host.learned == []  # nothing learned en route

    otherHost = MockProofreadHost()
    other = _dialog(SAMPLE, otherHost)
    _box(other).setText("bark")
    _child(other, QPushButton, "learnButton").click()
    assert otherHost.learned == ["bark"]
    other._phraseStates[0].accepted = True  # so the queue is non-empty after the learn
    _child(other, QPushButton, "cancelButton").click()
    assert other.result() == QDialog.DialogCode.Rejected
    # discarding means no further state changes: the queue is still derivable,
    # and the dialog never touched a document (Phase 1 has none)
    assert other.queuedChanges() != []
