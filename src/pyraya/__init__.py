# ******************************************************************************
# Copyright (c) 2026, RoXimn. All rights reserved.
# ******************************************************************************
"""PyRaya: a reusable, self-contained Qt (PySide6) text editor widget for Urdu.

Drop-in component for Urdu/Nastaliq text in Qt applications — currently PySide6 only.
"""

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
def main() -> None:
    """Run the PyRaya demo application.

    A thin entry point: the demo lives in the private :mod:`pyraya._demo`
    module, imported lazily so that importing :mod:`pyraya` never defines or
    loads it. This function is the ``pyraya`` console-script target
    (``pyraya = "pyraya:main"``); ``python -m pyraya`` reaches the same demo
    through :mod:`pyraya.__main__`. See :func:`pyraya._demo.main` for what
    the demo window holds.
    """
    from . import _demo

    _demo.main()
