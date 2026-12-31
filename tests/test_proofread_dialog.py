# ******************************************************************************
# Copyright (c) 2026, RoXimn. All rights reserved.
# ******************************************************************************
"""Tests for the proofread dialog.

The dialog runs against ``MockProofreadHost`` (the seam's test double); the
suite runs headless via the offscreen Qt platform so no window is opened.
"""

import os
from collections.abc import Generator, Sequence
from typing import cast

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import (
    QColor,
    QFocusEvent,
    QFont,
    QFontMetrics,
    QImage,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPalette,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QWidget,
)

from pyraya.proofread_dialog import (
    _LEGEND_FONT_SCALE,
    _MUTED_ALPHA,
    _PREVIEW_FONT_SCALE,
    GapSpan,
    PhrasePreviewWidget,
    ProofreadDialog,
    ProofreadHost,
    SpaceToken,
    SpaceTokenKind,
    SuggestionOption,
    SuggestionPill,
    ToggleSwitch,
    _drawSpaceGlyph,
    _LegendGlyph,
    _OriginalField,
    _PreviewBorderState,
    _PrimaryActionButton,
    _WordPillButton,
    alignTokens,
    gapRenders,
    previewText,
)
from pyraya.theme import DarkStop, LightStop


# ******************************************************************************
@pytest.fixture()
def app() -> Generator[QCoreApplication | QApplication]:
    """Provide a single offscreen QApplication for the tests."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    yield app
    app.quit()


# ******************************************************************************
# The seam's test double — Phase 1's fake parent, moved out of the production
# module (Phase 2's widget passes the engine-backed adapter instead).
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
}


class MockProofreadHost:
    """A :class:`ProofreadHost` over fixture data — the seam's test double.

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
def testSpaceTokenKindHasNoRemoved() -> None:
    """REMOVED is retired: segmentation is insert-only (spec §6.1.2)."""
    assert {k.name for k in SpaceTokenKind} == {"LOCKED", "INSERTED"}


# ******************************************************************************
def testAlignTokensInsertsAndLocks() -> None:
    """An inserted space becomes an INSERTED token; an original space stays LOCKED."""
    words, gaps = alignTokens("dogsbark loudly", "dogs bark loudly")
    assert words == ["dogs", "bark", "loudly"]
    assert [g.kind for g in gaps] == [SpaceTokenKind.INSERTED, SpaceTokenKind.LOCKED]
    assert all(g.on for g in gaps)
    assert previewText(words, gaps) == "dogs bark loudly"


# ******************************************************************************
def testAlignTokensIsInsertOnly() -> None:
    """A split that only inserts spaces yields INSERTED/LOCKED; an
    already-spaced phrase is a no-op (every gap LOCKED)."""
    words, gaps = alignTokens("dogsbark loudly", "dogs bark loudly")
    assert words == ["dogs", "bark", "loudly"]
    assert [g.kind for g in gaps] == [SpaceTokenKind.INSERTED, SpaceTokenKind.LOCKED]
    assert all(g.on for g in gaps)
    # no-op: split is None -> every gap LOCKED, text unchanged
    words2, gaps2 = alignTokens("e mail", None)
    assert words2 == ["e", "mail"]
    assert [g.kind for g in gaps2] == [SpaceTokenKind.LOCKED]
    assert previewText(words2, gaps2) == "e mail"


# ******************************************************************************
def testAlignTokensNoneSplitIsAllLocked() -> None:
    """No split outcome: the original's words, every gap LOCKED and rendering."""
    words, gaps = alignTokens("run fox", None)
    assert words == ["run", "fox"]
    assert [g.kind for g in gaps] == [SpaceTokenKind.LOCKED]
    assert previewText(words, gaps) == "run fox"


# ******************************************************************************
def testAlignTokensNoneSplitDropsTrailingWhitespace() -> None:
    """The None branch drops a trailing whitespace run like the split branch:
    the gap invariant holds and previewText does not raise."""
    words, gaps = alignTokens("run fox ", None)
    assert words == ["run", "fox"]
    assert len(gaps) == len(words) - 1  # the documented invariant
    assert [g.kind for g in gaps] == [SpaceTokenKind.LOCKED]
    assert previewText(words, gaps) == "run fox"  # no ValueError


# ******************************************************************************
def testPreviewTextHonoursInsertOnlyStates() -> None:
    """LOCKED always renders; INSERTED renders when on, merges when off."""
    locked = SpaceToken(SpaceTokenKind.LOCKED, False, " ")
    insertedOn = SpaceToken(SpaceTokenKind.INSERTED, True, " ")
    insertedOff = SpaceToken(SpaceTokenKind.INSERTED, False, " ")
    assert previewText(["a", "b"], [locked]) == "a b"
    assert previewText(["a", "b"], [insertedOn]) == "a b"
    assert previewText(["a", "b"], [insertedOff]) == "ab"
    assert gapRenders(locked) is True
    assert gapRenders(insertedOff) is False


# ******************************************************************************
def testPreviewTextRejectsWrongGapCount() -> None:
    """previewText raises when the gaps do not hold one token per gap."""
    with pytest.raises(ValueError):
        previewText(["a", "b"], [])


# ******************************************************************************
def testMockHostSatisfiesTheProtocol() -> None:
    """The mock implements the seam: splits, lookups, tiered suggestions, learn."""
    host = MockProofreadHost()
    assert isinstance(host, ProofreadHost)
    assert host.splitPhrase("dogsbark loudly") == "dogs bark loudly"
    assert host.splitPhrase("run fox") is None
    assert host.splitPhrase("e mail") is None  # insert-only: no removal split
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

    import pyraya.proofread_dialog as seg

    source = inspect.getsource(seg)
    for banned in ("romanalfaz", "roman_input", "RomanInputEngine", "pyraya.proofread"):
        assert banned not in source


# ******************************************************************************
def testDialogModuleCarriesNoHardcodedColours() -> None:
    """Every colour the module paints comes from a theme token: no hardcoded
    QColor constructor call (0x, decimal, or string literal). The computed
    alpha-copy helper (QColor(colour.red(), colour.green(), colour.blue(),
    alpha)) takes no literal and stays; QColor type references are not calls."""
    import inspect
    import re

    import pyraya.proofread_dialog as seg

    source = inspect.getsource(seg)
    assert re.search(r"QColor\(\s*(?:0x|\d|['\"])", source) is None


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
def testSuggestionPillCheckDoesNotReflowWidth(app: QApplication) -> None:
    """Checking a pill reserves the tick's advance in every state, so the
    selection never reflows the row (the base hint measures the text)."""
    pill = SuggestionPill(SuggestionOption("test", 0))
    width = pill.sizeHint().width()
    pill.setChecked(True)
    assert pill.sizeHint().width() == width
    assert pill.text().startswith("✓")


# ******************************************************************************
def testSuggestionPillTierColoursDiffer(app: QApplication) -> None:
    """The three tiers paint their own colour (green / orange / red)."""
    colours = (
        LightStop.semantic.success.foreground,
        LightStop.semantic.warning.foreground,
        LightStop.semantic.danger.foreground,
    )
    # the three tier colours are distinct ...
    assert len({(c.red(), c.green(), c.blue()) for c in colours}) == 3
    # ... and each tier's pill paints its own colour (border or tint).
    for tier, colour in enumerate(colours):
        pill = SuggestionPill(SuggestionOption(f"w{tier}", tier))
        pill.resize(pill.sizeHint())
        pill.show()
        app.processEvents()
        assert _hasColorNear(pill.grab().toImage(), colour), f"tier {tier} colour missing"


# ******************************************************************************
def testPreviewIsOneShapedRun(app: QApplication) -> None:
    """The whole phrase is one block whose layout is one QTextLayout run."""
    preview = PhrasePreviewWidget()
    preview.resize(400, 100)
    spans = [GapSpan(4, 5, SpaceTokenKind.INSERTED), GapSpan(9, 10, SpaceTokenKind.LOCKED)]
    preview.setRender("dogs bark loudly", spans, [(5, 9)])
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
    assert preview.unknownSpans() == [(5, 9)]
    assert preview.gapSpans() == spans


# ******************************************************************************
def testPreviewWrapsAtWordBoundaries(app: QApplication) -> None:
    """A narrow widget wraps the phrase into multiple centred lines."""
    preview = PhrasePreviewWidget()
    preview.resize(120, 200)
    spans = [
        GapSpan(s, e, SpaceTokenKind.INSERTED)
        for s, e in [(4, 5), (9, 10), (16, 17), (20, 21), (25, 26), (31, 32), (34, 35)]
    ]
    preview.setRender("dogs bark loudly and more words to wrap", spans, [])
    doc = preview.document()
    doc.size()  # force layout
    layout = doc.firstBlock().layout()
    assert layout is not None
    assert layout.lineCount() > 1


# ******************************************************************************
def testPreviewFontChangeRelayouts(app: QApplication) -> None:
    """A font change re-lays out the run with the new metrics."""
    from PySide6.QtGui import QFont

    preview = PhrasePreviewWidget()
    # Width chosen so the two (scaled) font sizes wrap to different line
    # counts; at the old 120px both saturated at the same count.
    preview.resize(200, 400)
    preview.setFont(QFont("Arial", 8))
    spans = [
        GapSpan(s, e, SpaceTokenKind.INSERTED)
        for s, e in [(4, 5), (9, 10), (16, 17), (20, 21), (25, 26), (31, 32), (34, 35)]
    ]
    preview.setRender("dogs bark loudly and more words to wrap", spans, [])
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
def _clickWithMods(widget: QWidget, pos: QPoint, modifiers: Qt.KeyboardModifier) -> None:
    """Send a left-button press with *modifiers* at ``pos`` (widget coordinates)."""
    event = QMouseEvent(
        QEvent.Type.MouseButtonPress,
        QPointF(pos),
        widget.mapToGlobal(pos),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        modifiers,
    )
    QApplication.sendEvent(widget, event)


# ******************************************************************************
def _key(
    widget: QWidget, key: int, modifiers: Qt.KeyboardModifier = Qt.KeyboardModifier.NoModifier
) -> None:
    """Send a key press to ``widget``."""
    event = QKeyEvent(QEvent.Type.KeyPress, key, modifiers)
    QApplication.sendEvent(widget, event)


# ******************************************************************************
def _wordCentre(preview: PhrasePreviewWidget, start: int, end: int) -> QPoint:
    """The widget-space centre point of the word run [*start*, *end*)."""
    layout = preview.document().firstBlock().layout()
    line = layout.lineForTextPosition(start)
    x1 = cast("tuple[float, float]", line.cursorToX(start))[0]
    x2 = cast("tuple[float, float]", line.cursorToX(end))[0]
    return QPoint(int((x1 + x2) / 2), int(line.position().y() + line.height() / 2))


# ******************************************************************************
def _dblClick(widget: QWidget, pos: QPoint) -> None:
    """Send a MouseButtonDblClick event at ``pos`` (widget coordinates)."""
    event = QMouseEvent(
        QEvent.Type.MouseButtonDblClick,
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
    preview = PhrasePreviewWidget()
    preview.resize(400, 100)
    preview.setRender(
        "dogs bark loudly",
        [GapSpan(4, 5, SpaceTokenKind.INSERTED), GapSpan(9, 10, SpaceTokenKind.LOCKED)],
        [],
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
    preview = PhrasePreviewWidget()
    preview.resize(400, 100)
    # gap 0 is off: zero-length span at the dogs|bark merge boundary;
    # gap 1 is the rendered whitespace of 'dogsbark loudly'
    preview.setRender(
        "dogsbark loudly",
        [GapSpan(4, 4, SpaceTokenKind.INSERTED), GapSpan(8, 9, SpaceTokenKind.LOCKED)],
        [],
    )
    pos = preview.gapPos(0)
    assert preview.tokenAt(pos.toPoint()) == 0
    assert preview.tokenAt(QPoint(5, 500)) is None  # far outside: no token


# ******************************************************************************
def testRtlRenderedGapWiderThanToleranceHits(app: QApplication) -> None:
    """A rendered RTL gap hits at its centre at any width — the zone is
    direction-independent.

    RTL text runs right-to-left, so the rendered span's end x is smaller
    than its start x: the hit zone spans min..max of the two ends' x, never
    an inverted interval. Pinned with a wide run-together span (wider than
    any font's space advance): under an LTR-assuming check the zone was
    empty and the marker unclickable — the font-dependent toggle bug, where
    only fonts whose space advance happened to fit under the tolerance
    responded to clicks.
    """
    preview = PhrasePreviewWidget()
    preview.resize(400, 100)
    text = "آجکا دن اچھاگزارابہتدیرازہے"
    run = "اچھاگزارابہتدیراز"
    start = text.index(run)
    preview.setRender(
        text,
        [GapSpan(start, start + len(run), SpaceTokenKind.INSERTED)],
        [],
    )
    pos = preview.gapPos(0)
    assert preview.tokenAt(pos.toPoint()) == 0
    fired: list[int] = []
    preview.tokenToggled.connect(fired.append)
    _click(preview, pos.toPoint())
    assert fired == [0]


# ******************************************************************************
def testRtlAdjacentGapsNearestWins(app: QApplication) -> None:
    """Two markers closer than their zones: the click picks the nearest one.

    Dense scripts pack word boundaries closer than the generous hit zones;
    the hit-test reports the zone nearest the click (tie: the glyph centre
    nearest), never the first index whose zone happens to cover it — the
    marker the user clicked must be the one that toggles.
    """
    preview = PhrasePreviewWidget()
    preview.resize(400, 100)
    # Two zero-length boundaries one character apart — a few pixels in any font.
    preview.setRender(
        "آجکا",
        [
            GapSpan(1, 1, SpaceTokenKind.INSERTED),
            GapSpan(2, 2, SpaceTokenKind.INSERTED),
        ],
        [],
    )
    for index in (0, 1):
        pos = preview.gapPos(index)
        assert preview.tokenAt(pos.toPoint()) == index


# ******************************************************************************
def testGenerousXZoneAroundTheMarker(app: QApplication) -> None:
    """The hit zone is generous: clicks a few pixels off the marker still
    toggle it; clicks well outside miss.

    The marker glyph is a thin bar and clicks arrive as integer pixels — a
    click landing a few pixels away from the boundary must still hit. The
    zone is the gap's position ± the generous tolerance; beyond it, no hit.
    """
    preview = PhrasePreviewWidget()
    preview.resize(400, 100)
    preview.setRender("آجکا", [GapSpan(2, 2, SpaceTokenKind.INSERTED)], [])
    pos = preview.gapPos(0)
    x = round(pos.x())
    y = round(pos.y())
    for dx in (-10, -5, 0, 5, 10):
        assert preview.tokenAt(QPoint(x + dx, y)) == 0, dx
    for dx in (-25, 25):
        assert preview.tokenAt(QPoint(x + dx, y)) is None, dx


# ******************************************************************************
def testYBandToleranceAroundTheLine(app: QApplication) -> None:
    """The hit band reaches a few pixels above and below the gap's line.

    A click that misses the line band by a few pixels — the user aims at
    the marker, not at the exact band — still toggles it; clicks far from
    the line miss.
    """
    preview = PhrasePreviewWidget()
    preview.resize(400, 100)
    preview.setRender("آجکا", [GapSpan(2, 2, SpaceTokenKind.INSERTED)], [])
    layout = preview.document().firstBlock().layout()
    line = layout.lineAt(0)
    x = round(preview.gapPos(0).x())
    bottom = round(line.position().y() + line.height())
    assert preview.tokenAt(QPoint(x, bottom + 4)) == 0
    assert preview.tokenAt(QPoint(x, bottom + 20)) is None
    assert preview.tokenAt(QPoint(x, -4)) == 0  # above the first line
    assert preview.tokenAt(QPoint(x, -20)) is None


# ******************************************************************************
def testCtrlClickRequestsArmAndPlainClickToggles(app: QApplication) -> None:
    """Ctrl+left-click emits tokenArmRequested with the hit index; a plain click
    over a marker still toggles (the historic gesture is untouched)."""
    preview = PhrasePreviewWidget()
    preview.resize(400, 100)
    preview.setRender(
        "dogs bark loudly",
        [GapSpan(4, 5, SpaceTokenKind.INSERTED), GapSpan(9, 10, SpaceTokenKind.LOCKED)],
        [],
    )
    armed: list[object] = []
    toggled: list[int] = []
    preview.tokenArmRequested.connect(armed.append)
    preview.tokenToggled.connect(toggled.append)
    ctrl = Qt.KeyboardModifier.ControlModifier
    _clickWithMods(preview, preview.gapPos(0).toPoint(), ctrl)
    _clickWithMods(preview, preview.gapPos(5).toPoint(), ctrl)  # no marker here
    assert armed == [0, None]
    _click(preview, preview.gapPos(0).toPoint())  # plain click still toggles
    assert toggled == [0]


# ******************************************************************************
def testPlainClickWhileArmedDisarmsOnly(app: QApplication) -> None:
    """A plain left-click while armed emits tokenDisarmRequested and swallows
    the toggle."""
    preview = PhrasePreviewWidget()
    preview.resize(400, 100)
    preview.setRender("dogs bark loudly", [GapSpan(4, 5, SpaceTokenKind.INSERTED)], [])
    preview.setArmedGap(0)
    disarmed: list[int] = []
    toggled: list[int] = []
    preview.tokenDisarmRequested.connect(lambda: disarmed.append(1))
    preview.tokenToggled.connect(toggled.append)
    _click(preview, preview.gapPos(0).toPoint())
    assert disarmed == [1]
    assert toggled == []  # the toggle was swallowed


# ******************************************************************************
def testStepKeysAndEscWhileArmed(app: QApplication) -> None:
    """Left/Right emit boundaryStep(∓1); Esc emits tokenDisarmRequested —
    only while a gap is armed."""
    preview = PhrasePreviewWidget()
    preview.resize(400, 100)
    preview.setRender("dogs bark loudly", [GapSpan(4, 5, SpaceTokenKind.INSERTED)], [])
    steps: list[int] = []
    disarmed: list[int] = []
    preview.boundaryStep.connect(steps.append)
    preview.tokenDisarmRequested.connect(lambda: disarmed.append(1))
    # Not armed: keys are inert.
    _key(preview, Qt.Key.Key_Left)
    _key(preview, Qt.Key.Key_Escape)
    assert steps == [] and disarmed == []
    preview.setArmedGap(0)
    _key(preview, Qt.Key.Key_Left)
    _key(preview, Qt.Key.Key_Right)
    _key(preview, Qt.Key.Key_Escape)
    assert steps == [-1, 1]
    assert disarmed == [1]


# ******************************************************************************
def testEnterWhileArmedDisarmsInsteadOfAdvancing(app: QApplication) -> None:
    """While a gap is armed, Return and Enter end the gesture through
    tokenDisarmRequested (the moved position is kept by the dialog's disarm
    funnel), mirroring QDialog's own Enter condition: plain Return/Enter,
    plus Enter with the keypad modifier. A modified Enter is inert, and with
    no gap armed the keys pass through."""
    preview = PhrasePreviewWidget()
    preview.resize(400, 100)
    preview.setRender("dogs bark loudly", [GapSpan(4, 5, SpaceTokenKind.INSERTED)], [])
    disarmed: list[int] = []
    preview.tokenDisarmRequested.connect(lambda: disarmed.append(1))
    # Not armed: the keys are inert.
    _key(preview, Qt.Key.Key_Return)
    _key(preview, Qt.Key.Key_Enter)
    assert disarmed == []
    preview.setArmedGap(0)
    _key(preview, Qt.Key.Key_Return)
    assert disarmed == [1]
    _key(preview, Qt.Key.Key_Enter)  # main-board Enter (no modifier)
    assert disarmed == [1, 1]
    _key(preview, Qt.Key.Key_Enter, Qt.KeyboardModifier.KeypadModifier)  # keypad Enter
    assert disarmed == [1, 1, 1]
    _key(preview, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)  # modified: inert
    _key(preview, Qt.Key.Key_Enter, Qt.KeyboardModifier.ShiftModifier)  # not keypad: inert
    assert disarmed == [1, 1, 1]


# ******************************************************************************
def testSetArmedGapManagesFocusPolicy(app: QApplication) -> None:
    """Arming sets StrongFocus (and focus); disarming restores NoFocus; a
    no-change call is silent."""
    preview = PhrasePreviewWidget()
    preview.resize(400, 100)
    preview.setRender("dogs bark loudly", [GapSpan(4, 5, SpaceTokenKind.INSERTED)], [])
    assert preview.focusPolicy() == Qt.FocusPolicy.NoFocus
    preview.setArmedGap(0)
    assert preview.focusPolicy() == Qt.FocusPolicy.StrongFocus
    preview.setArmedGap(None)
    assert preview.focusPolicy() == Qt.FocusPolicy.NoFocus


# ******************************************************************************
def testStepEdgeCharIsDirectionAgnosticAcrossScripts(app: QApplication) -> None:
    """stepEdgeChar returns the crossing character's logical position, read
    off the rendered geometry — LTR and RTL map the visual direction
    oppositely (probed: LTR x(3)<x(4), RTL x(3)>x(4))."""
    preview = PhrasePreviewWidget()
    preview.resize(400, 100)
    preview.setRender("abc def", [GapSpan(3, 4, SpaceTokenKind.INSERTED)], [])
    assert preview.stepEdgeChar(0, -1) == 2  # left crosses the left word's last char
    assert preview.stepEdgeChar(0, +1) == 4  # right crosses the right word's first char
    preview.setRender("کام کر", [GapSpan(3, 4, SpaceTokenKind.INSERTED)], [])
    assert preview.stepEdgeChar(0, -1) == 4  # RTL left crosses the logical-right word's first char
    assert preview.stepEdgeChar(0, +1) == 2  # RTL right crosses the logical-left word's last char
    # Off gap and out-of-range: None.
    preview.setRender("dogsbark", [GapSpan(4, 4, SpaceTokenKind.INSERTED)], [])
    assert preview.stepEdgeChar(0, -1) is None
    assert preview.stepEdgeChar(7, -1) is None


# ******************************************************************************
def testWordAtHitsTheWordRun(app: QApplication) -> None:
    """wordAt reports the word run covering the point, or None."""
    preview = PhrasePreviewWidget()
    preview.resize(400, 100)
    preview.setRender("dogs bark loudly", [GapSpan(4, 5, SpaceTokenKind.INSERTED)], [])
    assert preview.wordAt(_wordCentre(preview, 0, 4)) == (0, 4, "dogs")
    assert preview.wordAt(_wordCentre(preview, 5, 9)) == (5, 9, "bark")
    assert preview.wordAt(QPoint(5, 500)) is None  # far outside: no run


# ******************************************************************************
def testDoubleClickSelectsTheWordRun(app: QApplication) -> None:
    """A double-click over a word emits wordDoubleClicked with its run."""
    preview = PhrasePreviewWidget()
    preview.resize(400, 100)
    preview.setRender("dogs bark loudly", [GapSpan(4, 5, SpaceTokenKind.INSERTED)], [])
    selected: list[tuple] = []
    preview.wordDoubleClicked.connect(lambda s, e, t: selected.append((s, e, t)))
    _dblClick(preview, _wordCentre(preview, 5, 9))  # 'bark', away from the marker
    assert selected == [(5, 9, "bark")]


# ******************************************************************************
def testDoubleClickInMarkerTerritorySelectsNothing(app: QApplication) -> None:
    """A double-click landing in a gap marker's hit zone selects no word —
    marker territory stays a marker gesture (Review Focus 5)."""
    preview = PhrasePreviewWidget()
    preview.resize(400, 100)
    preview.setRender("dogs bark loudly", [GapSpan(4, 5, SpaceTokenKind.INSERTED)], [])
    selected: list[tuple] = []
    preview.wordDoubleClicked.connect(lambda s, e, t: selected.append((s, e, t)))
    _dblClick(preview, preview.gapPos(0).toPoint())  # on the marker
    assert selected == []


# ******************************************************************************
def testDoubleClickOnOffInsertedMarkerSelectsNothing(app: QApplication) -> None:
    """A double-click on an off (zero-length) suggested-space marker stays
    marker territory — the merge boundary does not leak into the word runs."""
    preview = PhrasePreviewWidget()
    preview.resize(400, 100)
    preview.setRender("dogsbark loudly", [GapSpan(4, 4, SpaceTokenKind.INSERTED)], [])
    selected: list[tuple] = []
    preview.wordDoubleClicked.connect(lambda s, e, t: selected.append((s, e, t)))
    _dblClick(preview, preview.gapPos(0).toPoint())  # on the off marker
    assert selected == []


# ******************************************************************************
def testPreviewScrollsOnExtremeOverflow(app: QApplication) -> None:
    """A word wider than the widget scrolls horizontally instead of wrapping."""
    preview = PhrasePreviewWidget()
    preview.resize(100, 60)
    preview.setRender("supercalifragilisticexpealidocious", [], [])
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
def testPreviewZeroDeltaWheelLeavesTheOffsetUnchanged(app: QApplication) -> None:
    """A zero-delta wheel carries no scroll direction: it must leave the
    offset unchanged (passing through to the base handler) instead of
    nudging it toward the run's start — the step floor would otherwise
    invent a 1px move from a directionless event."""
    preview = PhrasePreviewWidget()
    preview.resize(100, 60)
    preview.setRender("supercalifragilisticexpealidocious", [], [])

    def wheel(angleY: int) -> QWheelEvent:
        return QWheelEvent(
            QPointF(50, 30),
            QPointF(50, 30),
            QPoint(0, 0),
            QPoint(0, angleY),
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase,
            False,
        )

    # Park the offset away from 0 so a 1px nudge is observable.
    QApplication.sendEvent(preview, wheel(-120))
    parked = preview.horizontalScrollOffset()
    assert parked > 0
    QApplication.sendEvent(preview, wheel(0))
    assert preview.horizontalScrollOffset() == parked


# ******************************************************************************
def testPreviewRendersAtScaledFont(app: QApplication) -> None:
    """The preview run renders larger than the widget's base font."""
    preview = PhrasePreviewWidget()
    preview.setFont(QFont("Arial", 16))
    docFont = preview.document().defaultFont()
    assert docFont.pointSizeF() == pytest.approx(16 * _PREVIEW_FONT_SCALE, rel=0.01)
    assert preview.font().pointSize() == 16  # the widget font stays the base


# ******************************************************************************
def testPreviewMinimumHeightIsGoldenRatioOfRenderFont(app: QApplication) -> None:
    """The preview's minimum height is a golden-ratio multiple of the render
    font's line height — strictly taller than one line, and it rises with the
    font."""
    phi = (1.0 + 5.0**0.5) / 2
    preview = PhrasePreviewWidget()
    preview.setFont(QFont("Arial", 16))
    lineHeight = QFontMetrics(preview._renderFont()).height()
    assert preview.minimumHeight() == round(phi * lineHeight)
    assert preview.minimumHeight() > lineHeight
    preview.setFont(QFont("Arial", 30))
    biggerLine = QFontMetrics(preview._renderFont()).height()
    assert preview.minimumHeight() == round(phi * biggerLine)


# ******************************************************************************
# Marker-colour scan tolerance for the dialog-level pixel tests. After the
# Phase 2 convergence the wavy unknown-word underline shares the rejected
# marker's colour (the danger role's foreground), so the scans must still
# separate the underline's anti-aliased fringe from a drawn marker: the
# thin wavy stroke's closest pixel sits ~78 away (max channel difference)
# from the full colour (probed 2026-12-24), while a genuinely drawn marker
# keeps pure-core pixels (difference 0). 12 separates the two populations:
# the underline never matches, a drawn marker always does.
_MARKER_SCAN_TOLERANCE = 12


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
def _washComposite(token: QColor, base: QColor) -> QColor:
    """The SrcOver composite of *token* (alpha *a*) painted over *base*.

    Per channel ``a*c + (255-a)*b``, rounded — what a translucent wash
    actually reads as on screen. A wash token's raw RGB never appears in a
    grab (alpha 48/64 over an opaque surface blends toward the base), so
    tint pins compare against this composite, not the raw token.
    """
    a = token.alpha() / 255.0
    return QColor(
        round(a * token.red() + (1 - a) * base.red()),
        round(a * token.green() + (1 - a) * base.green()),
        round(a * token.blue() + (1 - a) * base.blue()),
    )


# ******************************************************************************
def testPreviewDrawsAllThreeSpaceShapes(app: QApplication) -> None:
    """Each marker paints its own colour: green line / red dashed line / orange dot."""
    preview = PhrasePreviewWidget()
    preview.resize(400, 100)
    # 'aaa bbbccc ddd': gap 0 INSERTED on (green line across 3..4), gap 1
    # INSERTED off (red dashed line at the 7 merge boundary), gap 2 LOCKED
    # (orange dot across 10..11).
    spans = [
        GapSpan(3, 4, SpaceTokenKind.INSERTED),
        GapSpan(7, 7, SpaceTokenKind.INSERTED),
        GapSpan(10, 11, SpaceTokenKind.LOCKED),
    ]
    preview.setRender("aaa bbbccc ddd", spans, [])
    image = preview.grab().toImage()
    assert _imageHasColor(image, LightStop.semantic.success.foreground), "inserted (green) missing"
    assert _imageHasColor(image, LightStop.semantic.danger.foreground), "rejected (red) missing"
    assert _imageHasColor(image, LightStop.semantic.warning.foreground), "locked (orange) missing"


# ******************************************************************************
def testArmedMarkerPaintsItsGlyphInThePrimaryRole(app: QApplication) -> None:
    """The armed marker's own glyph paints in the primary role's foreground —
    the marker's green is gone while armed (the highlight replaces the
    glyph's colour; it is not a badge added over it) — and disarming
    restores the green and removes the primary."""
    preview = PhrasePreviewWidget()
    preview.resize(400, 100)
    preview.setRender("dogs bark loudly", [GapSpan(4, 5, SpaceTokenKind.INSERTED)], [])
    primary = LightStop.semantic.primary.foreground
    green = LightStop.semantic.success.foreground
    image = preview.grab().toImage()
    assert _imageHasColor(image, green, tolerance=_MARKER_SCAN_TOLERANCE)
    assert not _imageHasColor(image, primary, tolerance=_MARKER_SCAN_TOLERANCE)
    preview.setArmedGap(0)
    image = preview.grab().toImage()
    assert _imageHasColor(image, primary, tolerance=_MARKER_SCAN_TOLERANCE)
    assert not _imageHasColor(image, green, tolerance=_MARKER_SCAN_TOLERANCE)
    preview.setArmedGap(None)
    image = preview.grab().toImage()
    assert _imageHasColor(image, green, tolerance=_MARKER_SCAN_TOLERANCE)
    assert not _imageHasColor(image, primary, tolerance=_MARKER_SCAN_TOLERANCE)


# ******************************************************************************
def testArmedGlyphFollowsTheDarkPalette(app: QApplication) -> None:
    """The armed glyph re-resolves from the dark stop's primary foreground per
    paint, and the marker's own dark green is gone while armed."""
    preview = PhrasePreviewWidget()
    preview.resize(400, 100)
    preview.setRender("dogs bark loudly", [GapSpan(4, 5, SpaceTokenKind.INSERTED)], [])
    preview.setPalette(_darkPalette())
    preview.setArmedGap(0)
    image = preview.grab().toImage()
    assert _hasColorNear(image, DarkStop.semantic.primary.foreground)
    assert not _hasColorNear(image, LightStop.semantic.primary.foreground)
    assert not _hasColorNear(image, DarkStop.semantic.success.foreground)


# ******************************************************************************
def _glyphRows(image: QImage, color: QColor, tolerance: int = 64) -> list[int]:
    """The image rows holding at least one pixel close to *color*."""
    rows: list[int] = []
    for y in range(image.height()):
        for x in range(image.width()):
            px = image.pixelColor(x, y)
            if (
                abs(px.red() - color.red()) <= tolerance
                and abs(px.green() - color.green()) <= tolerance
                and abs(px.blue() - color.blue()) <= tolerance
            ):
                rows.append(y)
                break
    return rows


# ******************************************************************************
def _glyphRowInk(image: QImage, color: QColor, row: int, tolerance: int = 64) -> int:
    """The row's total ink: the summed alphas of the pixels close to *color*.

    Alpha-weighted on purpose: a rounded cap's extreme row paints a faint,
    narrow arc, while a flat cap paints the full pen width at full opacity —
    counting pixels alone would let the faint arc fringe read as full width.
    """
    ink = 0
    for x in range(image.width()):
        px = image.pixelColor(x, row)
        if (
            abs(px.red() - color.red()) <= tolerance
            and abs(px.green() - color.green()) <= tolerance
            and abs(px.blue() - color.blue()) <= tolerance
        ):
            ink += px.alpha()
    return ink


# ******************************************************************************
def testSpaceGlyphBarsShareHeightWithRoundedCaps(app: QApplication) -> None:
    """The accepted (green) and rejected (red) bars paint at the same visual
    height, with rounded caps.

    The round cap reaches ``width / 2`` past each endpoint, so the drawn ends
    are inset by that much: both bars' visual extents equal the nominal
    *height*. The bars' extreme rows carry less ink than their middles (the
    cap arcs taper) — a flat cap would paint the full pen width at full
    opacity from the very first row.
    """
    nominal = 24.0

    def render(on: bool) -> QImage:
        image = QImage(40, 60, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        _drawSpaceGlyph(
            painter, SpaceTokenKind.INSERTED, on, QPointF(20.0, 30.0), nominal, 8.0, LightStop
        )
        painter.end()
        return image

    green = render(True)
    red = render(False)
    greenRows = _glyphRows(green, LightStop.semantic.success.foreground)
    redRows = _glyphRows(red, LightStop.semantic.danger.foreground)
    assert greenRows, "green bar missing"
    assert redRows, "red bar missing"
    greenExtent = greenRows[-1] - greenRows[0] + 1
    redExtent = redRows[-1] - redRows[0] + 1
    # Same visual height: both bars span the nominal extent (the dashed
    # bar's last dash may fall short of the pattern's end by a pixel or two).
    assert abs(greenExtent - redExtent) <= 2
    assert abs(greenExtent - nominal) <= 2
    # Rounded caps: each bar's extreme row tapers below its widest row.
    greenMid = max(_glyphRowInk(green, LightStop.semantic.success.foreground, r) for r in greenRows)
    assert _glyphRowInk(green, LightStop.semantic.success.foreground, greenRows[0]) < greenMid
    redMid = max(_glyphRowInk(red, LightStop.semantic.danger.foreground, r) for r in redRows)
    assert _glyphRowInk(red, LightStop.semantic.danger.foreground, redRows[0]) < redMid


# ******************************************************************************
def _pixelClose(image: QImage, x: int, y: int, color: QColor, tolerance: int = 24) -> bool:
    """Whether the pixel at (*x*, *y*) is close to *color*."""
    px = image.pixelColor(x, y)
    return (
        abs(px.red() - color.red()) <= tolerance
        and abs(px.green() - color.green()) <= tolerance
        and abs(px.blue() - color.blue()) <= tolerance
    )


# ******************************************************************************
def _hasColorNear(image: QImage, color: QColor, tolerance: int = _MARKER_SCAN_TOLERANCE) -> bool:
    """Whether *image* holds any pixel within *tolerance* of *color*.

    The paint-mechanism observation point: a widget that paints a theme
    colour leaves pure-core pixels for it (anti-aliased fringe stays
    further away), so a whole-image scan answers "did this widget paint
    that colour" without reading any stylesheet.
    """
    for y in range(image.height()):
        for x in range(image.width()):
            if _pixelClose(image, x, y, color, tolerance):
                return True
    return False


# ******************************************************************************
def testOriginalFieldCarriesTheReadOnlyScheme(app: QApplication) -> None:
    """The Original Text field reads as a recessed read-only surface per the
    reference — a grey-tinted background, grey text, and a thin light border
    (palette + paint, no stylesheet). The outline is fixed: the accepted
    marker lives on the preview panel, so no green ever appears on the field."""
    dialog = _dialog(SAMPLE)
    dialog.show()
    app.processEvents()
    field = _child(dialog, QLineEdit, "originalEdit")
    proofread = LightStop.proofread
    # the background and the ink ride the palette, resolved from the stop
    assert field.palette().color(QPalette.ColorRole.Base) == proofread.originalFieldBackground
    assert field.palette().color(QPalette.ColorRole.Text) == LightStop.ink
    # the thin border is painted in the stop's border colour
    assert _hasColorNear(field.grab().toImage(), proofread.originalFieldBorder)
    # Accepted: the scheme persists and the field stays green-free.
    _child(dialog, QPushButton, "acceptButton").click()
    _child(dialog, QPushButton, "navPrev").click()
    assert field.palette().color(QPalette.ColorRole.Base) == proofread.originalFieldBackground
    assert not _hasColorNear(field.grab().toImage(), LightStop.semantic.success.foreground)


# ******************************************************************************
def testPreviewPaintsTheEditableSurface(app: QApplication) -> None:
    """The preview paints the palette's Base surface — the input-surface
    contract the main editor shares — with the stop's visible border."""
    preview = PhrasePreviewWidget()
    preview.resize(300, 60)
    preview.setRender("aaa", [], [])
    # A distinctive Base (lightness 0.85 — still the light stop): the panel
    # must follow the palette, not a fixed value.
    tweaked = QPalette(preview.palette())
    tweaked.setColor(QPalette.ColorRole.Base, QColor(0xC8, 0xD8, 0xE8))
    preview.setPalette(tweaked)
    image = preview.grab().toImage()
    # Inside the border, away from the centred text: the palette's Base.
    assert _pixelClose(image, 6, 6, QColor(0xC8, 0xD8, 0xE8))
    assert _pixelClose(image, image.width() - 7, image.height() - 7, QColor(0xC8, 0xD8, 0xE8))
    # The edge: the visible border.
    assert _pixelClose(image, 0, image.height() // 2, LightStop.proofread.previewBorder)


# ******************************************************************************
def testPreviewBorderSwapsAcrossTheThreeStates(app: QApplication) -> None:
    """``setBorderStyle`` swaps the panel's border across the three states —
    paint-only, so the widget's geometry never changes: PLAIN is the thin
    border, IN_PROGRESS the 2px warning, ACCEPTED the 2px success."""
    preview = PhrasePreviewWidget()
    preview.resize(300, 60)
    preview.setRender("aaa", [], [])
    edgeY = 30
    # The default state is PLAIN: the thin border.
    image = preview.grab().toImage()
    assert _pixelClose(image, 0, edgeY, LightStop.proofread.previewBorder)
    # IN_PROGRESS: the 2px warning border.
    preview.setBorderStyle(_PreviewBorderState.IN_PROGRESS)
    image = preview.grab().toImage()
    assert _pixelClose(image, 0, edgeY, LightStop.semantic.warning.foreground)
    # The 2px frame: the second pixel is the warning, the third is the panel.
    assert _pixelClose(image, 1, edgeY, LightStop.semantic.warning.foreground)
    assert _pixelClose(image, 2, edgeY, preview.palette().color(QPalette.ColorRole.Base))
    # ACCEPTED: the 2px success border.
    preview.setBorderStyle(_PreviewBorderState.ACCEPTED)
    image = preview.grab().toImage()
    assert _pixelClose(image, 0, edgeY, LightStop.semantic.success.foreground)
    assert _pixelClose(image, 1, edgeY, LightStop.semantic.success.foreground)
    assert _pixelClose(image, 2, edgeY, preview.palette().color(QPalette.ColorRole.Base))
    # Back to PLAIN: the thin border.
    preview.setBorderStyle(_PreviewBorderState.PLAIN)
    image = preview.grab().toImage()
    assert _pixelClose(image, 0, edgeY, LightStop.proofread.previewBorder)


# ******************************************************************************
def testInProgressBorderIsWarningColoured(app: QApplication) -> None:
    """An in-progress phrase — un-accepted, its working copy differing from
    the original — carries the warning border (spec §5). Phrase 0 arrives in
    progress: the suggested split makes the rendered outcome differ from the
    original, so the border is the warning one from landing."""
    dialog = _dialog(SAMPLE)
    preview = _preview(dialog)
    dialog.show()
    app.processEvents()
    image = preview.grab().toImage()
    assert _pixelClose(image, 0, image.height() // 2, LightStop.semantic.warning.foreground)


# ******************************************************************************
def testBorderIsPlainForAnUnchangedUnacceptedPhrase(app: QApplication) -> None:
    """A gesture that returns the outcome to the original leaves an
    un-accepted phrase plain (spec §5): toggling phrase 0's only suggested
    gap off merges the split back, so the border is the plain thin one."""
    dialog = _dialog(SAMPLE)
    preview = _preview(dialog)
    dialog.show()
    app.processEvents()
    preview.tokenToggled.emit(0)  # the suggested split merges back
    image = preview.grab().toImage()
    assert _pixelClose(image, 0, image.height() // 2, LightStop.proofread.previewBorder)


# ******************************************************************************
def testPreviewRendersTheTextItself(app: QApplication) -> None:
    """The phrase text is actually painted — the space glyphs' pens must not
    swallow it (``QTextLayout.draw`` paints in the painter's current pen, and
    the locked dot leaves it as ``NoPen``)."""
    preview = PhrasePreviewWidget()
    preview.resize(400, 100)
    # The LOCKED gap is drawn last, leaving the pen as NoPen; the text must
    # still render because the paint pass resets the pen before drawing it.
    preview.setRender(
        "dogs bark loudly",
        [GapSpan(4, 5, SpaceTokenKind.INSERTED), GapSpan(9, 10, SpaceTokenKind.LOCKED)],
        [],
    )
    image = preview.grab().toImage()
    # The run's ink is the stop's ink token — the main editor's main-script
    # ink. Tolerance 4 separates the ink core from the stale palette-ink AA
    # ramp (probed 2026-12-24: 0 ramp pixels within 4 of #1F2937).
    assert _imageHasColor(image, LightStop.ink, tolerance=4), "preview text not rendered"


# ******************************************************************************
def testPreviewFollowsTheDarkPalette(app: QApplication) -> None:
    """The preview is an input surface like the main editor: the dark
    palette's Base carries the panel and the stop's ink token carries the
    run — the inverse of the historic light-ink-on-white-paper pairing."""
    preview = PhrasePreviewWidget()
    preview.resize(400, 100)
    preview.setRender("dogs bark loudly", [], [])
    preview.setPalette(_darkPalette())
    image = preview.grab().toImage()
    # The panel: the palette's Base (the historic white panel fails here —
    # probed 2026-12-24: the pre-fix pixel at (6, 6) is #ffffff).
    assert _pixelClose(image, 6, 6, QColor(0x23, 0x23, 0x23))
    # The run: the dark stop's ink token. Tolerance 4 excludes the stale
    # WindowText #DFDFDF (per-channel differences 6/8/12) — only genuine
    # ink-core pixels match.
    assert _imageHasColor(image, DarkStop.ink, tolerance=4), "dark ink missing"


# ******************************************************************************
def testCurrentTargetTintPaintsBeneathTheGlyphs(app: QApplication) -> None:
    """setCurrentWordSpan paints the wash over the word's run rect."""
    preview = PhrasePreviewWidget()
    preview.resize(400, 100)
    preview.setRender("dogs bark loudly", [GapSpan(4, 5, SpaceTokenKind.INSERTED)], [])
    base = preview.palette().color(QPalette.ColorRole.Base)
    expected = _washComposite(LightStop.proofread.currentWordTint, base)
    # No span: no wash.
    image = preview.grab().toImage()
    assert not _imageHasColor(image, expected, tolerance=8)
    # Span over 'bark' (5..9): the wash appears.
    preview.setCurrentWordSpan((5, 9))
    image = preview.grab().toImage()
    assert _imageHasColor(image, expected, tolerance=8)


# ******************************************************************************
def testCurrentTargetTintDecomposesAcrossWrappedLines(app: QApplication) -> None:
    """The wash is painted per line: a wrapped span's every line carries its
    own tint rect (the per-line decomposition of spec §4)."""
    preview = PhrasePreviewWidget()
    preview.resize(150, 500)
    preview.setFont(QFont("Arial", 10))
    text = "alpha beta gamma delta epsilon zeta eta theta"
    preview.setRender(text, [], [])
    layout = preview.document().firstBlock().layout()
    assert layout.lineCount() > 1  # the phrase wraps at this width
    preview.setCurrentWordSpan((0, len(text)))
    base = preview.palette().color(QPalette.ColorRole.Base)
    expected = _washComposite(LightStop.proofread.currentWordTint, base)
    image = preview.grab().toImage()
    for i in range(layout.lineCount()):
        line = layout.lineAt(i)
        top = max(0, int(line.position().y()))
        bottom = min(image.height() - 1, int(line.position().y() + line.height()))
        assert any(
            _pixelClose(image, x, y, expected, tolerance=8)
            for y in range(top, bottom + 1)
            for x in range(image.width())
        ), f"line {i} ({top}..{bottom}) lacks the wash"


# ******************************************************************************
def testCurrentTargetTintFollowsTheDarkPalette(app: QApplication) -> None:
    """The wash re-resolves from the dark stop on a palette swap (per paint)."""
    preview = PhrasePreviewWidget()
    preview.resize(400, 100)
    preview.setRender("dogs bark loudly", [], [])
    preview.setCurrentWordSpan((0, 4))
    base = QColor(0x1E, 0x1E, 0x1E)
    palette = preview.palette()
    palette.setColor(QPalette.ColorRole.Base, base)
    preview.setPalette(palette)
    expected = _washComposite(DarkStop.proofread.currentWordTint, base)
    image = preview.grab().toImage()
    assert _imageHasColor(image, expected, tolerance=8)


# ******************************************************************************
def testCurrentTargetTintNoneClearsIt(app: QApplication) -> None:
    """setCurrentWordSpan(None) removes the wash."""
    preview = PhrasePreviewWidget()
    preview.resize(400, 100)
    preview.setRender("dogs bark loudly", [], [])
    base = preview.palette().color(QPalette.ColorRole.Base)
    expected = _washComposite(LightStop.proofread.currentWordTint, base)
    preview.setCurrentWordSpan((5, 9))
    assert _imageHasColor(preview.grab().toImage(), expected, tolerance=8)
    preview.setCurrentWordSpan(None)
    assert not _imageHasColor(preview.grab().toImage(), expected, tolerance=8)


# ******************************************************************************
def testCurrentWordSpanAccessorTracksTheTint(app: QApplication) -> None:
    """The preview exposes the tint span it was last given (test surface)."""
    preview = PhrasePreviewWidget()
    assert preview.currentWordSpan() is None
    preview.setCurrentWordSpan((2, 5))
    assert preview.currentWordSpan() == (2, 5)
    preview.setCurrentWordSpan(None)
    assert preview.currentWordSpan() is None


# ******************************************************************************
def testTintMarksTheCurrentUnknownWordOnEntry(app: QApplication) -> None:
    """Phrase entry re-derives and marks the first unknown word."""
    dialog = _dialog(SAMPLE)
    assert _preview(dialog).currentWordSpan() == (5, 9)  # 'bark'


# ******************************************************************************
def testTintMovesWithWordNavigation(app: QApplication) -> None:
    """Word Prev/Next move the tint to the next unknown word."""
    dialog = _dialog(["x y z"], _KnownNavHost())  # unknowns: 'x' (0,1), 'z' (4,5)
    assert _preview(dialog).currentWordSpan() == (0, 1)
    _child(dialog, QPushButton, "wordNext").click()
    assert _preview(dialog).currentWordSpan() == (4, 5)


# ******************************************************************************
def testTintMovesToTheKnownWordOnDoubleClick(app: QApplication) -> None:
    """A known word's double-click moves the tint onto its run."""
    dialog = _dialog(SAMPLE, _KnownEditHost())
    _preview(dialog).wordDoubleClicked.emit(10, 16, "loudly")
    assert _preview(dialog).currentWordSpan() == (10, 16)


# ******************************************************************************
def testTintRidesTheSlotThroughACorrection(app: QApplication) -> None:
    """Review Focus 3: a correction that shifts word lengths moves the tint
    with the slot — the span is read off the rendered text, never the stale
    segmented one."""
    dialog = _dialog(SAMPLE)
    assert _preview(dialog).currentWordSpan() == (5, 9)  # 'bark'
    _pills(dialog)[1].click()  # 'barked' (tier 1) applied over the slot
    assert _preview(dialog).currentWordSpan() == (5, 11)  # the slot, now 'barked'


# ******************************************************************************
def testTintClearsWhenNoTarget(app: QApplication) -> None:
    """A phrase with no unknown words and no known target carries no tint."""
    dialog = _dialog(["run fox"])  # both known
    assert _preview(dialog).currentWordSpan() is None


# ******************************************************************************
def testTintDropsWithTheKnownTargetOnNavigation(app: QApplication) -> None:
    """Phrase navigation drops the known target; the tint resumes marking
    the new phrase's unknown word."""
    dialog = _dialog(SAMPLE, _KnownEditHost())
    _preview(dialog).wordDoubleClicked.emit(10, 16, "loudly")
    assert _preview(dialog).currentWordSpan() == (10, 16)
    _child(dialog, QPushButton, "navNext").click()  # phrase 1: 'e mail'
    assert _preview(dialog).currentWordSpan() == (0, 1)  # 'e' — phrase 1's unknown


# ******************************************************************************
def testDialogPassesGapKindsToThePreview(app: QApplication) -> None:
    """The dialog's space-token kinds reach the preview's gap spans."""
    dialog = _dialog(SAMPLE)  # phrase 0: INSERTED (dogs|bark) + LOCKED (bark|loudly)
    preview = _preview(dialog)
    spans = preview.gapSpans()
    assert [s.kind for s in spans] == [SpaceTokenKind.INSERTED, SpaceTokenKind.LOCKED]
    assert all(s.start < s.end for s in spans)  # both render


# ******************************************************************************
def testDialogOffInsertedGapIsZeroLengthInPreview(app: QApplication) -> None:
    """An off INSERTED gap reaches the preview as a zero-length span."""
    dialog = _dialog(SAMPLE)
    _preview(dialog).tokenToggled.emit(0)  # dogs|bark off
    spans = _preview(dialog).gapSpans()
    assert spans[0].start == spans[0].end  # space gone -> boundary span
    assert spans[0].kind is SpaceTokenKind.INSERTED


# ******************************************************************************
def _child[T: QWidget](parent: QWidget, type_: type[T], name: str) -> T:
    """`findChild` with the house None-assertion (narrowed for pyrefly)."""
    widget = parent.findChild(type_, name)
    assert widget is not None
    return widget


# ******************************************************************************
def _primaryButton(dialog: ProofreadDialog, name: str) -> _PrimaryActionButton:
    """`findChild` narrowed to the dialog's painted primary action button."""
    widget = dialog.findChild(_PrimaryActionButton, name)
    assert isinstance(widget, _PrimaryActionButton)
    return widget


# ******************************************************************************
def _dialog(
    items: list[str],
    host: ProofreadHost | None = None,
    contexts: Sequence[tuple[str, str]] | None = None,
    positions: Sequence[str] | None = None,
) -> ProofreadDialog:
    """Build a proofread dialog over the mock host (house helper pattern).

    The dialog requires a host, so the helper supplies the mock when the
    caller passes none (the production widget passes the engine adapter).
    """
    return ProofreadDialog(
        items,
        host if host is not None else MockProofreadHost(),
        contexts=contexts,
        positions=positions,
    )


SAMPLE: list[str] = ["dogsbark loudly", "e mail", "run fox"]


# ******************************************************************************
def testPhraseCarriesWorkingCopyAndNarrowedBaseline(app: QApplication) -> None:
    """The state model names the working copy and the narrowed baseline
    (spec §3): ``workingWords`` is what the Preview renders and the spell
    checker reads, ``segmentedWords`` is the Word-revert restore source only,
    and the dead ``initialGapOn`` field is gone."""
    dialog = _dialog(["dogsbark loudly"])
    state = dialog._phraseStates[0]
    assert state.workingWords == state.segmentedWords  # equal on landing
    assert len(state.gaps) == len(state.workingWords) - 1
    assert not hasattr(state, "words")
    assert not hasattr(state, "initialWords")
    assert not hasattr(state, "initialGapOn")


# ******************************************************************************
def testDialogTitleDefaultsAndCounter(app: QApplication) -> None:
    """Title 'Proofread Text'; the host is wired (the helper supplies the mock);
    the counter reads."""
    dialog = _dialog(SAMPLE)
    assert dialog.windowTitle() == "Proofread Text"
    assert isinstance(dialog.host, MockProofreadHost)
    assert dialog.itemCount() == 3
    assert dialog.currentIndex() == 0
    counter = _child(dialog, QLabel, "phraseCounterLabel")
    assert counter.text() == "Document Phrase 1 of 3 (0 accepted)"


# ******************************************************************************
def testCounterCountsAcceptedPhrases(app: QApplication) -> None:
    """The counter appends the accepted count (D5), recomputed on every
    surface refresh."""
    dialog = _dialog(SAMPLE)
    counter = _child(dialog, QLabel, "phraseCounterLabel")
    assert counter.text() == "Document Phrase 1 of 3 (0 accepted)"
    dialog._phraseStates[0].accepted = True
    dialog._phraseStates[2].accepted = True
    dialog._rederive()  # acceptance changed outside the gesture paths
    assert counter.text() == "Document Phrase 1 of 3 (2 accepted)"
    _child(dialog, QPushButton, "navNext").click()
    assert counter.text() == "Document Phrase 2 of 3 (2 accepted)"


# ******************************************************************************
def testCounterRefreshesOnAcceptAndInvalidate(app: QApplication) -> None:
    """The counter follows acceptance on both sides: the Accept gesture
    raises it; an invalidating edit drops it — the pill path refreshes the
    counter through the preview refresh."""
    dialog = _dialog(SAMPLE)
    counter = _child(dialog, QLabel, "phraseCounterLabel")
    _child(dialog, QPushButton, "acceptButton").click()  # accept 0, advance to 1
    assert counter.text() == "Document Phrase 2 of 3 (1 accepted)"
    dialog._goToPhrase(0)
    assert counter.text() == "Document Phrase 1 of 3 (1 accepted)"
    _pills(dialog)[1].click()  # 'barked' — invalidates the acceptance (D1)
    assert counter.text() == "Document Phrase 1 of 3 (0 accepted)"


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
def _foregroundAt(doc: QTextDocument, index: int) -> QColor:
    """The foreground of the character at logical *index* in *doc*.

    ``QTextCursor.charFormat()`` reports the format of the character *before*
    the cursor, so the cursor sits one offset past the target.
    """
    cursor = QTextCursor(doc)
    cursor.setPosition(index + 1)
    return cursor.charFormat().foreground().color()


def _rgbTriplet(color: QColor) -> tuple[int, int, int]:
    """The RGB components of *color* (alpha dropped, for comparison)."""
    return (color.red(), color.green(), color.blue())


# ******************************************************************************
def testOriginalFieldContextRunsCarryTheThemeInks(app: QApplication) -> None:
    """The context line is three runs: greyed neighbours, darker phrase.

    The prefix and postfix render in the stop's context ink and the phrase in
    the field ink, so the phrase reads as the focus. The line is one logical
    string — the phrase separated from its context by single spaces — so the
    document's bidi layout places the sides around the phrase.
    """
    prefix, phrase, postfix = "the quick", "fox", "brown jumps"
    dialog = _dialog([phrase], contexts=[(prefix, postfix)])
    dialog.show()
    app.processEvents()
    field = _child(dialog, _OriginalField, "originalEdit")
    doc = field._doc
    proofread = LightStop.proofread
    # The logical line separates the phrase from its context with spaces.
    assert doc.toPlainText() == f"{prefix} {phrase} {postfix}"
    contextRgb = _rgbTriplet(proofread.originalFieldContextText)
    phraseRgb = _rgbTriplet(LightStop.ink)
    # The neighbours are greyed ... ('t' of the prefix, 'b' of the postfix).
    assert _rgbTriplet(_foregroundAt(doc, 0)) == contextRgb
    assert _rgbTriplet(_foregroundAt(doc, len(prefix) + len(phrase) + 2)) == contextRgb
    # ... and the phrase is the darker field ink ('f' of the phrase).
    assert _rgbTriplet(_foregroundAt(doc, len(prefix) + 1)) == phraseRgb


# ******************************************************************************
def testOriginalFieldPaintsTheContextLine(app: QApplication) -> None:
    """The grabbed field shows both inks: the greyed context and the phrase."""
    prefix, phrase, postfix = "alpha", "beta", "gamma"
    dialog = _dialog([phrase], contexts=[(prefix, postfix)])
    dialog.show()
    app.processEvents()
    field = _child(dialog, QLineEdit, "originalEdit")
    image = field.grab().toImage()
    proofread = LightStop.proofread
    # The phrase ink and the context ink both leave pixels ...
    assert _hasColorNear(image, LightStop.ink)
    assert _hasColorNear(image, proofread.originalFieldContextText, tolerance=40)
    # ... on the recessed background, with the thin border.
    assert _hasColorNear(image, proofread.originalFieldBackground, tolerance=24)
    assert _hasColorNear(image, proofread.originalFieldBorder)


# ******************************************************************************
def testOriginalFieldStaysPhraseOnlyWithoutContext(app: QApplication) -> None:
    """No context means the historic phrase-only render: the line is the phrase."""
    dialog = _dialog(["dogsbark loudly"])  # no contexts
    dialog.show()
    app.processEvents()
    field = _child(dialog, _OriginalField, "originalEdit")
    assert field.text() == "dogsbark loudly"
    assert field._doc.toPlainText() == "dogsbark loudly"
    # The phrase still paints.
    assert _hasColorNear(field.grab().toImage(), LightStop.ink)


# ******************************************************************************
def testOriginalFieldTextAndAlignmentSurviveContext(app: QApplication) -> None:
    """The ``.text()``/centre pins hold with context: the text stays the phrase."""
    dialog = _dialog(["fox"], contexts=[("the quick", "brown jumps")])
    dialog.show()
    app.processEvents()
    field = _child(dialog, QLineEdit, "originalEdit")
    assert field.text() == "fox"  # the .text() contract is the phrase, not the line
    assert field.alignment() & Qt.AlignmentFlag.AlignHCenter
    assert field.isReadOnly() is True


# ******************************************************************************
def testDialogContextsDegradeToPhraseOnlyWhenShort(app: QApplication) -> None:
    """A context sequence shorter than the phrases pads the missing sides empty."""
    dialog = _dialog(["aaa", "bbb", "ccc"], contexts=[("pre", "post")])
    assert dialog._contexts == [("pre", "post"), ("", ""), ("", "")]
    # The first phrase shows its context; the rest stay phrase-only.
    field = _child(dialog, _OriginalField, "originalEdit")
    assert field._doc.toPlainText() == "pre aaa post"
    _child(dialog, QPushButton, "navNext").click()
    assert field.text() == "bbb"
    assert field._doc.toPlainText() == "bbb"


# ******************************************************************************
def testOriginalFieldContextFollowsNavigation(app: QApplication) -> None:
    """Each phrase's context renders as navigation moves through the phrases."""
    dialog = _dialog(
        ["alpha", "beta", "gamma"],
        contexts=[("one", "two"), ("three", "four"), ("five", "six")],
    )
    dialog.show()
    app.processEvents()
    field = _child(dialog, _OriginalField, "originalEdit")
    assert field._doc.toPlainText() == "one alpha two"
    _child(dialog, QPushButton, "navNext").click()
    assert field._doc.toPlainText() == "three beta four"
    _child(dialog, QPushButton, "navPrev").click()
    assert field._doc.toPlainText() == "one alpha two"


# ******************************************************************************
def testEmptyItemsOpensGracefully(app: QApplication) -> None:
    """Review Focus 1: zero phrases open without crashing; nav/Commit disabled."""
    dialog = _dialog([])
    assert dialog.itemCount() == 0
    assert dialog.results() == []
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
    assert state.workingWords == ["run", "fox"]  # untouched by the trip


# ******************************************************************************
def testEditorFontPropagatesToThePreview(app: QApplication) -> None:
    """Pin 12 at the dialog level: the editor font reaches the preview — a
    content surface — through ``applyEditorFont``. The chrome keeps the app
    font (pinned by ``testApplyEditorFontReachesContentNotChrome``)."""
    dialog = _dialog(SAMPLE)
    dialog.applyEditorFont(QFont("Arial", 16))
    preview = _child(dialog, PhrasePreviewWidget, "phrasePreview")
    assert preview.font().pointSize() == 16


# ******************************************************************************
class _MergeHost(MockProofreadHost):
    """'abcd' splits to 'ab cd' (an INSERTED token); every word is unknown."""

    def splitPhrase(self, text: str) -> str | None:
        return "ab cd" if text == "abcd" else None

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


class _MutableSuggestionsHost(MockProofreadHost):
    """No splits; every word unknown; the suggestion list is set by the test."""

    def __init__(self) -> None:
        """Start with an empty suggestion list."""
        super().__init__()
        self.options: tuple[SuggestionOption, ...] = ()

    def splitPhrase(self, text: str) -> str | None:
        return None

    def isKnown(self, word: str) -> bool:
        return False

    def suggestions(self, word: str) -> Sequence[SuggestionOption]:
        return self.options


class _PerWordCountHost(MockProofreadHost):
    """No splits; every word unknown; 'xy' offers two suggestions, others one."""

    def splitPhrase(self, text: str) -> str | None:
        return None

    def isKnown(self, word: str) -> bool:
        return False

    def suggestions(self, word: str) -> Sequence[SuggestionOption]:
        if word == "xy":
            return (SuggestionOption("xya", 0), SuggestionOption("xyb", 1))
        return (SuggestionOption(word + "!", 1),)


class _PillMakesKnownHost(MockProofreadHost):
    """'xy' is unknown; its only suggestion 'run' is a known word."""

    def splitPhrase(self, text: str) -> str | None:
        return None

    def suggestions(self, word: str) -> Sequence[SuggestionOption]:
        return (SuggestionOption("run", 0),) if word == "xy" else ()


class _IdenticalSuggestionHost(MockProofreadHost):
    """Every word is unknown and its suggestion equals the word itself (tier
    0): clicking the pill applies an identical word — the word stays
    uncorrected while the pill keeps its tick."""

    def splitPhrase(self, text: str) -> str | None:
        return None

    def isKnown(self, word: str) -> bool:
        return False

    def suggestions(self, word: str) -> Sequence[SuggestionOption]:
        return (SuggestionOption(word, 0),)


class _KnownCoverSplitHost(MockProofreadHost):
    """A dictionary-driven segmentation double.

    Each whitespace-separated run splits into greedy longest known-word
    pieces; a run that cannot be fully covered by known words stays whole
    (the split outcome is ``None``). Learning a word through the seam
    therefore re-splits the phrase exactly the way the engine's index delta
    does — the segmentation follows the dictionary, which is the property
    the load-time-snapshot bug broke.
    """

    def __init__(self, known: set[str]) -> None:
        """Start from *known* instead of the fixture's word set."""
        super().__init__()
        self._known = set(known)

    def splitPhrase(self, text: str) -> str | None:
        """Split every run into known-word pieces; uncoverable runs stay whole."""
        out: list[str] = []
        i = 0
        n = len(text)
        while i < n:
            if text[i].isspace():
                out.append(text[i])
                i += 1
                continue
            end = i
            while end < n and not text[end].isspace():
                end += 1
            pieces = self._coverRun(text[i:end])
            out.append(" ".join(pieces) if pieces is not None else text[i:end])
            i = end
        result = "".join(out)
        return result if result != text else None

    def _coverRun(self, run: str) -> list[str] | None:
        """Greedy longest-known-piece cover of *run*, or ``None`` if uncoverable."""
        pieces: list[str] = []
        i = 0
        n = len(run)
        while i < n:
            for end in range(n, i, -1):
                if run[i:end] in self._known:
                    pieces.append(run[i:end])
                    i = end
                    break
            else:
                return None
        return pieces


# ******************************************************************************
class _KnownEditHost(MockProofreadHost):
    """SAMPLE's split; 'loudly' (known) carries suggestions so the known-word
    pill row is non-empty — the seed-to-commit path is observable. 'zyx' is a
    probe word with a suggestion, for the live re-run pin."""

    def suggestions(self, word: str) -> Sequence[SuggestionOption]:
        if word == "loudly":
            return (SuggestionOption("loudly", 0), SuggestionOption("loud", 1))
        if word == "zyx":
            return (SuggestionOption("zyx!", 0),)
        return super().suggestions(word)


# ******************************************************************************
class _KnownNavHost(MockProofreadHost):
    """'x y z' unsplit; 'y' is known, 'x' and 'z' are unknown (two
    unknowns so word navigation has somewhere to go)."""

    def splitPhrase(self, text: str) -> str | None:
        return None

    def isKnown(self, word: str) -> bool:
        return word == "y"


# ******************************************************************************
class _RtlSplitHost(MockProofreadHost):
    """'چکرمکر' splits into 'چکر مکر' — both words known, one INSERTED gap:
    the RTL end-to-end boundary-shift fixture."""

    def splitPhrase(self, text: str) -> str | None:
        return "چکر مکر" if text == "چکرمکر" else None

    def isKnown(self, word: str) -> bool:
        return word in ("چکر", "مکر")


# ******************************************************************************
def _preview(dialog: ProofreadDialog) -> PhrasePreviewWidget:
    """The dialog's phrase preview widget."""
    return _child(dialog, PhrasePreviewWidget, "phrasePreview")


# ******************************************************************************
def _selectKnownWord(dialog: ProofreadDialog, word: str = "loudly") -> None:
    """Double-click *word* in the dialog's preview by emitting the hit signal
    with the word's current rendered span."""
    preview = _preview(dialog)
    start = preview.renderedText().index(word)
    preview.wordDoubleClicked.emit(start, start + len(word), word)


# ******************************************************************************
def testMidEditSwitchFlipChangesNothingOnScreen(app: QApplication) -> None:
    """The switch is landing-time intent (D4): a mid-edit flip changes
    nothing on screen — gaps, preview, word list, and acceptance are
    untouched until the next landing or revert."""
    dialog = _dialog(SAMPLE)
    state = dialog._phraseStates[0]
    _pills(dialog)[1].click()  # a correction: 'dogs barked loudly'
    state.accepted = True
    gapsBefore = [(g.kind, g.on) for g in state.gaps]
    textBefore = _preview(dialog).renderedText()
    countBefore = dialog.unknownWordCount()
    check = _child(dialog, ToggleSwitch, "autoSegCheck")
    check.setChecked(False)  # mid-edit flip: intent only, no handler
    assert check.isChecked() is False
    assert [(g.kind, g.on) for g in state.gaps] == gapsBefore  # gaps untouched
    assert _preview(dialog).renderedText() == textBefore  # preview untouched
    assert dialog.unknownWordCount() == countBefore  # word list untouched
    assert state.accepted is True  # acceptance untouched
    check.setChecked(True)  # flip back
    assert _preview(dialog).renderedText() == textBefore
    assert state.accepted is True


# ******************************************************************************
def testSwitchReadAtLandingForUnacceptedPhrase(app: QApplication) -> None:
    """A fresh un-accepted landing applies the switch to its gaps: the
    mid-edit flip's intent takes effect at the next landing."""
    dialog = _dialog(SAMPLE)
    _child(dialog, ToggleSwitch, "autoSegCheck").setChecked(False)  # intent: OFF
    assert _preview(dialog).renderedText() == "dogs bark loudly"  # nothing on screen yet
    dialog._goToPhrase(1)
    dialog._goToPhrase(0)  # the fresh un-accepted landing reads the switch
    state = dialog._phraseStates[0]
    assert all(not g.on for g in state.gaps if g.kind is not SpaceTokenKind.LOCKED)
    assert _preview(dialog).renderedText() == "dogsbark loudly"


# ******************************************************************************
def testToggleSwitchPaintsTheSemanticRoleInks(app: QApplication) -> None:
    """The switch paints the track from the semantic roles and the knob from
    the component token: checked = the primary track under the white knob,
    unchecked = the secondary track. The light stop's role values equal the
    historic constants, so this doubles as the zero-delta guard."""
    dialog = _dialog(SAMPLE)
    dialog.show()
    app.processEvents()
    toggle = _child(dialog, ToggleSwitch, "autoSegCheck")
    imageOn = toggle.grab().toImage()
    assert _hasColorNear(imageOn, LightStop.semantic.primary.foreground)
    assert _hasColorNear(imageOn, LightStop.proofread.toggleKnob)
    toggle.setChecked(False)
    imageOff = toggle.grab().toImage()
    assert _hasColorNear(imageOff, LightStop.semantic.secondary.foreground)


# ******************************************************************************
def testTokenToggleMergesAndSplitsTheWordList(app: QApplication) -> None:
    """Model A: a space off merges the words; the unknown list follows the segmentation."""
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
def testSegmentationChangeResetsTheSpellLayer(app: QApplication) -> None:
    """Review Focus 1: a gap toggle reverts substitutions and re-derives the list."""
    dialog = _dialog(SAMPLE)  # 'bark' unknown; suggestions bark/barked/barge
    _pills(dialog)[1].click()  # apply 'barked' -> rendered 'dogs barked loudly'
    assert _preview(dialog).renderedText() == "dogs barked loudly"
    _preview(dialog).tokenToggled.emit(0)  # segmentation change (dogs|bark off)
    assert _preview(dialog).renderedText() == "dogsbark loudly"  # substitution reverted
    assert dialog.currentWord() == "dogsbark"  # list re-derived over the new boundary
    assert _box(dialog).text() == "dogsbark"  # inputs reset; box re-seeds the merged word
    assert all(not p.isChecked() for p in _pills(dialog))  # tick cleared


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
def testLearnedWordReachesSegmentationOnPhraseReentry(app: QApplication) -> None:
    """Re-entering an unaccepted phrase establishes its segmentation from the
    live dictionary: the structure is re-derived at entry, not snapshotted at
    load — a word learned during the session reaches the phrase on the way
    back."""
    host = _KnownCoverSplitHost({"dogs"})
    dialog = _dialog(["dogsbark", "run"], host)
    _box(dialog).setText("bark")
    _child(dialog, QPushButton, "learnButton").click()
    dialog._goToPhrase(1)  # leave phrase 0 (unaccepted)
    dialog._goToPhrase(0)  # re-enter: the structure re-derives
    assert dialog._phraseStates[0].segmentedWords == ["dogs", "bark"]


# ******************************************************************************
def testLearnedWordReachesSegmentationOnRevert(app: QApplication) -> None:
    """Revert re-derives the segmentation from the live dictionary too: the
    restored baseline is the current dictionary's, not the load-time one."""
    host = _KnownCoverSplitHost({"dogs"})
    dialog = _dialog(["dogsbark"], host)
    _box(dialog).setText("bark")
    _child(dialog, QPushButton, "learnButton").click()
    _child(dialog, QPushButton, "revertButton").click()
    assert dialog._phraseStates[0].segmentedWords == ["dogs", "bark"]


# ******************************************************************************
def testStepMovesTheBoundaryInVisualDirection(app: QApplication) -> None:
    """A step migrates one character across the gap in the visual
    direction: Left hands the left word's last char to the right word,
    Right the mirror (the round trip restores the baseline)."""
    dialog = _dialog(SAMPLE)
    state = dialog._phraseStates[0]
    preview = _preview(dialog)
    ctrl = Qt.KeyboardModifier.ControlModifier
    _clickWithMods(preview, preview.gapPos(0).toPoint(), ctrl)
    assert dialog._armedGap == 0
    _key(preview, Qt.Key.Key_Left)
    assert state.segmentedWords == ["dog", "sbark", "loudly"]
    assert preview.renderedText() == "dog sbark loudly"
    _key(preview, Qt.Key.Key_Right)
    assert state.segmentedWords == ["dogs", "bark", "loudly"]
    assert preview.renderedText() == "dogs bark loudly"


# ******************************************************************************
def testStepMovesTheBoundaryInVisualDirectionRtl(app: QApplication) -> None:
    """RTL end-to-end (spec §2.2): Left hands the screen-left word's
    boundary-adjacent character to the screen-right word, Right mirrors —
    the mutation follows the rendered geometry, and the round trip restores
    the baseline."""
    dialog = _dialog(["چکرمکر"], _RtlSplitHost())
    state = dialog._phraseStates[0]
    assert state.segmentedWords == ["چکر", "مکر"]
    preview = _preview(dialog)
    ctrl = Qt.KeyboardModifier.ControlModifier
    _clickWithMods(preview, preview.gapPos(0).toPoint(), ctrl)
    assert dialog._armedGap == 0
    _key(preview, Qt.Key.Key_Left)  # مکر's boundary char (م) crosses to چکر
    assert state.segmentedWords == ["چکرم", "کر"]
    _key(preview, Qt.Key.Key_Right)  # the mirror: چکرم's boundary char (م) crosses back
    assert state.segmentedWords == ["چکر", "مکر"]  # the round trip restores the baseline


# ******************************************************************************
def testStepClearsTheAcceptedFlag(app: QApplication) -> None:
    """A boundary step on an accepted phrase clears the acceptance —
    the boundaries changed, so re-acceptance is required (Review Focus 4,
    mirroring the ON-toggle staleness rule)."""
    dialog = _dialog(SAMPLE)
    state = dialog._phraseStates[0]
    _primaryButton(dialog, "acceptButton").click()  # accept phrase 0, advance
    _child(dialog, QPushButton, "navPrev").click()  # back to it (accepted: kept)
    assert state.accepted is True
    preview = _preview(dialog)
    ctrl = Qt.KeyboardModifier.ControlModifier
    _clickWithMods(preview, preview.gapPos(0).toPoint(), ctrl)
    assert dialog._armedGap == 0
    _key(preview, Qt.Key.Key_Left)
    assert not state.accepted


# ******************************************************************************
def testEnterWhileArmedKeepsThePositionAndDoesNotAdvance(app: QApplication) -> None:
    """Enter while armed accepts the moved gap position and ends the
    boundary mode — it must not fire the dialog's Enter-to-advance path (the
    autoDefault Accept Phrase button): the arm drops, the phrase stays
    unaccepted, the index stays put, and the moved boundary is kept."""
    dialog = _dialog(SAMPLE)
    state = dialog._phraseStates[0]
    preview = _preview(dialog)
    ctrl = Qt.KeyboardModifier.ControlModifier
    _clickWithMods(preview, preview.gapPos(0).toPoint(), ctrl)
    assert dialog._armedGap == 0
    _key(preview, Qt.Key.Key_Left)  # move the boundary: dogs/bark -> dog/sbark
    assert state.segmentedWords == ["dog", "sbark", "loudly"]
    _key(preview, Qt.Key.Key_Return)
    assert dialog._armedGap is None  # the boundary mode ended
    assert dialog._currentIndex == 0  # no advance to the next phrase
    assert not state.accepted  # the phrase was not accepted
    assert state.segmentedWords == ["dog", "sbark", "loudly"]  # the moved position is kept
    assert preview.renderedText() == "dog sbark loudly"


# ******************************************************************************
def testStepAtTheCollapseLimitIsRefused(app: QApplication) -> None:
    """A step that would collapse a word to zero characters is refused
    silently — the arm survives, the baseline is untouched (Review Focus 2)."""
    dialog = _dialog(SAMPLE)
    state = dialog._phraseStates[0]
    preview = _preview(dialog)
    ctrl = Qt.KeyboardModifier.ControlModifier
    _clickWithMods(preview, preview.gapPos(0).toPoint(), ctrl)
    for _ in range(3):  # 'dogs' shrinks to 'd', one char per step
        _key(preview, Qt.Key.Key_Left)
    assert state.segmentedWords[0] == "d"
    _key(preview, Qt.Key.Key_Left)  # would collapse 'd' — refused
    assert state.segmentedWords[0] == "d"
    assert dialog._armedGap == 0  # the arm survives a refusal
    assert preview.renderedText() == "d ogsbark loudly"


# ******************************************************************************
def testRefusedStepKeepsTheAppliedCorrection(app: QApplication) -> None:
    """A refused step changes nothing (spec §2.2): the early revert is
    geometry-only — an applied correction and the word index survive it."""
    dialog = _dialog(SAMPLE)
    state = dialog._phraseStates[0]
    preview = _preview(dialog)
    ctrl = Qt.KeyboardModifier.ControlModifier
    _clickWithMods(preview, preview.gapPos(0).toPoint(), ctrl)
    for _ in range(3):  # 'dogs' shrinks to 'd' — the collapse limit
        _key(preview, Qt.Key.Key_Left)
    assert state.segmentedWords[0] == "d"
    # Apply a correction to the current unknown word ('d'), then refuse a step.
    _box(dialog).setText("xyz")
    _child(dialog, QPushButton, "learnButton").click()
    assert state.workingWords[0] == "xyz"  # the correction landed on 'd's slot
    assert state.wordIndex == 1  # learn advanced to 'ogsbark'
    _clickWithMods(preview, preview.gapPos(0).toPoint(), ctrl)  # re-arm gap 0
    _key(preview, Qt.Key.Key_Left)  # would collapse 'd' — refused
    assert state.segmentedWords == ["d", "ogsbark", "loudly"]  # baseline untouched
    assert state.workingWords == ["xyz", "ogsbark", "loudly"]  # the correction survived
    assert state.wordIndex == 1  # the word index survived
    assert dialog._armedGap == 0  # the arm survives a refusal


# ******************************************************************************
def testStepRevertsTheSpellLayerAndReDerives(app: QApplication) -> None:
    """Every step reverts the spell layer (prior corrections were relative
    to the old structure), resets the word index, and re-derives the
    unknown list over the mutated baseline."""
    dialog = _dialog(SAMPLE)
    state = dialog._phraseStates[0]
    _pills(dialog)[1].click()  # apply 'barked' to 'bark'
    assert state.workingWords == ["dogs", "barked", "loudly"]
    preview = _preview(dialog)
    ctrl = Qt.KeyboardModifier.ControlModifier
    _clickWithMods(preview, preview.gapPos(0).toPoint(), ctrl)
    _key(preview, Qt.Key.Key_Left)
    assert state.workingWords == state.segmentedWords == ["dog", "sbark", "loudly"]
    assert state.wordIndex == 0


# ******************************************************************************
def testArmRefusesLockedAndOffMarkers(app: QApplication) -> None:
    """Ctrl+click arms only a rendering INSERTED marker: a LOCKED gap is
    never armable, an OFF (snapped-off) gap is not armable, and a Ctrl+click
    that lands on no armable marker (or on empty space) disarms."""
    dialog = _dialog(SAMPLE)
    state = dialog._phraseStates[0]
    preview = _preview(dialog)
    ctrl = Qt.KeyboardModifier.ControlModifier
    _clickWithMods(preview, preview.gapPos(1).toPoint(), ctrl)  # LOCKED
    assert dialog._armedGap is None
    _clickWithMods(preview, preview.gapPos(0).toPoint(), ctrl)  # INSERTED on
    assert dialog._armedGap == 0
    _clickWithMods(preview, preview.gapPos(1).toPoint(), ctrl)  # LOCKED again
    assert dialog._armedGap is None  # the armed gap dropped
    _clickWithMods(preview, QPoint(5, 5), ctrl)  # empty space
    assert dialog._armedGap is None
    # An OFF (snapped-off) INSERTED gap: not armable.
    _click(preview, preview.gapPos(0).toPoint())  # plain click toggles gap 0 off
    assert state.gaps[0].on is False
    _clickWithMods(preview, preview.gapPos(0).toPoint(), ctrl)
    assert dialog._armedGap is None  # an off gap is not armable


# ******************************************************************************
def testFocusLossDisarmsTheArmedBoundary(app: QApplication) -> None:
    """Focus loss while armed ends the mode (spec §2.1). Qt delivers FocusOut
    to ``focusOutEvent`` — never to ``changeEvent`` — so the disarm rides the
    focus-out hook; a stale arm would otherwise survive navigation and step a
    boundary in another phrase. The event is sent synthetically: the routing
    (FocusOut → focusOutEvent) is framework-guaranteed, and offscreen windows
    are not active, so a real focus move cannot be staged reliably."""
    dialog = _dialog(SAMPLE)
    preview = _preview(dialog)
    ctrl = Qt.KeyboardModifier.ControlModifier
    _clickWithMods(preview, preview.gapPos(0).toPoint(), ctrl)
    armed = dialog._armedGap  # local: keep pyrefly from narrowing the attribute
    assert armed == 0
    QApplication.sendEvent(
        preview, QFocusEvent(QEvent.Type.FocusOut, Qt.FocusReason.TabFocusReason)
    )
    assert dialog._armedGap is None  # the focus-out hook disarmed


# ******************************************************************************
def testNavigationDropsTheArm(app: QApplication) -> None:
    """Phrase navigation drops a pending arm (defense in depth: focus loss
    disarms in real use, but a programmatic gesture must never leave a stale
    arm behind)."""
    dialog = _dialog(SAMPLE)
    preview = _preview(dialog)
    ctrl = Qt.KeyboardModifier.ControlModifier
    _clickWithMods(preview, preview.gapPos(0).toPoint(), ctrl)
    armed = dialog._armedGap  # local: keep pyrefly from narrowing the attribute
    assert armed == 0
    _child(dialog, QPushButton, "navNext").click()  # phrase 1
    assert dialog._armedGap is None


# ******************************************************************************
def testGapToggleDropsTheArm(app: QApplication) -> None:
    """A gap toggle is a segmentation change and drops a pending arm
    (programmatic signal path: the mouse path disarms before toggling)."""
    dialog = _dialog(SAMPLE)
    preview = _preview(dialog)
    ctrl = Qt.KeyboardModifier.ControlModifier
    _clickWithMods(preview, preview.gapPos(0).toPoint(), ctrl)
    armed = dialog._armedGap  # local: keep pyrefly from narrowing the attribute
    assert armed == 0
    preview.tokenToggled.emit(0)  # gap 0 off -> merged 'dogsbark'
    assert dialog._armedGap is None


# ******************************************************************************
def testDoubleClickOnKnownWordSeedsTheReviewSurface(app: QApplication) -> None:
    """A known word's double-click makes it the review target: the revert
    pill, the suggestion pills, and the box all seed from it."""
    dialog = _dialog(SAMPLE, _KnownEditHost())
    _preview(dialog).wordDoubleClicked.emit(10, 16, "loudly")  # 'loudly' in 'dogs bark loudly'
    target = dialog._knownTarget
    assert target is not None
    assert target.word == "loudly"
    assert target.covered == (2,)
    assert _box(dialog).text() == "loudly"
    assert _child(dialog, QPushButton, "wordRevertButton").text() == "loudly"
    assert [p.option.text for p in _pills(dialog)] == ["loudly", "loud"]


# ******************************************************************************
def testDoubleClickOnUnknownWordIsInert(app: QApplication) -> None:
    """An unknown word's double-click is inert — unknown words are reached
    by the Word row / Prev/Next navigation, which stays untouched."""
    dialog = _dialog(SAMPLE)
    _preview(dialog).wordDoubleClicked.emit(5, 9, "bark")  # 'bark' is unknown
    assert dialog._knownTarget is None
    assert _box(dialog).text() == "bark"  # unchanged: still the current unknown word


# ******************************************************************************
def testKnownSuggestionClickAppliesToTheTarget(app: QApplication) -> None:
    """A suggestion click applies its text to the target's covered tokens;
    the target persists and the box seeds with the applied text."""
    dialog = _dialog(SAMPLE, _KnownEditHost())
    _preview(dialog).wordDoubleClicked.emit(10, 16, "loudly")
    _pills(dialog)[1].click()  # 'loud' (tier 1)
    state = dialog._phraseStates[0]
    assert state.workingWords[2] == "loud"
    assert _box(dialog).text() == "loud"
    assert dialog._knownTarget is not None  # the target persists
    assert dialog._knownTarget.word == "loudly"  # the pill still shows the selection word


# ******************************************************************************
def testKnownWordRevertRestoresTheTarget(app: QApplication) -> None:
    """Word-revert restores the covered tokens to their selection-time
    values, reseeds the box, and takes the selection; the target persists."""
    dialog = _dialog(SAMPLE, _KnownEditHost())
    _preview(dialog).wordDoubleClicked.emit(10, 16, "loudly")
    _pills(dialog)[1].click()  # 'loud' applied
    _child(dialog, QPushButton, "wordRevertButton").click()
    state = dialog._phraseStates[0]
    assert state.workingWords[2] == "loudly"  # restored from the selection-time values
    assert _box(dialog).text() == "loudly"
    assert dialog._knownTarget is not None
    assert dialog._wordPillSelected is True


# ******************************************************************************
def testKnownLearnWritesAndPersists(app: QApplication) -> None:
    """Learn is the only commit path for a word no suggestion fits: it
    teaches the host, writes the box text to the covered tokens, and the
    target persists (end-stop — no advance)."""
    host = MockProofreadHost()
    dialog = _dialog(SAMPLE, host)
    _preview(dialog).wordDoubleClicked.emit(10, 16, "loudly")
    _box(dialog).setText("loudword")
    _child(dialog, QPushButton, "learnButton").click()
    assert host.learned == ["loudword"]
    assert dialog._phraseStates[0].workingWords[2] == "loudword"
    assert _box(dialog).text() == "loudword"  # the box keeps the text
    assert dialog._knownTarget is not None  # the target persists


# ******************************************************************************
def testKnownTargetDroppedByWordNavigation(app: QApplication) -> None:
    """Word Prev/Next replace a known target and resume unknown navigation."""
    dialog = _dialog(["x y z"], _KnownNavHost())
    _preview(dialog).wordDoubleClicked.emit(2, 3, "y")
    assert dialog._knownTarget is not None
    _child(dialog, QPushButton, "wordNext").click()
    assert dialog._knownTarget is None  # navigation wins
    assert dialog.currentWord() == "z"


# ******************************************************************************
def testKnownTargetDroppedByPhraseNavigation(app: QApplication) -> None:
    """Phrase navigation drops a pending known target."""
    dialog = _dialog(SAMPLE, _KnownEditHost())
    _preview(dialog).wordDoubleClicked.emit(10, 16, "loudly")
    assert dialog._knownTarget is not None
    _child(dialog, QPushButton, "navNext").click()
    assert dialog._knownTarget is None


# ******************************************************************************
def testKnownTargetDroppedByGapToggle(app: QApplication) -> None:
    """A gap toggle is a segmentation change and drops a pending known target
    (spec §3.1); the refresh re-marks the unknown word."""
    dialog = _dialog(SAMPLE, _KnownEditHost())
    _selectKnownWord(dialog)
    assert dialog._knownTarget is not None
    _preview(dialog).tokenToggled.emit(0)  # dogs|bark off -> 'dogsbark loudly'
    assert dialog._knownTarget is None
    assert _preview(dialog).currentWordSpan() == (0, 8)  # 'dogsbark' (unknown)


# ******************************************************************************
def testKnownTargetDroppedByBoundaryStep(app: QApplication) -> None:
    """A boundary step is a segmentation change (spec §2.3) and drops a
    pending known target; the baseline moves and the target clears."""
    dialog = _dialog(SAMPLE, _KnownEditHost())
    preview = _preview(dialog)
    _selectKnownWord(dialog)
    assert dialog._knownTarget is not None
    ctrl = Qt.KeyboardModifier.ControlModifier
    _clickWithMods(preview, preview.gapPos(0).toPoint(), ctrl)
    armed = dialog._armedGap  # local: keep pyrefly from narrowing the attribute
    assert armed == 0
    _key(preview, Qt.Key.Key_Left)
    assert dialog._phraseStates[0].segmentedWords[0] == "dog"
    assert dialog._knownTarget is None


# ******************************************************************************
def testKnownTargetCoveredTokensReadRenderedCoordinates(app: QApplication) -> None:
    """Review Focus 3: after a correction shifts word lengths, the known
    target's covered tokens map by RENDERED coordinates — a segmented-coordinate
    span would wrongly cover the shortened neighbour too."""
    dialog = _dialog(SAMPLE, _KnownEditHost())
    _box(dialog).setText("b")
    _child(dialog, QPushButton, "learnButton").click()  # 'bark' -> 'b'
    assert _preview(dialog).renderedText() == "dogs b loudly"
    # 'loudly' now renders at (7, 13) — not its segmented span (10, 16).
    _preview(dialog).wordDoubleClicked.emit(7, 13, "loudly")
    target = dialog._knownTarget
    assert target is not None
    assert target.covered == (2,)  # only 'loudly' — not ('bark', 'loudly')
    assert target.word == "loudly"


# ******************************************************************************
def testKnownTargetLiveSuggestionRerunFollowsTheBox(app: QApplication) -> None:
    """While a known target is active, a real box edit re-keys the suggestion
    row on the box text (the known flow only — the unknown flow keeps its
    stable-list contract); the target persists through the edit."""
    dialog = _dialog(SAMPLE, _KnownEditHost())
    _preview(dialog).wordDoubleClicked.emit(10, 16, "loudly")
    assert [p.option.text for p in _pills(dialog)] == ["loudly", "loud"]
    _box(dialog).setText("zyx")  # a real edit, not a guarded seed
    assert [p.option.text for p in _pills(dialog)] == ["zyx!"]  # re-keyed on the box
    assert dialog._knownTarget is not None  # the target persists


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
    assert _box(dialog).text() == "bark"  # review inputs reset; box re-seeds the word


# ******************************************************************************
def testEnteringAcceptedPhraseKeepsItUntouched(app: QApplication) -> None:
    """An accepted phrase is shown as-is on entry — no discard, no re-apply."""
    dialog = _dialog(SAMPLE)
    dialog._autoSegCheck.setChecked(False)  # intent: OFF
    dialog._goToPhrase(1)
    dialog._goToPhrase(0)  # the un-accepted landing applies the OFF intent
    gaps = dialog._phraseStates[0].gaps
    assert all(not g.on for g in gaps if g.kind is not SpaceTokenKind.LOCKED)
    dialog._phraseStates[0].accepted = True  # ...but phrase 0 is accepted
    dialog._goToPhrase(1)
    dialog._goToPhrase(0)
    assert dialog._autoSegCheck.isChecked() is False  # switch untouched
    assert all(not g.on for g in gaps if g.kind is not SpaceTokenKind.LOCKED)  # kept off


# ******************************************************************************
def testAcceptedPhraseKeepsAllFourStatesOnReentry(app: QApplication) -> None:
    """Review Focus 5: an accepted phrase's four states survive re-entry."""
    dialog = _dialog(SAMPLE)
    _pills(dialog)[1].click()  # apply 'barked' to phrase 0
    dialog._phraseStates[0].accepted = True
    dialog._goToPhrase(1)
    dialog._goToPhrase(0)  # re-enter the accepted phrase
    assert dialog._phraseStates[0].accepted is True
    assert _preview(dialog).renderedText() == "dogs barked loudly"  # substitution kept
    # D3: the list re-derives over the kept WORKING COPY on entry, so the Word
    # row points at the corrected word ('barked') — the baseline 'bark' stays
    # one Word-revert away (segmentedWords is untouched by the spell edit).
    assert dialog.currentWord() == "barked"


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
def testSwitchOffLandingShowsRedDashedMarkers(app: QApplication) -> None:
    """Switch-OFF landing: an off INSERTED gap still draws its marker — red
    dashed, by existence (spec §2) — while the text stays the original (the
    off gap's whitespace does not render). The landing reads the switch's
    intent (D4): the flip alone changes nothing on screen."""
    dialog = _dialog(SAMPLE)  # phrase 0: INSERTED gap 0 (dogs|bark)
    _child(dialog, ToggleSwitch, "autoSegCheck").setChecked(False)  # intent: OFF
    dialog._goToPhrase(1)
    dialog._goToPhrase(0)  # the un-accepted landing applies the intent
    preview = _preview(dialog)
    assert preview.renderedText() == "dogsbark loudly"  # the inserted space is gone
    image = preview.grab().toImage()
    assert _imageHasColor(
        image, LightStop.semantic.danger.foreground, tolerance=_MARKER_SCAN_TOLERANCE
    )  # red-dashed rejected marker: the gap exists, it is just off


# ******************************************************************************
def testInsertedMarkersShowOnAndOffShapes(app: QApplication) -> None:
    """INSERTED markers draw by existence and key their shape on the gap's
    state, not the phrase's acceptance: an on gap is green, an off gap red
    dashed (spec §2)."""
    dialog = _dialog(SAMPLE)  # unaccepted, switch ON
    preview = _preview(dialog)
    assert _imageHasColor(
        preview.grab().toImage(),
        LightStop.semantic.success.foreground,
        tolerance=_MARKER_SCAN_TOLERANCE,
    )  # gap 0 on -> green
    preview.tokenToggled.emit(0)  # gap 0 off -> red-dashed
    assert _imageHasColor(
        _preview(dialog).grab().toImage(),
        LightStop.semantic.danger.foreground,
        tolerance=_MARKER_SCAN_TOLERANCE,
    )
    preview.tokenToggled.emit(0)  # still clickable under switch ON
    assert _preview(dialog).renderedText() == "dogs bark loudly"


# ******************************************************************************
def testWordNavigationEndStopAndSegmentationChangeResetsSpellLayer(app: QApplication) -> None:
    """Word Prev/Next move with end-stop; a segmentation change resets the spell layer."""
    dialog = _dialog(["abcd"], _MergeHost())
    counter = _child(dialog, QLabel, "wordCounterLabel")
    assert dialog.unknownWordCount() == 2  # 'ab' and 'cd' are both unknown (segmented)
    assert dialog.currentWord() == "ab"  # the segmented word
    assert counter.text() == "Word 1 of 2"
    wprev = _child(dialog, QPushButton, "wordPrev")
    wnext = _child(dialog, QPushButton, "wordNext")
    assert wprev.isEnabled() is False
    assert wnext.isEnabled() is True
    wnext.click()
    assert dialog.currentWord() == "cd"
    assert wnext.isEnabled() is False  # end-stop at the last word
    # a substitution on the current word, then a segmentation change: the
    # spell layer resets and the list re-derives over the merged run
    _box(dialog).setText("xyz")
    _child(dialog, QPushButton, "learnButton").click()  # 'xyz' lands in 'cd's slot
    assert _preview(dialog).renderedText() == "ab xyz"
    _preview(dialog).tokenToggled.emit(0)  # gap off -> merged run 'abcd'
    assert dialog.unknownWordCount() == 1
    assert dialog.currentWord() == "abcd"  # substitution reverted; index reset to 0


# ******************************************************************************
def testPhraseWithoutUnknownWordsDisablesWordReview(app: QApplication) -> None:
    """Review Focus 2: a phrase with no unknown words disables the review inputs."""
    dialog = _dialog(["run fox"])
    assert dialog.unknownWordCount() == 0
    assert dialog.currentWord() is None
    revert = _child(dialog, QPushButton, "wordRevertButton")
    assert revert.text() == "No unknown words"
    assert revert.isEnabled() is False
    assert _child(dialog, QPushButton, "wordPrev").isEnabled() is False
    assert _child(dialog, QPushButton, "wordNext").isEnabled() is False
    assert _box(dialog).text() == ""  # no word to seed


# ******************************************************************************
def testCurrentWordDisplayAndHighlight(app: QApplication) -> None:
    """Pin 6: the word shows on the revert pill and the preview underlines the unknown runs."""
    dialog = _dialog(SAMPLE)
    assert _child(dialog, QPushButton, "wordRevertButton").text() == "bark"
    assert _child(dialog, QLabel, "wordCounterLabel").text() == "Word 1 of 1"
    # 'bark' occupies characters 5..9 of 'dogs bark loudly'
    assert _preview(dialog).unknownSpans() == [(5, 9)]


# ******************************************************************************
def testWordRowPillHighlightFollowsTheClickSelection(app: QApplication) -> None:
    """The Word pill highlights only as the click selection, exclusively across
    the Word pill and the suggestion pills."""
    dialog = _dialog(SAMPLE)  # 'bark' unknown; suggestions bark/barked/barge
    dialog.show()
    app.processEvents()
    wordPill = _child(dialog, QPushButton, "wordRevertButton")
    red = LightStop.semantic.danger.foreground
    orange = LightStop.semantic.warning.foreground

    def paintsSelectedOutline() -> bool:
        return _hasColorNear(wordPill.grab().toImage(), red)

    # fresh word: nothing selected — the plain warning-orange outline, no red
    assert not paintsSelectedOutline()
    assert _hasColorNear(wordPill.grab().toImage(), orange)
    # clicking the Word pill selects it (the revert seeds the box, the
    # selection still takes) — the highlighted red outline
    wordPill.click()
    assert paintsSelectedOutline()
    # clicking a suggestion pill moves the selection to it
    _pills(dialog)[1].click()  # apply 'barked'
    assert not paintsSelectedOutline()
    # reverting via the Word pill re-selects it after the reset clears it
    wordPill.click()
    assert paintsSelectedOutline()


# ******************************************************************************
def testPreviewUnderlinesEveryUnknownWord(app: QApplication) -> None:
    """Every unknown word carries a wavy spell-check underline in the palette colour."""
    dialog = _dialog(SAMPLE)  # 'dogs bark loudly': only 'bark' is unknown
    preview = _preview(dialog)
    assert preview.unknownSpans() == [(5, 9)]
    cursor = QTextCursor(preview.document())
    cursor.setPosition(6)  # inside 'bark'
    fmt = cursor.charFormat()
    assert fmt.underlineStyle() == QTextCharFormat.UnderlineStyle.SpellCheckUnderline
    assert fmt.underlineColor() == QColor("#C43B3B")


# ******************************************************************************
def testCorrectingAWordRemovesItsUnderline(app: QApplication) -> None:
    """A corrected (now known) word loses its underline; the rest keep theirs."""
    dialog = _dialog(["xy zz"], _PillMakesKnownHost())  # 'xy' suggests the known 'run'
    preview = _preview(dialog)
    assert preview.unknownSpans() == [(0, 2), (3, 5)]  # both underlined
    _pills(dialog)[0].click()  # apply 'run' -> 'xy' becomes known
    assert len(preview.unknownSpans()) == 1  # only 'zz' remains underlined
    cursor = QTextCursor(preview.document())
    cursor.setPosition(1)  # inside 'run' (corrected, now known)
    assert cursor.charFormat().underlineStyle() == QTextCharFormat.UnderlineStyle.NoUnderline


# ******************************************************************************
def _pills(dialog: ProofreadDialog) -> list[SuggestionPill]:
    """The dialog's suggestion pills, in row order."""
    return dialog.findChildren(SuggestionPill, "suggestionPill")


# ******************************************************************************
def testPillsRebuildUnderTheScrollArea(app: QApplication) -> None:
    """Pills come from the host for the current word; navigation rebuilds the
    row inside the scroll area — the pills land in the scroll area's widget and
    the row still overflows (the scroll area scrolls them)."""
    dialog = _dialog(["xy zz"], _PerWordCountHost())
    scroll = dialog.findChild(QScrollArea, "suggestionScroll")
    assert scroll is not None
    # phrase 1: two pills ('xy' has two suggestions)
    assert [p.option.text for p in _pills(dialog)] == ["xya", "xyb"]
    for pill in _pills(dialog):
        assert pill.parent() is scroll.widget()
    # word navigation rebuilds the row for 'zz'
    _child(dialog, QPushButton, "wordNext").click()
    assert [p.option.text for p in _pills(dialog)] == ["zz!"]
    for pill in _pills(dialog):
        assert pill.parent() is scroll.widget()
    _child(dialog, QPushButton, "wordPrev").click()
    assert [p.option.text for p in _pills(dialog)] == ["xya", "xyb"]
    # empty state: a known-only phrase clears the row
    other = _dialog(SAMPLE)
    assert [p.option.text for p in _pills(other)] == ["bark", "barked", "barge"]
    _child(other, QPushButton, "navNext").click()
    _child(other, QPushButton, "navNext").click()  # phrase 2: 'run fox', both known
    assert _pills(other) == []  # no unknown words: no pills


# ******************************************************************************
def _box(dialog: ProofreadDialog) -> QLineEdit:
    """The dialog's Manual Edit box."""
    return _child(dialog, QLineEdit, "manualEdit")


# ******************************************************************************
def testPillRowRebuildsPerCurrentWord(app: QApplication) -> None:
    """Pills come from the host for the current word; navigation rebuilds the row."""
    dialog = _dialog(["xy zz"], _UnknownHeavyHost())
    assert [p.option.text for p in _pills(dialog)] == ["xy!"]
    _child(dialog, QPushButton, "wordNext").click()
    assert [p.option.text for p in _pills(dialog)] == ["zz!"]
    _child(dialog, QPushButton, "wordPrev").click()
    assert [p.option.text for p in _pills(dialog)] == ["xy!"]
    # empty state: a known-only phrase clears the row
    other = _dialog(SAMPLE)
    assert [p.option.text for p in _pills(other)] == ["bark", "barked", "barge"]
    _child(other, QPushButton, "navNext").click()
    _child(other, QPushButton, "navNext").click()  # phrase 2: 'run fox', both known
    assert _pills(other) == []  # no unknown words: no pills


# ******************************************************************************
def testSuggestionRowReservesItsHeightAgainstReflow(app: QApplication) -> None:
    """The suggestion row reserves the tallest pill state's height plus the
    horizontal scrollbar's extent, so an empty row (no unknown words, a word
    with no suggestions) does not collapse and reflow the form below it, and
    the scrollbar's appearance never changes the dialog's height either."""
    dialog = _dialog(SAMPLE)
    row = _child(dialog, QWidget, "suggestionRow")
    checked = SuggestionPill(SuggestionOption("x", 0))
    checked.setChecked(True)  # the 2px border makes the checked pill tallest
    scroll = dialog.findChild(QScrollArea, "suggestionScroll")
    assert scroll is not None
    bar = scroll.horizontalScrollBar()
    extent = bar.sizeHint().height() if bar.sizeHint().isValid() else bar.height()
    assert row.minimumHeight() >= checked.sizeHint().height() + extent


# ******************************************************************************
def testSuggestionRowCountCarriesThePillCount(app: QApplication) -> None:
    """The row label is 'Suggestions (N):' — N the current pill count, refreshed
    on every rebuild (the count is derived, never hand-written)."""
    dialog = _dialog(["xy zz"], _MutableSuggestionsHost())
    host = cast("_MutableSuggestionsHost", dialog.host)
    host.options = (SuggestionOption("xya", 0), SuggestionOption("xyb", 1))
    label = _child(dialog, QLabel, "suggestionRowLabel")
    dialog._rederive()  # landing on phrase 1 rebuilds the row
    assert label.text() == "Suggestions (2):"
    assert len(_pills(dialog)) == 2

    host.options = (SuggestionOption("zzz", 0),)
    _child(dialog, QPushButton, "wordNext").click()  # rebuilds the row for 'zz'
    assert label.text() == "Suggestions (1):"
    assert len(_pills(dialog)) == 1

    host.options = ()
    _child(dialog, QPushButton, "wordPrev").click()
    assert label.text() == "Suggestions (0):"


# ******************************************************************************
def testEditorFontParameterOverridesTheParentFont(app: QApplication) -> None:
    """The optional ``editorFont`` parameter overrides the parent's font for the
    content surfaces (the pills, preview, Manual Edit box, Word pill) — used
    when the widget parents the dialog to a sibling of PyRaya so the two-font
    split survives — while the default (no parameter) keeps the parent's font.
    """
    editorFont = QFont("Arial", 17)
    parentFont = QFont("Arial", 10)
    parent = QWidget()
    parent.setFont(parentFont)
    dialog = ProofreadDialog(
        ["xy zz"], _MutableSuggestionsHost(), parent=parent, editorFont=editorFont
    )
    host = cast("_MutableSuggestionsHost", dialog.host)
    host.options = (SuggestionOption("xya", 0),)
    dialog._rederive()  # seed suggestions, then land on phrase 1
    pill = _pills(dialog)[0]
    assert pill.font().pointSize() == 17
    assert _preview(dialog).font().pointSize() == 17
    # Chrome keeps the app/UI font — not the editor font.
    assert _child(dialog, QPushButton, "wordNext").font().pointSize() != 17
    dialog.deleteLater()

    # The default keeps the parent's font (backward compatible).
    defaultDialog = ProofreadDialog(["xy zz"], _MutableSuggestionsHost(), parent=parent)
    host = cast("_MutableSuggestionsHost", defaultDialog.host)
    host.options = (SuggestionOption("xya", 0),)
    defaultDialog._rederive()
    defaultPill = _pills(defaultDialog)[0]
    assert defaultPill.font().pointSize() == 10
    assert _preview(defaultDialog).font().pointSize() == 10
    defaultDialog.deleteLater()


# ******************************************************************************
def testPillScrollRowIsHorizontalAndSizePolicyIndependent(app: QApplication) -> None:
    """The pill row lives in a frameless horizontal scroll area whose size
    policy ignores the row's own width, so the dialog width comes from the
    other rows and the pills scroll instead of resizing the window."""
    dialog = _dialog(["xy zz"], _PerWordCountHost())
    scroll = dialog.findChild(QScrollArea, "suggestionScroll")
    assert scroll is not None
    assert scroll.widget() is not None
    assert scroll.frameShape() == QFrame.Shape.NoFrame
    assert scroll.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAsNeeded
    assert scroll.verticalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff
    # The area never demands the content's width: the dialog is laid out by
    # the other rows, and the pills scroll inside the area.
    assert scroll.sizePolicy().horizontalPolicy() in (
        QSizePolicy.Policy.Ignored,
        QSizePolicy.Policy.MinimumExpanding,
        QSizePolicy.Policy.Expanding,
        QSizePolicy.Policy.Preferred,
    )
    assert scroll.sizePolicy().horizontalPolicy() != QSizePolicy.Policy.Fixed
    assert scroll.sizePolicy().horizontalPolicy() != QSizePolicy.Policy.Maximum
    # The pills are the scroll area's widget, in row order.
    pills = _pills(dialog)
    assert [p.option.text for p in pills] == ["xya", "xyb"]
    for pill in pills:
        assert pill.parent() is scroll.widget()


# ******************************************************************************
def testPillsDoNotChangeTheDialogWidth(app: QApplication) -> None:
    """Changing the suggestion set (pill count) never changes the dialog's
    width: the row scrolls horizontally inside its fixed frame."""
    dialog = _dialog(["xy zz"], _MutableSuggestionsHost())
    dialog.resize(560, 640)
    dialog.show()
    app.processEvents()
    dialog._rederive()
    app.processEvents()
    widthBefore = dialog.width()

    host = cast("_MutableSuggestionsHost", dialog.host)
    # A wide suggestion set that would overflow any reasonable width.
    host.options = tuple(SuggestionOption(f"verylongsuggestion{i}", 1) for i in range(40))
    dialog._rederive()
    app.processEvents()
    assert dialog.width() == widthBefore

    # And the pills really do overflow the scroll area (the row scrolls):
    scroll = dialog.findChild(QScrollArea, "suggestionScroll")
    assert scroll is not None
    assert scroll.widget().sizeHint().width() > scroll.viewport().width()
    dialog.hide()


# ******************************************************************************
def testWordRowReservesItsHeightAgainstReflow(app: QApplication) -> None:
    """The Word row reserves the highlighted pill's height, so the click-
    selection outline growing does not reflow the form below it."""
    dialog = _dialog(SAMPLE)
    row = _child(dialog, QWidget, "wordRow")
    wordPill = _child(dialog, QPushButton, "wordRevertButton")
    wordPill.click()  # select: the 2px outline makes the pill taller
    assert row.minimumHeight() >= wordPill.sizeHint().height()


# ******************************************************************************
def testSpellCheckFormLabelsFillTheirRows(app: QApplication) -> None:
    """The Spell Check form's three row labels carry an Expanding vertical
    size policy, so each fills its row's height and — at QLabel's default
    AlignLeft|AlignVCenter — reads vertically centred beside its field.
    Preferred (the baseline) parks the label at the row's top at its text
    height, which drifts above the field's centre whenever the row is taller
    than the label — a real editor font makes the pill / line-edit rows taller.
    """
    dialog = _dialog(SAMPLE)
    dialog.show()
    labels = {label.text(): label for label in dialog._unknownGroup.findChildren(QLabel)}
    # The count rides the current word's suggestions: phrase 0 of SAMPLE
    # ('bark' — three suggestions), so the label reads 'Suggestions (3):'.
    for text in ("Word:", "Suggestions (3):", "Manual Edit:"):
        label = labels[text]
        assert label.sizePolicy().verticalPolicy() == QSizePolicy.Policy.Expanding


# ******************************************************************************
def testSpellCheckButtonsMatchTheRowHeight(app: QApplication) -> None:
    """The Word row's Prev/Next and the Manual Edit row's Learn Word button
    carry an Expanding vertical size policy, so each fills its row's height —
    the height the pill / line-edit (content surfaces on the editor font)
    drives — and matches it. The baseline Fixed policy leaves them at the
    app-font chrome height, short of the row (the gap widens with a larger
    editor font)."""
    dialog = _dialog(SAMPLE)
    dialog.show()
    pill = _child(dialog, QPushButton, "wordRevertButton")
    line_edit = _child(dialog, QLineEdit, "manualEdit")
    prev = _child(dialog, QPushButton, "wordPrev")
    nxt = _child(dialog, QPushButton, "wordNext")
    learn = _child(dialog, QPushButton, "learnButton")
    assert prev.height() == pill.height()
    assert nxt.height() == pill.height()
    assert learn.height() == line_edit.height()


# ******************************************************************************
def testPreviewBorderReflectsThePhraseState(app: QApplication) -> None:
    """The preview panel's border reflects the phrase's computed state: a
    fresh phrase 0 is in progress (the suggested split makes the outcome
    differ from the original) so its edge is the warning border; accepting
    swaps it to the success outline — and the Original Text field's outline
    stays fixed (it never carries either)."""
    dialog = _dialog(SAMPLE)
    field = _child(dialog, QLineEdit, "originalEdit")
    preview = _child(dialog, PhrasePreviewWidget, "phrasePreview")
    dialog.show()  # offscreen: lay the dialog out so the panel grabs at size
    app.processEvents()

    def edgeIs(color: QColor) -> bool:
        image = preview.grab().toImage()
        return _pixelClose(image, 0, image.height() // 2, color)

    # Fresh phrase 0: in progress -> the warning edge; the field stays clean.
    assert edgeIs(LightStop.semantic.warning.foreground)
    assert not _hasColorNear(field.grab().toImage(), LightStop.semantic.warning.foreground)
    # Accept phrase 0 -> advances; back to phrase 0: the panel's edge is green.
    _child(dialog, QPushButton, "acceptButton").click()
    _child(dialog, QPushButton, "navPrev").click()
    assert edgeIs(LightStop.semantic.success.foreground)
    assert not _hasColorNear(field.grab().toImage(), LightStop.semantic.success.foreground)


# ******************************************************************************
def testPillAppliesImmediatelySeedsBoxAndTicks(app: QApplication) -> None:
    """A pill click applies at once, seeds the box, keeps its tick, and leaves the row."""
    dialog = _dialog(SAMPLE)  # 'bark' unknown; suggestions bark/barked/barge
    pills = _pills(dialog)
    assert [p.option.text for p in pills] == ["bark", "barked", "barge"]
    pills[1].click()  # apply 'barked' to the current word
    assert _preview(dialog).renderedText() == "dogs barked loudly"  # applied at once
    assert _box(dialog).text() == "barked"  # seeded
    assert pills[1].isChecked() is True  # exclusive tick
    assert pills[0].isChecked() is False and pills[2].isChecked() is False
    assert [p.option.text for p in _pills(dialog)] == ["bark", "barked", "barge"]  # row NOT rebuilt


# ******************************************************************************
def testCorrectingAWordDoesNotDropItFromTheList(app: QApplication) -> None:
    """Review Focus 2: a known-ifying correction keeps the word in the list
    between segmentation changes — the list is stable across spell edits."""
    dialog = _dialog(["xy zz"], _PillMakesKnownHost())  # 'xy' -> the known 'run'
    assert dialog.unknownWordCount() == 2  # 'xy', 'zz'
    _pills(dialog)[0].click()  # apply 'run' (known) to 'xy'
    assert dialog.unknownWordCount() == 2  # 'xy' stays — no drop-out
    assert dialog.currentWord() == "xy"  # the Word row holds the original
    assert len(_preview(dialog).unknownSpans()) == 1  # only 'zz' underlined ('run' known)


# ******************************************************************************
def testCorrectedWordLeavesTheListAtTheNextSegmentationChange(app: QApplication) -> None:
    """D3 / spec §7: the list derives from the WORKING COPY — a corrected
    word stays in the list between segmentation changes (the test above) but
    leaves it at the next one: Clear re-derives over the corrected working
    copy, where 'run' is known, and the list drops it."""
    dialog = _dialog(["xy zz"], _PillMakesKnownHost())  # 'xy' -> the known 'run'
    assert dialog.unknownWordCount() == 2  # 'xy', 'zz'
    _pills(dialog)[0].click()  # apply 'run' (known) to 'xy'
    assert dialog.unknownWordCount() == 2  # stable between changes: no drop-out
    _child(dialog, QPushButton, "clearButton").click()  # a segmentation change
    assert dialog.unknownWordCount() == 1  # 'run' is known: the corrected word leaves
    assert dialog.currentWord() == "zz"  # the list re-derived over the working copy


# ******************************************************************************
def testWordListIsStableAcrossSpellEdits(app: QApplication) -> None:
    """Spec §7: the list re-derives only on a segmentation change — pill
    applies, Learn, and navigation never move it (no drop-out, no addition,
    no mid-review shift)."""
    dialog = _dialog(["ab cd"], _UnknownHeavyHost())  # 'ab', 'cd' both unknown
    assert dialog.unknownWordCount() == 2
    assert dialog.currentWord() == "ab"
    _pills(dialog)[0].click()  # apply 'ab!' to word 0
    assert dialog.unknownWordCount() == 2  # no drop-out under the edit
    assert dialog.currentWord() == "ab"  # the Word row holds the original
    _child(dialog, QPushButton, "wordNext").click()
    assert dialog.currentWord() == "cd"
    _box(dialog).setText("qqq")
    _child(dialog, QPushButton, "learnButton").click()  # learn 'qqq' into 'cd'
    assert dialog.unknownWordCount() == 2  # 'cd' stays; 'qqq' is not added
    assert dialog.currentWord() == "cd"  # end-stop: the word stays current


# ******************************************************************************
def testWordRowHoldsTheOriginalUnderPillApply(app: QApplication) -> None:
    """The Word row never moves under a suggestion apply (spec §6.3)."""
    dialog = _dialog(SAMPLE)
    assert _child(dialog, QPushButton, "wordRevertButton").text() == "bark"
    _pills(dialog)[1].click()  # apply 'barked'
    assert _child(dialog, QPushButton, "wordRevertButton").text() == "bark"  # original
    assert _preview(dialog).renderedText() == "dogs barked loudly"  # the slot changed


# ******************************************************************************
def testManualEditClearsPillSelection(app: QApplication) -> None:
    """A real user edit clears the selection; a pill-driven write does not."""
    dialog = _dialog(SAMPLE)
    pills = _pills(dialog)
    pills[0].click()  # apply 'bark' -> survived (still unknown), row stays
    assert pills[0].isChecked() is True
    _box(dialog).setText("typed")  # user edit
    assert pills[0].isChecked() is False
    pills[1].click()  # pill-driven write keeps the selection
    assert pills[1].isChecked() is True


# ******************************************************************************
def testManualEditBoxStripsWhitespaceAtInput(app: QApplication) -> None:
    """Review Focus 4: the box holds a single space-free word."""
    dialog = _dialog(SAMPLE)  # phrase 0's only unknown word is 'bark' (current)
    box = _box(dialog)
    box.setText("run away")  # user pastes two words
    assert box.text() == "runaway"  # whitespace stripped at input
    _child(dialog, QPushButton, "learnButton").click()  # dual action
    # the substitution lands in the CURRENT word's slot ('bark')
    assert _preview(dialog).renderedText() == "dogs runaway loudly"
    assert dialog.currentWord() == "bark"  # no drop-out; still phrase word 1
    # the box keeps the applied text: the spec resets it only on navigation,
    # a segmentation change, or accept (§6.3) — Learn is not a word change
    assert _box(dialog).text() == "runaway"


# ******************************************************************************
def testReclickingACheckedPillKeepsItChecked(app: QApplication) -> None:
    """Choosing means selecting: re-clicking the checked pill keeps its tick."""
    dialog = _dialog(SAMPLE)
    pills = _pills(dialog)
    pills[1].click()  # apply 'barked' -> ticked
    assert pills[1].isChecked() is True
    pills[1].click()  # the click unchecks first; the handler re-ticks the sender
    assert pills[1].isChecked() is True
    assert pills[1].text() == "✓ barked"
    assert _box(dialog).text() == "barked"  # re-applied (idempotent), still seeded


# ******************************************************************************
def testWordChangeReseedsBoxAndClearsSelection(app: QApplication) -> None:
    """Spec §6.3: word navigation and a token toggle reset the review inputs
    and re-seed the box with the landed word."""
    dialog = _dialog(["ab ab cd"], _UnknownHeavyHost())
    _pills(dialog)[0].click()  # apply 'ab!' -> box seeded, pill ticked
    assert _box(dialog).text() == "ab!"
    assert _pills(dialog)[0].isChecked() is True
    _child(dialog, QPushButton, "wordNext").click()  # word change: inputs reset
    assert _box(dialog).text() == "ab"  # re-seeded with the landed word (the twin)
    assert all(not p.isChecked() for p in _pills(dialog))
    # a token toggle that shifts boundaries resets too (SAMPLE phrase 0's
    # INSERTED gap merges 'dogs' + 'bark' into one run)
    other = _dialog(SAMPLE)
    _box(other).setText("typed")
    _preview(other).tokenToggled.emit(0)
    assert _box(other).text() == "dogsbark"  # re-seeded with the merged run


# ******************************************************************************
def testEntrySeedsTheBoxWithTheCurrentWord(app: QApplication) -> None:
    """Seeding an unknown word populates all three review options: the Word
    pill, the suggestion row, and the Manual Edit box."""
    dialog = _dialog(SAMPLE)
    word = dialog.currentWord()
    assert word == "bark"
    assert _child(dialog, QPushButton, "wordRevertButton").text() == word
    assert [p.option.text for p in _pills(dialog)] == ["bark", "barked", "barge"]
    assert _box(dialog).text() == word  # the box matches the Word pill


# ******************************************************************************
def testWordNavigationSeedsTheBoxWithTheNewWord(app: QApplication) -> None:
    """Word Prev/Next re-seed the box with the landed word."""
    dialog = _dialog(["ab cd"], _UnknownHeavyHost())
    assert _box(dialog).text() == "ab"
    _child(dialog, QPushButton, "wordNext").click()
    assert _box(dialog).text() == "cd"
    _child(dialog, QPushButton, "wordPrev").click()
    assert _box(dialog).text() == "ab"


# ******************************************************************************
def testPillApplyIsPositionalWithDuplicateWords(app: QApplication) -> None:
    """The applied suggestion lands on the current occurrence, not an identical twin."""
    dialog = _dialog(["ab ab cd"], _UnknownHeavyHost())  # three unknown words
    assert dialog.currentWord() == "ab"
    _pills(dialog)[0].click()  # suggestion 'ab!' -> first occurrence
    assert _preview(dialog).renderedText() == "ab! ab cd"  # the twin at index 1 is untouched
    assert dialog.currentWord() == "ab"  # the Word row holds the original, same list slot


# ******************************************************************************
def testPillApplyOnBecomingKnownWordStaysInList(app: QApplication) -> None:
    """An applied known suggestion stays in the list; the Word row holds the original."""
    dialog = _dialog(["xy zz"], _PillMakesKnownHost())  # 'xy' suggestion 'run' is known
    assert dialog.currentWord() == "xy"
    _pills(dialog)[0].click()  # apply 'run' -> no drop-out, no clamp
    assert dialog.unknownWordCount() == 2  # the list is stable across the correction
    assert dialog.currentWord() == "xy"  # the Word row holds the original
    assert _box(dialog).text() == "run"  # the seed reflects the applied suggestion


# ******************************************************************************
def testWordRevertPillRestoresOriginal(app: QApplication) -> None:
    """The Word-revert pill restores the pre-correction tokens and seeds the original."""
    dialog = _dialog(["ab cd"], _UnknownHeavyHost())  # words ab, cd; suggestion 'ab!'
    _pills(dialog)[0].click()  # apply 'ab!' -> word 'ab!'
    assert _preview(dialog).renderedText() == "ab! cd"
    _child(dialog, QPushButton, "wordRevertButton").click()  # revert
    assert _preview(dialog).renderedText() == "ab cd"  # original restored
    assert _box(dialog).text() == "ab"  # original seeded


# ******************************************************************************
def testWordRevertOnUncorrectedWordSeedsTheWord(app: QApplication) -> None:
    """The Word click on an uncorrected word seeds the box with the word's
    text and takes the selection: the click always seeds — there is nothing
    to restore, but the seed and the selection still happen."""
    dialog = _dialog(["ab cd"], _UnknownHeavyHost())
    _child(dialog, QPushButton, "wordRevertButton").click()  # 'ab' is uncorrected
    assert _preview(dialog).renderedText() == "ab cd"  # unchanged
    assert _box(dialog).text() == "ab"  # the word seeded
    assert dialog._wordPillSelected is True  # the click takes the selection
    assert _child(dialog, QPushButton, "learnButton").isEnabled() is True


# ******************************************************************************
def testWordRevertClickMovesTheSelectionOffASuggestionPill(app: QApplication) -> None:
    """The selection is exclusive across both pill rows: an identical-text
    suggestion click leaves its pill checked (the word stays uncorrected);
    the subsequent Word click moves the selection — the Word pill takes it
    and the suggestion pill releases it."""
    dialog = _dialog(["ab cd"], _IdenticalSuggestionHost())
    _pills(dialog)[0].click()  # apply 'ab' over 'ab': identical, uncorrected
    assert _pills(dialog)[0].isChecked() is True  # the pill keeps its tick
    assert dialog.currentWord() == "ab"  # the word is unchanged
    _child(dialog, QPushButton, "wordRevertButton").click()  # uncorrected Word click
    assert dialog._wordPillSelected is True  # the Word pill takes the selection
    assert _pills(dialog)[0].isChecked() is False  # the suggestion pill releases it
    assert _box(dialog).text() == "ab"  # and the click seeded the word


# ******************************************************************************
def testWordRevertOnMergedRunSeedsTheMergedForm(app: QApplication) -> None:
    """A merged run reverts as a unit; the seed is the merged form (Reading A)."""
    # 'abcd' splits to 'ab cd' -> two tokens; toggling the inserted gap off
    # merges them into one segmented run.
    dialog = _dialog(["abcd"], _MergeHost())
    _preview(dialog).tokenToggled.emit(0)  # segmentation change -> merged run 'abcd'
    assert dialog.currentWord() == "abcd"  # the list re-derived over the merged run
    _box(dialog).setText("xyz")
    _child(dialog, QPushButton, "learnButton").click()  # learn + apply -> collapses 'cd' to ""
    assert _preview(dialog).renderedText() == "xyz"  # the box text landed in the word
    assert dialog.currentWord() == "abcd"  # the list is stable: no drop-out under the edit
    _child(dialog, QPushButton, "wordRevertButton").click()  # revert the merged run as a unit
    assert _preview(dialog).renderedText() == "abcd"  # BOTH tokens restored, gap still off
    assert _box(dialog).text() == "abcd"  # Reading A: merged form, never 'ab cd'


# ******************************************************************************
def testLearnButtonGatesOnNonBlankBox(app: QApplication) -> None:
    """Learn Word is enabled only while the box holds a non-blank word —
    and the entry seed makes the box non-blank from the start."""
    dialog = _dialog(SAMPLE)
    learn = _child(dialog, QPushButton, "learnButton")
    assert learn.isEnabled() is True  # entry-seeded with 'bark'
    _box(dialog).setText("   ")
    assert learn.isEnabled() is False  # stripped to blank at input
    _box(dialog).setText("bark")
    assert learn.isEnabled() is True


# ******************************************************************************
class _RejectingLearnHost(MockProofreadHost):
    """Records learns but refuses them (Review Focus 5)."""

    def learn(self, text: str) -> bool:
        self.learned.append(text)
        return False


# ******************************************************************************
def testAcceptPhraseSetsFlagAndAdvances(app: QApplication) -> None:
    """Accept Phrase sets the accepted flag and advances to the next phrase."""
    dialog = _dialog(SAMPLE)
    dialog._phraseStates[0].accepted = False
    _child(dialog, QPushButton, "acceptButton").click()
    assert dialog._phraseStates[0].accepted is True  # flag set
    assert dialog.currentIndex() == 1  # advanced
    assert dialog._phraseStates[0].accepted is True  # survived navigation


# ******************************************************************************
def testAcceptPhraseRendersTheWholeOutcome(app: QApplication) -> None:
    """Accepting renders the phrase's whole str -> str outcome."""
    dialog = _dialog(SAMPLE)
    _child(dialog, QPushButton, "acceptButton").click()  # accept phrase 0, advance to 1
    # accepting the segmented phrase renders its segmented text — the whole
    # phrase's str -> str outcome, not a per-word edit
    assert dialog.results() == ["dogs bark loudly", "e mail", "run fox"]


# ******************************************************************************
def testAcceptPhraseStaysEnabledWhenAlreadyAccepted(app: QApplication) -> None:
    """An accepted phrase's Accept Phrase stays enabled; re-press re-finalises."""
    dialog = _dialog(SAMPLE)
    _child(dialog, QPushButton, "acceptButton").click()  # accept 0, now at 1
    dialog._goToPhrase(0)  # back to the accepted phrase
    assert dialog._acceptButton.isEnabled() is True  # still enabled
    _child(dialog, QPushButton, "acceptButton").click()  # re-press re-finalises...
    assert dialog._phraseStates[0].accepted is True
    assert dialog.currentIndex() == 1  # ...and advances again


# ******************************************************************************
def testAcceptPhraseOnLastPhraseStays(app: QApplication) -> None:
    """Accept Phrase at the last phrase end-stops (stays) and still accepts."""
    dialog = _dialog(SAMPLE)
    dialog._goToPhrase(2)  # last phrase
    _child(dialog, QPushButton, "acceptButton").click()
    assert dialog.currentIndex() == 2  # end-stop
    assert dialog._phraseStates[2].accepted is True


# ******************************************************************************
def testSpellEditOnAcceptedPhraseInvalidatesAcceptance(app: QApplication) -> None:
    """A spell edit on an accepted phrase changes its outcome and drops the
    acceptance (D1): the pill and the Learn path each invalidate, and the
    preview border falls to IN_PROGRESS (un-accepted, outcome differs)."""
    # Pill path: apply 'barked' over the accepted phrase's 'bark'.
    dialog = _dialog(SAMPLE)
    _child(dialog, QPushButton, "acceptButton").click()  # accept 0, advance to 1
    dialog._goToPhrase(0)  # back to the accepted phrase
    assert dialog._phraseStates[0].accepted is True
    _pills(dialog)[1].click()  # apply 'barked' — a real correction
    assert dialog._phraseStates[0].accepted is False
    assert _preview(dialog)._borderState is _PreviewBorderState.IN_PROGRESS
    # Learn path: a fresh accept, then type + Learn a differing word.
    other = _dialog(SAMPLE)
    _child(other, QPushButton, "acceptButton").click()
    other._goToPhrase(0)
    _box(other).setText("barged")
    _child(other, QPushButton, "learnButton").click()
    assert other._phraseStates[0].accepted is False
    assert _preview(other)._borderState is _PreviewBorderState.IN_PROGRESS


# ******************************************************************************
def testIdenticalSuggestionEditDoesNotInvalidateAcceptance(app: QApplication) -> None:
    """A no-op spell edit — applying the current word's identical suggestion —
    raises no flag (D1): acceptance stands and the border stays ACCEPTED."""
    dialog = _dialog(SAMPLE)
    _child(dialog, QPushButton, "acceptButton").click()  # accept 0, advance to 1
    dialog._goToPhrase(0)  # back to the accepted phrase
    assert dialog._phraseStates[0].accepted is True
    _pills(dialog)[0].click()  # apply 'bark' over 'bark' — identical, a no-op
    assert dialog._phraseStates[0].accepted is True  # no invalidation
    assert _preview(dialog)._borderState is _PreviewBorderState.ACCEPTED


# ******************************************************************************
def testGapToggleOnAcceptedPhraseInvalidatesAcceptance(app: QApplication) -> None:
    """Toggling a gap on an accepted phrase is a segmentation op that changes
    the outcome and drops the acceptance (D1): the suggested split merges back,
    so the outcome returns to the original."""
    dialog = _dialog(SAMPLE)
    _child(dialog, QPushButton, "acceptButton").click()  # accept 0, advance to 1
    dialog._goToPhrase(0)  # back to the accepted phrase
    assert dialog._phraseStates[0].accepted is True
    _preview(dialog).tokenToggled.emit(0)  # flip the INSERTED gap off
    assert dialog._phraseStates[0].accepted is False


# ******************************************************************************
def testWordRevertOnAcceptedPhraseInvalidatesAcceptance(app: QApplication) -> None:
    """An outcome-changing Word-revert drops the acceptance like every other
    outcome-changing edit (D1): the restore writes the baseline tokens
    directly — no box text, no apply chokepoint — so the revert path runs
    the outcome rule itself. A no-op restore (nothing to correct) leaves
    the flag standing."""
    dialog = _dialog(SAMPLE)
    _pills(dialog)[1].click()  # apply 'barked' over 'bark' — stays unknown
    _child(dialog, QPushButton, "acceptButton").click()  # accept 0, advance to 1
    dialog._goToPhrase(0)  # land back on the accepted phrase
    assert dialog._phraseStates[0].accepted is True
    _child(dialog, QPushButton, "wordRevertButton").click()  # restore 'bark'
    assert dialog._phraseStates[0].accepted is False
    assert _preview(dialog)._borderState is _PreviewBorderState.IN_PROGRESS
    # The no-op half: an uncorrected phrase's revert changes nothing.
    other = _dialog(SAMPLE)
    _child(other, QPushButton, "acceptButton").click()  # accept 0 unchanged
    other._goToPhrase(0)
    assert other._phraseStates[0].accepted is True
    _child(other, QPushButton, "wordRevertButton").click()  # 'bark' uncorrected
    assert other._phraseStates[0].accepted is True  # no invalidation


# ******************************************************************************
def testKnownWordRevertOnAcceptedPhraseInvalidatesAcceptance(app: QApplication) -> None:
    """D1 reaches the known-target revert branch too: a restore that changes
    the outcome drops the acceptance. The user-gesture path cannot stage this
    state — accepting navigates, which drops the known target, and any edit
    that would stale the captured values first invalidates — so acceptance is
    set directly (the pattern testClearInvalidatesAcceptance uses) to pin the
    wiring."""
    dialog = _dialog(SAMPLE, _KnownEditHost())
    _selectKnownWord(dialog, "loudly")  # known target on the word loudly
    _pills(dialog)[1].click()  # apply loud — the captured values go stale
    dialog._phraseStates[0].accepted = True  # stage acceptance directly
    _child(dialog, QPushButton, "wordRevertButton").click()  # Word-revert
    assert dialog._phraseStates[0].accepted is False  # the restore changed the outcome
    assert dialog._phraseStates[0].workingWords[2] == "loudly"  # the word is restored


# ******************************************************************************
def testResultsUnaffectedByInvalidation(app: QApplication) -> None:
    """An invalidated phrase's results() entry falls back to its original
    verbatim — the str -> str contract and the commit gate's read stay aligned
    (D1): invalidation never misaligns the parallel list."""
    dialog = _dialog(SAMPLE)
    _child(dialog, QPushButton, "acceptButton").click()  # accept 0, advance to 1
    assert dialog.results()[0] == "dogs bark loudly"  # accepted: renders its split
    dialog._goToPhrase(0)
    _pills(dialog)[1].click()  # apply 'barked' — invalidates the acceptance
    assert dialog._phraseStates[0].accepted is False
    assert dialog.results()[0] == "dogsbark loudly"  # falls back to the original
    assert len(dialog.results()) == 3  # still parallel


# ******************************************************************************
def testSkipButtonIsGone(app: QApplication) -> None:
    """The Skip button no longer exists."""
    dialog = _dialog(SAMPLE)
    assert dialog.findChild(QPushButton, "skipButton") is None


# ******************************************************************************
def testResetButtonIsGone(app: QApplication) -> None:
    """Reset Phrase is gone — Revert replaces it (D8)."""
    dialog = _dialog(SAMPLE)
    assert dialog.findChild(QPushButton, "resetButton") is None
    assert dialog.findChild(QPushButton, "revertButton") is not None


# ******************************************************************************
def testLearnWordAppliesAndReEvaluates(app: QApplication) -> None:
    """Learn writes the box text into the word; the learned word stays in the list."""
    host = MockProofreadHost()
    dialog = _dialog(SAMPLE, host)
    _box(dialog).setText("qq")
    _child(dialog, QPushButton, "learnButton").click()
    assert host.learned == ["qq"]
    assert _preview(dialog).renderedText() == "dogs qq loudly"  # the box text landed
    assert dialog.unknownWordCount() == 1  # 'bark' stays — no drop-out
    assert dialog.currentWord() == "bark"  # the Word row holds the original
    assert _preview(dialog).unknownSpans() == []  # 'qq' is known: no underline covers it


# ******************************************************************************
def testLearnWordIsTheOnlyManualPathIntoThePhrase(app: QApplication) -> None:
    """Typing in the box never mutates the phrase; Learn does."""
    dialog = _dialog(SAMPLE)
    box = _box(dialog)
    box.setText("barged")
    assert _preview(dialog).renderedText() == "dogs bark loudly"  # untouched
    _child(dialog, QPushButton, "learnButton").click()
    assert _preview(dialog).renderedText() == "dogs barged loudly"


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
    assert _preview(dialog).renderedText() == "dogs bark loudly"  # nothing written


# ******************************************************************************
def testLearnWordAdvancesToTheNextUnknownWord(app: QApplication) -> None:
    """A successful learn advances to the next unknown word in the phrase —
    the box reseeds with it (navigation semantics)."""
    dialog = _dialog(["xy zw"])  # two unknown words; word 1 of 2 is current
    assert dialog.currentWord() == "xy"
    _box(dialog).setText("xyz")
    _child(dialog, QPushButton, "learnButton").click()
    assert dialog._phraseStates[0].wordIndex == 1  # advanced
    assert dialog.currentWord() == "zw"  # the next unknown word
    assert _box(dialog).text() == "zw"  # reseeded with the next word


# ******************************************************************************
def testLearnWordOnLastWordStaysAndKeepsTheBoxText(app: QApplication) -> None:
    """The last unknown word's learn end-stops: the word stays and the box
    keeps the applied text (the historic behavior)."""
    dialog = _dialog(["xy zw"])
    _child(dialog, QPushButton, "wordNext").click()
    assert dialog.currentWord() == "zw"  # word 2 of 2 — the last
    _box(dialog).setText("zzz")
    _child(dialog, QPushButton, "learnButton").click()
    assert dialog._phraseStates[0].wordIndex == 1  # end-stop: stays
    assert _box(dialog).text() == "zzz"  # the box keeps the applied text


# ******************************************************************************
def testFailedLearnDoesNotAdvance(app: QApplication) -> None:
    """A refused learn changes nothing: no advance, no box reseed, and the
    inline feedback shows."""
    host = _RejectingLearnHost()
    dialog = _dialog(["xy zw"], host)
    assert dialog.currentWord() == "xy"
    _box(dialog).setText("xyz")
    _child(dialog, QPushButton, "learnButton").click()
    assert dialog._phraseStates[0].wordIndex == 0  # no advance
    assert _box(dialog).text() == "xyz"  # the box keeps the typed text
    assert _child(dialog, QLabel, "learnFeedback").text() != ""


# ******************************************************************************
def testRevertReseedsFromOriginalHonouringSwitch(app: QApplication) -> None:
    """Revert re-seeds the working copy from the original, applying the
    switch's current state to the gaps (D4 — Revert reads the switch)."""
    dialog = _dialog(SAMPLE)
    state = dialog._phraseStates[0]
    _preview(dialog).tokenToggled.emit(0)  # gap 0 off -> merged 'dogsbark'
    assert _preview(dialog).renderedText() == "dogsbark loudly"
    dialog._autoSegCheck.setChecked(False)  # intent: OFF
    _child(dialog, QPushButton, "revertButton").click()
    # The rebuild starts from the unchanged original; the OFF intent lands.
    assert state.workingWords == ["dogs", "bark", "loudly"]
    assert state.gaps[0].kind is SpaceTokenKind.INSERTED
    assert state.gaps[0].on is False
    assert _preview(dialog).renderedText() == "dogsbark loudly"
    dialog._autoSegCheck.setChecked(True)  # intent: ON
    _child(dialog, QPushButton, "revertButton").click()
    assert state.gaps[0].on is True
    assert _preview(dialog).renderedText() == "dogs bark loudly"


# ******************************************************************************
def testRevertDiscardsCorrections(app: QApplication) -> None:
    """Revert discards the spell layer: the corrections are gone, the
    working copy is the fresh baseline, and the review inputs reset."""
    dialog = _dialog(SAMPLE)
    state = dialog._phraseStates[0]
    _pills(dialog)[1].click()  # apply 'barked'
    assert _preview(dialog).renderedText() == "dogs barked loudly"
    _child(dialog, QPushButton, "revertButton").click()
    assert state.workingWords == ["dogs", "bark", "loudly"]  # correction discarded
    assert _preview(dialog).renderedText() == "dogs bark loudly"
    assert dialog.currentWord() == "bark"  # the list re-derived; the index reset
    assert _box(dialog).text() == "bark"  # the box re-seeds the word


# ******************************************************************************
def testRevertInvalidatesAcceptance(app: QApplication) -> None:
    """Revert invalidates unconditionally (D8 — it replaces Reset Phrase and
    inherits its flag-clear): even a revert that re-seeds the identical
    outcome drops the flag."""
    dialog = _dialog(SAMPLE)
    dialog._phraseStates[0].accepted = True  # outcome 'dogs bark loudly'
    _child(dialog, QPushButton, "revertButton").click()  # re-seeds the same structure
    assert dialog._phraseStates[0].accepted is False
    assert _preview(dialog).renderedText() == "dogs bark loudly"  # outcome unchanged


# ******************************************************************************
def testRevertClearsKnownTargetAndArm(app: QApplication) -> None:
    """Revert drops a pending known target and a pending arm — the reset-half
    of the old defense-in-depth set (the navigation arm drop is pinned by
    ``testNavigationDropsTheArm``)."""
    dialog = _dialog(SAMPLE, _KnownEditHost())
    preview = _preview(dialog)
    ctrl = Qt.KeyboardModifier.ControlModifier
    _clickWithMods(preview, preview.gapPos(0).toPoint(), ctrl)
    armed = dialog._armedGap  # local: keep pyrefly from narrowing the attribute
    assert armed == 0
    _selectKnownWord(dialog)
    assert dialog._knownTarget is not None
    _child(dialog, QPushButton, "revertButton").click()
    assert dialog._knownTarget is None
    assert dialog._armedGap is None  # the revert ends the boundary mode


# ******************************************************************************
def testClearAndResegmentDropTheArm(app: QApplication) -> None:
    """Clear and Re-segment end the boundary mode like Revert and navigation
    do — a pending arm drops when the segmentation change lands."""
    ctrl = Qt.KeyboardModifier.ControlModifier
    # Clear drops the arm.
    dialog = _dialog(SAMPLE)
    preview = _preview(dialog)
    _clickWithMods(preview, preview.gapPos(0).toPoint(), ctrl)  # arm the gap
    armed = dialog._armedGap  # local: keep pyrefly from narrowing the attribute
    assert armed == 0
    _child(dialog, QPushButton, "clearButton").click()
    assert dialog._armedGap is None  # Clear ends the boundary mode
    # Re-segment drops the arm (fresh dialog — Clear collapsed the gaps).
    other = _dialog(SAMPLE)
    otherPreview = _preview(other)
    _clickWithMods(otherPreview, otherPreview.gapPos(0).toPoint(), ctrl)
    armedOther = other._armedGap  # local: keep pyrefly from narrowing the attribute
    assert armedOther == 0
    _child(other, QPushButton, "resegmentButton").click()
    assert other._armedGap is None  # Re-segment ends the boundary mode


# ******************************************************************************
def testClearRemovesAllInsertedGapsKeepingCorrections(app: QApplication) -> None:
    """Clear removes every INSERTED gap regardless of on/off and merges the
    words it separated; the corrections ride along (spec §4 — Clear is not a
    spell reset)."""
    dialog = _dialog(SAMPLE)
    state = dialog._phraseStates[0]
    _pills(dialog)[1].click()  # 'barked' -> working [dogs, barked, loudly]
    _child(dialog, QPushButton, "clearButton").click()
    assert state.workingWords == ["dogsbarked", "loudly"]  # merged, correction kept
    assert state.segmentedWords == ["dogsbark", "loudly"]  # baseline merged the same way
    assert [g.kind for g in state.gaps] == [SpaceTokenKind.LOCKED]
    assert _preview(dialog).renderedText() == "dogsbarked loudly"
    assert dialog.currentWord() == "dogsbarked"  # the list re-derived over the merged WORKING copy


# ******************************************************************************
def testClearInvalidatesAcceptance(app: QApplication) -> None:
    """Clear changes the outcome (the ON suggested spaces vanish): D1's
    outcome rule drops the acceptance."""
    dialog = _dialog(SAMPLE)
    dialog._phraseStates[0].accepted = True  # outcome 'dogs bark loudly'
    _child(dialog, QPushButton, "clearButton").click()
    assert dialog._phraseStates[0].accepted is False
    assert _preview(dialog).renderedText() == "dogsbark loudly"
    assert dialog.results()[0] == "dogsbark loudly"  # unaccepted: the original passes through


# ******************************************************************************
def testClearOnNoInsertedGapIsANoop(app: QApplication) -> None:
    """D1: a clear with nothing to clear (all-LOCKED gaps) changes no
    outcome — the acceptance stands."""
    dialog = _dialog(SAMPLE)
    dialog._phraseStates[1].accepted = True  # 'e mail': no split, all-LOCKED
    dialog._goToPhrase(1)
    _child(dialog, QPushButton, "clearButton").click()
    assert dialog._phraseStates[1].accepted is True  # no-op: the flag stands
    assert _preview(dialog).renderedText() == "e mail"


# ******************************************************************************
def testResegmentReRunsAlgorithmAfterClear(app: QApplication) -> None:
    """Re-segment collapses the INSERTED gaps, then re-runs the algorithm
    over the cleared text: the suggested space comes back as a new ON
    INSERTED gap; the LOCKED gap keeps its place."""
    dialog = _dialog(SAMPLE)
    state = dialog._phraseStates[0]
    _preview(dialog).tokenToggled.emit(0)  # gap 0 off -> merged 'dogsbark'
    assert _preview(dialog).renderedText() == "dogsbark loudly"
    _child(dialog, QPushButton, "resegmentButton").click()
    assert state.workingWords == ["dogs", "bark", "loudly"]  # re-split over the cleared text
    assert state.segmentedWords == ["dogs", "bark", "loudly"]
    assert state.gaps[0].kind is SpaceTokenKind.INSERTED
    assert state.gaps[0].on is True  # the new gap starts on
    assert state.gaps[1].kind is SpaceTokenKind.LOCKED
    assert _preview(dialog).renderedText() == "dogs bark loudly"


# ******************************************************************************
def testResegmentGapsAreAllNewAndOn(app: QApplication) -> None:
    """Every space the re-run produces is a new INSERTED gap, on: over text
    with no original whitespace, the collapsed structure starts fresh from
    the algorithm."""
    host = _KnownCoverSplitHost({"dogs", "bark"})
    dialog = _dialog(["dogsbark"], host)
    state = dialog._phraseStates[0]
    assert [g.kind for g in state.gaps] == [SpaceTokenKind.INSERTED]  # landing split
    _preview(dialog).tokenToggled.emit(0)  # off -> 'dogsbark'
    _child(dialog, QPushButton, "resegmentButton").click()
    assert state.workingWords == ["dogs", "bark"]
    assert len(state.gaps) == 1
    assert state.gaps[0].kind is SpaceTokenKind.INSERTED
    assert state.gaps[0].on is True  # new and on
    assert _preview(dialog).renderedText() == "dogs bark"


# ******************************************************************************
def testResegmentBakesCorrectionsIntoBaseline(app: QApplication) -> None:
    """The algorithm is insert-only over the corrected text: the corrections
    stay and bake into the baseline — Word-revert after Re-segment restores
    the corrected form, never the pre-correction one."""
    dialog = _dialog(SAMPLE)
    state = dialog._phraseStates[0]
    _pills(dialog)[1].click()  # 'barked' -> 'dogs barked loudly'
    _child(dialog, QPushButton, "resegmentButton").click()
    # The collapse merges the corrected words; the re-run over 'dogsbarked
    # loudly' finds no split (the fixture knows no such run): the corrected
    # form IS the new structure, baseline included.
    assert state.workingWords == ["dogsbarked", "loudly"]
    assert state.segmentedWords == ["dogsbarked", "loudly"]  # corrections baked in
    assert _preview(dialog).renderedText() == "dogsbarked loudly"
    # A correction applied after the re-segment reverts to the baked form.
    _box(dialog).setText("zzz")
    _child(dialog, QPushButton, "learnButton").click()
    assert _preview(dialog).renderedText() == "zzz loudly"
    _child(dialog, QPushButton, "wordRevertButton").click()
    assert _preview(dialog).renderedText() == "dogsbarked loudly"  # baked, not 'dogsbark'
    assert _box(dialog).text() == "dogsbarked"


# ******************************************************************************
def testResegmentInvalidatesAcceptance(app: QApplication) -> None:
    """Re-segment changes the outcome (the corrected words merge across the
    removed gap): D1's outcome rule drops the acceptance."""
    dialog = _dialog(SAMPLE)
    _pills(dialog)[1].click()  # 'barked' -> 'dogs barked loudly'
    dialog._phraseStates[0].accepted = True  # accept the corrected outcome
    _child(dialog, QPushButton, "resegmentButton").click()
    assert dialog._phraseStates[0].accepted is False
    assert _preview(dialog).renderedText() == "dogsbarked loudly"
    assert dialog.results()[0] == "dogsbark loudly"  # unaccepted: the original passes through


# ******************************************************************************
def testWordRevertUndoesOnlyCorrectionsSinceLastSegmentation(app: QApplication) -> None:
    """Word-revert is scoped to the current word's covered tokens: it undoes
    the corrections applied since the last segmentation for THIS word —
    another word's correction stands (the list never moves on a spell edit)."""
    dialog = _dialog(["ab cd"], _UnknownHeavyHost())  # words ab, cd; both unknown
    _pills(dialog)[0].click()  # apply 'ab!' to word 0
    _child(dialog, QPushButton, "wordNext").click()  # word 1 ('cd')
    _pills(dialog)[0].click()  # apply 'cd!' to word 1
    assert _preview(dialog).renderedText() == "ab! cd!"
    _child(dialog, QPushButton, "wordRevertButton").click()  # revert word 1 only
    assert _preview(dialog).renderedText() == "ab! cd"  # word 0's correction stands
    assert _box(dialog).text() == "cd"  # the baseline word seeded
    assert dialog.unknownWordCount() == 2  # the list is stable across the revert


# ******************************************************************************
def testResultsFilterByAccepted(app: QApplication) -> None:
    """The parallel list renders accepted phrases; unaccepted stay verbatim."""
    dialog = _dialog(SAMPLE)
    assert dialog.results() == ["dogsbark loudly", "e mail", "run fox"]  # nothing accepted
    dialog._phraseStates[0].accepted = True  # renders as "dogs bark loudly"
    assert dialog.results() == ["dogs bark loudly", "e mail", "run fox"]


# ******************************************************************************
def testAcceptedPhraseWithoutChangesPassesThroughVerbatim(app: QApplication) -> None:
    """An accepted phrase whose rendered text equals its original yields it verbatim."""
    dialog = _dialog(SAMPLE)
    dialog._phraseStates[2].accepted = True  # "run fox": known, rendered == original
    assert dialog.results() == ["dogsbark loudly", "e mail", "run fox"]


# ******************************************************************************
def testResultsDeriveAcrossPhrases(app: QApplication) -> None:
    """Each accepted phrase contributes its render; unchanged ones pass through."""
    dialog = _dialog(SAMPLE)
    # phrase 0: applied segmentation changes the text; phrase 1: 'e mail' is a
    # no-op now (no split) and renders unchanged; phrase 2: 'run fox' is
    # known/unchanged and is not accepted
    dialog._phraseStates[0].accepted = True
    dialog._phraseStates[1].accepted = True
    assert dialog.results() == ["dogs bark loudly", "e mail", "run fox"]


# ******************************************************************************
def testResultsAreParallelAndPassThroughSkippedPhrases(app: QApplication) -> None:
    """Accepted phrase 0 renders its split; skipped phrases stay verbatim."""
    dialog = _dialog(SAMPLE)
    dialog._acceptButton.click()
    assert dialog.results() == ["dogs bark loudly", "e mail", "run fox"]


# ******************************************************************************
def testCommitGateEnablesOnUnchangedAccept(app: QApplication) -> None:
    """Accepting 'e mail' (no split, no edits) still enables Commit: the
    gate keys on the accepted count, not on a text difference. The unchanged
    accept is absorbed at commit time (results pass it through verbatim)."""
    dialog = _dialog(SAMPLE)
    _child(dialog, QPushButton, "navNext").click()  # phrase 1
    _child(dialog, QPushButton, "acceptButton").click()
    assert dialog.results() == ["dogsbark loudly", "e mail", "run fox"]  # unchanged
    assert _child(dialog, QPushButton, "commitButton").isEnabled()  # accepted -> gate on


# ******************************************************************************
def testCommitGateFollowsAcceptance(app: QApplication) -> None:
    """An accepted phrase enables Commit; reverting it clears acceptance,
    dropping the count and disabling the gate again."""
    dialog = _dialog(SAMPLE)
    dialog._acceptButton.click()
    assert _child(dialog, QPushButton, "commitButton").isEnabled()
    _child(dialog, QPushButton, "navPrev").click()  # back to accepted phrase 0
    _child(dialog, QPushButton, "revertButton").click()  # clears accepted, re-derives
    assert not _child(dialog, QPushButton, "commitButton").isEnabled()


# ******************************************************************************
def testCommitGateSharesTheCounterAcceptedCount(app: QApplication) -> None:
    """The Commit gate and the nav counter read the same accepted count: the
    gate is on exactly while the counter reports a nonzero accepted count. An
    unchanged accept turns it on (the old difference-based gate stayed off)."""
    dialog = _dialog(SAMPLE)
    counter = _child(dialog, QLabel, "phraseCounterLabel")
    assert not _child(dialog, QPushButton, "commitButton").isEnabled()  # none accepted
    assert "(0 accepted)" in counter.text()
    dialog._phraseStates[1].accepted = True  # 'e mail': unchanged accept
    dialog._rederive()  # both surfaces refresh there
    assert _child(dialog, QPushButton, "commitButton").isEnabled()  # accepted -> on
    assert "(1 accepted)" in counter.text()
    dialog._phraseStates[1].accepted = False  # the count drops back to zero
    dialog._rederive()
    assert not _child(dialog, QPushButton, "commitButton").isEnabled()
    assert "(0 accepted)" in counter.text()


# ******************************************************************************
def testCommitButtonLabelMirrorsTheAcceptedCount(app: QApplication) -> None:
    """The Commit button's label is 'Commit' with nothing accepted and
    'Commit (N)' with N accepted phrases — the same count the nav counter
    reports (one source: ``_acceptedCount``)."""
    dialog = _dialog(SAMPLE)
    button = _child(dialog, QPushButton, "commitButton")
    assert button.text() == "Commit"  # startup: the plain label
    dialog._phraseStates[0].accepted = True
    dialog._rederive()
    assert button.text() == "Commit (1)"
    dialog._phraseStates[2].accepted = True
    dialog._rederive()
    assert button.text() == "Commit (2)"
    dialog._phraseStates[0].accepted = False  # the count drops back
    dialog._rederive()
    assert button.text() == "Commit (1)"


# ******************************************************************************
def testCommitButtonLabelFollowsTheGestures(app: QApplication) -> None:
    """Accept raises the label's count; Revert (D8) drops it back — the
    label rides the same refresh as the gate."""
    dialog = _dialog(SAMPLE)
    button = _child(dialog, QPushButton, "commitButton")
    assert button.text() == "Commit"
    dialog._acceptButton.click()  # accept phrase 0, advance to 1
    assert button.text() == "Commit (1)"
    _child(dialog, QPushButton, "navNext").click()  # phrase 2
    dialog._acceptButton.click()  # accept phrase 2 (the last: end-stop)
    assert button.text() == "Commit (2)"
    dialog._goToPhrase(0)  # back to the accepted phrase 0
    _child(dialog, QPushButton, "revertButton").click()  # D8 clears its acceptance
    assert button.text() == "Commit (1)"


# ******************************************************************************
def testCommitAcceptsAndCancelRejects(app: QApplication) -> None:
    """Commit closes Accepted; Cancel closes Rejected and discards."""
    host = MockProofreadHost()
    dialog = _dialog(SAMPLE, host)
    assert _child(dialog, QPushButton, "commitButton").isEnabled() is False  # none accepted
    _child(dialog, QPushButton, "acceptButton").click()  # accept phrase 0, advance
    assert _child(dialog, QPushButton, "commitButton").isEnabled() is True  # accepted -> on
    _child(dialog, QPushButton, "commitButton").click()
    assert dialog.result() == QDialog.DialogCode.Accepted
    assert host.learned == []  # nothing learned en route

    otherHost = MockProofreadHost()
    other = _dialog(SAMPLE, otherHost)
    _box(other).setText("bark")
    _child(other, QPushButton, "learnButton").click()
    assert otherHost.learned == ["bark"]
    _child(other, QPushButton, "acceptButton").click()  # accepted
    _child(other, QPushButton, "cancelButton").click()
    assert other.result() == QDialog.DialogCode.Rejected
    # discarding means no further state changes: the output is still derivable,
    # and the dialog never touched a document (Phase 1 has none)
    assert other.results() == ["dogs bark loudly", "e mail", "run fox"]


# ******************************************************************************
def testCommitOnAcceptModeKeepsTheCommitButtonDisabled(app: QApplication) -> None:
    """The word trigger's dialog disables Commit: even with a differing
    output the gate never enables it — Accept Phrase is the commit path."""
    dialog = ProofreadDialog(SAMPLE, MockProofreadHost(), commitOnAccept=True)
    dialog._phraseStates[0].accepted = True  # a diff exists (render ≠ original)
    assert dialog.results()[0] != SAMPLE[0]  # the diff is real
    dialog._rederive()  # the gate runs
    assert not _child(dialog, QPushButton, "commitButton").isEnabled()


# ******************************************************************************
def testCommitOnAcceptModeAcceptPhraseClosesTheDialogAccepted(app: QApplication) -> None:
    """In commit-on-accept mode Accept Phrase commits: the dialog closes
    Accepted and results() renders the reviewed text."""
    dialog = ProofreadDialog(["dogsbark loudly"], MockProofreadHost(), commitOnAccept=True)
    _child(dialog, QPushButton, "acceptButton").click()
    assert dialog.result() == QDialog.DialogCode.Accepted
    assert dialog.results() == ["dogs bark loudly"]


# ******************************************************************************
def testOriginalFieldTextIsCentered(app: QApplication) -> None:
    dialog = _dialog(SAMPLE)
    field = _child(dialog, QLineEdit, "originalEdit")
    assert field.alignment() & Qt.AlignmentFlag.AlignHCenter


# ******************************************************************************
def testUnknownGroupAndManualEditAreLtr(app: QApplication) -> None:
    dialog = _dialog(SAMPLE)
    group = _child(dialog, QGroupBox, "unknownGroup")
    assert group.layoutDirection() == Qt.LayoutDirection.LeftToRight
    edit = _child(dialog, QLineEdit, "manualEdit")
    assert edit.layoutDirection() == Qt.LayoutDirection.LeftToRight  # no RTL flag
    row = _child(dialog, QWidget, "suggestionRow")
    assert row.layoutDirection() == Qt.LayoutDirection.LeftToRight  # inherited


# ******************************************************************************
def testPillsFlowLeftToRight(app: QApplication) -> None:
    """The first suggestion pill sits leftmost; the row flows left-to-right."""
    dialog = _dialog(SAMPLE)  # phrase 0: 'bark' with three suggestions
    dialog.show()  # offscreen: resolves the geometry
    pills = dialog._pills()
    assert len(pills) == 3
    assert pills[0].geometry().x() < pills[-1].geometry().x()


# ******************************************************************************
def testLearnButtonSitsRightOfTheEditBox(app: QApplication) -> None:
    dialog = _dialog(SAMPLE)
    dialog.show()
    learn = _child(dialog, QPushButton, "learnButton")
    edit = _child(dialog, QLineEdit, "manualEdit")
    assert learn.geometry().left() >= edit.geometry().right()


# ******************************************************************************
def testAcceptPhraseRidesTheLegendRow(app: QApplication) -> None:
    """The Accept Phrase button lives in the Segmentation group's legend row,
    right of the legend's text with a spacer between."""
    dialog = _dialog(SAMPLE)
    dialog.show()
    accept = _child(dialog, QPushButton, "acceptButton")
    group = _child(dialog, QGroupBox, "segmentGroup")
    assert accept.parent() is group
    legend = dialog._legendLabels
    assert len(legend) == 4  # the "Spaces:" prefix plus the three marked words
    assert accept.geometry().left() > legend[-1].geometry().right()


# ******************************************************************************
def testLegendReadsTheShortenedSpacesLine(app: QApplication) -> None:
    """The legend is one short line: a "Spaces:" prefix, then each word keeps
    its own glyph marker — the labels read "Spaces:", "Original,", "On,",
    "Off," (the INSERTED glyphs speak the switch's on/off language, not
    accept/reject — Task 7.1's relabel)."""
    dialog = _dialog(SAMPLE)
    texts = [label.text() for label in dialog._legendLabels]
    assert texts == ["Spaces:", "Original,", "On,", "Off,"]


# ******************************************************************************
def testRevertAndSwitchSitByTheOriginalField(app: QApplication) -> None:
    """The Revert button and the auto-segmentation switch sit with the
    Original field (Task 7.2's regroup): both live in the original section,
    below the field — Revert acts on the original (D8) and the switch is the
    landing-time preference Revert and every unaccepted landing read (D4),
    so both belong beside the text they act on."""
    dialog = _dialog(SAMPLE)
    dialog.show()
    revert = _child(dialog, QPushButton, "revertButton")
    toggle = _child(dialog, ToggleSwitch, "autoSegCheck")
    original = _child(dialog, _OriginalField, "originalEdit")
    # both sit below the field — the section's action row comes after it
    assert revert.geometry().top() >= original.geometry().bottom()
    assert toggle.geometry().top() >= original.geometry().bottom()
    # Revert leads the row (left), the switch rides its right end
    assert revert.geometry().left() < toggle.geometry().left()


# ******************************************************************************
def testClearAndResegmentSitOnThePreviewRow(app: QApplication) -> None:
    """The segmentation ops Clear and Re-segment ride the 'Preview' row's
    right end (Task 7.2), in that order, and the auto-seg switch is gone
    from the row (it sits with the Original field now)."""
    dialog = _dialog(SAMPLE)
    dialog.show()
    clear = _child(dialog, QPushButton, "clearButton")
    resegment = _child(dialog, QPushButton, "resegmentButton")
    group = _child(dialog, QGroupBox, "segmentGroup")
    assert clear.parent() is group
    assert resegment.parent() is group
    # the row runs left-to-right: label, stretch, Re-segment, Clear
    assert resegment.geometry().top() == clear.geometry().top()
    assert clear.geometry().left() > resegment.geometry().left()
    # the switch left the preview row for the original section
    toggle = _child(dialog, ToggleSwitch, "autoSegCheck")
    assert toggle.parent() is not group


# ******************************************************************************
def testFooterHasNoResetButton(app: QApplication) -> None:
    """The footer keeps only Cancel and Commit — Revert replaced Reset
    Phrase (D8) and the segmentation ops moved to their own rows (Task
    7.2); no Reset button exists anywhere in the dialog."""
    dialog = _dialog(SAMPLE)
    dialog.show()
    assert dialog.findChild(QPushButton, "resetButton") is None
    root = dialog.layout()
    assert root is not None
    footer: QHBoxLayout | None = None
    for i in range(root.count()):
        item = root.itemAt(i)
        nested = item.layout() if item is not None else None
        if not isinstance(nested, QHBoxLayout):
            continue
        items = [nested.itemAt(j) for j in range(nested.count())]
        if any(it is not None and it.widget() is dialog._cancelButton for it in items):
            footer = nested
            break
    assert footer is not None
    buttons = [
        it.widget()
        for it in (footer.itemAt(i) for i in range(footer.count()))
        if it is not None and isinstance(it.widget(), QPushButton)
    ]
    assert buttons == [dialog._cancelButton, dialog._commitButton]


# ******************************************************************************
def testLegendTextMarkerGapIsHalved(app: QApplication) -> None:
    """The legend's visible text-to-marker gap is halved.

    The gap the eye measures runs from each label's text edge to the painted
    marker shape: the row's item spacing plus the dead padding inside the
    glyph box (the shapes are thin — a ~4 px dot and ~4 px / ~2 px bars —
    centred in the box). Probed at the old geometry (the 3 px spacing the
    nested row inherits from the Segmentation group, an 18 px box): 10 px for
    the dot and the accepted bar, 11 px for the rejected bar. Tightening to an
    explicit 1 px row spacing and a 12 px glyph box lands the visible gap near
    5 / 5 / 6 px — about half. Both levers are load-bearing: the row spacing
    must be explicit (a nested layout otherwise follows the group's 3 px), and
    the glyph box must shrink (its dead padding is the larger half of the gap).
    """
    dialog = _dialog(SAMPLE)
    prefix = dialog._legendLabels[0]
    segLayout = dialog._segmentGroup.layout()
    assert segLayout is not None
    legendRow: QHBoxLayout | None = None
    for i in range(segLayout.count()):
        item = segLayout.itemAt(i)
        nested = item.layout() if item is not None else None
        if not isinstance(nested, QHBoxLayout):
            continue
        items = [nested.itemAt(j) for j in range(nested.count())]
        if any(it is not None and it.widget() is prefix for it in items):
            legendRow = nested
            break
    assert legendRow is not None
    assert legendRow.spacing() == 1
    glyphs = dialog._segmentGroup.findChildren(_LegendGlyph)
    assert len(glyphs) == 3
    for glyph in glyphs:
        assert glyph.width() == 12
        assert glyph.height() == 18


# ******************************************************************************
def testLegendTextFontsRideAtTheLegendScale(app: QApplication) -> None:
    """The legend's text renders at the legend scale fraction of the dialog
    font — the three descriptions, not the painted glyphs."""
    dialog = _dialog(SAMPLE)
    dialog.setFont(QFont("Arial", 20))
    for label in dialog._legendLabels:
        assert label.font().pointSizeF() == pytest.approx(20 * _LEGEND_FONT_SCALE, rel=0.01)


# ******************************************************************************
def testLegendFontsFollowALiveFontChange(app: QApplication) -> None:
    """The scaled legend text tracks successive live font changes."""
    dialog = _dialog(SAMPLE)
    dialog.setFont(QFont("Arial", 16))
    first = [label.font().pointSizeF() for label in dialog._legendLabels]
    dialog.setFont(QFont("Arial", 30))
    second = [label.font().pointSizeF() for label in dialog._legendLabels]
    assert first == [pytest.approx(16 * _LEGEND_FONT_SCALE, rel=0.01)] * 4
    assert second == [pytest.approx(30 * _LEGEND_FONT_SCALE, rel=0.01)] * 4


# ******************************************************************************
def testManualEditInnerTextIsLeftAligned(app: QApplication) -> None:
    """The box pins absolute-left alignment: script text lands physically left.

    ``AlignAbsolute`` makes the alignment ignore the paragraph's direction, so
    pure Urdu content — which Qt would otherwise mirror to the right edge of
    the LTR field — renders at the box's left edge (probed on Qt 6.12 with
    the real demo fonts); Latin and mixed content are unaffected. The
    accepted trade-off: while typing pure RTL content the caret pins at the
    clipped left edge, and a click repositions it.
    """
    dialog = _dialog(SAMPLE)
    edit = _child(dialog, QLineEdit, "manualEdit")
    alignment = edit.alignment()
    assert alignment & Qt.AlignmentFlag.AlignLeft
    assert alignment & Qt.AlignmentFlag.AlignAbsolute
    assert not alignment & Qt.AlignmentFlag.AlignRight


# ******************************************************************************
def _darkPalette() -> QPalette:
    """The standard Fusion dark palette (test_theming.py's construction)."""
    dark = QPalette()
    dark.setColor(QPalette.ColorRole.Window, QColor(0x31, 0x31, 0x31))
    dark.setColor(QPalette.ColorRole.WindowText, QColor(0xDF, 0xDF, 0xDF))
    dark.setColor(QPalette.ColorRole.Base, QColor(0x23, 0x23, 0x23))
    dark.setColor(QPalette.ColorRole.AlternateBase, QColor(0x2C, 0x2C, 0x2C))
    dark.setColor(QPalette.ColorRole.Text, QColor(0xDF, 0xDF, 0xDF))
    dark.setColor(QPalette.ColorRole.Button, QColor(0x31, 0x31, 0x31))
    dark.setColor(QPalette.ColorRole.ButtonText, QColor(0xDF, 0xDF, 0xDF))
    dark.setColor(QPalette.ColorRole.Highlight, QColor(0x29, 0x7D, 0xC6))
    dark.setColor(QPalette.ColorRole.HighlightedText, QColor(0xFF, 0xFF, 0xFF))
    return dark


# ******************************************************************************
def _hasGreenNear(image: QImage, target: tuple[int, int, int]) -> bool:
    """Whether *image* holds a pixel within the marker-scan tolerance of *target*.

    The marker-scan pattern (``_MARKER_SCAN_TOLERANCE``): a genuinely drawn
    marker keeps pure-core pixels, while anti-aliased fringe stays further
    away.
    """
    red, green, blue = target
    for y in range(image.height()):
        for x in range(image.width()):
            px = image.pixelColor(x, y)
            if (
                abs(px.red() - red) <= _MARKER_SCAN_TOLERANCE
                and abs(px.green() - green) <= _MARKER_SCAN_TOLERANCE
                and abs(px.blue() - blue) <= _MARKER_SCAN_TOLERANCE
            ):
                return True
    return False


# ******************************************************************************
def testOriginalFieldSchemeFollowsThePalette(app: QApplication) -> None:
    """The field's palette scheme re-resolves from the parent's new stop."""
    dialog = _dialog(SAMPLE)
    field = _child(dialog, QLineEdit, "originalEdit")
    assert (
        field.palette().color(QPalette.ColorRole.Base)
        == LightStop.proofread.originalFieldBackground
    )
    dialog.setPalette(_darkPalette())  # test_theming.py's construction
    assert (
        field.palette().color(QPalette.ColorRole.Base) == DarkStop.proofread.originalFieldBackground
    )
    assert field.palette().color(QPalette.ColorRole.Text) == DarkStop.ink


# ******************************************************************************
def testOriginalFieldSchemeFollowsABaseOnlyPaletteSwap(app: QApplication) -> None:
    """The masked-role blind spot, pinned: a palette change that alters *only*
    ``Base`` — the very role ``resolveTheme`` reads — never reaches a masked
    child (probed on Qt 6.12: the field's resolved palette is unchanged, so
    Qt sends no event). The dialog's ``changeEvent`` push keeps the field's
    scheme in step through it."""
    dialog = _dialog(SAMPLE)
    field = _child(dialog, QLineEdit, "originalEdit")
    assert (
        field.palette().color(QPalette.ColorRole.Base)
        == LightStop.proofread.originalFieldBackground
    )
    tweaked = QPalette(dialog.palette())
    # Base-only, across the stop threshold — the role the field masks.
    tweaked.setColor(QPalette.ColorRole.Base, QColor(0x23, 0x23, 0x23))
    dialog.setPalette(tweaked)
    assert (
        field.palette().color(QPalette.ColorRole.Base) == DarkStop.proofread.originalFieldBackground
    )


# ******************************************************************************
def testToggleSwitchFollowsThePalette(app: QApplication) -> None:
    """The switch resolves its tokens per paint, so a stop swap repaints the
    track at the new stop's primary — the historic constants were stop-blind.
    A Base-only swap across the threshold follows too (probed 2026-12-24: an
    unmasked child reflects the parent's Base-only tweak at one and two
    nesting levels), and the switch's own palette wins over the inherited one."""
    dialog = _dialog(SAMPLE)
    dialog.show()
    app.processEvents()
    toggle = _child(dialog, ToggleSwitch, "autoSegCheck")
    toggle.setChecked(True)
    assert _hasColorNear(toggle.grab().toImage(), LightStop.semantic.primary.foreground)
    # A full stop swap.
    dialog.setPalette(_darkPalette())
    app.processEvents()
    # Tolerance 6: the knob's anti-aliased fringe reaches within 12 of the
    # dark primary while the track still paints the stale constant (probed
    # 2026-12-24); 6 excludes it, and the wired core is exact.
    assert _hasColorNear(toggle.grab().toImage(), DarkStop.semantic.primary.foreground, tolerance=6)
    # Base-only across the threshold — back to the light stop.
    tweaked = QPalette(dialog.palette())
    tweaked.setColor(QPalette.ColorRole.Base, QColor(0xFF, 0xFF, 0xFF))
    dialog.setPalette(tweaked)
    app.processEvents()
    assert _hasColorNear(toggle.grab().toImage(), LightStop.semantic.primary.foreground)
    # The switch's own palette: dark under a light dialog, from first paint.
    own = QPalette(toggle.palette())
    own.setColor(QPalette.ColorRole.Base, QColor(0x23, 0x23, 0x23))
    toggle.setPalette(own)
    # Tolerance 6: the knob's anti-aliased fringe reaches within 12 of the
    # dark primary while the track still paints the stale constant (probed
    # 2026-12-24); 6 excludes it, and the wired core is exact.
    assert _hasColorNear(toggle.grab().toImage(), DarkStop.semantic.primary.foreground, tolerance=6)


# ******************************************************************************
def testWordRevertPillSelectionFollowsTheDangerRole(app: QApplication) -> None:
    """The selected Word pill's outline is the danger role's foreground."""
    dialog = _dialog(SAMPLE)  # phrase 0's unknown word is 'bark'
    dialog.show()
    app.processEvents()
    pill = _child(dialog, QPushButton, "wordRevertButton")
    pill.click()  # takes the selection
    assert _hasColorNear(pill.grab().toImage(), LightStop.semantic.danger.foreground)
    dialog.setPalette(_darkPalette())
    assert _hasColorNear(pill.grab().toImage(), DarkStop.semantic.danger.foreground)


# ******************************************************************************
def testDisabledWordPillMutes(app: QApplication) -> None:
    """A disabled Word pill mutes its border and text at _MUTED_ALPHA,
    consistent with the primary action buttons' disabled state."""
    pill = _WordPillButton("word")
    pill.setEnabled(True)
    border, text = pill._borderColour(), pill._textColour()
    pill.setEnabled(False)
    assert pill._borderColour() != border
    assert pill._textColour() != text


# ******************************************************************************
def testSuggestionPillTintFollowsThePalette(app: QApplication) -> None:
    dialog = _dialog(SAMPLE)  # phrase 0: three suggestion pills
    dialog.show()
    app.processEvents()
    first = dialog._pills()[0]
    first.resize(first.sizeHint())
    lightExact = LightStop.semantic.success.foreground
    darkExact = DarkStop.semantic.success.foreground
    # the light stop's exact tier rides the first pill ...
    assert _hasColorNear(first.grab().toImage(), lightExact)
    dialog.setPalette(_darkPalette())
    # ... and the dark stop's (a different green) replaces it
    assert _hasColorNear(first.grab().toImage(), darkExact)
    assert not _hasColorNear(first.grab().toImage(), lightExact)


# ******************************************************************************
def testPrimaryButtonsCarryTheTonalPrimaryRole(app: QApplication) -> None:
    """Accept Phrase and Commit paint the primary role's tonal tint: the
    surface is the role's background tint, the border and the text the role's
    accent ink — and both follow the palette's stop."""
    dialog = _dialog(SAMPLE)
    dialog.show()
    app.processEvents()
    accept = _primaryButton(dialog, "acceptButton")
    commit = _primaryButton(dialog, "commitButton")
    commit.setEnabled(True)  # the pixel pin reads the enabled tonal paint
    assert _hasColorNear(accept.grab().toImage(), LightStop.semantic.primary.background)
    assert _hasColorNear(accept.grab().toImage(), LightStop.semantic.primary.foreground)
    assert _hasColorNear(commit.grab().toImage(), LightStop.semantic.primary.background)
    assert _hasColorNear(commit.grab().toImage(), LightStop.semantic.primary.foreground)
    dialog.setPalette(_darkPalette())
    assert _hasColorNear(accept.grab().toImage(), DarkStop.semantic.primary.background)
    assert _hasColorNear(accept.grab().toImage(), DarkStop.semantic.primary.foreground)
    assert not _hasColorNear(accept.grab().toImage(), LightStop.semantic.primary.background)


# ******************************************************************************
def testDisabledPrimaryButtonMutesTheRole(app: QApplication) -> None:
    """Commit starts gated off: the tonal colors mute at the reduced
    alpha (the computed alpha-copy idiom) and un-mute when the button is
    enabled."""
    dialog = _dialog(SAMPLE)
    commit = _primaryButton(dialog, "commitButton")
    assert commit.isEnabled() is False  # the commit gate starts it off
    tint = LightStop.semantic.primary.background
    ink = LightStop.semantic.primary.foreground
    fill = commit._fillColour()
    assert fill is not None
    assert fill.alpha() == _MUTED_ALPHA
    assert (fill.red(), fill.green(), fill.blue()) == (tint.red(), tint.green(), tint.blue())
    assert commit._borderColour().alpha() == _MUTED_ALPHA
    assert commit._textColour().alpha() == _MUTED_ALPHA
    commit.setEnabled(True)
    assert commit._fillColour() == tint
    assert commit._borderColour() == ink
    assert commit._textColour() == ink


# ******************************************************************************
def testNoOpPaletteChangeLeavesTheDialogUnchanged(app: QApplication) -> None:
    dialog = _dialog(SAMPLE)
    dialog._acceptButton.click()
    dialog._goToPhrase(0)
    size = dialog.size()
    results = dialog.results()
    gate = _child(dialog, QPushButton, "commitButton").isEnabled()
    # A Window-role tweak the stop never reads: the palettes differ, so
    # PaletteChange fires and the retheme path runs — while resolveTheme
    # (Base lightness only) keeps the stop, so every stylesheet re-applies
    # identical. A no-op retheme with teeth: an equal copy would early-return
    # in setPalette and emit nothing, leaving the assertions vacuous.
    swapped = QPalette(dialog.palette())
    swapped.setColor(QPalette.ColorRole.Window, QColor(0x12, 0x34, 0x56))
    dialog.setPalette(swapped)
    assert dialog.size() == size
    assert dialog.results() == results
    assert _child(dialog, QPushButton, "commitButton").isEnabled() == gate
    assert dialog.currentIndex() == 0


# ******************************************************************************
def testBorderColorFollowsThePalette(app: QApplication) -> None:
    """All three border states resolve per paint from the palette: each
    state's colour tracks the stop (light and dark)."""
    preview = PhrasePreviewWidget()
    preview.resize(300, 60)
    preview.setRender("aaa", [], [])
    edgeY = 30
    light_palette = preview.palette()
    dark_palette = _darkPalette()
    cases = (
        (
            _PreviewBorderState.PLAIN,
            LightStop.proofread.previewBorder,
            DarkStop.proofread.previewBorder,
        ),
        (
            _PreviewBorderState.IN_PROGRESS,
            LightStop.semantic.warning.foreground,
            DarkStop.semantic.warning.foreground,
        ),
        (
            _PreviewBorderState.ACCEPTED,
            LightStop.semantic.success.foreground,
            DarkStop.semantic.success.foreground,
        ),
    )
    for state, light_color, dark_color in cases:
        preview.setBorderStyle(state)
        preview.setPalette(light_palette)
        assert _pixelClose(preview.grab().toImage(), 0, edgeY, light_color)
        preview.setPalette(dark_palette)
        assert _pixelClose(preview.grab().toImage(), 0, edgeY, dark_color)


# ******************************************************************************
def testApplyEditorFontReachesContentNotChrome(app: QApplication) -> None:
    """``applyEditorFont`` carries the editor font into the content surfaces
    (Original field, Word revert pill, manual edit, every suggestion pill);
    the chrome keeps the app font.

    The split rests on the dialog's two font sources: the base font is the
    app/UI font, which the chrome inherits, and the content surfaces carry an
    explicit editor font (probed on Qt 6.12: an explicit font survives the
    parent's font changes while an inheriting child follows them). A chrome
    widget therefore never takes the editor font. A second change proves the
    content tracks successive editor fonts while the chrome stays put.
    """
    dialog = _dialog(SAMPLE)  # phrase 0: 'dogsbark loudly' — three suggestion pills
    app_size = QApplication.font().pointSize()
    original = _child(dialog, QLineEdit, "originalEdit")
    revert = _child(dialog, QPushButton, "wordRevertButton")
    manual = _child(dialog, QLineEdit, "manualEdit")
    counter = _child(dialog, QLabel, "phraseCounterLabel")
    # the regrouped chrome buttons (Task 7.2/7.3): Revert, Clear, Re-segment
    revertBtn = _child(dialog, QPushButton, "revertButton")
    clearBtn = _child(dialog, QPushButton, "clearButton")
    resegBtn = _child(dialog, QPushButton, "resegmentButton")
    dialog.applyEditorFont(QFont("Arial", 16))
    assert original.font().pointSize() == 16
    assert revert.font().pointSize() == 16
    assert manual.font().pointSize() == 16
    assert [pill.font().pointSize() for pill in dialog._pills()] == [16, 16, 16]
    # the chrome keeps the app font — it inherits the dialog's app-font base
    assert counter.font().pointSize() == app_size
    for btn in (revertBtn, clearBtn, resegBtn):
        assert btn.font().pointSize() == app_size
    dialog.applyEditorFont(QFont("Arial", 30))
    assert original.font().pointSize() == 30
    assert revert.font().pointSize() == 30
    assert manual.font().pointSize() == 30
    assert [pill.font().pointSize() for pill in dialog._pills()] == [30, 30, 30]
    assert counter.font().pointSize() == app_size
    for btn in (revertBtn, clearBtn, resegBtn):
        assert btn.font().pointSize() == app_size


# ******************************************************************************
def testNoWidgetInTheDialogCarriesAStylesheet(app: QApplication) -> None:
    """The directive, pinned: no stylesheet is set on any widget in the dialog
    — every visual comes from the theme (palette + paint). A per-widget sheet
    is what broke the font cascade (the ``WA_StyleSheet`` exclusion), so the
    ban is structural: the dialog's whole tree stays sheet-free."""
    dialog = _dialog(SAMPLE)
    offenders = [w for w in [dialog, *dialog.findChildren(QWidget)] if w.styleSheet()]
    assert offenders == []


# ******************************************************************************
def testOriginalLabelShowsCurrentPhrasePosition(app: QApplication) -> None:
    """The Original Text label carries the current phrase's [row:column]."""
    dialog = _dialog(
        ["dogsbark loudly", "e mail", "run fox"],
        positions=["1:1", "2:4", "3:2"],
    )
    label = _child(dialog, QLabel, "originalLabel")
    assert label.text() == "Original Text [1:1]"
    _child(dialog, QPushButton, "navNext").click()
    assert label.text() == "Original Text [2:4]"
    _child(dialog, QPushButton, "navNext").click()
    assert label.text() == "Original Text [3:2]"
    _child(dialog, QPushButton, "navPrev").click()
    assert label.text() == "Original Text [2:4]"
    # Accept Phrase's advance moves the label with the phrase.
    _child(dialog, QPushButton, "navPrev").click()
    _child(dialog, QPushButton, "acceptButton").click()
    assert label.text() == "Original Text [2:4]"


# ******************************************************************************
def testOriginalLabelFallsBackWithoutPositions(app: QApplication) -> None:
    """No (or a short) positions sequence degrades to the plain label."""
    dialog = _dialog(SAMPLE)
    label = _child(dialog, QLabel, "originalLabel")
    assert label.text() == "Original Text:"
    short = _dialog(SAMPLE, positions=["4:2"])
    label = _child(short, QLabel, "originalLabel")
    assert label.text() == "Original Text [4:2]"
    _child(short, QPushButton, "navNext").click()
    assert label.text() == "Original Text:"
    empty = _dialog([], positions=["1:1"])
    assert _child(empty, QLabel, "originalLabel").text() == "Original Text:"


# ******************************************************************************
def testPhraseShownSignalFiresOnNavigationAndAccept(app: QApplication) -> None:
    """phraseShown reports the index of every phrase the dialog displays."""
    dialog = _dialog(SAMPLE)
    seen: list[int] = []
    dialog.phraseShown.connect(seen.append)
    _child(dialog, QPushButton, "navNext").click()
    _child(dialog, QPushButton, "navNext").click()
    _child(dialog, QPushButton, "navPrev").click()
    _child(dialog, QPushButton, "acceptButton").click()  # accept 1 -> advance to 2
    assert seen == [1, 2, 1, 2]
