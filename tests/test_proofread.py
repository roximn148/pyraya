# ******************************************************************************
# Copyright (c) 2026, RoXimn. All rights reserved.
# ******************************************************************************
"""Tests for the proofreading feature: segmentation wrapper, hasErrors, dialog.

Runs headless via the offscreen Qt platform so no window is opened.
"""

import os
from collections.abc import Generator

import pytest
from PySide6.QtCore import QCoreApplication
from PySide6.QtGui import QAction, QFont, QTextCursor
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QLabel,
    QLineEdit,
    QPushButton,
    QWidget,
)

from pyraya import PyRaya, RegionType
from pyraya.proofread import ProofreadDialog
from pyraya.regions import RegionKindProperty
from pyraya.roman_input import RomanInputEngine, _sharedEngine
from pyraya.segment_dialog import ProofreadSegmentDialog, SegmentPreviewWidget, SuggestionOption
from pyraya.segment_host import EngineProofreadHost


# ******************************************************************************
@pytest.fixture()
def app() -> Generator[QCoreApplication | QApplication]:
    """Provide a single offscreen QApplication for the tests."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    yield app
    app.quit()


# ******************************************************************************
def testSegmentPhraseWrapperSplitsRunTogetherWords(app: QApplication) -> None:
    """The engine wrapper exposes RomanAlfaz.segmentWords at distance 0."""
    engine = _sharedEngine.engine()
    assert engine.segmentPhrase("کےمیں") == "کے میں"
    assert engine.segmentPhrase("کتابقلم") == "کتاب قلم"
    # The original code points are preserved (diacritics ride through).
    assert engine.segmentPhrase("کِتابقلم") == "کِتاب قلم"
    # Nothing to insert returns None, not the unchanged string.
    assert engine.segmentPhrase("کتاب") is None
    assert engine.segmentPhrase("خلمق") is None


# ******************************************************************************
def testSegmentPhraseWrapperNoneWhenUnavailable(app: QApplication) -> None:
    """An unavailable engine reports no segmentation."""
    engine = RomanInputEngine()
    engine._alfaz = None
    engine.available = False
    assert engine.segmentPhrase("کےمیں") is None


# ******************************************************************************
def testSuggestArabicTiersLooksUpTheArabicDictionary(app: QApplication) -> None:
    """The wrapper routes Arabic-script input through the ARABIC pathway."""
    engine = _sharedEngine.engine()
    fuzzy = engine.suggestArabicTiers("خلمق")
    arabics = [suggestion.arabic for suggestion, _ in fuzzy]
    assert "خلق" in arabics
    assert all(tier >= 1 for _suggestion, tier in fuzzy)
    # A known word lands in the exact tier.
    exact = engine.suggestArabicTiers("کلمہ")
    assert exact[0][0].arabic == "کلمہ"
    assert exact[0][1] == 0
    # Normalization folds positional variants into the dictionary key.
    folded = engine.suggestArabicTiers("کِتاب")
    assert folded[0][0].arabic == "کتاب"
    assert folded[0][1] == 0
    # Empty input and roman-script input yield nothing.
    assert engine.suggestArabicTiers("") == []
    assert engine.suggestArabicTiers("kitab") == []


# ******************************************************************************
def testSuggestArabicTiersNoneWhenUnavailable(app: QApplication) -> None:
    """An unavailable engine reports no suggestions."""
    engine = RomanInputEngine()
    engine._alfaz = None
    engine.available = False
    assert engine.suggestArabicTiers("خلمق") == []


# ******************************************************************************
def testHasErrorsIsFalseOnFreshWidget(app: QApplication) -> None:
    """A fresh widget has no errors, exposed as a read-only Qt property."""
    widget = PyRaya()
    assert widget.hasErrors is False
    assert widget.property("hasErrors") is False
    assert (
        widget.metaObject().property(widget.metaObject().indexOfProperty("hasErrors")).isWritable()
        is False
    )
    with pytest.raises(AttributeError):
        widget.hasErrors = True  # type: ignore[misc]
    assert widget.setProperty("hasErrors", True) is False
    assert widget.hasErrors is False


# ******************************************************************************
def testHighlighterSetsHasErrorsWhenUnknownWordIsUnderlined(app: QApplication) -> None:
    """The highlighter sets hasErrors True and notifies once on a real flip."""
    widget = PyRaya()
    changes: list[bool] = []
    widget.hasErrorsChanged.connect(changes.append)
    widget.setPlainText("کتاب خلمق")
    assert widget.hasErrors is True
    assert changes == [True]


# ******************************************************************************
def testHasErrorsStaysFalseForKnownOrNativeOrSpellCheckOff(app: QApplication) -> None:
    """Only an underlined (RomanUrdu, spell-checked) unknown word raises it."""
    known = PyRaya()
    known.setPlainText("کتاب قلم")
    assert known.hasErrors is False

    native = PyRaya()
    native.setPlainText("کتاب خلمق")
    native.setRegionType(RegionType.Native, 5, 9)
    native._setHasErrors(False)
    native._highlighter.rehighlight()
    assert native.hasErrors is False

    off = PyRaya()
    off.setSpellCheckEnabled(False)
    off.setPlainText("کتاب خلمق")
    assert off.hasErrors is False


# ******************************************************************************
def testHasErrorsChangeOnlySignal(app: QApplication) -> None:
    """Repeated writes of the current value emit nothing."""
    widget = PyRaya()
    changes: list[bool] = []
    widget.hasErrorsChanged.connect(changes.append)
    widget._setHasErrors(True)
    widget._setHasErrors(True)
    widget._setHasErrors(False)
    widget._setHasErrors(False)
    assert changes == [True, False]


# ******************************************************************************
def _dialog(
    items: list[tuple[int, int, str]],
    learn=None,  # noqa: ANN001
) -> ProofreadDialog:
    """Build a proofread dialog over ``_sharedEngine.engine()``."""
    engine = _sharedEngine.engine()
    return ProofreadDialog(engine, items, learn or (lambda _word: None))


# ******************************************************************************
def testProofreadDialogShowsOriginalAndSegmentationOutcome(app: QApplication) -> None:
    """Original word stays on top; outcome below shows segments and flags."""
    dialog = _dialog([(0, 5, "کےمیں")])
    assert dialog.itemCount() == 1
    assert dialog.currentIndex() == 0
    assert dialog.currentWord() == "کےمیں"
    assert dialog.currentSegments() == [("کے", True), ("میں", True)]
    assert dialog.currentResult() == "کے میں"
    labels = [label.text() for label in dialog.findChildren(QLabel)]
    assert "کےمیں" in labels
    assert dialog._segmentationCheckBox.isChecked() is True
    # No flagged segments: no Learn button, no suggestion combo.
    assert dialog.findChildren(QPushButton, "learnButton") == []
    assert dialog.findChildren(QComboBox) == []

    # Toggling segmentation re-renders the current item immediately.
    dialog._segmentationCheckBox.setChecked(False)
    assert dialog.currentSegments() == [("کےمیں", False)]
    assert dialog.currentResult() == "کےمیں"
    dialog._segmentationCheckBox.setChecked(True)
    assert dialog.currentSegments() == [("کے", True), ("میں", True)]


# ******************************************************************************
def testProofreadDialogFlaggedSegmentOffersSuggestionsAndLearn(app: QApplication) -> None:
    """A flagged segment gets its suggestions and a Learn button."""
    dialog = _dialog([(0, 6, "خلمقکے")])
    assert dialog.currentSegments() == [("خلمق", False), ("کے", True)]
    combos = dialog.findChildren(QComboBox)
    assert len(combos) == 1
    suggestions = [combos[0].itemText(i) for i in range(combos[0].count())]
    assert "خلق" in suggestions
    assert len(dialog.findChildren(QPushButton, "learnButton")) == 1

    # Picking a suggestion replaces that segment and re-renders.
    target = suggestions.index("خلق")
    combos[0].setCurrentIndex(target)
    assert dialog.currentSegments() == [("خلق", True), ("کے", True)]
    assert dialog.currentResult() == "خلق کے"


# ******************************************************************************
def testProofreadDialogSuggestionsDoNotRouteThroughRomanization(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Flagged segments suggest from the native arabic dictionary directly."""

    def failRomanize(_self: RomanInputEngine, _word: str) -> str:
        raise AssertionError("the dialog must not romanize for suggestions")

    monkeypatch.setattr(RomanInputEngine, "romanizeArabic", failRomanize)
    dialog = _dialog([(0, 6, "خلمقکے")])
    combos = dialog.findChildren(QComboBox)
    assert len(combos) == 1
    assert "خلق" in [combos[0].itemText(i) for i in range(combos[0].count())]


# ******************************************************************************
def testProofreadDialogLearnReevaluatesFlags(app: QApplication) -> None:
    """Learn calls the funnel; learning the segment clears its flag."""
    engine = _sharedEngine.engine()
    calls: list[str] = []

    def learn(word: str) -> str:
        calls.append(word)
        engine.learnRomanWord(word)
        return word

    dialog = _dialog([(0, 4, "خلمق")], learn)
    learnButton = dialog.findChildren(QPushButton, "learnButton")[0]
    learnButton.click()
    assert calls == ["خلمق"]
    assert dialog.currentSegments() == [("خلمق", True)]
    assert dialog.findChildren(QPushButton, "learnButton") == []
    assert dialog.currentResult() == "خلمق"


# ******************************************************************************
def testProofreadDialogLearnDifferentWordDoesNotChangeSegment(app: QApplication) -> None:
    """A handler returning a different word learns it, not the segment text."""
    engine = _sharedEngine.engine()

    def learn(_word: str) -> str:
        engine.learnRomanWord("کلمہ")
        return "کلمہ"

    dialog = _dialog([(0, 4, "خلمق")], learn)
    dialog.findChildren(QPushButton, "learnButton")[0].click()
    # The segment is still the unknown خلمق: the returned word is not written.
    assert dialog.currentSegments() == [("خلمق", False)]
    assert dialog.currentResult() == "خلمق"
    assert engine.hasWord("کلمہ") is True


# ******************************************************************************
def testProofreadDialogNavigationAcceptSkipAndCommitState(app: QApplication) -> None:
    """Accept/Skip queue then advance; Previous/Next stop at ends; Commit gates."""
    dialog = _dialog([(0, 5, "کےمیں"), (6, 11, "کےمیں"), (12, 17, "کےمیں")])
    assert dialog._previousButton.isEnabled() is False
    assert dialog._nextButton.isEnabled() is True
    assert dialog._commitButton.isEnabled() is False

    # Accept queues the displayed split result and advances to the next item.
    dialog._acceptButton.click()
    assert dialog.queuedChanges() == [(0, 5, "کے میں")]
    assert dialog.currentIndex() == 1
    assert dialog._commitButton.isEnabled() is True

    # Toggling re-renders the current item and applies to remaining items.
    dialog._segmentationCheckBox.setChecked(False)
    assert dialog.currentSegments() == [("کےمیں", False)]

    # Skipping queues nothing; the earlier queued change stays; it advances.
    dialog._skipButton.click()
    assert dialog.queuedChanges() == [(0, 5, "کے میں")]
    assert dialog.currentIndex() == 2
    assert dialog._nextButton.isEnabled() is False

    # Accepting an unchanged result queues nothing and stays at the last item.
    dialog._acceptButton.click()
    assert dialog.queuedChanges() == [(0, 5, "کے میں")]
    assert dialog.currentIndex() == 2

    # Walk back: previous item kept its undecided state; accept a split.
    dialog._previousButton.click()
    assert dialog.currentIndex() == 1
    dialog._segmentationCheckBox.setChecked(True)
    dialog._acceptButton.click()
    assert dialog.queuedChanges() == [(0, 5, "کے میں"), (6, 11, "کے میں")]
    assert dialog.currentIndex() == 2


# ******************************************************************************
def testProofreadDialogAcceptAndSkipStayAtTheLastItem(app: QApplication) -> None:
    """Accept and Skip on the last item do not advance past the end."""
    dialog = _dialog([(0, 5, "کےمیں"), (6, 11, "کےمیں")])
    dialog._skipButton.click()
    assert dialog.currentIndex() == 1
    dialog._skipButton.click()
    assert dialog.currentIndex() == 1
    dialog._acceptButton.click()
    assert dialog.currentIndex() == 1


# ******************************************************************************
def testProofreadDialogUnchangedAcceptQueuesNothing(app: QApplication) -> None:
    """Accepting a word with no textual change leaves Commit disabled."""
    dialog = _dialog([(0, 4, "خلمق")])
    dialog._acceptButton.click()
    assert dialog.queuedChanges() == []
    assert dialog._commitButton.isEnabled() is False


# ******************************************************************************
def testProofreadDialogCommitAndCancelButtons(app: QApplication) -> None:
    """Commit accepts only with a queued change; Cancel always rejects."""
    dialog = _dialog([(0, 5, "کےمیں")])
    dialog._commitButton.click()
    assert dialog.result() == 0
    dialog._acceptButton.click()
    dialog._commitButton.click()
    assert dialog.result() == QDialog.DialogCode.Accepted

    second = _dialog([(0, 5, "کےمیں")])
    second._cancelButton.click()
    assert second.result() == QDialog.DialogCode.Rejected


# ******************************************************************************
def testProofreadDialogCheckboxResetsCheckedAtOpen(app: QApplication) -> None:
    """Each new dialog starts with segmentation checked."""
    dialog = _dialog([(0, 5, "کےمیں")])
    dialog._segmentationCheckBox.setChecked(False)
    fresh = _dialog([(0, 5, "کےمیں")])
    assert fresh._segmentationCheckBox.isChecked() is True
    assert fresh.currentSegments() == [("کے", True), ("میں", True)]


# ******************************************************************************
def _moveCursor(widget: PyRaya, position: int) -> None:
    """Place the widget's document cursor at an offset."""
    cursor = widget.textCursor()
    cursor.setPosition(position)
    widget.setTextCursor(cursor)


# ******************************************************************************
def _sizedFont(base: QFont, size: float) -> QFont:
    """A copy of ``base`` with a different point size."""
    font = QFont(base)
    font.setPointSizeF(size)
    return font


# ******************************************************************************
def _menuLabels(widget: PyRaya) -> dict[str, QAction]:
    """The widget's context menu actions keyed by label."""
    return {action.text(): action for action in widget.createPopupMenu().actions()}


# ******************************************************************************
def _child[T: QWidget](parent: QWidget, type_: type[T], name: str) -> T:
    """`findChild` with the house None-assertion (narrowed for pyrefly)."""
    widget = parent.findChild(type_, name)
    assert widget is not None
    return widget


# ******************************************************************************
def testProofreadMenuEntriesAndGating(app: QApplication) -> None:
    """Proofread word / document appear per gate; spell check off hides both."""
    widget = PyRaya()
    widget.setPlainText("کتاب خلمق")
    assert widget.hasErrors is True
    _moveCursor(widget, 6)  # inside the unknown word
    labels = _menuLabels(widget)
    assert "Proofread word" in labels
    assert "Proofread document" in labels
    assert "Add to dictionary" not in labels

    # Known word: word entry hidden, document entry still offered.
    _moveCursor(widget, 1)
    labels = _menuLabels(widget)
    assert "Proofread word" not in labels
    assert "Proofread document" in labels

    # Selection hides the word entry.
    cursor = widget.textCursor()
    cursor.setPosition(0)
    cursor.setPosition(5, QTextCursor.MoveMode.KeepAnchor)
    widget.setTextCursor(cursor)
    labels = _menuLabels(widget)
    assert "Proofread word" not in labels

    # Spell check off hides both, even while hasErrors is still latched true.
    widget.setSpellCheckEnabled(False)
    _moveCursor(widget, 6)
    labels = _menuLabels(widget)
    assert "Proofread word" not in labels
    assert "Proofread document" not in labels


# ******************************************************************************
def testProofreadMenuRespectsNativeAndSelectionGates(app: QApplication) -> None:
    """Native-tagged and whitespace/Latin cursors offer no proofread word."""
    widget = PyRaya()
    widget.setPlainText("کتاب خلمق خلمق")
    widget.setRegionType(RegionType.Native, 5, 9)
    _moveCursor(widget, 6)
    labels = _menuLabels(widget)
    assert "Proofread word" not in labels
    # The second unknown still raises the document-level flag.
    assert widget.hasErrors is True
    assert "Proofread document" in labels

    _moveCursor(widget, 4)  # whitespace
    assert "Proofread word" not in _menuLabels(widget)


# ******************************************************************************
def testProofreadCandidatesUseSpellCheckScopeInOrder(app: QApplication) -> None:
    """Candidates are unknown RomanUrdu word runs in document order only."""
    widget = PyRaya()
    widget.setPlainText("کتاب خلمق کتابچہ خلمق")
    # Tag the first کتابچہ Native: exempt. Positions: کتاب 0-4, space 4,
    # خلمق 5-9, space 9, کتابچہ 10-16, space 16, خلمق 17-21.
    widget.setRegionType(RegionType.Native, 10, 16)
    candidates = widget._proofreadCandidates()
    assert candidates == [(5, 9, "خلمق"), (17, 21, "خلمق")]


# ******************************************************************************
def testProofreadDocumentZeroCandidatesClearsFlagWithoutOpening(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An empty sweep clears hasErrors and opens no dialog."""
    widget = PyRaya()
    widget.setPlainText("کتاب قلم")
    widget._setHasErrors(True)
    changes: list[bool] = []
    widget.hasErrorsChanged.connect(changes.append)

    def failExec(_self: ProofreadSegmentDialog) -> int:
        raise AssertionError("dialog must not open for an empty sweep")

    monkeypatch.setattr(ProofreadSegmentDialog, "exec", failExec)
    widget._proofreadDocument()
    assert widget.hasErrors is False
    assert changes == [False]


# ******************************************************************************
def testProofreadDocumentOpensDialogWithCollectedItems(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The document action collects candidates at trigger time and opens."""
    widget = PyRaya()
    widget.setPlainText("کتاب خلمق خلمق")
    captured: list[ProofreadSegmentDialog] = []

    def fakeExec(self: ProofreadSegmentDialog) -> int:
        captured.append(self)
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(ProofreadSegmentDialog, "exec", fakeExec)
    widget._proofreadDocument()
    assert len(captured) == 1
    dialog = captured[0]
    assert dialog.itemCount() == 2
    assert dialog.currentWord() == "خلمق"
    _child(dialog, QPushButton, "navNext").click()
    assert dialog.currentWord() == "خلمق"


# ******************************************************************************
def testContextMenuDoesNotCollectProofreadCandidates(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Building the context menu never scans the whole document."""
    widget = PyRaya()
    widget.setPlainText("کتاب خلمق")
    _moveCursor(widget, 6)

    def failScan(_self: PyRaya) -> list[tuple[int, int, str]]:
        raise AssertionError("menu build must not scan the whole document")

    monkeypatch.setattr(PyRaya, "_proofreadCandidates", failScan)
    labels = _menuLabels(widget)
    assert "Proofread word" in labels
    assert "Proofread document" in labels


# ******************************************************************************
def testProofreadDocumentMenuActionTriggersSweep(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Triggering the Proofread document action opens the sweep dialog."""
    widget = PyRaya()
    widget.setPlainText("کتاب خلمق")
    captured: list[ProofreadSegmentDialog] = []

    def fakeExec(self: ProofreadSegmentDialog) -> int:
        captured.append(self)
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(ProofreadSegmentDialog, "exec", fakeExec)
    action = _menuLabels(widget)["Proofread document"]
    action.trigger()
    assert len(captured) == 1
    assert captured[0].currentWord() == "خلمق"


# ******************************************************************************
def testProofreadCommitPreservesExplicitRegionTag(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A queued replacement keeps the word's stored RomanUrdu region tag."""
    widget = PyRaya()
    widget.setPlainText("کےمیں")
    widget.setRegionType(RegionType.RomanUrdu, 0, 5)

    def fakeExec(self: ProofreadSegmentDialog) -> int:
        _child(self, QPushButton, "acceptButton").click()
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(ProofreadSegmentDialog, "exec", fakeExec)
    widget._proofreadDocument()
    assert widget.toPlainText() == "کے میں"
    assert widget._charFormatAt(0).hasProperty(RegionKindProperty) is True
    assert widget.regions()[0].kind is RegionType.RomanUrdu


# ******************************************************************************
def testProofreadWordMenuOpensSingleItem(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The Proofread word action opens one item for the clicked word."""
    widget = PyRaya()
    widget.setPlainText("کتاب خلمق")
    _moveCursor(widget, 6)
    captured: list[ProofreadSegmentDialog] = []

    def fakeExec(self: ProofreadSegmentDialog) -> int:
        captured.append(self)
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(ProofreadSegmentDialog, "exec", fakeExec)
    action = _menuLabels(widget)["Proofread word"]
    action.trigger()
    assert len(captured) == 1
    dialog = captured[0]
    assert dialog.itemCount() == 1
    assert dialog.currentWord() == "خلمق"


# ******************************************************************************
def testProofreadCommitAppliesQueuedChangesAsOneUndo(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Commit writes queued edits right-to-left in one edit block (one undo)."""
    widget = PyRaya()
    widget.setPlainText("کےمیں خلمقکے")
    changes: list[bool] = []
    widget.hasErrorsChanged.connect(changes.append)

    def fakeExec(self: ProofreadSegmentDialog) -> int:
        # Accept the first phrase's split, then the second phrase's split.
        _child(self, QPushButton, "acceptButton").click()
        _child(self, QPushButton, "navNext").click()
        _child(self, QPushButton, "acceptButton").click()
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(ProofreadSegmentDialog, "exec", fakeExec)
    widget._proofreadDocument()
    assert widget.toPlainText() == "کے میں خلمق کے"
    # One edit block: one logical undo restores the whole original text.
    assert widget.document().availableUndoSteps() > 0
    # Remaining خلمق re-raises the error flag after the clear-before-writes.
    assert changes == [False, True]
    assert widget.hasErrors is True
    widget.undo()
    assert widget.toPlainText() == "کےمیں خلمقکے"
    widget.redo()
    assert widget.toPlainText() == "کے میں خلمق کے"


# ******************************************************************************
def testProofreadCommitAllResolvedClearsFlag(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With no unknown surviving, hasErrors stays False after commit."""
    widget = PyRaya()
    widget.setPlainText("کےمیں")
    assert widget.hasErrors is True
    changes: list[bool] = []
    widget.hasErrorsChanged.connect(changes.append)

    def fakeExec(self: ProofreadSegmentDialog) -> int:
        _child(self, QPushButton, "acceptButton").click()
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(ProofreadSegmentDialog, "exec", fakeExec)
    widget._proofreadDocument()
    assert widget.toPlainText() == "کے میں"
    assert widget.hasErrors is False
    assert changes == [False]


# ******************************************************************************
def testProofreadCancelDiscardsQueue(app: QApplication, monkeypatch: pytest.MonkeyPatch) -> None:
    """Cancel drops queued changes: the document and undo stack stay untouched."""
    widget = PyRaya()
    widget.setPlainText("کےمیں")
    baseline = widget.document().availableUndoSteps()

    def fakeExec(self: ProofreadSegmentDialog) -> int:
        _child(self, QPushButton, "acceptButton").click()
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(ProofreadSegmentDialog, "exec", fakeExec)
    widget._proofreadDocument()
    assert widget.toPlainText() == "کےمیں"
    assert widget.document().availableUndoSteps() == baseline


# ******************************************************************************
def testProofreadLearnRoutesThroughWidgetFunnel(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Learn inside the dialog uses setAddWordHandler, learns, and clears flag."""
    widget = PyRaya()
    widget.setPlainText("کتاب خلمق")
    calls: list[str] = []

    def handler(trigger: str) -> str | None:
        calls.append(trigger)
        return trigger

    widget.setAddWordHandler(handler)
    added: list[str] = []
    widget.wordAdded.connect(added.append)

    def fakeExec(self: ProofreadSegmentDialog) -> int:
        _child(self, QLineEdit, "manualEdit").setText("خلمق")
        _child(self, QPushButton, "learnButton").click()
        # The learned word's underline clears: the preview derives its
        # unknown spans from the live dictionary on every render.
        assert _child(self, SegmentPreviewWidget, "segmentPreview").unknownSpans() == []
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(ProofreadSegmentDialog, "exec", fakeExec)
    widget._proofreadDocument()
    assert calls == ["خلمق"]  # exactly one funnel call, with the box's word
    assert added == ["خلمق"]
    assert widget.localDictionary().counter["خلمق"] == 1
    assert widget.toPlainText() == "کتاب خلمق"
    assert widget.hasErrors is True  # latch stays until a sweep proves clear


# ******************************************************************************
def testProofreadLearnWritesTheBoxTextNotTheFunnelReturn(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The box text substitutes into the slot and lands in the document; the
    funnel is called with the box's word, and its return never reaches the
    document."""
    widget = PyRaya()
    widget.setPlainText("کتاب خلمق")
    triggers: list[str] = []

    def handler(trigger: str) -> str | None:
        triggers.append(trigger)
        return "کلمہ"

    widget.setAddWordHandler(handler)

    def fakeExec(self: ProofreadSegmentDialog) -> int:
        _child(self, QLineEdit, "manualEdit").setText("قلم")
        _child(self, QPushButton, "learnButton").click()
        # The box text substituted into the word's slot — not the funnel's
        # return ("کلمہ"); the preview renders the substituted text.
        assert _child(self, SegmentPreviewWidget, "segmentPreview").renderedText() == "قلم"
        _child(self, QPushButton, "acceptButton").click()
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(ProofreadSegmentDialog, "exec", fakeExec)
    widget._proofreadDocument()
    # The funnel's trigger was the BOX's word ("قلم") — not the document's
    # segment candidate ("خلمق"), which differs from the box text: the
    # trigger's source is pinned, exactly one call.
    assert triggers == ["قلم"]
    # The funnel's return was learned into the dictionary...
    assert widget.localDictionary().counter["کلمہ"] == 1
    # ...and the box text — never the funnel's return — landed in the document.
    assert widget.toPlainText() == "کتاب قلم"


# ******************************************************************************
def testProofreadDialogGetsEditorFontAtCreation(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The PyRaya-owned proofread dialog is created with the editor font."""
    widget = PyRaya()
    assert widget.setFont(_sizedFont(widget.font(), 26.0)) is True
    widget.setPlainText("کتاب خلمق")
    captured: list[ProofreadSegmentDialog] = []

    def fakeExec(self: ProofreadSegmentDialog) -> int:
        captured.append(self)
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(ProofreadSegmentDialog, "exec", fakeExec)
    widget._proofreadDocument()
    dialog = captured[0]
    # The dialog takes the parent's font at construction (parent=self).
    assert dialog.font() == widget.font()


# ******************************************************************************
def testOpenProofreadDialogFollowsALiveFontChange(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A setFont during the modal loop reaches the open proofread dialog."""
    widget = PyRaya()
    widget.setPlainText("کتاب خلمق")

    def fakeExec(self: ProofreadSegmentDialog) -> int:
        assert widget.setFont(_sizedFont(widget.font(), 40.0)) is True
        assert self.font().pointSizeF() == 40.0
        # The Manual Edit box (no stylesheet) follows the parent's cascade.
        assert _child(self, QLineEdit, "manualEdit").font().pointSizeF() == 40.0
        # The dialog's FontChange branch pushes the font into the
        # stylesheet-carrying widgets (Original field, Word pill, pills):
        # Qt excludes them from the parent's cascade, and the old dialog —
        # zero stylesheet handling — never needed the push.
        assert _child(self, QLineEdit, "originalEdit").font().pointSizeF() == 40.0
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(ProofreadSegmentDialog, "exec", fakeExec)
    widget._proofreadDocument()


# ******************************************************************************
def testProofreadDialogCascadeDoesNotActivateTheOverlay(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A learn commit's re-highlight inside the cascade must not pop the overlay.

    The menu-opening right-click parks the cursor on the word with the
    overlay inactive and the coalescing pair stale; the built-in learn
    dialog's accept then runs ``_learnWord`` mid-cascade, and its
    re-highlight is the signal that used to activate the overlay over the
    parked word while the dialogs were still open.
    """
    widget = PyRaya()
    widget.resize(640, 300)
    widget.show()
    widget.setPlainText("کتاب خلمق")
    cursor = widget.textCursor()
    cursor.setPosition(6)
    widget.setTextCursor(cursor)
    widget._deactivateOverlay()
    widget._syncedOverlayInputs = (0, 0)

    def fakeExec(self: ProofreadSegmentDialog) -> int:
        widget._learnWord("کلمہ")
        assert widget._overlayActive() is False
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(ProofreadSegmentDialog, "exec", fakeExec)
    widget._proofreadWord((5, 9, "خلمق"))
    assert widget._overlayActive() is False


# ******************************************************************************
def testEngineHostSplitPhraseForwardsToTheEngine(app: QApplication) -> None:
    """The host forwards splitPhrase to the engine wrapper."""
    host = EngineProofreadHost(_sharedEngine.engine(), learn=lambda word: None)
    assert host.splitPhrase("کےمیں") == "کے میں"
    assert host.splitPhrase("کتاب") is None  # nothing to insert


# ******************************************************************************
def testEngineHostIsKnownForwardsToTheEngine(app: QApplication) -> None:
    """The host forwards isKnown to the engine wrapper."""
    host = EngineProofreadHost(_sharedEngine.engine(), learn=lambda word: None)
    assert host.isKnown("کتاب") is True
    assert host.isKnown("خلمق") is False


# ******************************************************************************
def testEngineHostSuggestionsMapArabicTextAndTier(app: QApplication) -> None:
    """The host maps each (suggestion, tier) pair to a SuggestionOption."""
    engine = _sharedEngine.engine()
    host = EngineProofreadHost(engine, learn=lambda word: None)
    options = host.suggestions("خلمق")
    assert all(isinstance(option, SuggestionOption) for option in options)
    expected = [
        SuggestionOption(text=suggestion.arabic, tier=tier)
        for suggestion, tier in engine.suggestArabicTiers("خلمق")
    ]
    assert list(options) == expected
    tiers = [option.tier for option in options]
    assert tiers == sorted(tiers)  # the wrapper's ascending order rides through


# ******************************************************************************
def testEngineHostLearnGatesOnTheFunnelResult(app: QApplication) -> None:
    """The funnel's result gates the boolean; exactly one call per learn."""
    calls: list[str] = []

    def record(word: str) -> str | None:
        calls.append(word)
        return word  # the funnel contract: the accepted word on success

    host = EngineProofreadHost(_sharedEngine.engine(), learn=record)
    assert host.learn("قلم") is True
    assert calls == ["قلم"]  # exactly one funnel call per learn
    failing = EngineProofreadHost(_sharedEngine.engine(), learn=lambda word: None)
    assert failing.learn("قلم") is False


# ******************************************************************************
def testEngineHostDegradesGracefullyWhenUnavailable(app: QApplication) -> None:
    """An unavailable engine degrades through the engine wrappers' guards."""
    engine = RomanInputEngine()
    engine._alfaz = None
    engine.available = False
    host = EngineProofreadHost(engine, learn=lambda word: None)
    assert host.splitPhrase("کےمیں") is None
    assert host.isKnown("کتاب") is False
    assert list(host.suggestions("خلمق")) == []
    assert host.learn("قلم") is False
