# ******************************************************************************
# Copyright (c) 2026, RoXimn. All rights reserved.
# ******************************************************************************
"""The palette-derived theme token set.

The colours PyRaya paints as stop tokens — the highlighter's ink rules, the
region tint, the roman-input overlay's kept accents, the proofread dialog's
surfaces, and the semantic role palette — live in this module: one
:class:`ThemeTokens` bundle per stop (:data:`LightStop` and :data:`DarkStop`),
no hard-coded styling in the components. The tier tints, the gap markers,
and the spell-check underline ride the semantic roles; the overlay's panel
surface and row text ride the palette. :func:`resolveTheme` picks the stop
from the palette's ``Base`` role's lightness. The light stop is the
package's historic palette, converged onto the semantic roles in Phase 2:
a light theme renders as the stop defines.
"""

from dataclasses import dataclass
from enum import Enum

from PySide6.QtGui import QColor, QPalette

# ******************************************************************************
#: The number of edit-distance tiers the suggestion tiers distinguish:
#: exact (0), edit distance 1, and edit distance 2.
TierCount: int = 3


# ******************************************************************************
class EditorStyle(Enum):
    """The named editor styles PyRaya ships.

    Styles are fixed at PyRaya design time: the host selects one, and
    cannot change a style's colours, ink or texture at runtime.

    Members:
        Plain: The existing simple themed implementation; the default.
        Notebook: Homogenized parchment paper over the text area, a 1 px
            rule per visual line, notebook ink on the primary rule, and
            the gutter border as the vertical margin rule.
    """

    Plain = "plain"
    Notebook = "notebook"


# ******************************************************************************
@dataclass(frozen=True, slots=True)
class NotebookTokens:
    """The fixed Notebook style's colours and texture, one bundle per stop.

    Args:
        paper: The page background — the flat fill when no texture is
            named (or the texture is missing).
        ink: The notebook primary text ink.
        rule: The horizontal line colour.
        marginRule: The vertical margin rule colour (the gutter border).
        paperTexture: The packaged texture file name, or ``None`` for a
            blank stop that falls back to :attr:`paper`.
    """

    paper: QColor
    ink: QColor
    rule: QColor
    marginRule: QColor
    paperTexture: str | None


# ******************************************************************************
@dataclass(frozen=True, slots=True)
class ProofreadTokens:
    """The proofread dialog's colours, one bundle per theme stop.

    The unknown-word underline and the three gap markers are deliberately
    not part of this bundle: they read the semantic roles directly
    (:attr:`SemanticTokens.danger`, :attr:`SemanticTokens.success`, and
    :attr:`SemanticTokens.warning` foregrounds).

    Args:
        tierTintAlpha: The alpha the tier tints are painted at.
        originalFieldBackground: The read-only Original field's background.
        originalFieldBorder: The read-only Original field's border.
        originalFieldContextText: The greyed context ink around the Original
            field's phrase — the surrounding words recede toward the field
            background (lighter than :attr:`ThemeTokens.ink` on the light
            stop, darker on the dark one) so the phrase reads as the focus.
        previewBorder: The preview surface's border.
        toggleKnob: The toggle switch's sliding knob — white in both stops,
            a component surface.
        currentWordTint: The current-target wash — the translucent tint
            painted beneath the word under review in the preview.
    """

    tierTintAlpha: int
    originalFieldBackground: QColor
    originalFieldBorder: QColor
    originalFieldContextText: QColor
    previewBorder: QColor
    toggleKnob: QColor
    currentWordTint: QColor


# ******************************************************************************
@dataclass(frozen=True, slots=True)
class SemanticRole:
    """One semantic role's ink pair.

    Args:
        foreground: The role's accent ink — usable as a solid fill and as
            text on a plain surface.
        background: The role's subtle surface tint — never a text carrier.
    """

    foreground: QColor
    background: QColor


# ******************************************************************************
@dataclass(frozen=True, slots=True)
class SemanticTokens:
    """The semantic role palette one stop paints.

    Args:
        primary: The primary action role (the toggle's ON track).
        secondary: The neutral/inactive role (the toggle's OFF track).
        success: The success/accepted role.
        info: The informational role.
        warning: The warning role.
        danger: The danger/rejected role.
    """

    primary: SemanticRole
    secondary: SemanticRole
    success: SemanticRole
    info: SemanticRole
    warning: SemanticRole
    danger: SemanticRole


# ******************************************************************************
@dataclass(frozen=True, slots=True)
class ThemeTokens:
    """The full set of colours one stop paints.

    Args:
        ink: The default Arabic-script ink (the highlighter's first rule).
        diacritics: The diacritical marks rule's colour (italic).
        arabicDigits: The Arabic-Indic digits rule's colour.
        latin: The Latin (ASCII letters) rule's colour.
        asciiDigits: The ASCII digits rule's colour.
        punctuation: The punctuation rule's colour.
        whitespace: The whitespace rule's colour (the visible-space dot).
        regionTint: The RomanUrdu region tint (the Native kind is
            colourless).
        currentLineTint: The caret's current-line wash — a translucent
            full-width fill painted beneath the glyphs in every editor
            style.
        selectedAlpha: The selected suggestion row's highlight alpha.
        rowTintAlpha: The alpha the suggestion rows' tier tints are painted
            at.
        accentBorder: The selected suggestion row's accent border.
        undefinedWord: The undefined-word (Learn) row's dashed underline.
        listBorder: The suggestion panel's border.
        gutterBackground: The gutter strip's background colour.
        gutterText: The gutter line numbers' ink colour.
        gutterBorder: The gutter strip's border colour.
        proofread: The proofread dialog's colour bundle.
        semantic: The semantic role palette — six roles, each a
            foreground/background pair.
        notebook: The fixed Notebook style's colours and texture.
    """

    ink: QColor
    diacritics: QColor
    arabicDigits: QColor
    latin: QColor
    asciiDigits: QColor
    punctuation: QColor
    whitespace: QColor
    regionTint: QColor
    currentLineTint: QColor
    selectedAlpha: int
    rowTintAlpha: int
    accentBorder: QColor
    undefinedWord: QColor
    listBorder: QColor
    gutterBackground: QColor
    gutterText: QColor
    gutterBorder: QColor
    proofread: ProofreadTokens
    semantic: SemanticTokens
    notebook: NotebookTokens


# ******************************************************************************
#: The light stop: the package's historic palette, retuned in place.
#:
#: Every colour the highlighter rules, the spell-check underline, the
#: region tint, and the roman-input overlay paint, so a light theme
#: renders as the stop defines.
LightStop: ThemeTokens = ThemeTokens(
    ink=QColor("#1F2937"),
    diacritics=QColor("#BE185D"),
    arabicDigits=QColor("#B45309"),
    latin=QColor("#1D4ED8"),
    asciiDigits=QColor("#6D28D9"),
    punctuation=QColor("#2E6B2E"),
    whitespace=QColor("#D9D9D9"),
    regionTint=QColor(0x3B, 0x82, 0xF6, 30),
    currentLineTint=QColor(0xDA, 0xC3, 0x9B, 64),  # rgba(218, 195, 155, 0.25)
    selectedAlpha=90,
    rowTintAlpha=30,
    accentBorder=QColor(0x1D, 0x4E, 0x89),
    undefinedWord=QColor(0x8A, 0x8F, 0x98, 30),
    listBorder=QColor(0xD0, 0xD5, 0xDD),
    gutterBackground=QColor(0xF5, 0xF5, 0xF5),
    gutterText=QColor(0x6B, 0x72, 0x80),
    gutterBorder=QColor(0xD0, 0xD5, 0xDD),
    proofread=ProofreadTokens(
        tierTintAlpha=40,
        originalFieldBackground=QColor(0xF0, 0xF0, 0xF0),
        originalFieldBorder=QColor(0xCC, 0xCC, 0xCC),
        originalFieldContextText=QColor(0xA3, 0xA3, 0xA3),
        previewBorder=QColor(0x9E, 0x9E, 0x9E),
        toggleKnob=QColor(0xFF, 0xFF, 0xFF),
        currentWordTint=QColor(0x3B, 0x82, 0xF6, 48),
    ),
    semantic=SemanticTokens(
        primary=SemanticRole(foreground=QColor("#3B82F6"), background=QColor("#DBEAFE")),
        secondary=SemanticRole(foreground=QColor("#9CA3AF"), background=QColor("#F3F4F6")),
        success=SemanticRole(foreground=QColor("#4F9D4F"), background=QColor("#DCFCE7")),
        info=SemanticRole(foreground=QColor("#0891B2"), background=QColor("#CFFAFE")),
        warning=SemanticRole(foreground=QColor("#E88A1A"), background=QColor("#FEF3C7")),
        danger=SemanticRole(foreground=QColor("#C43B3B"), background=QColor("#FEE2E2")),
    ),
    notebook=NotebookTokens(
        paper=QColor("#F5F1E8"),
        ink=QColor("#2C2825"),
        rule=QColor("#DFD8C8"),
        marginRule=QColor("#D97E75"),
        paperTexture="parchment-light.jpeg",
    ),
)


# ******************************************************************************
#: The dark stop: the dark-theme values for every token.
#:
#: A reasonable first guess from the light stop's values, tuned for a
#: standard Fusion dark palette; one table edit fine-tunes them.
DarkStop: ThemeTokens = ThemeTokens(
    ink=QColor("#E5E7EB"),
    diacritics=QColor("#F472B6"),
    arabicDigits=QColor("#FBBF24"),
    latin=QColor("#60A5FA"),
    asciiDigits=QColor("#A78BFA"),
    punctuation=QColor("#4ADE80"),
    whitespace=QColor("#3A4159"),
    regionTint=QColor(0x60, 0xA5, 0xFA, 30),
    currentLineTint=QColor(0xEA, 0xDA, 0xC0, 18),  # rgba(234, 218, 192, 0.07)
    selectedAlpha=90,
    rowTintAlpha=30,
    accentBorder=QColor(0x30, 0x8C, 0xC6),
    undefinedWord=QColor(0xB0, 0xB4, 0xBC, 30),
    listBorder=QColor(0x3A, 0x3F, 0x4B),
    gutterBackground=QColor(0x2B, 0x2B, 0x2B),
    gutterText=QColor(0x9C, 0xA3, 0xAF),
    gutterBorder=QColor(0x3A, 0x3F, 0x4B),
    proofread=ProofreadTokens(
        tierTintAlpha=40,
        originalFieldBackground=QColor(0x2B, 0x2B, 0x2B),
        originalFieldBorder=QColor(0x3A, 0x3F, 0x4B),
        originalFieldContextText=QColor(0x6B, 0x72, 0x80),
        previewBorder=QColor(0x6B, 0x72, 0x80),  # mid grey (gutterText hue)
        toggleKnob=QColor(0xFF, 0xFF, 0xFF),
        currentWordTint=QColor(0x60, 0xA5, 0xFA, 64),
    ),
    semantic=SemanticTokens(
        primary=SemanticRole(foreground=QColor("#60A5FA"), background=QColor("#172554")),
        secondary=SemanticRole(foreground=QColor("#9CA3AF"), background=QColor("#1F2937")),
        success=SemanticRole(foreground=QColor("#4ADE80"), background=QColor("#052E16")),
        info=SemanticRole(foreground=QColor("#22D3EE"), background=QColor("#164E63")),
        warning=SemanticRole(foreground=QColor("#FB923C"), background=QColor("#451A03")),
        danger=SemanticRole(foreground=QColor("#F87171"), background=QColor("#450A0A")),
    ),
    notebook=NotebookTokens(
        paper=QColor("#1E1B18"),
        ink=QColor("#EAE4D7"),
        rule=QColor("#322D28"),
        marginRule=QColor("#8C4743"),
        paperTexture="parchment-dark.jpeg",
    ),
)


# ******************************************************************************
#: The spell-check underline colour, a copy of the light stop's danger-role
#: foreground (#C43B3B after the Phase 2 convergence — the underline rides
#: the danger role).
#:
#: Kept at this import path for the spell-check pass and its tests; the
#: widget module re-exports it. A copy (not the stop's own ``QColor``), so
#: mutating this constant in place cannot reach the stop's value.
SpellCheckUnderlineColor: QColor = QColor(LightStop.semantic.danger.foreground)


# ******************************************************************************
def resolveTheme(palette: QPalette) -> ThemeTokens:
    """The theme tokens for a palette.

    The stop is picked by the ``Base`` role's lightness: below 0.5 the
    dark stop, at exactly 0.5 (and above) the light stop. The chosen stop
    rides through unchanged — no token is re-derived; the suggestion panel
    reads the palette's own ``Base`` and ``Text`` roles at paint time, so
    it matches the document it floats over under any palette.

    Args:
        palette: The palette to resolve.

    Returns:
        The :class:`ThemeTokens` for the palette's stop.
    """
    base = palette.color(QPalette.ColorRole.Base)
    return DarkStop if base.lightnessF() < 0.5 else LightStop
