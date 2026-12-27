# ******************************************************************************
# Copyright (c) 2026, RoXimn. All rights reserved.
# ******************************************************************************
"""Shared Notebook-style painting helpers.

The Notebook style's paper is painted by the editor viewport and the
gutter strip from the same stop tokens: a packaged texture tile (anchored
to the document's content offset) when the stop names one, else the flat
page colour. Loaded tiles are cached per texture name and device pixel
ratio so repaints never re-read the image files.
"""

from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QPointF, QRect
from PySide6.QtGui import QBrush, QPainter, QPixmap, QTextBlock, QTextLine

from .theme import ThemeTokens

if TYPE_CHECKING:
    from .pyraya_widget import PyRaya

#: Loaded texture tiles, keyed by ``(file name, device pixel ratio)``.
_TextureCache: dict[tuple[str, float], QPixmap | None] = {}


# ******************************************************************************
def paperPixmap(name: str | None, devicePixelRatio: float) -> QPixmap | None:
    """Load (or reuse) the packaged paper texture tile.

    Args:
        name: The texture file name beside the package modules, or None.
        devicePixelRatio: The target device pixel ratio the tile is drawn
            for; the tile is kept at device-pixel scale.

    Returns:
        The cached pixmap, or None when no texture is named or the file
        cannot be loaded (the caller falls back to the page colour).
    """
    if not name:
        return None
    key = (name, devicePixelRatio)
    if key not in _TextureCache:
        path = Path(__file__).with_name(name)
        pixmap = QPixmap(str(path)) if path.is_file() else None
        if pixmap is not None and not pixmap.isNull() and devicePixelRatio != 1.0:
            pixmap.setDevicePixelRatio(devicePixelRatio)
        _TextureCache[key] = pixmap
    return _TextureCache[key]


# ******************************************************************************
def lineBaseline(editor: "PyRaya", block: QTextBlock, line: QTextLine) -> float:
    """The baseline of a visual line in viewport coordinates.

    The single source of the Notebook rule row: both the viewport paint
    and the gutter paint call this helper and round only after their
    coordinate conversion, so the two halves always land on the same
    screen row (no per-widget truncation or hard-coded shift).

    Args:
        editor: The PyRaya widget (a QPlainTextEdit).
        block: The block owning the line.
        line: The visual line within the block's layout.

    Returns:
        The baseline y in viewport coordinates (unrounded).
    """
    offset = editor.contentOffset()
    top = editor.blockBoundingGeometry(block).translated(offset).top()
    return float(top + line.y() + line.ascent())


# ******************************************************************************
def paintPaper(
    painter: QPainter,
    rect: QRect,
    tokens: ThemeTokens,
    origin: QPointF,
) -> None:
    """Paint the Notebook paper over ``rect``.

    The stop's texture tile fills the rect tiled and anchored at
    ``origin`` (the editor's content offset, so the paper scrolls with the
    document); when the stop names no texture, or the tile is missing,
    the flat page colour fills the rect instead.

    Args:
        painter: The active painter.
        rect: The area to cover, in the painter's coordinates.
        tokens: The resolved theme stop.
        origin: The tile anchor in the painter's coordinates.
    """
    pixmap = paperPixmap(tokens.notebook.paperTexture, painter.device().devicePixelRatioF())
    if pixmap is None:
        painter.fillRect(rect, tokens.notebook.paper)
        return
    painter.save()
    painter.setBrushOrigin(origin)
    painter.fillRect(rect, QBrush(pixmap))
    painter.restore()
