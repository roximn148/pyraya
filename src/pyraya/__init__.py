# ******************************************************************************
# Copyright (c) 2026, RoXimn. All rights reserved.
# ******************************************************************************
"""PyRaya: a reusable, self-contained Qt (PySide6) text editor widget for Urdu.

Drop-in component for Urdu/Nastaliq text in Qt applications — currently PySide6 only.
"""

import sys

from PySide6.QtGui import QColor, QFont, QKeySequence, QPalette, QShortcut, QTextCursor
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QHBoxLayout,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)
from romanalfaz.engine import Suggestion

from .gutter import DigitSet, GutterArea
from .proofread_dialog import ProofreadDialog, ProofreadHost, SuggestionOption
from .proofread_host import EngineProofreadHost
from .pyraya_widget import (
    DefaultFontSize,
    EscDoubleTapInterval,
    PyRaya,
    PyRayaFonts,
    PyRayaHighlighter,
    SpellCheckUnderlineColor,
    wordRuns,
)
from .regions import (
    RegionColors,
    RegionKindProperty,
    RegionSubstitutions,
    RegionType,
    SeedRegionKind,
    TextRegion,
    resolveRegionKind,
    substituteChar,
    substituteText,
)
from .roman_input import (
    AddWordDialog,
    ArabicScriptRanges,
    ArabicScriptSeparators,
    ArabicScriptWordChars,
    MaxVisibleRows,
    OverlayLayoutSpacing,
    RomanInputEngine,
    RomanLineEdit,
    RomanOverlay,
    SuggestionList,
    SuggestionListMargin,
)
from .theme import EditorStyle
from .wrapping import (
    DefaultWrapPairs,
    WrapPair,
    WrapPairs,
)

__all__ = [
    "PyRaya",
    "PyRayaHighlighter",
    "PyRayaFonts",
    "DefaultFontSize",
    "EditorStyle",
    "EscDoubleTapInterval",
    "RegionColors",
    "RegionType",
    "TextRegion",
    "SeedRegionKind",
    "RegionKindProperty",
    "RegionSubstitutions",
    "resolveRegionKind",
    "substituteChar",
    "substituteText",
    "WrapPair",
    "WrapPairs",
    "DefaultWrapPairs",
    "wordRuns",
    "RomanInputEngine",
    "RomanOverlay",
    "ArabicScriptRanges",
    "ArabicScriptSeparators",
    "ArabicScriptWordChars",
    "SpellCheckUnderlineColor",
    "Suggestion",
    "SuggestionList",
    "RomanLineEdit",
    "MaxVisibleRows",
    "OverlayLayoutSpacing",
    "SuggestionListMargin",
    "AddWordDialog",
    "ProofreadDialog",
    "ProofreadHost",
    "SuggestionOption",
    "EngineProofreadHost",
    "DigitSet",
    "GutterArea",
    "main",
]


# ******************************************************************************
def _darkDemoPalette() -> QPalette:
    """The standard Fusion dark palette for the demo's light/dark toggle."""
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
#: The demo window's bottom font-button row: ``(family, point size)`` pairs.
#: Each button calls :meth:`PyRaya.setFont` with its font, exercising the
#: dynamic font path (reflow, overlay metrics and placement, gutter) live.
_DemoFonts: tuple[tuple[str, int], ...] = (
    ("Arial", 12),
    ("Jalebi Mono", 14),
    ("Calibri", 10),
)


# ******************************************************************************
def _buildDemoWindow(app: QApplication) -> tuple[QWidget, PyRaya]:
    """Build the demo window: the editor plus the bottom font-button row.

    The editor is not top-level: it sits in a plain :class:`QWidget` window
    whose layout stacks the editor above a horizontal row of one button per
    :data:`_DemoFonts` entry. Each button applies its font through
    :meth:`PyRaya.setFont` — the single editor-font pathway — so a click
    reflows the document, repoints the overlay and (with no gutter override)
    the gutter, and repaints them. A font the platform does not have is
    simply rejected by ``setFont`` (which returns ``False``); the buttons
    carry no rejection feedback.

    A spacer separates the font buttons from a Save / Load pair at the right
    end of the row. Save writes the document — text and region tags — to a
    JSON file chosen with a file dialog via :meth:`PyRaya.toJson`; Load reads
    a JSON file and restores it through :meth:`PyRaya.setJson`. A failed
    write or an unreadable / malformed file is reported in a message box and
    leaves the document untouched.

    The window also carries the demo shortcuts: Ctrl+D toggles the light and
    dark palettes (the widget's document and overlay colours follow the
    effective palette), Ctrl+L toggles the line-number gutter, Ctrl+T cycles
    through the fixed editor styles, Ctrl+W toggles the region background
    wash, F6 toggles word wrap (``WidgetWidth`` <-> ``NoWrap``), F7
    toggles visible whitespace, and F3 / F4 move the cursor to the
    previous / next spell-check error (walking :meth:`PyRaya.errorRuns`
    lazily, wrapping at the document ends, scrolling to the landing
    cursor, and printing the error's bounds and text to stdout).

    Args:
        app: The running :class:`QApplication`; the theme toggle swaps its
            palette.

    Returns:
        The top-level demo window and the :class:`PyRaya` editor inside it.
    """
    light = app.palette()
    dark = _darkDemoPalette()
    editor = PyRaya()
    demoFont = editor.font()
    demoFont.setPointSizeF(24.0)
    editor.setFont(demoFont)

    toggle = QShortcut(QKeySequence("Ctrl+D"), editor)

    def _toggleTheme() -> None:
        app.setPalette(dark if app.palette() == light else light)

    toggle.activated.connect(_toggleTheme)
    gutterToggle = QShortcut(QKeySequence("Ctrl+L"), editor)

    def _toggleGutter() -> None:
        editor.setGutterEnabled(not editor.isGutterEnabled())

    gutterToggle.activated.connect(_toggleGutter)
    styleCycle = QShortcut(QKeySequence("Ctrl+T"), editor)

    def _cycleStyle() -> None:
        styles = list(EditorStyle)
        editor.setEditorStyle(styles[(styles.index(editor.editorStyle()) + 1) % len(styles)])

    styleCycle.activated.connect(_cycleStyle)
    washToggle = QShortcut(QKeySequence("Ctrl+W"), editor)

    def _toggleWash() -> None:
        editor.setRegionWashEnabled(not editor.isRegionWashEnabled())

    washToggle.activated.connect(_toggleWash)
    wrapToggle = QShortcut(QKeySequence("F6"), editor)

    def _toggleWrap() -> None:
        editor.setLineWrapEnabled(not editor.isLineWrapEnabled())

    wrapToggle.activated.connect(_toggleWrap)
    whitespaceToggle = QShortcut(QKeySequence("F7"), editor)

    def _toggleWhitespace() -> None:
        editor.setShowWhitespace(not editor.isShowWhitespace())

    whitespaceToggle.activated.connect(_toggleWhitespace)

    def _landOnError(start: int, end: int) -> None:
        cursor = editor.textCursor()
        cursor.setPosition(start)
        editor.setTextCursor(cursor)
        editor.ensureCursorVisible()
        valueCursor = QTextCursor(editor.document())
        valueCursor.setPosition(start)
        valueCursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        value = valueCursor.selectedText()
        try:
            print(f"error {start}..{end}: {value}")
        except UnicodeEncodeError:
            escaped = value.encode("unicode_escape").decode("ascii")
            print(f"error {start}..{end}: {escaped}")

    nextError = QShortcut(QKeySequence("F4"), editor)

    def _goToNextError() -> None:
        position = editor.textCursor().position()
        for start, end in editor.errorRuns():
            if start > position:
                _landOnError(start, end)
                return
        for start, end in editor.errorRuns():
            _landOnError(start, end)
            return
        print("no next error")

    nextError.activated.connect(_goToNextError)
    previousError = QShortcut(QKeySequence("F3"), editor)

    def _goToPreviousError() -> None:
        position = editor.textCursor().position()
        found: tuple[int, int] | None = None
        for start, end in editor.errorRuns():
            if end > position:
                break
            found = (start, end)
        if found is None:
            for start, end in editor.errorRuns():
                found = (start, end)
        if found is None:
            print("no previous error")
            return
        _landOnError(*found)

    previousError.activated.connect(_goToPreviousError)

    def _fontButton(family: str, size: int) -> QPushButton:
        button = QPushButton(f"{family} {size}")
        button.clicked.connect(lambda: editor.setFont(QFont(family, size)))
        return button

    buttonRow = QHBoxLayout()
    for family, size in _DemoFonts:
        buttonRow.addWidget(_fontButton(family, size))

    window = QWidget()
    layout = QVBoxLayout(window)
    layout.addWidget(editor)
    layout.addLayout(buttonRow)

    # Save / Load persist the document (text + region tags) as a version-1
    # JSON snapshot via :meth:`PyRaya.toJson` / :meth:`PyRaya.setJson`. A
    # file dialog picks the path; a failed write or an unreadable / malformed
    # file is reported in a message box and leaves the document untouched.
    def _saveDocument() -> None:
        chosen = QFileDialog.getSaveFileName(window, "Save Document", "", "JSON Files (*.json)")
        # PySide6 returns (path, filter); tolerate a bare path too.
        path = chosen[0] if isinstance(chosen, tuple) else chosen
        if not path:
            return
        if not path.lower().endswith(".json"):
            path += ".json"
        try:
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(editor.toJson())
        except OSError as exc:
            QMessageBox.warning(window, "Save Failed", str(exc))

    def _loadDocument() -> None:
        chosen = QFileDialog.getOpenFileName(window, "Load Document", "", "JSON Files (*.json)")
        path = chosen[0] if isinstance(chosen, tuple) else chosen
        if not path:
            return
        try:
            with open(path, encoding="utf-8") as handle:
                data = handle.read()
            editor.setJson(data)
        except (OSError, ValueError, TypeError) as exc:
            QMessageBox.warning(window, "Load Failed", str(exc))

    buttonRow.addStretch(1)
    saveButton = QPushButton("Save")
    saveButton.clicked.connect(_saveDocument)
    buttonRow.addWidget(saveButton)
    loadButton = QPushButton("Load")
    loadButton.clicked.connect(_loadDocument)
    buttonRow.addWidget(loadButton)

    window.resize(1000, 700)
    return window, editor


# ******************************************************************************
def main() -> None:
    """Run the PyRaya demo application.

    Creates a :class:`QApplication`, shows the demo window built by
    :func:`_buildDemoWindow`, and enters the Qt event loop. The window holds
    the editor above a bottom row of three font buttons (``Arial 12``,
    ``Jalebi Mono 14``, ``Calibri 10``): each click calls
    :meth:`PyRaya.setFont` with its font, so the dynamic font path — reflow,
    overlay metrics and placement, gutter — can be exercised live. A spacer
    separates them from a Save / Load pair that persists and restores the
    document as a JSON file. Ctrl+D
    toggles the light and dark palettes: the widget's document and overlay
    colours follow the effective palette, so the toggle repaints them live.
    Ctrl+L toggles the line-number gutter; Ctrl+T cycles through the fixed
    editor styles; Ctrl+W toggles the region background wash; F6 toggles
    word wrap; F7 toggles visible whitespace; F3 and F4 move to the
    previous and next spell-check error, printing each error's bounds and
    text to stdout.
    """
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    window, _editor = _buildDemoWindow(app)
    window.show()
    sys.exit(app.exec())


# ******************************************************************************
if __name__ == "__main__":
    main()


# ******************************************************************************
