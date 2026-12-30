# ******************************************************************************
# Copyright (c) 2026, RoXimn. All rights reserved.
# ******************************************************************************
"""Tests for the host-facing error list and its invalidation signal.

``errorRuns()`` yields the spell-check error spans (unknown RomanUrdu word
runs) in document order, gated on active spell check and engine
availability. ``errorRunsInvalidated`` is a coarse invalidation signal —
it announces that the list may have changed, on document changes, on the
spell-check toggle, and on any mutation of any vocabulary the engine
consults (the qamoos default and the shared local one).

Runs headless via the offscreen Qt platform so no window is opened.
"""

import os
from collections.abc import Generator
from typing import cast

import pytest
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QApplication
from romanalfaz import DictionaryNotFoundError, Vocabulary
from shiboken6 import isValid

from pyraya import PyRaya, RegionType
from pyraya.roman_input import _sharedEngine


# ******************************************************************************
@pytest.fixture()
def app() -> Generator[QCoreApplication | QApplication]:
    """Provide a single offscreen QApplication for the tests."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    yield app
    app.quit()


# ******************************************************************************
def _insertAtEnd(widget: PyRaya, text: str) -> None:
    """Insert text at the end of the document through a text cursor."""
    cursor = widget.textCursor()
    cursor.movePosition(QTextCursor.MoveOperation.End)
    cursor.insertText(text)


# ******************************************************************************
@pytest.mark.engine
def testErrorRunsYieldsUnknownRomanUrduSpansInOrder(app: QApplication) -> None:
    """errorRuns is a generator of unknown RomanUrdu spans in document order.

    Known words are excluded, Native-tagged spans are exempt, and the
    returned object is an iterator rather than a materialized list.
    """
    widget = PyRaya()
    widget.setPlainText("کتاب خلمق کتابچہ خلمق")
    # Positions: کتاب 0-4, space 4, خلمق 5-9, space 9, کتابچہ 10-16,
    # space 16, خلمق 17-21. Tag the first کتابچہ Native: exempt.
    widget.setRegionType(RegionType.Native, 10, 16)
    runs = widget.errorRuns()
    assert not isinstance(runs, list)
    assert list(runs) == [(5, 9), (17, 21)]


# ******************************************************************************
@pytest.mark.engine
def testErrorRunsMatchesProofreadCandidateScan(app: QApplication) -> None:
    """The public error list agrees with the internal proofread candidate scan."""
    widget = PyRaya()
    widget.setPlainText("کتاب خلمق کتابچہ خلمق")
    widget.setRegionType(RegionType.Native, 10, 16)
    expected = [(start, end) for start, end, _ in widget._proofreadCandidates()]
    assert list(widget.errorRuns()) == expected


# ******************************************************************************
@pytest.mark.engine
def testErrorRunsEmptyWhenSpellCheckOff(app: QApplication) -> None:
    """The error list is gated to active spell check."""
    widget = PyRaya()
    widget.setPlainText("کتاب خلمق")
    assert list(widget.errorRuns()) == [(5, 9)]
    widget.setSpellCheckEnabled(False)
    assert list(widget.errorRuns()) == []
    widget.setSpellCheckEnabled(True)
    assert list(widget.errorRuns()) == [(5, 9)]


# ******************************************************************************
@pytest.mark.engine
def testErrorRunsEmptyWhenEngineUnavailable(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An unavailable engine yields no errors — never every word."""

    def _missing(self, vocabularies=None, includeBuiltIn=True):
        raise DictionaryNotFoundError("missing")

    class _Missing:
        __init__ = _missing

    monkeypatch.setattr("pyraya.roman_input.RomanAlfaz", _Missing)
    widget = PyRaya()
    widget.setPlainText("کتاب خلمق")
    assert list(widget.errorRuns()) == []


# ******************************************************************************
@pytest.mark.engine
def testErrorRunsIsLazyAndDefersEngineLoad(app: QApplication) -> None:
    """Calling errorRuns creates no engine until the generator is pulled."""
    widget = PyRaya()
    assert _sharedEngine._engine is None
    runs = widget.errorRuns()
    assert _sharedEngine._engine is None
    assert next(runs, None) is None
    assert _sharedEngine._engine is not None


# ******************************************************************************
@pytest.mark.engine
def testErrorRunsIsReadOnly(app: QApplication) -> None:
    """Iterating errorRuns touches no document state."""
    widget = PyRaya()
    widget.setPlainText("کتاب خلمق")
    revision = widget.document().revision()
    undoSteps = widget.document().availableUndoSteps()
    modified = widget.document().isModified()
    assert list(widget.errorRuns()) == [(5, 9)]
    assert widget.document().revision() == revision
    assert widget.document().availableUndoSteps() == undoSteps
    assert widget.document().isModified() is modified


# ******************************************************************************
@pytest.mark.engine
def testErrorRunsSupportsEarlyStopWalk(app: QApplication) -> None:
    """A host can walk the generator until the first span it wants."""
    widget = PyRaya()
    widget.setPlainText("خلمق کتاب خلمق")
    runs = cast("Generator[tuple[int, int]]", widget.errorRuns())
    assert next(runs) == (0, 4)
    runs.close()


# ******************************************************************************
@pytest.mark.engine
def testErrorRunsInvalidatedFiresOnTextEditsAndUndo(app: QApplication) -> None:
    """Typing, edits and their undo/redo fire the invalidation signal."""
    widget = PyRaya()
    widget.setPlainText("کتاب")
    seen: list[int] = []
    widget.errorRunsInvalidated.connect(lambda: seen.append(1))
    _insertAtEnd(widget, " خلمق")
    assert seen
    seen.clear()
    widget.undo()
    assert seen
    seen.clear()
    widget.redo()
    assert seen


# ******************************************************************************
@pytest.mark.engine
def testErrorRunsInvalidatedFiresOnSetPlainTextAndClear(app: QApplication) -> None:
    """Whole-document replacement and clear fire the invalidation signal once."""
    widget = PyRaya()
    seen: list[int] = []
    widget.errorRunsInvalidated.connect(lambda: seen.append(1))
    widget.setPlainText("کتاب خلمق")
    assert len(seen) == 1
    seen.clear()
    widget.clear()
    assert len(seen) == 1


# ******************************************************************************
@pytest.mark.engine
def testErrorRunsInvalidatedFiresOnRegionWritesAndUndo(app: QApplication) -> None:
    """Region tag writes and their undo/redo invalidate the error list."""
    widget = PyRaya()
    widget.setPlainText("کتاب خلمق")
    seen: list[int] = []
    widget.errorRunsInvalidated.connect(lambda: seen.append(1))
    widget.setRegionType(RegionType.Native, 0, 4)
    assert seen
    seen.clear()
    widget.undo()
    assert seen
    seen.clear()
    widget.redo()
    assert seen
    seen.clear()
    widget.clearRegions()
    assert seen


# ******************************************************************************
@pytest.mark.engine
def testErrorRunsInvalidatedFiresOnceOnSpellCheckToggle(app: QApplication) -> None:
    """The spell-check toggle fires the invalidation signal exactly once."""
    widget = PyRaya()
    widget.setPlainText("کتاب خلمق")
    seen: list[int] = []
    widget.errorRunsInvalidated.connect(lambda: seen.append(1))
    widget.setSpellCheckEnabled(False)
    assert len(seen) == 1
    seen.clear()
    widget.setSpellCheckEnabled(True)
    assert len(seen) == 1
    seen.clear()
    # A no-op toggle emits nothing.
    widget.setSpellCheckEnabled(True)
    assert seen == []


# ******************************************************************************
@pytest.mark.engine
def testErrorRunsInvalidatedFiresOnDirectLocalDictionaryMutation(
    app: QApplication,
) -> None:
    """A direct localDictionary mutation fires invalidation, not dictionaryChanged."""
    widget = PyRaya()
    widget.setPlainText("کتاب خلمق")
    seen: list[int] = []
    dictionarySeen: list[object] = []
    widget.errorRunsInvalidated.connect(lambda: seen.append(1))
    widget.dictionaryChanged.connect(dictionarySeen.append)
    assert list(widget.errorRuns()) == [(5, 9)]

    widget.localDictionary().add("خلمق")
    assert seen
    assert dictionarySeen == []
    assert list(widget.errorRuns()) == []


# ******************************************************************************
@pytest.mark.engine
def testErrorRunsInvalidatedFiresOnSetLocalDictionaryAndNewVocabulary(
    app: QApplication,
) -> None:
    """setLocalDictionary invalidates once, and the new vocabulary is hooked."""
    widget = PyRaya()
    widget.setPlainText("کتاب خلمق")
    seen: list[int] = []
    widget.errorRunsInvalidated.connect(lambda: seen.append(1))
    vocabulary = Vocabulary({"کتاب": 1})
    widget.setLocalDictionary(vocabulary)
    assert len(seen) == 1
    assert list(widget.errorRuns()) == [(5, 9)]
    seen.clear()
    vocabulary.add("خلمق")
    assert seen
    assert list(widget.errorRuns()) == []


# ******************************************************************************
@pytest.mark.engine
def testErrorRunsInvalidatedCoversQamoosDefaultVocabulary(app: QApplication) -> None:
    """Mutating the engine's qamoos default vocabulary also invalidates."""
    widget = PyRaya()
    widget.setPlainText("کتاب خلمق")
    assert list(widget.errorRuns()) == [(5, 9)]
    engine = _sharedEngine.engine()
    defaults = [
        vocabulary
        for vocabulary in engine.vocabularies
        if vocabulary is not widget.localDictionary()
    ]
    assert len(defaults) == 1
    seen: list[int] = []
    widget.errorRunsInvalidated.connect(lambda: seen.append(1))
    defaults[0].add("خلمق")
    assert seen
    assert list(widget.errorRuns()) == []


# ******************************************************************************
@pytest.mark.engine
def testErrorRunsInvalidatedFiresOnceOnLearn(app: QApplication) -> None:
    """Learning a word invalidates once and removes it from the error list."""
    widget = PyRaya()
    widget.setPlainText("کتاب خلمق")
    seen: list[int] = []
    widget.errorRunsInvalidated.connect(lambda: seen.append(1))
    widget._learnWord("خلمق")
    assert len(seen) == 1
    assert list(widget.errorRuns()) == []


# ******************************************************************************
@pytest.mark.engine
def testErrorRunsInvalidatedSuppressedWhileSpellCheckOff(app: QApplication) -> None:
    """Document and dictionary triggers stay silent while spell check is off."""
    widget = PyRaya()
    widget.setPlainText("کتاب خلمق")
    widget.setSpellCheckEnabled(False)
    seen: list[int] = []
    widget.errorRunsInvalidated.connect(lambda: seen.append(1))

    _insertAtEnd(widget, " خلمق")
    assert seen == []
    widget.localDictionary().add("خلمق")
    assert seen == []
    widget.setLocalDictionary(Vocabulary({"کتاب": 1}))
    assert seen == []

    # Re-enabling emits once, and the list reflects the live dictionary:
    # the appended second خلمق is unknown too.
    widget.setSpellCheckEnabled(True)
    assert len(seen) == 1
    assert list(widget.errorRuns()) == [(5, 9), (10, 14)]


# ******************************************************************************
@pytest.mark.engine
def testErrorRunsInvalidatedFansOutToEveryWidget(app: QApplication) -> None:
    """A shared dictionary mutation or swap invalidates every live widget."""
    first = PyRaya()
    second = PyRaya()
    first.setPlainText("کتاب خلمق")
    second.setPlainText("کتاب خلمق")
    seenFirst: list[int] = []
    seenSecond: list[int] = []
    first.errorRunsInvalidated.connect(lambda: seenFirst.append(1))
    second.errorRunsInvalidated.connect(lambda: seenSecond.append(1))

    first.localDictionary().add("خلمق")
    assert seenFirst
    assert seenSecond

    seenFirst.clear()
    seenSecond.clear()
    first.setLocalDictionary(Vocabulary())
    assert seenFirst
    assert seenSecond


# ******************************************************************************
@pytest.mark.engine
def testDeletedWidgetStopsReceivingInvalidation(app: QApplication) -> None:
    """A destroyed widget is disconnected from the shared vocabulary hook."""
    widget = PyRaya()
    widget.setPlainText("کتاب خلمق")
    vocabulary = widget.localDictionary()
    _sharedEngine.engine()
    widget.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert not isValid(widget)
    # Must not raise (the destroyed receiver was disconnected).
    vocabulary.add("خلمق")


# ******************************************************************************
@pytest.mark.engine
def testReplacedVocabularyIsDetachedFromHook(app: QApplication) -> None:
    """A vocabulary replaced out of the engine no longer invalidates widgets."""
    widget = PyRaya()
    widget.setPlainText("کتاب خلمق")
    oldVocabulary = widget.localDictionary()
    _sharedEngine.engine()
    seen: list[int] = []
    widget.errorRunsInvalidated.connect(lambda: seen.append(1))
    widget.setLocalDictionary(Vocabulary({"کتاب": 1}))
    seen.clear()
    oldVocabulary.add("خلمق")
    assert seen == []
