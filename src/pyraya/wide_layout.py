# ******************************************************************************
# Copyright (c) 2026, RoXimn. All rights reserved.
# ******************************************************************************
"""Guarded bridge to ``QPlainTextDocumentLayout``'s private line-box width.

``QPlainTextEdit`` lays every block's lines inside the document layout's
private line-box width (``QPlainTextDocumentLayoutPrivate::width``), which
``QPlainTextEditPrivate::relayoutDocument`` keeps at the viewport width.
Text alignment is computed inside that box, so under ``NoWrap`` — where a
line's natural width can exceed the viewport — right- or center-aligned
overflow lands left of the document origin (a negative line offset). The
widget widens the box instead of remapping the scroll: a line box at least
as wide as the widest natural line keeps every alignment inside the
document.

The only writer of that width is the layout's private ``setTextWidth``
(``QPlainTextDocumentLayout`` declares it — and the matching ``textWidth``
getter — private, with ``QPlainTextEdit`` and ``QPlainTextEditPrivate`` as
friends), so neither the public Python API nor ``QTextDocument``'s own
``setTextWidth``/``setPageSize`` can reach it. This module resolves both
symbols at runtime — :class:`QLibrary` for the already-loaded Qt widget
library, the platform's mangled names for the two methods — and calls them
through ``ctypes`` with the layout's native pointer
(:func:`shiboken6.getCppPointer`).

Everything is guarded: 32-bit builds (where the member-call convention is
not representable through ctypes), platforms whose Qt build does not export
the symbols, and any resolution or call failure all report the bridge
unavailable, and the widget keeps Qt's base behaviour. The calls are
view/layout-only: they move the line box and relayout the block layouts —
never document content, the undo stack, the modified flag, or the document
revision.
"""

import ctypes
import logging
import math
import sys
from collections.abc import Callable

import shiboken6
from PySide6.QtCore import QLibrary
from PySide6.QtGui import QAbstractTextDocumentLayout
from PySide6.QtWidgets import QPlainTextDocumentLayout

logger = logging.getLogger(__name__)

# MSVC names as they appear in the Qt6Widgets export table (Windows x64).
# ``QLibrary.resolve``'s one-argument overload takes the symbol as ``str`` at
# runtime even though the bundled stubs declare ``bytes`` (the str call is
# UTF-8 converted to ``const char*``, so the ASCII mangled names are exact).
_WIN_SET_TEXT_WIDTH = "?setTextWidth@QPlainTextDocumentLayout@@AEAAXN@Z"
_WIN_TEXT_WIDTH = "?textWidth@QPlainTextDocumentLayout@@AEBANXZ"
# Itanium ABI names (Linux / macOS): ``QPlainTextDocumentLayout`` is 24
# characters, ``setTextWidth`` 12, ``textWidth`` 9; ``qreal`` is double
# (``d``) and the getter takes no parameters (``v``).
_ITANIUM_SET_TEXT_WIDTH = "_ZN24QPlainTextDocumentLayout12setTextWidthEd"
_ITANIUM_TEXT_WIDTH = "_ZN24QPlainTextDocumentLayout9textWidthEv"

# QLibrary tries the platform naming conventions per name; the soname
# candidate matches the library PySide6 already loaded on Linux.
_LIBRARY_NAMES = ("Qt6Widgets", "libQt6Widgets.so.6", "libQt6Widgets.so")


class _WidthAccessors:
    """Lazily resolved private width accessors for the Qt widget library.

    Resolution happens once, on first use, and is never retried after a
    failure: an unavailable bridge is a platform fact, not a transient
    error. The loaded :class:`QLibrary` is kept alive for the process
    lifetime so the resolved addresses stay mapped.
    """

    def __init__(self) -> None:
        self._resolved = False
        self._library: QLibrary | None = None
        self._set_text_width: Callable[[int, float], None] | None = None
        self._text_width: Callable[[int], float] | None = None

    def resolve(self) -> None:
        """Resolve the two private accessors once; failures stay failures."""
        if self._resolved:
            return
        self._resolved = True
        # A 32-bit build passes ``this`` off the call stack (thiscall), which
        # ctypes cannot express; the bridge stays unavailable there.
        if sys.maxsize <= 2**32:
            return
        library = self._load_library()
        if library is None:
            return
        if sys.platform == "win32":
            set_symbol, get_symbol = _WIN_SET_TEXT_WIDTH, _WIN_TEXT_WIDTH
            set_proto = ctypes.WINFUNCTYPE(None, ctypes.c_uint64, ctypes.c_double)
            get_proto = ctypes.WINFUNCTYPE(ctypes.c_double, ctypes.c_uint64)
        else:
            set_symbol, get_symbol = _ITANIUM_SET_TEXT_WIDTH, _ITANIUM_TEXT_WIDTH
            set_proto = ctypes.CFUNCTYPE(None, ctypes.c_uint64, ctypes.c_double)
            get_proto = ctypes.CFUNCTYPE(ctypes.c_double, ctypes.c_uint64)
        try:
            set_address = library.resolve(set_symbol)  # pyrefly: ignore [no-matching-overload]
            get_address = library.resolve(get_symbol)  # pyrefly: ignore [no-matching-overload]
        except (TypeError, ValueError) as exc:
            logger.debug("wide-layout bridge: symbol resolution failed (%s)", exc)
            return
        if not set_address or not get_address:
            logger.debug("wide-layout bridge: private width symbols not exported")
            return
        try:
            self._set_text_width = set_proto(set_address)
            self._text_width = get_proto(get_address)
        except (TypeError, ValueError, OverflowError) as exc:
            logger.debug("wide-layout bridge: callables unavailable (%s)", exc)
            return
        self._library = library

    @staticmethod
    def _load_library() -> QLibrary | None:
        """Load the Qt widget library through QLibrary's search conventions."""
        for name in _LIBRARY_NAMES:
            library = QLibrary(name)
            if library.load():
                return library
        logger.debug("wide-layout bridge: Qt6Widgets library not loadable")
        return None

    @property
    def available(self) -> bool:
        """Whether both private accessors resolved on this platform."""
        return self._set_text_width is not None and self._text_width is not None

    @staticmethod
    def _cpp_pointer(layout: QAbstractTextDocumentLayout) -> int | None:
        """The layout's native ``QPlainTextDocumentLayout*``, or None."""
        if not isinstance(layout, QPlainTextDocumentLayout):
            return None
        try:
            return int(shiboken6.getCppPointer(layout)[0])
        except (TypeError, ValueError, RuntimeError) as exc:
            logger.debug("wide-layout bridge: no native pointer (%s)", exc)
            return None

    def read(self, layout: QAbstractTextDocumentLayout) -> float | None:
        """Read the layout's private line-box width, or None if unavailable."""
        self.resolve()
        if self._text_width is None:
            return None
        pointer = self._cpp_pointer(layout)
        if pointer is None:
            return None
        try:
            return float(self._text_width(pointer))
        except (TypeError, ValueError) as exc:
            logger.debug("wide-layout bridge: read failed (%s)", exc)
            return None

    def write(self, layout: QAbstractTextDocumentLayout, width: float) -> bool:
        """Write the layout's private line-box width, relayouting the blocks.

        Args:
            layout: The document layout to widen (a ``QPlainTextDocumentLayout``).
            width: The new line-box width; must be positive and finite.

        Returns:
            True when the write went through; False when the bridge is
            unavailable, the width is not usable, or the call failed.
        """
        self.resolve()
        if self._set_text_width is None:
            return False
        if not math.isfinite(width) or width <= 0:
            return False
        pointer = self._cpp_pointer(layout)
        if pointer is None:
            return False
        try:
            self._set_text_width(pointer, width)
        except (TypeError, ValueError, OverflowError) as exc:
            logger.debug("wide-layout bridge: write failed (%s)", exc)
            return False
        return True


_bridge = _WidthAccessors()


# ******************************************************************************
def wide_layout_available() -> bool:
    """Whether the private line-box width accessors resolved on this platform.

    Returns:
        True when both the private ``setTextWidth`` and ``textWidth``
        symbols resolved and the callables were built; False otherwise (the
        widget then keeps Qt's base line-box behaviour under ``NoWrap``).
    """
    _bridge.resolve()
    return _bridge.available


# ******************************************************************************
def layout_text_width(layout: QAbstractTextDocumentLayout) -> float | None:
    """Read a document layout's private line-box width.

    Args:
        layout: The layout to read (expected: ``QPlainTextDocumentLayout``).

    Returns:
        The current line-box width, or None when the bridge is unavailable,
        the layout is not a ``QPlainTextDocumentLayout``, or the call failed.
    """
    return _bridge.read(layout)


# ******************************************************************************
def set_layout_text_width(layout: QAbstractTextDocumentLayout, width: float) -> bool:
    """Write a document layout's private line-box width.

    The write mirrors Qt's own ``setTextWidth``: it sets the line box (and
    the layout's maximum width) and relayouts every block layout. It never
    touches document content, the undo stack, the modified flag, or the
    document revision.

    Args:
        layout: The layout to widen (expected: ``QPlainTextDocumentLayout``).
        width: The new line-box width; must be positive and finite.

    Returns:
        True when the write went through; False when the bridge is
        unavailable, the width is not usable, or the call failed.
    """
    return _bridge.write(layout, width)
