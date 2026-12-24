# ******************************************************************************
# Copyright (c) 2026, RoXimn. All rights reserved.
# ******************************************************************************
"""Tests for the font subsystem: editor font propagation and gutter override."""

import logging
import os
from collections.abc import Generator

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtGui import QFont, QFontDatabase, QFontMetrics, QKeyEvent
from PySide6.QtWidgets import QApplication, QDialog, QWidget

from pyraya import AddWordDialog, DefaultFontSize, PyRaya, PyRayaFonts, RegionType


# ******************************************************************************
@pytest.fixture()
def app() -> Generator[QCoreApplication | QApplication]:
    """Provide a single offscreen QApplication for the tests."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    yield app
    app.quit()


# ******************************************************************************
def _sizedFont(base: QFont, size: float) -> QFont:
    """A copy of ``base`` with a different point size."""
    font = QFont(base)
    font.setPointSizeF(size)
    return font


# ******************************************************************************
def _moveCursor(widget: PyRaya, position: int) -> None:
    """Place the widget's text cursor at ``position``."""
    cursor = widget.textCursor()
    cursor.setPosition(position)
    widget.setTextCursor(cursor)
    QCoreApplication.processEvents()


# ******************************************************************************
def _sendKey(widget: QWidget, key: Qt.Key, text: str = "") -> None:
    """Send a key-press event to a widget."""
    QCoreApplication.sendEvent(
        widget,
        QKeyEvent(QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier, text),
    )


# ******************************************************************************
def testConstructorAppliesHostFontOnce(app: QApplication, monkeypatch) -> None:
    """A constructor font is applied through one internal apply, no default."""
    calls: list[float] = []
    original = PyRaya._applyEditorFont

    def spy(self: PyRaya, font: QFont) -> None:
        calls.append(font.pointSizeF())
        original(self, font)

    monkeypatch.setattr(PyRaya, "_applyEditorFont", spy)
    hostFont = QFont()
    hostFont.setFamilies(["Host One", "Host Two"])
    hostFont.setPointSizeF(17.5)
    hostFont.setWeight(QFont.Weight.DemiBold)
    hostFont.setItalic(True)

    widget = PyRaya(font=hostFont)

    assert calls == [17.5]
    assert widget.font().families() == ["Host One", "Host Two"]
    assert widget.font().pointSizeF() == 17.5
    assert widget.font().weight() == QFont.Weight.DemiBold
    assert widget.font().italic() is True


# ******************************************************************************
def testConstructorDefaultFontUsesPyRayaStack(app: QApplication) -> None:
    """Without a host font the constructor builds the default PyRaya font."""
    widget = PyRaya()
    assert widget.font().families() == [PyRayaFonts[0], "Noto Sans"]
    assert widget.font().pointSizeF() == DefaultFontSize
    assert widget.font().weight() == QFont.Weight.Normal


# ******************************************************************************
def testConstructorGutterFontOverride(app: QApplication) -> None:
    """A constructor gutter font is an override independent of the editor font."""
    hostFont = _sizedFont(QFont(), 18.0)
    override = _sizedFont(QFont(), 11.0)
    widget = PyRaya(font=hostFont, gutterFont=override)

    assert widget.gutterFont().pointSizeF() == 11.0
    override.setPointSizeF(40.0)
    assert widget.gutterFont().pointSizeF() == 11.0
    assert widget.setFont(_sizedFont(hostFont, 24.0)) is True
    assert widget.gutterFont().pointSizeF() == 11.0


# ******************************************************************************
def testConstructorGutterFontDefaultsToEditorFont(app: QApplication) -> None:
    """No constructor gutter font follows the editor font."""
    hostFont = _sizedFont(QFont(), 18.0)
    widget = PyRaya(font=hostFont)
    assert widget.gutterFont().pointSizeF() == 18.0
    assert widget.setFont(_sizedFont(hostFont, 26.0)) is True
    assert widget.gutterFont().pointSizeF() == 26.0


# ******************************************************************************
def testConstructorRejectsUninstalledAndInvalidFonts(app: QApplication, monkeypatch) -> None:
    """Explicit constructor fonts use the same validation gate as setFont."""
    monkeypatch.setattr(QFontDatabase, "families", staticmethod(lambda: ["Arial"]))
    with pytest.raises(ValueError):
        PyRaya(font=QFont("MissingFontXYZ", 12))
    with pytest.raises(ValueError):
        PyRaya(gutterFont=QFont("MissingFontXYZ", 12))
    with pytest.raises(ValueError):
        PyRaya(font=QFont(""))


# ******************************************************************************
def testConstructorFontArgumentsAreKeywordOnly(app: QApplication) -> None:
    """The font arguments cannot be passed positionally."""
    with pytest.raises(TypeError):
        PyRaya(None, QFont())  # pyrefly: ignore [bad-argument-count]
    with pytest.raises(TypeError):
        PyRaya(None, None, QFont())  # pyrefly: ignore [bad-argument-count]


# ******************************************************************************
@pytest.mark.engine
def testSetFontValidatesAndRejectsBeforeStateChange(app: QApplication, monkeypatch) -> None:
    """An invalid or uninstalled font is rejected without touching any state."""
    monkeypatch.setattr(QFontDatabase, "families", staticmethod(lambda: ["Arial"]))
    widget = PyRaya()
    widget.resize(640, 480)
    widget.show()
    widget.setPlainText("hello خوش world")
    widget.setRegionType(RegionType.RomanUrdu, 6, 9)
    _moveCursor(widget, 7)
    assert widget._overlay is not None and widget._overlay.isVisible()
    assert widget.setFont(QFont("Arial", 16)) is True
    widget.setGutterEnabled(True)
    QCoreApplication.processEvents()
    widget.document().setModified(False)

    before = widget.font().pointSizeF()
    beforeGutter = widget.gutterFont().pointSizeF()
    beforeWidth = widget.viewportMargins().right()
    beforeRevision = widget.document().revision()
    beforeUndo = widget.document().availableUndoSteps()
    beforeOverlayFont = widget._overlay.lineEdit().font().pointSizeF()
    emissions: list[int] = []
    widget.regionsChanged.connect(lambda: emissions.append(1))

    assert widget.setFont(QFont("MissingFontXYZ", 30)) is False

    assert widget.font().pointSizeF() == before
    assert widget.document().defaultFont().pointSizeF() == before
    assert widget.gutterFont().pointSizeF() == beforeGutter
    assert widget.viewportMargins().right() == beforeWidth
    assert widget._overlay.lineEdit().font().pointSizeF() == beforeOverlayFont
    assert widget.document().revision() == beforeRevision
    assert widget.document().availableUndoSteps() == beforeUndo
    assert widget.document().isModified() is False
    assert emissions == []


# ******************************************************************************
def testSetFontRejectsNonFontValues(app: QApplication) -> None:
    """A string or sequence is rejected instead of reaching QFont internals."""
    widget = PyRaya()
    before = widget.font().pointSizeF()
    assert widget.setFont("Arial") is False  # pyrefly: ignore [bad-argument-type]
    assert widget.setFont(["Arial"]) is False  # pyrefly: ignore [bad-argument-type]
    assert widget.font().pointSizeF() == before


# ******************************************************************************
def testSetFontAcceptsMultiFamilyWithOneInstalled(app: QApplication, monkeypatch) -> None:
    """A multi-family font is accepted when at least one family is installed."""
    monkeypatch.setattr(QFontDatabase, "families", staticmethod(lambda: ["Arial"]))
    widget = PyRaya()
    font = QFont()
    font.setFamilies(["MissingFontXYZ", "Arial"])
    font.setPointSizeF(19.0)
    assert widget.setFont(font) is True
    assert widget.font().families() == ["MissingFontXYZ", "Arial"]


# ******************************************************************************
@pytest.mark.engine
def testSetFontPropagatesToOverlayAndReplacesIt(app: QApplication) -> None:
    """An accepted editor font updates the overlay, list metrics, and placement."""
    widget = PyRaya()
    widget.resize(700, 500)
    widget.show()
    widget.setPlainText("hello خوش world")
    widget.setRegionType(RegionType.RomanUrdu, 6, 9)
    _moveCursor(widget, 7)
    overlay = widget._overlay
    assert overlay is not None and overlay.isVisible()
    lineEdit = overlay.lineEdit()
    suggestionList = overlay.suggestionList()
    oldRowHeight = suggestionList.rowHeight()
    oldListHint = suggestionList.sizeHint()
    newFont = _sizedFont(widget.font(), widget.font().pointSizeF() + 12.0)
    newFont.setWeight(QFont.Weight.DemiBold)
    newFont.setItalic(True)
    revision = widget.document().revision()
    undoSteps = widget.document().availableUndoSteps()
    widget.document().setModified(False)
    emissions: list[int] = []
    widget.regionsChanged.connect(lambda: emissions.append(1))

    assert widget.setFont(newFont) is True

    assert widget.font().families() == newFont.families()
    assert widget.font().pointSizeF() == newFont.pointSizeF()
    assert widget.font().weight() == QFont.Weight.DemiBold
    assert widget.font().italic() is True
    assert widget.document().defaultFont().pointSizeF() == newFont.pointSizeF()
    assert overlay.font().pointSizeF() == newFont.pointSizeF()
    assert lineEdit.font().pointSizeF() == newFont.pointSizeF()
    assert suggestionList.font().pointSizeF() == newFont.pointSizeF()
    expectedRowHeight = QFontMetrics(newFont).height() + 6
    assert suggestionList.rowHeight() == expectedRowHeight
    assert suggestionList.rowHeight() > oldRowHeight
    assert suggestionList.sizeHint().height() > oldListHint.height()
    assert lineEdit.sizeHint().width() > 0
    wordRect = widget._wordRect(6, 9)
    assert overlay.geometry().right() == wordRect.right()
    assert overlay.geometry().top() == wordRect.top()
    assert widget.document().revision() == revision
    assert widget.document().availableUndoSteps() == undoSteps
    assert widget.document().isModified() is False
    assert emissions == []


# ******************************************************************************
@pytest.mark.engine
def testSetFontRecomputesSeededOverlayBaseline(app: QApplication) -> None:
    """A seeded overlay recomputes its four-character baseline on font change."""
    widget = PyRaya()
    widget.resize(800, 600)
    widget.show()
    widget.setPlainText("hello world ")
    widget.setRegionType(RegionType.RomanUrdu, 6, 12)
    _moveCursor(widget, 11)
    _sendKey(widget, Qt.Key.Key_D, "d")
    overlay = widget._overlay
    assert overlay is not None and overlay.isVisible()
    assert widget._activeWord is None
    oldBaseline = widget._minOverlayWidth
    assert oldBaseline > 0
    newFont = _sizedFont(widget.font(), widget.font().pointSizeF() + 14.0)

    assert widget.setFont(newFont) is True

    expectedBaseline = 4 * overlay.lineEdit().fontMetrics().averageCharWidth()
    assert widget._minOverlayWidth == expectedBaseline
    assert expectedBaseline > oldBaseline
    assert overlay.width() == max(overlay.sizeHint().width(), expectedBaseline)
    rightX, top = widget._cursorAnchor(11)
    assert overlay.geometry().right() == rightX - 1
    lineTop = overlay.lineEdit().mapTo(widget.viewport(), overlay.lineEdit().rect().topLeft()).y()
    assert lineTop == top


# ******************************************************************************
def testSetFontWarnsOnlyOnExternalFontChange(app: QApplication, caplog) -> None:
    """Internal font applies are quiet; an external FontChange logs guidance."""
    widget = PyRaya()
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="pyraya.pyraya_widget"):
        assert widget.setFont(_sizedFont(widget.font(), 18.0)) is True
    assert caplog.records == []

    beforeSize = widget.font().pointSizeF()
    with caplog.at_level(logging.WARNING, logger="pyraya.pyraya_widget"):
        QCoreApplication.sendEvent(widget, QEvent(QEvent.Type.FontChange))
    assert len(caplog.records) == 1
    assert "PyRaya.setFont" in caplog.text
    assert widget.font().pointSizeF() == beforeSize


# ******************************************************************************
def testParentAndApplicationFontsDoNotPropagate(app: QApplication) -> None:
    """PyRaya keeps its explicit font: parent/application fonts do not reach it."""
    parent = QWidget()
    widget = PyRaya(parent)
    initialSize = widget.font().pointSizeF()
    parentFont = QFont(parent.font())
    parentFont.setPointSizeF(initialSize + 10.0)
    parent.setFont(parentFont)
    assert widget.font().pointSizeF() == initialSize

    oldAppFont = QFont(app.font())
    try:
        appFont = QFont(oldAppFont)
        appFont.setPointSizeF(initialSize + 12.0)
        app.setFont(appFont)
        assert widget.font().pointSizeF() == initialSize
    finally:
        app.setFont(oldAppFont)


# ******************************************************************************
def testLearnDialogGetsTheEditorFontAtCreation(app: QApplication, monkeypatch) -> None:
    """The built-in learn dialog's content surfaces take the editor font at
    creation — the widget pushes it (the dialog is parentless, so it cannot
    capture the editor font itself); the chrome keeps the app font."""
    widget = PyRaya()
    assert widget.setFont(_sizedFont(widget.font(), 26.0)) is True
    captured: list[AddWordDialog] = []

    def fakeExec(self: AddWordDialog) -> int:
        captured.append(self)
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(AddWordDialog, "exec", fakeExec)

    assert widget._learnDialog("khos") is None

    dialog = captured[0]
    app_size = QApplication.font().pointSizeF()
    # The content surfaces (the word field, the roman preview) carry the
    # editor font (26), pushed at creation.
    assert dialog._field.font().pointSizeF() == 26.0
    assert dialog._preview.font().pointSizeF() == 26.0
    # The chrome (the OK/Cancel box) keeps the app font — the dialog's base.
    assert dialog._buttons.font().pointSizeF() == app_size


# ******************************************************************************
def testOpenLearnDialogFollowsALiveFontChange(app: QApplication, monkeypatch) -> None:
    """A font change while the learn dialog is open reaches the open dialog's
    content surfaces; the chrome (and the dialog's base) keep the app font."""
    widget = PyRaya()
    captured: list[AddWordDialog] = []

    def fakeExec(self: AddWordDialog) -> int:
        captured.append(self)
        # The host changes the editor font while the modal loop runs.
        assert widget.setFont(_sizedFont(widget.font(), 40.0)) is True
        app_size = QApplication.font().pointSizeF()
        # The content surfaces follow the editor font (40) through the push.
        assert self._field.font().pointSizeF() == 40.0
        # The dialog's base (the chrome's source) keeps the app font.
        assert self.font().pointSizeF() == app_size
        assert self._buttons.font().pointSizeF() == app_size
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(AddWordDialog, "exec", fakeExec)

    assert widget._learnDialog("khos") is None

    dialog = captured[0]
    assert dialog._field.font().pointSizeF() == 40.0
