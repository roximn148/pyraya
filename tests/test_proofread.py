# ******************************************************************************
# Copyright (c) 2026, RoXimn. All rights reserved.
# ******************************************************************************
"""Tests for the proofreading feature: segmentation wrapper, host adapter,
hasErrors, and widget mechanics.

Runs headless via the offscreen Qt platform so no window is opened.
"""

import logging
import os
from collections.abc import Generator

import pytest
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtGui import QAction, QFont, QTextCursor
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QLabel,
    QLineEdit,
    QPushButton,
    QWidget,
)
from romanalfaz import DictionaryNotFoundError

from pyraya import PyRaya, RegionType
from pyraya.proofread_dialog import PhrasePreviewWidget, ProofreadDialog, SuggestionOption
from pyraya.proofread_host import EngineProofreadHost
from pyraya.pyraya_widget import _ContextCharBudget, _contextSide, _whitespaceWords
from pyraya.regions import RegionKindProperty
from pyraya.roman_input import RomanInputEngine, _sharedEngine


# ******************************************************************************
@pytest.fixture()
def app() -> Generator[QCoreApplication | QApplication]:
    """Provide a single offscreen QApplication for the tests."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    yield app
    app.quit()


# ******************************************************************************
@pytest.mark.engine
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
@pytest.mark.engine
def testSegmentPhraseWrapperNoneWhenUnavailable(app: QApplication) -> None:
    """An unavailable engine reports no segmentation."""
    engine = RomanInputEngine()
    engine._alfaz = None
    engine.available = False
    assert engine.segmentPhrase("کےمیں") is None


# ******************************************************************************
@pytest.mark.engine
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
@pytest.mark.engine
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
@pytest.mark.engine
def testHighlighterSetsHasErrorsWhenUnknownWordIsUnderlined(app: QApplication) -> None:
    """The highlighter sets hasErrors True and notifies once on a real flip."""
    widget = PyRaya()
    changes: list[bool] = []
    widget.hasErrorsChanged.connect(changes.append)
    widget.setPlainText("کتاب خلمق")
    assert widget.hasErrors is True
    assert changes == [True]


# ******************************************************************************
@pytest.mark.engine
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
def _openDialog(widget: PyRaya, gesture, monkeypatch: pytest.MonkeyPatch):
    """Drive the proofread flow with a non-modal dialog and run *gesture*.

    The dialog is shown non-modally (the host keeps working, PyRaya is
    disabled while it is open), so the old ``exec()``-monkeypatch harness
    cannot capture it. This helper patches ``ProofreadDialog.show`` to
    capture the constructed dialog, calls the flow, then performs the test's
    *gesture* — click a button, read a field — and emits ``finished`` with
    the gesture's returned result (the non-modal signal the widget's
    ``_onProofreadDialogFinished`` slot is connected to), which runs the
    same commit path ``exec()`` used to. The widget is restored to enabled
    by the slot itself. Returns the captured dialog.
    """
    captured: list[ProofreadDialog] = []

    def fakeShow(self: ProofreadDialog) -> None:
        captured.append(self)

    monkeypatch.setattr(ProofreadDialog, "show", fakeShow)
    widget.proofreadDocument()
    assert len(captured) == 1
    dialog = captured[0]
    result = gesture(dialog)
    dialog.finished.emit(int(result))
    return dialog


# ******************************************************************************
def _openWordDialog(
    widget: PyRaya, item: tuple[int, int, str], gesture, monkeypatch: pytest.MonkeyPatch
):
    """The word trigger's non-modal flow (single item, commit-on-accept)."""
    captured: list[ProofreadDialog] = []

    def fakeShow(self: ProofreadDialog) -> None:
        captured.append(self)

    monkeypatch.setattr(ProofreadDialog, "show", fakeShow)
    widget._proofreadWord(item)
    assert len(captured) == 1
    dialog = captured[0]
    result = gesture(dialog)
    dialog.finished.emit(int(result))
    return dialog


# ******************************************************************************
@pytest.mark.engine
def testProofreadMenuEntriesAndGating(app: QApplication) -> None:
    """Proofread word / document and the restored "Add to dictionary" appear per
    gate; "Add to dictionary" shares the "Proofread word" gate (spell check on +
    an unknown word under the cursor), so spell check off hides all of them."""
    widget = PyRaya()
    widget.setPlainText("کتاب خلمق")
    assert widget.hasErrors is True
    _moveCursor(widget, 6)  # inside the unknown word
    labels = _menuLabels(widget)
    assert "Proofread word" in labels
    assert "Proofread document" in labels
    assert "Add to dictionary" in labels

    # Known word: word entries hidden, document entry still offered.
    _moveCursor(widget, 1)
    labels = _menuLabels(widget)
    assert "Proofread word" not in labels
    assert "Proofread document" in labels
    assert "Add to dictionary" not in labels

    # Selection hides the word entries.
    cursor = widget.textCursor()
    cursor.setPosition(0)
    cursor.setPosition(5, QTextCursor.MoveMode.KeepAnchor)
    widget.setTextCursor(cursor)
    labels = _menuLabels(widget)
    assert "Proofread word" not in labels
    assert "Add to dictionary" not in labels

    # Spell check off hides the section, even while hasErrors is still latched.
    widget.setSpellCheckEnabled(False)
    _moveCursor(widget, 6)
    labels = _menuLabels(widget)
    assert "Proofread word" not in labels
    assert "Proofread document" not in labels
    assert "Add to dictionary" not in labels


# ******************************************************************************
def testMenuOmitsWordEntriesWhenTheEngineIsUnavailable(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An unavailable engine keeps the word-level menu entries inert.

    ``hasWord`` returns False when the dictionary is missing, so every word
    would read as unknown and the menu would offer "Add to dictionary" /
    "Proofread word" over all of them. Mirroring the highlighter's
    ``available`` guard, the candidate gate refuses instead — the entries
    stay hidden (and ``hasErrors`` never latches, so the document entry is
    absent too).
    """

    def _missing(self, vocabularies=None, includeBuiltIn=True):
        raise DictionaryNotFoundError("missing")

    class _Missing:
        __init__ = _missing

    monkeypatch.setattr("pyraya.roman_input.RomanAlfaz", _Missing)
    widget = PyRaya()
    widget.setPlainText("کتاب خلمق")
    _moveCursor(widget, 6)  # inside the (would-be) unknown word
    labels = _menuLabels(widget)
    assert "Add to dictionary" not in labels
    assert "Proofread word" not in labels
    assert widget.hasErrors is False


# ******************************************************************************
@pytest.mark.engine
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
@pytest.mark.engine
def testProofreadSectionSeparatorAndOrder(app: QApplication) -> None:
    """The proofread section forms one block: a separator precedes it, and
    "Add to dictionary" precedes "Proofread word", which precedes "Proofread
    document"."""
    widget = PyRaya()
    widget.setPlainText("کتاب خلمق")
    assert widget.hasErrors is True

    # Every entry offered: the separator sits immediately before the section
    # (whose first entry is "Add to dictionary"), the word-level entries keep
    # their order, and both precede the document entry.
    _moveCursor(widget, 6)  # inside the unknown word
    actions = widget.createPopupMenu().actions()
    # ``texts`` is annotated because ``widget.hasErrors`` is a Qt ``Property``
    # descriptor pyrefly cannot resolve to ``bool``; the preceding assert
    # degrades the comprehension's inference to ``list[Never]`` without it.
    texts: list[str] = [a.text() for a in actions]
    addIdx = texts.index("Add to dictionary")
    wordIdx = texts.index("Proofread word")
    docIdx = texts.index("Proofread document")
    assert addIdx < wordIdx < docIdx
    assert actions[addIdx - 1].isSeparator()

    # Word entries hidden (cursor on a known word): the separator still
    # precedes the section's first entry, now "Proofread document".
    _moveCursor(widget, 1)
    actions = widget.createPopupMenu().actions()
    texts = [a.text() for a in actions]
    assert "Add to dictionary" not in texts
    assert "Proofread word" not in texts
    assert actions[texts.index("Proofread document") - 1].isSeparator()

    # Spell check on with nothing to proofread (a fresh clean document): the
    # section is empty, so no dangling separator trails the menu.
    clean = PyRaya()
    clean.setPlainText("کتاب")
    _moveCursor(clean, 1)
    actions = clean.createPopupMenu().actions()
    texts = [a.text() for a in actions]
    assert "Add to dictionary" not in texts
    assert "Proofread word" not in texts
    assert "Proofread document" not in texts
    assert not actions[-1].isSeparator()


# ******************************************************************************
@pytest.mark.engine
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
@pytest.mark.engine
def testProofreadDocumentZeroCandidatesClearsFlagWithoutOpening(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An empty sweep clears hasErrors and opens no dialog."""
    widget = PyRaya()
    widget.setPlainText("کتاب قلم")
    widget._setHasErrors(True)
    changes: list[bool] = []
    widget.hasErrorsChanged.connect(changes.append)

    def failShow(_self: ProofreadDialog) -> None:
        raise AssertionError("dialog must not open for an empty sweep")

    monkeypatch.setattr(ProofreadDialog, "show", failShow)
    widget.proofreadDocument()
    assert widget.hasErrors is False
    assert changes == [False]


# ******************************************************************************
@pytest.mark.engine
def testProofreadDocumentOpensDialogWithCollectedItems(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The document action collects candidates at trigger time and opens."""
    widget = PyRaya()
    widget.setPlainText("کتاب خلمق خلمق")

    def gesture(dialog: ProofreadDialog) -> QDialog.DialogCode:
        assert dialog.itemCount() == 2
        assert dialog.currentWord() == "خلمق"
        _child(dialog, QPushButton, "navNext").click()
        assert dialog.currentWord() == "خلمق"
        return QDialog.DialogCode.Rejected

    dialog = _openDialog(widget, gesture, monkeypatch)
    assert dialog is not None


# ******************************************************************************
@pytest.mark.engine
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
@pytest.mark.engine
def testProofreadDocumentMenuActionTriggersSweep(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Triggering the Proofread document action opens the sweep dialog."""
    widget = PyRaya()
    widget.setPlainText("کتاب خلمق")

    def gesture(dialog: ProofreadDialog) -> QDialog.DialogCode:
        assert dialog.currentWord() == "خلمق"
        return QDialog.DialogCode.Rejected

    _openDialog(widget, gesture, monkeypatch)


# ******************************************************************************
@pytest.mark.engine
def testProofreadDocumentSlotIsConnectable(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The public slot wires to a signal and opens the dialog when triggered.

    Pins the host-facing contract: a zero-argument ``@Slot()`` method connects
    to a ``triggered(bool)`` signal — Qt drops the signal's argument — and runs
    the document proofread flow, so a host can wire it to a toolbar button, a
    menu item, or a shortcut.
    """
    widget = PyRaya()
    widget.setPlainText("کتاب خلمق")
    assert widget.hasErrors is True

    def gesture(dialog: ProofreadDialog) -> QDialog.DialogCode:
        assert dialog.currentWord() == "خلمق"
        return QDialog.DialogCode.Rejected

    action = QAction("Proofread", widget)
    action.triggered.connect(widget.proofreadDocument)
    captured: list[ProofreadDialog] = []

    def fakeShow(self: ProofreadDialog) -> None:
        captured.append(self)

    monkeypatch.setattr(ProofreadDialog, "show", fakeShow)
    action.trigger()
    assert len(captured) == 1
    dialog = captured[0]
    result = gesture(dialog)
    dialog.finished.emit(int(result))
    assert dialog.currentWord() == "خلمق"


# ******************************************************************************
@pytest.mark.engine
def testProofreadDocumentNoErrorsSkipsScanAndOpensNothing(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With :attr:`hasErrors` False the gate returns before any document scan.

    The ``hasErrors`` gate is a fast path for a clean document: it must
    short-circuit ahead of the whole-document candidate sweep, so a widget
    with no unknown words never pays for ``_proofreadCandidates``.
    Monkeypatching the sweep to raise pins that ordering — a removed gate
    would reach the scan and fail here.
    """
    widget = PyRaya()
    widget.setPlainText("کتاب قلم")  # known words: hasErrors stays False
    assert widget.hasErrors is False

    def failScan(self: PyRaya) -> list[tuple[int, int, str]]:
        raise AssertionError("must not scan the document when hasErrors is False")

    monkeypatch.setattr(PyRaya, "_proofreadCandidates", failScan)
    widget.proofreadDocument()


# ******************************************************************************
@pytest.mark.engine
def testProofreadDocumentSpellCheckOffOpensNothing(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Spell check off suppresses the dialog even while :attr:`hasErrors` is
    latched True.

    Turning spell check off re-highlights but never clears the ``hasErrors``
    latch, so this is the one scenario where the spell-check gate — not the
    ``hasErrors`` gate — must refuse. Without it the sweep would still find
    the unknown word (it does not consult the spell-check flag) and open the
    dialog.
    """
    widget = PyRaya()
    widget.setPlainText("کتاب خلمق")
    widget.setSpellCheckEnabled(False)
    assert widget.hasErrors is True  # the latch survives spell check off

    def failShow(self: ProofreadDialog) -> None:
        raise AssertionError("must not open the dialog with spell check off")

    monkeypatch.setattr(ProofreadDialog, "show", failShow)
    widget.proofreadDocument()


# ******************************************************************************
@pytest.mark.engine
def testProofreadCommitPreservesExplicitRegionTag(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A queued replacement keeps the word's stored RomanUrdu region tag."""
    widget = PyRaya()
    widget.setPlainText("کےمیں")
    widget.setRegionType(RegionType.RomanUrdu, 0, 5)

    def gesture(dialog: ProofreadDialog) -> QDialog.DialogCode:
        _child(dialog, QPushButton, "acceptButton").click()
        return QDialog.DialogCode.Accepted

    _openDialog(widget, gesture, monkeypatch)
    assert widget.toPlainText() == "کے میں"
    assert widget._charFormatAt(0).hasProperty(RegionKindProperty) is True
    assert widget.regions()[0].kind is RegionType.RomanUrdu


# ******************************************************************************
@pytest.mark.engine
def testProofreadCommitSkippedWhenTheDocumentChangesMidCascade(
    app: QApplication,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A mid-cascade document change refuses the stale-offset commit.

    The host mutates the document while the dialog is open (a timer or a
    queued call), so the candidate spans are stale by commit time: the write
    is skipped — the document keeps the host's text — and the skip is logged.
    The tripwire re-verifies each changed span's block-local slice against the
    live document, not a document signal: the learn funnel's layout-only
    re-highlight fires ``contentsChanged`` and bumps the revision without
    touching the text, so a legitimate learn-then-commit cascade stays clean
    (pinned by ``testProofreadLearnLandsTheBoxTextDirectly``).
    """
    widget = PyRaya()
    widget.setPlainText("کےمیں")

    def gesture(dialog: ProofreadDialog) -> QDialog.DialogCode:
        _child(dialog, QPushButton, "acceptButton").click()
        # The host mutates the document mid-cascade: the candidate span
        # (0, 5) goes stale.
        widget.setPlainText("نئے الفاظ")
        return QDialog.DialogCode.Accepted

    with caplog.at_level(logging.WARNING):
        _openDialog(widget, gesture, monkeypatch)
    # The stale commit wrote nothing: the document keeps the host's text.
    assert widget.toPlainText() == "نئے الفاظ"
    assert any("proofread" in record.getMessage().lower() for record in caplog.records)


# ******************************************************************************
@pytest.mark.engine
def testProofreadWordMenuOpensSingleItem(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The Proofread word action opens one item for the clicked word."""
    widget = PyRaya()
    widget.setPlainText("کتاب خلمق")
    _moveCursor(widget, 6)

    def gesture(dialog: ProofreadDialog) -> QDialog.DialogCode:
        assert dialog.itemCount() == 1
        assert dialog.currentWord() == "خلمق"
        return QDialog.DialogCode.Rejected

    dialog = _openWordDialog(widget, (5, 9, "خلمق"), gesture, monkeypatch)
    assert dialog is not None


# ******************************************************************************
@pytest.mark.engine
def testProofreadWordTriggerAcceptPhraseCommitsTheChange(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The word trigger's dialog commits through Accept Phrase: Commit
    stays disabled in this mode even though the accept would enable the
    document-mode gate, and the accept click writes the change."""
    widget = PyRaya()
    widget.setPlainText("کےمیں")
    _moveCursor(widget, 2)  # inside کےمیں — the word trigger's candidate gate

    def gesture(dialog: ProofreadDialog) -> QDialog.DialogCode:
        _child(dialog, QPushButton, "acceptButton").click()
        # Commit-on-accept mode: the accept set the flag (and rendered the
        # split), so the document-mode gate would be enabled — this mode
        # keeps Commit disabled; Accept Phrase is the commit path.
        assert not _child(dialog, QPushButton, "commitButton").isEnabled()
        return QDialog.DialogCode.Accepted

    _openWordDialog(widget, (0, 5, "کےمیں"), gesture, monkeypatch)
    assert widget.toPlainText() == "کے میں"


# ******************************************************************************
@pytest.mark.engine
def testProofreadDocumentTriggerKeepsCommitAllGated(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The document trigger keeps the commit flow: an accepted phrase enables
    Commit (the gate runs); rejecting writes nothing."""
    widget = PyRaya()
    widget.setPlainText("کےمیں")

    def gesture(dialog: ProofreadDialog) -> QDialog.DialogCode:
        _child(dialog, QPushButton, "acceptButton").click()  # accept the split
        assert _child(dialog, QPushButton, "commitButton").isEnabled()  # accepted -> on
        return QDialog.DialogCode.Rejected

    _openDialog(widget, gesture, monkeypatch)
    assert widget.toPlainText() == "کےمیں"  # rejected: untouched


# ******************************************************************************
@pytest.mark.engine
def testProofreadCommitAppliesQueuedChangesAsOneUndo(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Commit writes queued edits right-to-left in one edit block (one undo)."""
    widget = PyRaya()
    widget.setPlainText("کےمیں خلمقکے")
    changes: list[bool] = []
    widget.hasErrorsChanged.connect(changes.append)

    def gesture(dialog: ProofreadDialog) -> QDialog.DialogCode:
        # Accept the first phrase's split, then the second phrase's split.
        _child(dialog, QPushButton, "acceptButton").click()
        _child(dialog, QPushButton, "navNext").click()
        _child(dialog, QPushButton, "acceptButton").click()
        return QDialog.DialogCode.Accepted

    _openDialog(widget, gesture, monkeypatch)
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
@pytest.mark.engine
def testProofreadCommitAllResolvedClearsFlag(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With no unknown surviving, hasErrors stays False after commit."""
    widget = PyRaya()
    widget.setPlainText("کےمیں")
    assert widget.hasErrors is True
    changes: list[bool] = []
    widget.hasErrorsChanged.connect(changes.append)

    def gesture(dialog: ProofreadDialog) -> QDialog.DialogCode:
        _child(dialog, QPushButton, "acceptButton").click()
        return QDialog.DialogCode.Accepted

    _openDialog(widget, gesture, monkeypatch)
    assert widget.toPlainText() == "کے میں"
    assert widget.hasErrors is False
    assert changes == [False]


# ******************************************************************************
@pytest.mark.engine
def testProofreadCommitKeepsTheDocumentEntryWhenAnUnknownWordSurvivesInAnotherBlock(
    app: QApplication,
) -> None:
    """A commit that fixes one block but leaves an unknown word in another
    (untouched) block must keep the document-wide flag — and the "Proofread
    document" entry — alive.

    The writes re-highlight only the block they edit, so an unknown word in a
    block the commit does not touch never re-raises the latch on its own; the
    flag has to be recomputed from a full scan. This is the reported bug: the
    entry vanished after a proofread session while the word stayed underlined
    and "Proofread word" (the independent cursor gate) kept working.
    """
    widget = PyRaya()
    # Three blocks: unknown / known / unknown — the two unknowns are non-adjacent.
    widget.setPlainText("خلمق\nکتاب\nزرق")
    assert widget.hasErrors is True
    # Fix ONLY the first block's unknown word (خلمق -> کتاب); زرق survives.
    widget._applyProofreadChanges([(0, len("خلمق"), "کتاب")])
    assert widget.toPlainText() == "کتاب\nکتاب\nزرق"
    # The surviving unknown in the untouched block keeps the flag raised...
    assert widget.hasErrors is True
    # ...so the document entry is still offered (the reported symptom). Block
    # positions shift once the first block is rewritten, so re-find the word.
    second_unknown = widget.document().findBlockByNumber(2).position()
    _moveCursor(widget, second_unknown + 1)  # park on the surviving unknown
    labels = _menuLabels(widget)
    assert "Proofread document" in labels
    assert "Proofread word" in labels


# ******************************************************************************
@pytest.mark.engine
def testProofreadCancelDiscardsQueue(app: QApplication, monkeypatch: pytest.MonkeyPatch) -> None:
    """Cancel drops queued changes: the document and undo stack stay untouched."""
    widget = PyRaya()
    widget.setPlainText("کےمیں")
    baseline = widget.document().availableUndoSteps()

    def gesture(dialog: ProofreadDialog) -> QDialog.DialogCode:
        _child(dialog, QPushButton, "acceptButton").click()
        return QDialog.DialogCode.Rejected

    _openDialog(widget, gesture, monkeypatch)
    assert widget.toPlainText() == "کےمیں"
    assert widget.document().availableUndoSteps() == baseline


# ******************************************************************************
@pytest.mark.engine
def testProofreadLearnBypassesTheHandlerAndLearnsDirectly(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Learn inside the dialog adds straight to the dictionary: the host
    handler never intercepts, no dialog opens, and the underline clears."""
    widget = PyRaya()
    widget.setPlainText("کتاب خلمق")
    calls: list[str] = []

    def handler(trigger: str) -> str | None:
        calls.append(trigger)
        return trigger

    widget.setAddWordHandler(handler)
    added: list[str] = []
    widget.wordAdded.connect(added.append)

    def gesture(dialog: ProofreadDialog) -> QDialog.DialogCode:
        _child(dialog, QLineEdit, "manualEdit").setText("خلمق")
        _child(dialog, QPushButton, "learnButton").click()
        # The learned word's underline clears: the preview derives its
        # unknown spans from the live dictionary on every render.
        assert _child(dialog, PhrasePreviewWidget, "phrasePreview").unknownSpans() == []
        return QDialog.DialogCode.Rejected

    _openDialog(widget, gesture, monkeypatch)
    assert calls == []  # the handler is bypassed — the learn is direct
    assert added == ["خلمق"]
    assert widget.localDictionary().counter["خلمق"] == 1
    assert widget.toPlainText() == "کتاب خلمق"
    assert widget.hasErrors is False  # learning the last unknown clears the flag


# ******************************************************************************
@pytest.mark.engine
def testProofreadLearnLandsTheBoxTextDirectly(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The box text substitutes into the slot and lands in the dictionary;
    a handler's return never intercepts the direct learn."""
    widget = PyRaya()
    widget.setPlainText("کتاب خلمق")
    triggers: list[str] = []

    def handler(trigger: str) -> str | None:
        triggers.append(trigger)
        return "کلمہ"

    widget.setAddWordHandler(handler)

    def gesture(dialog: ProofreadDialog) -> QDialog.DialogCode:
        _child(dialog, QLineEdit, "manualEdit").setText("قلم")
        _child(dialog, QPushButton, "learnButton").click()
        # The box text substituted into the word's slot; the preview renders
        # the substituted text.
        assert _child(dialog, PhrasePreviewWidget, "phrasePreview").renderedText() == "قلم"
        _child(dialog, QPushButton, "acceptButton").click()
        return QDialog.DialogCode.Accepted

    _openDialog(widget, gesture, monkeypatch)
    # The handler never intercepts the direct learn...
    assert triggers == []
    # ...the box text — learned directly — landed in the dictionary, and the
    # handler's return ("کلمہ") never reached it.
    assert widget.localDictionary().counter["قلم"] == 1
    assert "کلمہ" not in widget.localDictionary().counter
    # The box text — never the handler's return — landed in the document.
    assert widget.toPlainText() == "کتاب قلم"


# ******************************************************************************
@pytest.mark.engine
def testLearningTheLastUnknownWordClearsTheFlag(app: QApplication) -> None:
    """Learning the document's only unknown word recomputes the flag down to
    False. The latch is raised per re-highlighted block and never cleared by a
    learn, so without a recompute it would stay stale-True; learning only ever
    makes words known, so the flag can only fall here.
    """
    widget = PyRaya()
    widget.setPlainText("کتاب خلمق")  # one unknown word
    assert widget.hasErrors is True
    assert widget._learnWordDirect("خلمق") == "خلمق"
    assert widget.hasErrors is False


# ******************************************************************************
@pytest.mark.engine
def testLearningOneUnknownWhileAnotherSurvivesKeepsTheFlag(
    app: QApplication,
) -> None:
    """Learning one unknown word while another survives leaves the flag True
    and emits nothing. The recompute is change-only, so a surviving unknown
    never produces a spurious False->True flicker (which a clear-then-reattach
    approach would emit).
    """
    widget = PyRaya()
    widget.setPlainText("خلمق\nزرق")  # two unknown words, two blocks
    assert widget.hasErrors is True
    flips: list[bool] = []
    widget.hasErrorsChanged.connect(flips.append)
    assert widget._learnWordDirect("خلمق") == "خلمق"  # زرق survives
    assert widget.hasErrors is True
    assert flips == []  # no spurious flip: the flag never left True


# ******************************************************************************
@pytest.mark.engine
def testRefreshHasErrorsFlagStopsAtTheFirstUnknownWord(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The flag recompute short-circuits: it only needs to know whether at
    least one unknown word exists, so it must stop at the first one instead
    of consulting the dictionary for every candidate. The first word is
    unknown, so exactly one ``hasWord`` lookup happens — the two known words
    after it are never consulted.
    """
    widget = PyRaya()
    widget.setPlainText("خلمق کتاب کتاب")  # unknown, then two known
    engine = widget._ensureEngine()
    looked_up: list[str] = []
    real_has_word = engine.hasWord

    def counting_has_word(word: str) -> bool:
        looked_up.append(word)
        return real_has_word(word)

    monkeypatch.setattr(engine, "hasWord", counting_has_word)
    widget._refreshHasErrorsFlag()
    assert looked_up == ["خلمق"]  # stopped at the first unknown word
    assert widget.hasErrors is True


# ******************************************************************************
@pytest.mark.engine
def testProofreadDialogGetsEditorFontAtCreation(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The proofread dialog's content surfaces take the editor font at
    creation; the chrome takes the app font."""
    widget = PyRaya()
    assert widget.setFont(_sizedFont(widget.font(), 26.0)) is True
    widget.setPlainText("کتاب خلمق")

    def gesture(dialog: ProofreadDialog) -> QDialog.DialogCode:
        app_size = QApplication.font().pointSize()
        # The content surfaces carry the editor font (26), passed in explicitly
        # (the dialog is parented to a sibling of the editor).
        assert _child(dialog, QLineEdit, "manualEdit").font().pointSizeF() == 26.0
        assert _child(dialog, QLineEdit, "originalEdit").font().pointSizeF() == 26.0
        # The chrome keeps the app font (the dialog's base).
        assert _child(dialog, QPushButton, "cancelButton").font().pointSize() == app_size
        return QDialog.DialogCode.Rejected

    dialog = _openDialog(widget, gesture, monkeypatch)
    assert dialog is not None


# ******************************************************************************
@pytest.mark.engine
def testOpenProofreadDialogFollowsALiveFontChange(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A live editor font change reaches the open dialog's content surfaces;
    the chrome (and the dialog's base) keep the app font."""
    widget = PyRaya()
    widget.setPlainText("کتاب خلمق")

    def gesture(dialog: ProofreadDialog) -> QDialog.DialogCode:
        assert widget.setFont(_sizedFont(widget.font(), 40.0)) is True
        app_size = QApplication.font().pointSize()
        # The content surfaces follow the editor font (40) through the push.
        assert _child(dialog, QLineEdit, "manualEdit").font().pointSizeF() == 40.0
        assert _child(dialog, QLineEdit, "originalEdit").font().pointSizeF() == 40.0
        # The dialog's base (the chrome's source) keeps the app font.
        assert dialog.font().pointSize() == app_size
        return QDialog.DialogCode.Rejected

    _openDialog(widget, gesture, monkeypatch)


# ******************************************************************************
@pytest.mark.engine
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

    def gesture(dialog: ProofreadDialog) -> QDialog.DialogCode:
        widget._learnWord("کلمہ")
        assert widget._overlayActive() is False
        return QDialog.DialogCode.Rejected

    _openWordDialog(widget, (5, 9, "خلمق"), gesture, monkeypatch)
    assert widget._overlayActive() is False


# ******************************************************************************
@pytest.mark.engine
def testProofreadDialogIsDeletedAfterClose(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A closed proofread dialog is scheduled for deletion, so repeated opens
    do not accumulate hidden dialog widget trees."""
    widget = PyRaya()
    widget.setPlainText("کتاب خلمق")

    def gesture(dialog: ProofreadDialog) -> QDialog.DialogCode:
        return QDialog.DialogCode.Rejected

    dialog = _openWordDialog(widget, (5, 9, "خلمق"), gesture, monkeypatch)
    # Drain the deferred-delete queue so the dialog's deleteLater() lands,
    # then assert the dialog is gone: touching the wrapper after deletion
    # raises (the C++ object is deleted), which is the contract.
    QCoreApplication.sendPostedEvents(dialog, QEvent.Type.DeferredDelete)
    app.processEvents()
    raised = False
    try:
        _ = dialog.isVisible()
    except RuntimeError:
        raised = True
    assert raised  # the wrapper is dead — the dialog was deleted
    # The dialog was a sibling of the editor (parent = parentWidget), so it
    # never appeared under the editor; the editor's parent owns no dialogs.
    parent = widget.parentWidget()
    assert parent is None or parent.findChildren(ProofreadDialog) == []


# ******************************************************************************
@pytest.mark.engine
def testEngineHostSplitPhraseForwardsToTheEngine(app: QApplication) -> None:
    """The host forwards splitPhrase to the engine wrapper."""
    host = EngineProofreadHost(_sharedEngine.engine(), learn=lambda word: None)
    assert host.splitPhrase("کےمیں") == "کے میں"
    assert host.splitPhrase("کتاب") is None  # nothing to insert


# ******************************************************************************
@pytest.mark.engine
def testEngineHostIsKnownForwardsToTheEngine(app: QApplication) -> None:
    """The host forwards isKnown to the engine wrapper."""
    host = EngineProofreadHost(_sharedEngine.engine(), learn=lambda word: None)
    assert host.isKnown("کتاب") is True
    assert host.isKnown("خلمق") is False


# ******************************************************************************
@pytest.mark.engine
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
@pytest.mark.engine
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
@pytest.mark.engine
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


# ******************************************************************************
def testWhitespaceWordsSplitsOnWhitespaceRuns() -> None:
    """A word is a maximal run of non-whitespace characters, spans ascending."""
    assert _whitespaceWords("one two three") == [(0, 3), (4, 7), (8, 13)]
    # Punctuation-attached forms read as one token; a whitespace run collapses.
    assert _whitespaceWords("hello,  world!") == [(0, 6), (8, 14)]
    assert _whitespaceWords("") == []
    assert _whitespaceWords("   ") == []


# ******************************************************************************
def testContextSideTakesWholeNeighbouringWords() -> None:
    """The sides accumulate whole words, nearest-first, in logical order."""
    text = "one two three four five"  # "three" occupies [8, 13)
    # The prefix side reads farthest-first (its nearest word stays adjacent to
    # the phrase); the postfix side reads nearest-first.
    assert _contextSide(text, 8, 13, before=True) == "one two"
    assert _contextSide(text, 8, 13, before=False) == "four five"


# ******************************************************************************
def testContextSideEmptyAtTheEdges() -> None:
    """A span at the text's edge has no word on that side."""
    text = "abc def"
    assert _contextSide(text, 0, 3, before=True) == ""  # nothing before "abc"
    assert _contextSide(text, 0, 3, before=False) == "def"
    assert _contextSide(text, 4, 7, before=True) == "abc"
    assert _contextSide(text, 4, 7, before=False) == ""  # nothing after "def"


# ******************************************************************************
def testContextSideBudgetStopsAtWholeWords() -> None:
    """Accumulation stops at the budget; a word is never split or truncated."""
    text = "aaa bbb ccc ddd"  # "ccc" occupies [8, 11); prefix: "bbb" then "aaa"
    assert _contextSide(text, 8, 11, before=True, budget=3) == "bbb"  # nearest only
    assert _contextSide(text, 8, 11, before=True, budget=7) == "aaa bbb"  # both fit
    # A nearest word that alone exceeds the budget leaves the side empty.
    assert _contextSide(text, 8, 11, before=True, budget=2) == ""


# ******************************************************************************
def testContextSideDefaultBudgetIsTheModuleConstant() -> None:
    """The default budget is the module constant; a side never passes it."""
    assert _ContextCharBudget == 24
    text = "aa bb cc dd ee ff gg hh"  # "hh" occupies [21, 23)
    side = _contextSide(text, 21, 23, before=True)
    assert len(side) <= _ContextCharBudget
    # Whole words only: every token in the side is an intact source token.
    source = text.split(" ")
    assert all(token in source for token in side.split(" "))


# ******************************************************************************
def testContextAroundReadsThePhraseBlockLocally(app: QApplication) -> None:
    """``_contextAround`` snaps to word boundaries inside the span's block."""
    widget = PyRaya()
    widget.setPlainText("one two three four five")
    assert widget._contextAround(8, 13) == ("one two", "four five")


# ******************************************************************************
def testContextAroundStopsAtParagraphEdges(app: QApplication) -> None:
    """A word run cannot cross a block: the paragraph-edge side comes back empty."""
    widget = PyRaya()
    widget.setPlainText("first line\nsecond line")
    # "first" starts block 0: the prefix side is empty, the postfix is block-local.
    assert widget._contextAround(0, 5) == ("", "line")
    # "line" ends block 0: the postfix side is empty (block 1 is out of reach).
    assert widget._contextAround(6, 10) == ("first", "")


# ******************************************************************************
@pytest.mark.engine
def testProofreadDialogReceivesContextsPositionally(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``_runProofreadDialog`` passes one context snippet per candidate, in order."""
    widget = PyRaya()
    widget.setPlainText("کتاب خلمق قلم")  # "خلمق" unknown; "کتاب"/"قلم" its neighbours
    candidates = widget._proofreadCandidates()

    def gesture(dialog: ProofreadDialog) -> QDialog.DialogCode:
        # One context per phrase, positionally parallel to the candidates.
        assert len(dialog._contexts) == len(candidates)
        contextsByWord = {
            word: ctx for (_, _, word), ctx in zip(candidates, dialog._contexts, strict=True)
        }
        # The unknown word's snippet is its neighbouring words, in logical order.
        assert contextsByWord["خلمق"] == ("کتاب", "قلم")
        return QDialog.DialogCode.Rejected

    dialog = _openDialog(widget, gesture, monkeypatch)
    assert dialog is not None


# ******************************************************************************
@pytest.mark.engine
def testProofreadDialogIsNonModalAndDisablesTheEditor(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The dialog shows non-modally: PyRaya is disabled while the dialog is
    open (no interaction reaches the editor), the dialog itself stays
    enabled (it is parented to a sibling of the editor, not a child), and
    PyRaya is re-enabled when the dialog closes."""
    widget = PyRaya()
    widget.setPlainText("کتاب خلمق")
    captured: list[ProofreadDialog] = []

    def fakeShow(self: ProofreadDialog) -> None:
        captured.append(self)

    monkeypatch.setattr(ProofreadDialog, "show", fakeShow)
    widget.proofreadDocument()
    assert len(captured) == 1
    dialog = captured[0]
    # PyRaya is disabled while the dialog is open; the dialog stays enabled.
    assert widget.isEnabled() is False
    assert dialog.isEnabled() is True
    assert widget._activeProofreadDialog is dialog
    # The dialog is parented to the editor's parent (a sibling), not the editor.
    assert dialog.parent() is widget.parentWidget()
    # Closing the dialog restores PyRaya's pre-open enabled state.
    dialog.finished.emit(int(QDialog.DialogCode.Rejected))
    assert widget.isEnabled() is True
    assert widget._activeProofreadDialog is None


# ******************************************************************************
@pytest.mark.engine
def testProofreadDialogRestoresThePriorEnabledState(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A disabled widget that opens the dialog is restored to disabled when
    the dialog closes (the pre-open enabled state is preserved, not forced on).
    """
    widget = PyRaya()
    widget.setPlainText("کتاب خلمق")
    widget.setEnabled(False)
    captured: list[ProofreadDialog] = []

    def fakeShow(self: ProofreadDialog) -> None:
        captured.append(self)

    monkeypatch.setattr(ProofreadDialog, "show", fakeShow)
    widget._proofreadWord((5, 9, "خلمق"))
    assert len(captured) == 1
    dialog = captured[0]
    assert widget.isEnabled() is False  # already disabled before the open
    assert dialog.isEnabled() is True  # the dialog is still usable
    dialog.finished.emit(int(QDialog.DialogCode.Rejected))
    assert widget.isEnabled() is False  # restored to its prior state


# ******************************************************************************
@pytest.mark.engine
def testProofreadSecondOpenWhileOneIsActiveIsANoop(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Opening the proofread dialog while one is already open is a no-op:
    the second call does not replace the active dialog or disable twice."""
    widget = PyRaya()
    widget.setPlainText("کتاب خلمق")
    captured: list[ProofreadDialog] = []

    def fakeShow(self: ProofreadDialog) -> None:
        captured.append(self)

    monkeypatch.setattr(ProofreadDialog, "show", fakeShow)
    widget.proofreadDocument()
    assert len(captured) == 1
    first = captured[0]
    # A second trigger while the first dialog is open: no new dialog, the
    # active one is untouched, and the widget stays disabled exactly once.
    widget.proofreadDocument()
    assert len(captured) == 1
    assert widget._activeProofreadDialog is first
    assert widget.isEnabled() is False
    first.finished.emit(int(QDialog.DialogCode.Rejected))
    assert widget.isEnabled() is True


# ******************************************************************************
@pytest.mark.engine
def testProofreadDialogReceivesPositionsPositionally(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``_runProofreadDialog`` passes one one-based row:column per candidate."""
    widget = PyRaya()
    widget.setPlainText("کتاب خلمق\nقلم خلمق")
    candidates = widget._proofreadCandidates()
    assert [(start, end) for start, end, _ in candidates] == [(5, 9), (14, 18)]

    def gesture(dialog: ProofreadDialog) -> QDialog.DialogCode:
        assert dialog._positions == ["1:6", "2:5"]
        return QDialog.DialogCode.Rejected

    _openDialog(widget, gesture, monkeypatch)


# ******************************************************************************
@pytest.mark.engine
def testProofreadDialogPlacesCursorAtFirstPhraseAndFollowsNavigation(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Opening places the cursor on phrase 0; Prev/Next move it with the
    dialog, keeping it collapsed, visible, and the label in step; closing
    leaves the cursor on the phrase last shown."""
    widget = PyRaya()
    widget.resize(640, 300)
    widget.show()
    widget.setPlainText("کتاب خلمق\nقلم خلمق")
    _moveCursor(widget, 0)
    widget._deactivateOverlay()
    scrolled: list[int] = []
    monkeypatch.setattr(
        widget, "ensureCursorVisible", lambda: scrolled.append(widget.textCursor().position())
    )

    def gesture(dialog: ProofreadDialog) -> QDialog.DialogCode:
        cursor = widget.textCursor()
        assert cursor.position() == 5
        assert not cursor.hasSelection()
        label = _child(dialog, QLabel, "originalLabel")
        assert label.text() == "Original Text [1:6]"
        _child(dialog, QPushButton, "navNext").click()
        assert widget.textCursor().position() == 14
        assert not widget.textCursor().hasSelection()
        assert label.text() == "Original Text [2:5]"
        _child(dialog, QPushButton, "navPrev").click()
        assert widget.textCursor().position() == 5
        assert label.text() == "Original Text [1:6]"
        return QDialog.DialogCode.Rejected

    _openDialog(widget, gesture, monkeypatch)
    # 5, 14, 5 from the dialog navigation — the close moves nothing.
    assert scrolled == [5, 14, 5]
    assert widget.textCursor().position() == 5
    assert widget._overlayActive() is False


# ******************************************************************************
@pytest.mark.engine
def testProofreadDialogKeepsCursorOnTheShownPhraseAfterClose(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Closing without committing leaves the cursor where the dialog
    navigation left it — on the phrase being reviewed, not the pre-open spot."""
    widget = PyRaya()
    widget.setPlainText("کتاب خلمق\nقلم خلمق")
    _moveCursor(widget, 12)

    def gesture(dialog: ProofreadDialog) -> QDialog.DialogCode:
        _child(dialog, QPushButton, "navNext").click()
        assert widget.textCursor().position() == 14  # follows the phrase
        return QDialog.DialogCode.Rejected

    _openDialog(widget, gesture, monkeypatch)
    assert widget.textCursor().position() == 14
    assert not widget.textCursor().hasSelection()


# ******************************************************************************
@pytest.mark.engine
def testProofreadCommitKeepsCursorOnTheEditedPhraseStart(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The commit does not move the cursor: on the phrase being corrected it
    stays at the phrase's start (Qt's own tracking would drag it to the end
    of the replacement)."""
    widget = PyRaya()
    widget.setPlainText("کےمیں خلمق")
    _moveCursor(widget, 8)

    def gesture(dialog: ProofreadDialog) -> QDialog.DialogCode:
        assert widget.textCursor().position() == 0  # the word's start
        _child(dialog, QPushButton, "acceptButton").click()
        return QDialog.DialogCode.Accepted

    _openWordDialog(widget, (0, 5, "کےمیں"), gesture, monkeypatch)
    assert widget.toPlainText() == "کے میں خلمق"
    assert widget.textCursor().position() == 0
    assert not widget.textCursor().hasSelection()


# ******************************************************************************
@pytest.mark.engine
def testProofreadCommitKeepsCursorOnShownPhraseShiftedPastEarlierEdits(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A commit before the cursor shifts the cursor with the text, keeping it
    on the phrase the dialog was showing when it closed."""
    widget = PyRaya()
    widget.setPlainText("کےمیں خلمق")
    _moveCursor(widget, 9)

    def gesture(dialog: ProofreadDialog) -> QDialog.DialogCode:
        _child(dialog, QPushButton, "acceptButton").click()  # accept 0, advance to 1
        assert widget.textCursor().position() == 6  # phrase 1's start
        return QDialog.DialogCode.Accepted

    _openDialog(widget, gesture, monkeypatch)
    assert widget.toPlainText() == "کے میں خلمق"
    assert widget.textCursor().position() == 7  # phrase 1's start after the edit
    assert not widget.textCursor().hasSelection()


# ******************************************************************************
@pytest.mark.engine
def testProofreadCommitCursorMoveDoesNotActivateTheOverlay(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Re-positioning the cursor past the commits must not pop the overlay."""
    widget = PyRaya()
    widget.resize(640, 300)
    widget.show()
    widget.setPlainText("کےمیں خلمق")
    _moveCursor(widget, 8)
    widget._deactivateOverlay()
    widget._syncedOverlayInputs = (0, 0)

    def gesture(dialog: ProofreadDialog) -> QDialog.DialogCode:
        _child(dialog, QPushButton, "acceptButton").click()
        return QDialog.DialogCode.Accepted

    _openDialog(widget, gesture, monkeypatch)
    assert widget.toPlainText() == "کے میں خلمق"
    assert widget._overlayActive() is False


# ******************************************************************************
@pytest.mark.engine
def testProofreadDialogLeavesPreOpenSelectionCollapsed(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Opening the dialog collapses a pre-open selection onto the phrase being
    reviewed; closing leaves the cursor there (no restore)."""
    widget = PyRaya()
    widget.setPlainText("کتاب خلمق قلم")
    cursor = widget.textCursor()
    cursor.setPosition(0)
    cursor.setPosition(4, QTextCursor.MoveMode.KeepAnchor)
    widget.setTextCursor(cursor)

    def gesture(dialog: ProofreadDialog) -> QDialog.DialogCode:
        assert widget.textCursor().position() == 5
        assert not widget.textCursor().hasSelection()
        return QDialog.DialogCode.Rejected

    _openDialog(widget, gesture, monkeypatch)
    closed = widget.textCursor()
    assert closed.position() == 5
    assert not closed.hasSelection()


# ******************************************************************************
@pytest.mark.engine
def testProofreadWordDialogPlacesCursorOnTheWord(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The word trigger places the cursor on the word's start and closing
    leaves it there."""
    widget = PyRaya()
    widget.setPlainText("کتاب خلمق")
    _moveCursor(widget, 7)

    def gesture(dialog: ProofreadDialog) -> QDialog.DialogCode:
        assert widget.textCursor().position() == 5  # the word's start
        return QDialog.DialogCode.Rejected

    _openWordDialog(widget, (5, 9, "خلمق"), gesture, monkeypatch)
    assert widget.textCursor().position() == 5
