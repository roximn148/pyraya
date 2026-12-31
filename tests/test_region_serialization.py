# ******************************************************************************
# Copyright (c) 2026, RoXimn. All rights reserved.
# ******************************************************************************
"""Tests for PyRaya document JSON serialization (toJson / setJson).

Runs headless via the offscreen Qt platform so no window is opened.
"""

import json
import os
from collections.abc import Generator
from typing import cast

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtGui import QColor, QKeyEvent, QTextCharFormat
from PySide6.QtWidgets import QApplication

from pyraya import PyRaya, RegionType, TextRegion


# ******************************************************************************
@pytest.fixture()
def app() -> Generator[QCoreApplication | QApplication]:
    """Provide a single offscreen QApplication for the tests."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    yield app
    app.quit()


# ******************************************************************************
def _regionsOf(payload: str) -> dict[str, object]:
    """The ``regions`` block of a snapshot, parsed from JSON."""
    parsed = cast(dict[str, object], json.loads(payload))
    return cast(dict[str, object], parsed["regions"])


# ******************************************************************************
def _snapshot(text: str, regions: dict[str, object]) -> str:
    """A snapshot JSON string with the given text and region block."""
    return json.dumps({"version": 1, "text": text, "regions": regions})


# ******************************************************************************
def testToJsonEmptyDocument(app: QApplication) -> None:  # noqa: ARG001
    """An empty document serializes to an empty region block with no kind."""
    widget = PyRaya()
    assert json.loads(widget.toJson()) == {
        "version": 1,
        "text": "",
        "regions": {"docCharCount": 0, "starts": []},
    }


# ******************************************************************************
def testToJsonUntaggedTextSerializesAsSeedKind(app: QApplication) -> None:
    """Untagged text is serialized with the seed kind, covering the whole
    text."""
    widget = PyRaya()
    widget.setPlainText("hello world")
    assert json.loads(widget.toJson()) == {
        "version": 1,
        "text": "hello world",
        "regions": {"docCharCount": 11, "kind": "RomanUrdu", "starts": [0]},
    }


# ******************************************************************************
def testToJsonEmitsMergedAlternatingSpans(app: QApplication) -> None:
    """Adjacent same-kind tags merge; the spans start at 0 and alternate."""
    widget = PyRaya()
    widget.setPlainText("abcdef")
    widget.setRegionType(RegionType.Native, 2, 4)
    widget.setRegionType(RegionType.Native, 4, 5)
    widget.setRegionType(RegionType.Native, 1, 2)
    assert json.loads(widget.toJson())["regions"] == {
        "docCharCount": 6,
        "kind": "RomanUrdu",
        "starts": [0, 1, 5],
    }


# ******************************************************************************
def testToJsonIsViewOnly(app: QApplication) -> None:
    """Serialization writes nothing: no undo step, revision bump, modified
    flag, or regionsChanged."""
    widget = PyRaya()
    widget.setPlainText("abc")
    widget.setRegionType(RegionType.Native, 0, 1)
    widget.document().setModified(False)
    revision = widget.document().revision()
    undoSteps = widget.document().availableUndoSteps()
    fired: list[bool] = []
    widget.regionsChanged.connect(lambda: fired.append(True))
    widget.toJson()
    assert widget.document().revision() == revision
    assert widget.document().availableUndoSteps() == undoSteps
    assert widget.document().isModified() is False
    assert fired == []


# ******************************************************************************
def testToJsonStoredSeedTagAndUntaggedSerializeAlike(app: QApplication) -> None:
    """A stored tag equal to the seed and untagged text serialize identically."""
    untagged = PyRaya()
    untagged.setPlainText("abcd")
    tagged = PyRaya()
    tagged.setPlainText("abcd")
    tagged.setRegionType(RegionType.RomanUrdu, 0, 4)
    assert json.loads(untagged.toJson()) == json.loads(tagged.toJson())


# ******************************************************************************
def testSetJsonRoundTripsTextAndRegions(app: QApplication) -> None:
    """A snapshot restores the text and the resolved region spans."""
    source = PyRaya()
    source.setPlainText("hello world")
    source.setRegionType(RegionType.Native, 0, 5)
    payload = source.toJson()

    target = PyRaya()
    target.setJson(payload)
    assert target.toPlainText() == "hello world"
    assert target.regions() == [
        TextRegion(0, 5, RegionType.Native),
        TextRegion(5, 11, RegionType.RomanUrdu),
    ]
    assert json.loads(target.toJson()) == json.loads(payload)


# ******************************************************************************
def testSetJsonWritesExplicitTagsForEverySpan(app: QApplication) -> None:
    """Restore writes an explicit stored tag over every span, including
    seed-kind spans."""
    widget = PyRaya()
    widget.setPlainText("hello")
    widget.setRegionType(RegionType.Native, 0, 2)
    payload = widget.toJson()

    restored = PyRaya()
    restored.setJson(payload)
    fired: list[bool] = []
    restored.regionsChanged.connect(lambda: fired.append(True))
    restored.clearRegions()
    assert fired == [True]
    assert restored.regions() == [TextRegion(0, 5, RegionType.RomanUrdu)]
    restored.undo()
    assert restored.regions() == [
        TextRegion(0, 2, RegionType.Native),
        TextRegion(2, 5, RegionType.RomanUrdu),
    ]


# ******************************************************************************
def testSetJsonOntoUntaggedTextWritesExplicitTags(app: QApplication) -> None:
    """A snapshot whose resolved view matches untagged text is not a no-op:
    the explicit tags are written."""
    widget = PyRaya()
    widget.setPlainText("abcd")
    fired: list[bool] = []
    widget.regionsChanged.connect(lambda: fired.append(True))
    widget.setJson(_snapshot("abcd", {"docCharCount": 4, "kind": "RomanUrdu", "starts": [0]}))
    assert fired == [True]
    # The stored tags exist now, so clearRegions has something to remove.
    cleared: list[bool] = []
    widget.regionsChanged.connect(lambda: cleared.append(True))
    widget.clearRegions()
    assert cleared == [True]


# ******************************************************************************
def testSetJsonLeavesPristineDocument(app: QApplication) -> None:
    """Loading replaces the document: no undo history and not modified."""
    widget = PyRaya()
    widget.setPlainText("old")
    widget.setRegionType(RegionType.Native, 0, 1)
    assert widget.document().isModified() is True
    widget.setJson(_snapshot("new", {"docCharCount": 3, "kind": "RomanUrdu", "starts": [0]}))
    assert widget.toPlainText() == "new"
    assert widget.document().isModified() is False
    assert widget.document().availableUndoSteps() == 0
    widget.undo()
    assert widget.toPlainText() == "new"


# ******************************************************************************
def testSetJsonEmitsRegionsChangedOnce(app: QApplication) -> None:
    """A changed load emits regionsChanged exactly once."""
    source = PyRaya()
    source.setPlainText("abc")
    source.setRegionType(RegionType.Native, 0, 1)
    target = PyRaya()
    fired: list[bool] = []
    target.regionsChanged.connect(lambda: fired.append(True))
    target.setJson(source.toJson())
    assert fired == [True]


# ******************************************************************************
def testSetJsonIdenticalLoadIsNoop(app: QApplication) -> None:
    """Loading the same snapshot again writes nothing and emits nothing."""
    source = PyRaya()
    source.setPlainText("abc")
    source.setRegionType(RegionType.Native, 0, 1)
    payload = source.toJson()
    target = PyRaya()
    target.setJson(payload)
    revision = target.document().revision()
    fired: list[bool] = []
    target.regionsChanged.connect(lambda: fired.append(True))
    target.setJson(payload)
    assert fired == []
    assert target.document().revision() == revision
    assert target.document().availableUndoSteps() == 0
    assert target.document().isModified() is False


# ******************************************************************************
def testSetJsonAlternatesKindsFromTheFirstSpan(app: QApplication) -> None:
    """The ``kind`` field names the span at offset 0; kinds alternate after
    it."""
    payload = _snapshot("abcdef", {"docCharCount": 6, "kind": "Native", "starts": [0, 2, 4]})
    widget = PyRaya()
    widget.setJson(payload)
    assert widget.regions() == [
        TextRegion(0, 2, RegionType.Native),
        TextRegion(2, 4, RegionType.RomanUrdu),
        TextRegion(4, 6, RegionType.Native),
    ]
    assert json.loads(widget.toJson()) == json.loads(payload)


# ******************************************************************************
def testSetJsonRoundTripsMultiBlockTextAndSpansAcrossNewlines(
    app: QApplication,
) -> None:
    """Spans crossing block separators survive the round trip."""
    source = PyRaya()
    source.setPlainText("abc\ndef")
    source.setRegionType(RegionType.Native, 1, 5)
    payload = source.toJson()
    target = PyRaya()
    target.setJson(payload)
    assert target.toPlainText() == "abc\ndef"
    assert target.regions() == [
        TextRegion(0, 1, RegionType.RomanUrdu),
        TextRegion(1, 5, RegionType.Native),
        TextRegion(5, 7, RegionType.RomanUrdu),
    ]
    assert json.loads(target.toJson()) == json.loads(payload)


# ******************************************************************************
def testSetJsonCountsUtf16CodeUnits(app: QApplication) -> None:
    """``docCharCount`` and ``starts`` are UTF-16 code-unit offsets."""
    widget = PyRaya()
    widget.setPlainText("a\U0001f600b")
    assert _regionsOf(widget.toJson())["docCharCount"] == 4
    widget.setRegionType(RegionType.Native, 0, 1)
    payload = widget.toJson()
    target = PyRaya()
    target.setJson(payload)
    assert target.toPlainText() == "a\U0001f600b"
    assert target.regions() == [
        TextRegion(0, 1, RegionType.Native),
        TextRegion(1, 4, RegionType.RomanUrdu),
    ]


# ******************************************************************************
def testSetJsonRehighlightsRestoredTags(app: QApplication) -> None:
    """The restored tags' tint is painted immediately after the load."""
    widget = PyRaya()
    widget.setPlainText("plain")
    widget.setJson(_snapshot("abcd", {"docCharCount": 4, "kind": "Native", "starts": [0, 2]}))
    wash = widget.regionColors()[RegionType.RomanUrdu]
    ranges: list[tuple[int, int, QColor | None]] = []
    block = widget.document().begin()
    while block.isValid():
        base = block.position()
        for r in block.layout().formats():
            rformat = cast(QTextCharFormat, r.format)
            bg = (
                rformat.background().color()
                if rformat.hasProperty(QTextCharFormat.Property.BackgroundBrush)
                else None
            )
            ranges.append(
                (
                    base + cast(int, r.start),
                    base + cast(int, r.start) + cast(int, r.length),
                    bg,
                )
            )
        block = block.next()
    assert ranges
    for start, end, bg in ranges:
        if end <= 2:
            assert bg is None
        elif start >= 2:
            assert bg == wash


# ******************************************************************************
@pytest.mark.engine
def testSetJsonDismissesActiveOverlay(app: QApplication) -> None:
    """Loading dismisses an active roman-input overlay, as setPlainText does."""
    widget = PyRaya()
    widget.show()
    QCoreApplication.sendEvent(
        widget,
        QKeyEvent(
            QEvent.Type.KeyPress,
            Qt.Key.Key_K,
            Qt.KeyboardModifier.NoModifier,
            "k",
        ),
    )
    overlay = widget._overlay
    assert overlay is not None and overlay.isVisible()
    widget.setJson(_snapshot("xyz", {"docCharCount": 3, "kind": "RomanUrdu", "starts": [0]}))
    assert widget._overlay is None or not widget._overlay.isVisible()


# ******************************************************************************
def testSetJsonRejectsNonString(app: QApplication) -> None:
    """A non-string payload raises TypeError and leaves the document alone."""
    widget = PyRaya()
    widget.setPlainText("keep")
    for bad in (None, 1, 1.5, b"{}", {}, []):
        with pytest.raises(TypeError):
            widget.setJson(cast(str, bad))
    assert widget.toPlainText() == "keep"


# ******************************************************************************
_BASE_REGIONS: dict[str, object] = {
    "docCharCount": 4,
    "kind": "RomanUrdu",
    "starts": [0],
}

_INVALID_PAYLOADS: list[object] = [
    "not json",
    "[]",
    "{}",
    json.dumps({"version": 1, "text": "abcd"}),
    json.dumps(
        {
            "version": 1,
            "text": "abcd",
            "regions": _BASE_REGIONS,
            "extra": 1,
        }
    ),
    json.dumps({"version": 2, "text": "abcd", "regions": _BASE_REGIONS}),
    json.dumps({"version": "1", "text": "abcd", "regions": _BASE_REGIONS}),
    json.dumps({"version": True, "text": "abcd", "regions": _BASE_REGIONS}),
    json.dumps({"version": 1, "text": 5, "regions": _BASE_REGIONS}),
    json.dumps({"version": 1, "text": "abcd", "regions": []}),
    _snapshot("abcd", {**_BASE_REGIONS, "extra": 1}),
    _snapshot("abcd", {"docCharCount": 4, "starts": [0]}),
    _snapshot("abcd", {"docCharCount": 4, "kind": "RomanUrdu"}),
    _snapshot("abcd", {"kind": "RomanUrdu", "starts": [0]}),
    _snapshot("abcd", {**_BASE_REGIONS, "docCharCount": 5}),
    _snapshot("a", {"docCharCount": True, "kind": "RomanUrdu", "starts": [0]}),
    _snapshot("abcd", {**_BASE_REGIONS, "kind": "Unknown"}),
    _snapshot("abcd", {**_BASE_REGIONS, "kind": 1}),
    _snapshot("abcd", {**_BASE_REGIONS, "starts": []}),
    _snapshot("abcd", {**_BASE_REGIONS, "starts": 0}),
    _snapshot("abcd", {**_BASE_REGIONS, "starts": [1]}),
    _snapshot("abcd", {**_BASE_REGIONS, "starts": [0, 0]}),
    _snapshot("abcd", {**_BASE_REGIONS, "starts": [0, 2, 1]}),
    _snapshot("abcd", {**_BASE_REGIONS, "starts": [0, 4]}),
    _snapshot("abcd", {**_BASE_REGIONS, "starts": [False, True]}),
    _snapshot("abcd", {**_BASE_REGIONS, "starts": [0.0]}),
    _snapshot("", {"docCharCount": 0, "kind": "RomanUrdu", "starts": []}),
    _snapshot("", {"docCharCount": 0, "starts": [0]}),
    _snapshot("", {"docCharCount": 1, "starts": []}),
    _snapshot("abcd", {"docCharCount": 0, "starts": []}),
    _snapshot(
        "a\U0001f600b",
        {"docCharCount": 3, "kind": "RomanUrdu", "starts": [0]},
    ),
]


# ******************************************************************************
@pytest.mark.parametrize("payload", _INVALID_PAYLOADS)
def testSetJsonRejectsInvalidPayloadsWithoutTouchingDocument(
    app: QApplication, payload: object
) -> None:
    """Every malformed snapshot raises ValueError and changes nothing."""
    widget = PyRaya()
    widget.setPlainText("keep me")
    widget.setRegionType(RegionType.Native, 0, 4)
    widget.document().setModified(False)
    revision = widget.document().revision()
    undoSteps = widget.document().availableUndoSteps()
    fired: list[bool] = []
    widget.regionsChanged.connect(lambda: fired.append(True))
    with pytest.raises(ValueError):
        widget.setJson(cast(str, payload))
    assert widget.toPlainText() == "keep me"
    assert widget.regions() == [
        TextRegion(0, 4, RegionType.Native),
        TextRegion(4, 7, RegionType.RomanUrdu),
    ]
    assert widget.document().revision() == revision
    assert widget.document().availableUndoSteps() == undoSteps
    assert widget.document().isModified() is False
    assert fired == []
