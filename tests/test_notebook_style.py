# ******************************************************************************
# Copyright (c) 2026, RoXimn. All rights reserved.
# ******************************************************************************
"""Tests for the fixed design-time editor styles (`EditorStyle`).

`EditorStyle.Plain` (the default) keeps the current simple themed
implementation; `EditorStyle.Notebook` paints homogenized parchment paper
across the viewport and gutter, one rule per visual line, notebook ink on
the primary highlighter rule, and the gutter border as the vertical margin
rule. Runs headless via the offscreen Qt platform.
"""

import os
from collections.abc import Generator
from dataclasses import replace
from pathlib import Path
from typing import cast

import pytest
from PySide6.QtCore import QCoreApplication, QPoint
from PySide6.QtGui import (
    QColor,
    QImage,
    QPainter,
    QPalette,
    QTextCharFormat,
    QTextDocument,
)
from PySide6.QtWidgets import QApplication

import pyraya
from pyraya import EditorStyle, GutterArea, PyRaya, PyRayaHighlighter, RegionType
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
def _darkPalette() -> QPalette:
    """The standard Fusion dark palette."""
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
def _processEvents() -> None:
    """Let Qt settle layout and pending signals."""
    QCoreApplication.processEvents()


# ******************************************************************************
def _show(widget: PyRaya, width: int = 900, height: int = 600) -> None:
    """Resize, show and settle a widget without the roman-input overlay."""
    widget.setRomanInputEnabled(False)
    widget.resize(width, height)
    widget.show()
    _processEvents()


# ******************************************************************************
def _render(widget: PyRaya) -> QImage:
    """Grab the viewport's rendered image."""
    _processEvents()
    return widget.viewport().grab().toImage()


# ******************************************************************************
def _render_gutter(gutter: GutterArea) -> QImage:
    """Render the gutter into a widget-local image."""
    _processEvents()
    image = QImage(gutter.size(), QImage.Format.Format_ARGB32)
    image.fill(QColor(0, 0, 0, 0))
    painter = QPainter(image)
    gutter.render(painter, QPoint(0, 0))
    painter.end()
    return image


# ******************************************************************************
def _near(actual: QColor, expected: QColor, tolerance: int = 25) -> bool:
    """Whether two colours match channel-wise within a tolerance."""
    return (
        abs(actual.red() - expected.red()) <= tolerance
        and abs(actual.green() - expected.green()) <= tolerance
        and abs(actual.blue() - expected.blue()) <= tolerance
    )


# ******************************************************************************
def _layoutForegrounds(widget: PyRaya) -> list[tuple[int, int, QColor | None]]:
    """The per-character layout foreground ranges of a widget's document."""
    ranges: list[tuple[int, int, QColor | None]] = []
    block = widget.document().begin()
    while block.isValid():
        base = block.position()
        for r in block.layout().formats():
            rformat = cast(QTextCharFormat, r.format)
            fg = (
                rformat.foreground().color()
                if rformat.hasProperty(QTextCharFormat.Property.ForegroundBrush)
                else None
            )
            ranges.append(
                (
                    base + cast(int, r.start),
                    base + cast(int, r.start) + cast(int, r.length),
                    fg,
                )
            )
        block = block.next()
    return ranges


# ******************************************************************************
def _baseline_y(widget: PyRaya, block: object, line: object) -> int:
    """The viewport-coordinate baseline row of a layout line."""
    geometry = widget.blockBoundingGeometry(block)  # type: ignore[arg-type]
    top = geometry.translated(widget.contentOffset()).top()
    return int(round(top + line.y() + line.ascent()))  # type: ignore[attr-defined]


# ******************************************************************************
def _gutter_baseline_y(widget: PyRaya, gutter: GutterArea, block: object, line: object) -> int:
    """The gutter-local row of a layout line's baseline (mapped via geometry)."""
    viewport_origin = gutter.mapFrom(widget, widget.viewport().mapTo(widget, QPoint(0, 0))).y()
    return _baseline_y(widget, block, line) + viewport_origin


# ******************************************************************************
def _blend(first: QColor, second: QColor) -> QColor:
    """The 50/50 blend of two colours (the antialiased 1 px edge pixel)."""
    return QColor(
        (first.red() + second.red()) // 2,
        (first.green() + second.green()) // 2,
        (first.blue() + second.blue()) // 2,
    )


# ******************************************************************************
def _imageHasColor(image: QImage, color: QColor, tolerance: int = 4) -> bool:
    """Whether any pixel in the image is near the colour."""
    for y in range(image.height()):
        for x in range(image.width()):
            if _near(QColor(image.pixel(x, y)), color, tolerance):
                return True
    return False


# ******************************************************************************
def testEditorStyleEnumHasExactMembersAndPlainIsDefault(app: QApplication) -> None:
    """The style enum has Plain (default) and Notebook; a style always exists."""
    assert list(EditorStyle) == [EditorStyle.Plain, EditorStyle.Notebook]
    widget = PyRaya()
    assert widget.editorStyle() is EditorStyle.Plain
    widget.setEditorStyle(EditorStyle.Notebook)
    assert widget.editorStyle() is EditorStyle.Notebook
    widget.setEditorStyle(EditorStyle.Plain)
    assert widget.editorStyle() is EditorStyle.Plain


# ******************************************************************************
def testSetEditorStyleRejectsNonEnumValues(app: QApplication) -> None:
    """setEditorStyle accepts only EditorStyle members."""
    widget = PyRaya()
    with pytest.raises(TypeError):
        widget.setEditorStyle("Notebook")  # type: ignore[arg-type]


# ******************************************************************************
def testEditorStyleIsExportedFromPackage(app: QApplication) -> None:
    """The public package exports EditorStyle."""
    assert "EditorStyle" in pyraya.__all__
    assert pyraya.EditorStyle is EditorStyle


# ******************************************************************************
def testNotebookTokensMatchTheAgreedTables(app: QApplication) -> None:
    """Light and dark notebook tokens match the agreed colour/table values."""
    light = LightStop.notebook
    assert light.paper == QColor("#F5F1E8")
    assert light.ink == QColor("#2C2825")
    assert light.rule == QColor("#DFD8C8")
    assert light.marginRule == QColor("#D97E75")
    assert light.paperTexture == "parchment-light.jpeg"

    dark = DarkStop.notebook
    assert dark.paper == QColor("#1E1B18")
    assert dark.ink == QColor("#EAE4D7")
    assert dark.rule == QColor("#322D28")
    assert dark.marginRule == QColor("#8C4743")
    assert dark.paperTexture == "parchment-dark.jpeg"


# ******************************************************************************
def testNotebookTextureResourcesShipWithThePackage(app: QApplication) -> None:
    """Both approved textures live beside the package modules and load."""
    package_dir = Path(pyraya.__file__).parent
    light_path = package_dir / "parchment-light.jpeg"
    dark_path = package_dir / "parchment-dark.jpeg"
    assert light_path.is_file()
    assert dark_path.is_file()
    for path, expected in (
        (light_path, LightStop.notebook.paper),
        (dark_path, DarkStop.notebook.paper),
    ):
        image = QImage(str(path))
        assert not image.isNull()
        assert image.width() == 1024 and image.height() == 1024
        # Sampling average is close to the page colour.
        total_r = total_g = total_b = total = 0
        for y in range(0, image.height(), 16):
            for x in range(0, image.width(), 16):
                c = QColor(image.pixel(x, y))
                total_r += c.red()
                total_g += c.green()
                total_b += c.blue()
                total += 1
        avg = QColor(total_r // total, total_g // total, total_b // total)
        assert _near(avg, expected, tolerance=8)


# ******************************************************************************
def testPlainStyleIsUnchangedAndNotebookSwitchesBackCleanly(app: QApplication) -> None:
    """Switching to Notebook and back to Plain reproduces the original painting."""
    widget = PyRaya()
    widget.setSpellCheckEnabled(False)
    widget.setPlainText("کلام")
    _show(widget)
    before = _render(widget)

    widget.setEditorStyle(EditorStyle.Notebook)
    _processEvents()
    notebook = _render(widget)
    assert notebook != before

    widget.setEditorStyle(EditorStyle.Plain)
    _processEvents()
    after = _render(widget)
    assert after == before


# ******************************************************************************
def testPrimaryInkFollowsNotebookStyleAndStop(app: QApplication) -> None:
    """Notebook ink inks the primary rule; Plain keeps the stop ink."""
    widget = PyRaya()
    widget.setSpellCheckEnabled(False)
    widget.setPlainText("کلام")
    _show(widget)
    for start, _end, fg in _layoutForegrounds(widget):
        if start < 4:
            assert fg == LightStop.ink

    widget.setEditorStyle(EditorStyle.Notebook)
    _processEvents()
    for start, _end, fg in _layoutForegrounds(widget):
        if start < 4:
            assert fg == LightStop.notebook.ink

    widget.setPalette(_darkPalette())
    _processEvents()
    for start, _end, fg in _layoutForegrounds(widget):
        if start < 4:
            assert fg == DarkStop.notebook.ink

    widget.setEditorStyle(EditorStyle.Plain)
    _processEvents()
    for start, _end, fg in _layoutForegrounds(widget):
        if start < 4:
            assert fg == DarkStop.ink


# ******************************************************************************
def testNonPrimarySyntaxRulesKeepStopColoursInNotebookStyle(app: QApplication) -> None:
    """Notebook ink applies only to the primary rule; Latin keeps its stop value."""
    widget = PyRaya()
    widget.setSpellCheckEnabled(False)
    widget.setPlainText("abc")
    widget.setEditorStyle(EditorStyle.Notebook)
    _show(widget)
    for start, _end, fg in _layoutForegrounds(widget):
        if start < 3:
            assert fg == LightStop.latin


# ******************************************************************************
def testStandaloneHighlighterSupportsNotebookStyle(app: QApplication) -> None:
    """A standalone highlighter defaults to Plain and retheme can switch style."""
    document = QTextDocument()
    document.setPlainText("کلام")
    highlighter = PyRayaHighlighter(document)
    assert highlighter.tokens == LightStop
    changed = highlighter.retheme(QApplication.palette(), EditorStyle.Notebook)
    assert changed is True
    assert not highlighter.retheme(QApplication.palette(), EditorStyle.Notebook)


# ******************************************************************************
def testNotebookPaperCoversWholeViewportIncludingBelowLastLine(app: QApplication) -> None:
    """The light texture fills the viewport, including the empty area below text."""
    widget = PyRaya()
    widget.setSpellCheckEnabled(False)
    widget.setPlainText("ایک")
    widget.setEditorStyle(EditorStyle.Notebook)
    _show(widget, 900, 600)
    image = _render(widget)
    # Bottoms-left region lies below the single text line and away from RTL text.
    sample = image.copy(10, 500, 120, 80)
    colors: set[int] = set()
    for y in range(sample.height()):
        for x in range(sample.width()):
            pixel = QColor(sample.pixel(x, y))
            colors.add(pixel.rgb())
            assert _near(pixel, LightStop.notebook.paper, tolerance=30)
    assert len(colors) > 1, "textured paper should not be a single flat colour"


# ******************************************************************************
def testNotebookDarkPaletteUsesDarkTextureAndTokens(app: QApplication) -> None:
    """A dark palette paints dark textured paper, dark rules and dark ink."""
    widget = PyRaya()
    widget.setSpellCheckEnabled(False)
    widget.setPlainText("کلام")
    widget.setEditorStyle(EditorStyle.Notebook)
    widget.setPalette(_darkPalette())
    _show(widget)
    image = _render(widget)
    sample = image.copy(10, 400, 100, 80)
    for y in range(sample.height()):
        for x in range(sample.width()):
            assert _near(QColor(sample.pixel(x, y)), DarkStop.notebook.paper, tolerance=30)
    for start, _end, fg in _layoutForegrounds(widget):
        if start < 4:
            assert fg == DarkStop.notebook.ink


# ******************************************************************************
def testBlankOrMissingTextureFallsBackToPageColour(app: QApplication, monkeypatch) -> None:
    """A stop with no texture (or a missing one) paints the flat page colour."""
    fake = replace(LightStop, notebook=replace(LightStop.notebook, paperTexture=None))
    monkeypatch.setattr("pyraya.pyraya_widget.resolveTheme", lambda palette: fake)
    widget = PyRaya()
    widget.setSpellCheckEnabled(False)
    widget.setPlainText("ایک")
    widget.setEditorStyle(EditorStyle.Notebook)
    _show(widget, 600, 400)
    image = _render(widget)
    assert QColor(image.pixel(10, 350)) == LightStop.notebook.paper

    fake_missing = replace(
        LightStop, notebook=replace(LightStop.notebook, paperTexture="does-not-exist.jpeg")
    )
    monkeypatch.setattr("pyraya.pyraya_widget.resolveTheme", lambda palette: fake_missing)
    image = _render(widget)
    assert QColor(image.pixel(10, 350)) == LightStop.notebook.paper


# ******************************************************************************
def testHorizontalRulesSitAtEveryVisualLineBaseline(app: QApplication) -> None:
    """One 1 px rule per visual line (wrapped lines included), in rule colour."""
    widget = PyRaya()
    widget.setSpellCheckEnabled(False)
    # A narrow viewport forces the long block to wrap onto several visual lines.
    widget.setPlainText("کلام کلام کلام کلام کلام کلام کلام کلام\nدوسرا")
    widget.setEditorStyle(EditorStyle.Notebook)
    _show(widget, 220, 500)
    # Isolate the rule layer: the current-line wash tints the caret's line
    # over the rule (its own contract is pinned in the extra-selection
    # tests), so clear it here to check pure rule geometry and colour.
    widget.setExtraSelections([])
    image = _render(widget)
    rule = LightStop.notebook.rule

    block = widget.document().firstBlock()
    lineCount = 0
    while block.isValid():
        layout = block.layout()
        for index in range(layout.lineCount()):
            line = layout.lineAt(index)
            lineCount += 1
            y = _baseline_y(widget, block, line)
            if 0 <= y < image.height():
                pixel = QColor(image.pixel(4, y))
                assert pixel == rule, f"missing rule at line {lineCount} row {y}: {pixel.name()}"
        block = block.next()
    assert lineCount > 2, "the first block must wrap to multiple lines"

    # No rules below the last block.
    last = widget.document().lastBlock()
    lastLine = last.layout().lineAt(last.layout().lineCount() - 1)
    lastY = _baseline_y(widget, last, lastLine)
    for y in range(lastY + 12, image.height()):
        assert QColor(image.pixel(4, y)) != rule


# ******************************************************************************
def testGutterInNotebookSharesPaperRulesAndMarginBorder(app: QApplication) -> None:
    """The gutter paints paper, the same rule rows, and the margin-rule border."""
    widget = PyRaya()
    widget.setSpellCheckEnabled(False)
    widget.setPlainText("پہلا\nدوسرا\nتیسرا")
    widget.setEditorStyle(EditorStyle.Notebook)
    widget.setGutterEnabled(True)
    _show(widget)
    gutter = widget.findChild(GutterArea)
    assert gutter is not None
    image = _render_gutter(gutter)
    paper = LightStop.notebook.paper
    rule = LightStop.notebook.rule

    # Paper-ish background in an empty row band (not a rule row).
    block = widget.document().firstBlock()
    line = block.layout().lineAt(0)
    y0 = _gutter_baseline_y(widget, gutter, block, line)
    # Rule row present across the gutter at the viewport's baseline.
    x = image.width() // 2
    for offset in range(0, widget.document().blockCount()):
        b = widget.document().findBlockByNumber(offset)
        line = b.layout().lineAt(0)
        y = _gutter_baseline_y(widget, gutter, b, line)
        assert QColor(image.pixel(x, y)) == rule, f"gutter rule missing for block {offset}"
    # Background away from numbers/rules is paper-toned, not the plain gutter colour.
    assert _near(QColor(image.pixel(image.width() - 1, y0 - 6)), paper, tolerance=30)
    assert QColor(image.pixel(image.width() - 1, y0 - 6)) != LightStop.gutterBackground
    # The left-edge border paints in the margin-rule colour (the 1 px
    # antialiased edge blends it halfway with the adjacent paper pixel).
    background = QColor(image.pixel(1, y0 - 6))
    border = QColor(image.pixel(0, y0 - 6))
    assert _near(border, _blend(background, LightStop.notebook.marginRule), tolerance=3)


# ******************************************************************************
def testPlainGutterKeepsItsExistingColours(app: QApplication) -> None:
    """In Plain style the gutter keeps its stop background and border tokens."""
    widget = PyRaya()
    widget.setSpellCheckEnabled(False)
    widget.setPlainText("ایک")
    widget.setGutterEnabled(True)
    _show(widget)
    gutter = widget.findChild(GutterArea)
    assert gutter is not None
    image = _render_gutter(gutter)
    block = widget.document().firstBlock()
    line = block.layout().lineAt(0)
    y = _gutter_baseline_y(widget, gutter, block, line) - 6
    assert QColor(image.pixel(image.width() - 1, y)) == LightStop.gutterBackground
    expectedBorder = _blend(LightStop.gutterBackground, LightStop.gutterBorder)
    assert _near(QColor(image.pixel(0, y)), expectedBorder, tolerance=3)


# ******************************************************************************
def testGutterOffMeansNoVerticalMarginRule(app: QApplication) -> None:
    """With the gutter off, no margin-rule colour paints in the viewport."""
    widget = PyRaya()
    widget.setSpellCheckEnabled(False)
    widget.setPlainText("کلام")
    widget.setEditorStyle(EditorStyle.Notebook)
    widget.setGutterEnabled(False)
    _show(widget, 500, 300)
    image = _render(widget)
    assert not _imageHasColor(image, LightStop.notebook.marginRule, tolerance=6)


# ******************************************************************************
def testPaletteFlipWhileNotebookIsActiveRethemesEverything(app: QApplication) -> None:
    """A palette change under Notebook swaps paper, rules and gutter border."""
    widget = PyRaya()
    widget.setSpellCheckEnabled(False)
    widget.setPlainText("کلام")
    widget.setEditorStyle(EditorStyle.Notebook)
    widget.setGutterEnabled(True)
    _show(widget, 500, 300)
    gutter = widget.findChild(GutterArea)
    assert gutter is not None

    widget.setPalette(_darkPalette())
    _processEvents()
    image = _render(widget)
    sample = image.copy(5, 200, 60, 40)
    for yy in range(sample.height()):
        for xx in range(sample.width()):
            assert _near(QColor(sample.pixel(xx, yy)), DarkStop.notebook.paper, tolerance=30)
    gutterImage = _render_gutter(gutter)
    block = widget.document().firstBlock()
    y = _gutter_baseline_y(widget, gutter, block, block.layout().lineAt(0))
    border = QColor(gutterImage.pixel(0, y - 6))
    assert _near(border, _blend(DarkStop.notebook.paper, DarkStop.notebook.marginRule), tolerance=8)


# ******************************************************************************
def testStyleSwitchIsViewOnlyAndNoOpDoesNothing(app: QApplication) -> None:
    """Style switching records no undo step, does not modify, emits nothing."""
    widget = PyRaya()
    widget.setSpellCheckEnabled(False)
    widget.setPlainText("کلام")
    _show(widget)
    fired: list[object] = []
    widget.regionsChanged.connect(lambda: fired.append(True))
    document = widget.document()

    # A no-op style call is completely inert, even revision-wise.
    revision = document.revision()
    widget.setEditorStyle(EditorStyle.Plain)
    assert document.revision() == revision

    widget.setEditorStyle(EditorStyle.Notebook)
    assert document.availableUndoSteps() == 0
    assert not document.isModified()
    assert not fired
    widget.setEditorStyle(EditorStyle.Plain)
    assert document.availableUndoSteps() == 0
    assert not document.isModified()
    assert not fired


# ******************************************************************************
def testRegionWashOffSurvivesStyleSwitchAndReturns(app: QApplication) -> None:
    """A style re-highlight while the wash is off paints no backgrounds;
    enabling it afterwards restores the current tint."""
    widget = PyRaya()
    widget.setPlainText("کلام")
    widget.setRegionWashEnabled(False)
    widget.setEditorStyle(EditorStyle.Notebook)
    block = widget.document().begin()
    while block.isValid():
        for r in block.layout().formats():
            rformat = cast(QTextCharFormat, r.format)
            assert not rformat.hasProperty(QTextCharFormat.Property.BackgroundBrush)
        block = block.next()

    widget.setRegionWashEnabled(True)
    tint = widget.regionColors()[RegionType.RomanUrdu]
    block = widget.document().begin()
    found = False
    while block.isValid():
        for r in block.layout().formats():
            rformat = cast(QTextCharFormat, r.format)
            if rformat.hasProperty(QTextCharFormat.Property.BackgroundBrush):
                found = True
                assert rformat.background().color() == tint
        block = block.next()
    assert found


# ******************************************************************************
def testCurrentLineHighlightRendersAcrossStyles(app: QApplication) -> None:
    """The extra selection visibly changes the viewport in Plain and Notebook."""
    widget = PyRaya()
    widget.setSpellCheckEnabled(False)
    widget.setPlainText("کلام\nسلام\nدنیا")
    _show(widget)
    cursor = widget.textCursor()
    cursor.setPosition(6)
    widget.setTextCursor(cursor)
    _processEvents()
    highlighted = _render(widget)

    for style in (EditorStyle.Plain, EditorStyle.Notebook):
        widget.setEditorStyle(style)
        _processEvents()
        withHighlight = _render(widget)
        saved = widget.extraSelections()
        widget.setExtraSelections([])
        _processEvents()
        withoutHighlight = _render(widget)
        widget.setExtraSelections(saved)
        _processEvents()
        assert withHighlight != withoutHighlight
        assert withHighlight != highlighted or style is EditorStyle.Plain


# ******************************************************************************
def testHighlighterPrimaryInkMatchesTokensOnBothStops(app: QApplication) -> None:
    """Standalone highlighter's primary rule follows Plain/Notebook ink."""
    document = QTextDocument()
    document.setPlainText("کلام")
    highlighter = PyRayaHighlighter(document)
    plain_color = highlighter.rules[0][1].foreground().color()
    assert plain_color == LightStop.ink
    highlighter.retheme(QApplication.palette(), EditorStyle.Notebook)
    assert highlighter.rules[0][1].foreground().color() == LightStop.notebook.ink


# ******************************************************************************
def testNotebookRulesAreDrawnBeneathGlyphs(app: QApplication) -> None:
    """Rules paint before the text so glyphs stay visible on top."""
    widget = PyRaya()
    widget.setSpellCheckEnabled(False)
    widget.setPlainText("کلام")
    widget.setEditorStyle(EditorStyle.Notebook)
    _show(widget, 500, 300)
    image = _render(widget)
    # Somewhere in the document there must be non-paper, non-rule ink pixels.
    rule = LightStop.notebook.rule
    foundInk = False
    for y in range(image.height()):
        for x in range(image.width()):
            c = QColor(image.pixel(x, y))
            if not _near(c, LightStop.notebook.paper, tolerance=30) and c != rule:
                foundInk = True
                break
        if foundInk:
            break
    assert foundInk, "text glyphs should remain visible over the notebook paper"
