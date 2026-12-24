# ******************************************************************************
# Copyright (c) 2026, RoXimn. All rights reserved.
# ******************************************************************************
"""The palette-derived theme token set.

Every colour PyRaya paints — the highlighter's ink rules, the spell-check
underline, the region tint, the roman-input overlay's tier tints and
panel, the proofread dialog's tokens, and the semantic role palette —
lives in this module: one
:class:`ThemeTokens` bundle per stop (:data:`LightStop` and :data:`DarkStop`),
no hard-coded styling in the components. :func:`resolveTheme` picks the stop
from the palette's ``Base`` role's lightness and re-derives the panel
background from that role, so the opaque suggestion panel matches the
document it floats over under any palette. The light stop is the package's
historic palette, retuned in place: a light theme renders as the stop defines.
"""

from dataclasses import dataclass, replace

from PySide6.QtGui import QColor, QPalette

# ******************************************************************************
#: The number of edit-distance tiers the suggestion tiers distinguish:
#: exact (0), edit distance 1, and edit distance 2.
TierCount: int = 3


# ******************************************************************************
@dataclass(frozen=True, slots=True)
class ProofreadTokens:
    """The proofread dialog's colours, one bundle per theme stop.

    The unknown-word underline is deliberately not part of this bundle: it
    reuses :attr:`ThemeTokens.spellUnderline`, whose light value is
    byte-identical to the dialog's historic underline colour.

    Args:
        tierExact: The exact-match (distance-0) suggestion tier tint.
        tierNear: The edit-distance-1 suggestion tier tint.
        tierFar: The edit-distance-2 suggestion tier tint.
        tierTintAlpha: The alpha the tier tints are painted at.
        tokenLocked: The locked token's marker colour (grey dot).
        tokenInserted: The inserted token's marker colour (green solid).
        tokenRejected: The rejected token's marker colour (red dashed).
        originalFieldBackground: The read-only Original field's background.
        originalFieldBorder: The read-only Original field's border.
        originalFieldText: The read-only Original field's text ink.
        originalFieldContextText: The greyed context ink around the Original
            field's phrase — the surrounding words recede toward the field
            background (lighter than :attr:`originalFieldText` on the light
            stop, darker on the dark one) so the phrase reads as the focus.
        previewBackground: The preview's editable-paper background.
        previewBorder: The preview surface's border.
        toggleKnob: The toggle switch's sliding knob — white in both stops,
            a component surface like the editable-paper preview.
    """

    tierExact: QColor
    tierNear: QColor
    tierFar: QColor
    tierTintAlpha: int
    tokenLocked: QColor
    tokenInserted: QColor
    tokenRejected: QColor
    originalFieldBackground: QColor
    originalFieldBorder: QColor
    originalFieldText: QColor
    originalFieldContextText: QColor
    previewBackground: QColor
    previewBorder: QColor
    toggleKnob: QColor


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
        spellUnderline: The spell-check underline colour.
        regionTint: The RomanUrdu region tint (the Native kind is
            colourless).
        tiers: The three edit-distance tier tints, exact first.
        selectedAlpha: The selected suggestion row's highlight alpha.
        accentBorder: The selected suggestion row's accent border.
        undefinedWord: The undefined-word (Learn) row's dashed underline.
        listBackground: The suggestion panel's opaque background.
        listBorder: The suggestion panel's border.
        listText: The suggestion rows' text colour.
        gutterBackground: The gutter strip's background colour.
        gutterText: The gutter line numbers' ink colour.
        gutterBorder: The gutter strip's border colour.
        proofread: The proofread dialog's colour bundle.
        semantic: The semantic role palette — six roles, each a
            foreground/background pair.
    """

    ink: QColor
    diacritics: QColor
    arabicDigits: QColor
    latin: QColor
    asciiDigits: QColor
    punctuation: QColor
    whitespace: QColor
    spellUnderline: QColor
    regionTint: QColor
    tiers: tuple[QColor, QColor, QColor]
    selectedAlpha: int
    accentBorder: QColor
    undefinedWord: QColor
    listBackground: QColor
    listBorder: QColor
    listText: QColor
    gutterBackground: QColor
    gutterText: QColor
    gutterBorder: QColor
    proofread: ProofreadTokens
    semantic: SemanticTokens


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
    spellUnderline=QColor("#B22222"),
    regionTint=QColor(0x3B, 0x82, 0xF6, 30),
    tiers=(
        QColor(0x4F, 0x9D, 0x4F, 30),
        QColor(0xE8, 0x8A, 0x1A, 30),
        QColor(0xC4, 0x3B, 0x3B, 30),
    ),
    selectedAlpha=90,
    accentBorder=QColor(0x1D, 0x4E, 0x89),
    undefinedWord=QColor(0x8A, 0x8F, 0x98, 30),
    listBackground=QColor(0xFF, 0xFF, 0xFF),
    listBorder=QColor(0xD0, 0xD5, 0xDD),
    listText=QColor(0x00, 0x00, 0x00),
    gutterBackground=QColor(0xF5, 0xF5, 0xF5),
    gutterText=QColor(0x6B, 0x72, 0x80),
    gutterBorder=QColor(0xD0, 0xD5, 0xDD),
    proofread=ProofreadTokens(
        tierExact=QColor(0x4F, 0x9D, 0x4F),
        tierNear=QColor(0xE8, 0x8A, 0x1A),
        tierFar=QColor(0xC4, 0x3B, 0x3B),
        tierTintAlpha=40,
        tokenLocked=QColor(0x9C, 0xA3, 0xAF),
        tokenInserted=QColor(0x4F, 0x9D, 0x4F),
        tokenRejected=QColor(0xE8, 0x5D, 0x75),
        originalFieldBackground=QColor(0xF0, 0xF0, 0xF0),
        originalFieldBorder=QColor(0xCC, 0xCC, 0xCC),
        originalFieldText=QColor(0x55, 0x55, 0x55),
        originalFieldContextText=QColor(0xA3, 0xA3, 0xA3),
        previewBackground=QColor(0xFF, 0xFF, 0xFF),
        previewBorder=QColor(0x9E, 0x9E, 0x9E),
        toggleKnob=QColor(0xFF, 0xFF, 0xFF),
    ),
    semantic=SemanticTokens(
        primary=SemanticRole(foreground=QColor("#3B82F6"), background=QColor("#DBEAFE")),
        secondary=SemanticRole(foreground=QColor("#9CA3AF"), background=QColor("#F3F4F6")),
        success=SemanticRole(foreground=QColor("#4F9D4F"), background=QColor("#DCFCE7")),
        info=SemanticRole(foreground=QColor("#0891B2"), background=QColor("#CFFAFE")),
        warning=SemanticRole(foreground=QColor("#E88A1A"), background=QColor("#FEF3C7")),
        danger=SemanticRole(foreground=QColor("#C43B3B"), background=QColor("#FEE2E2")),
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
    punctuation=QColor("#2E6B2E"),
    whitespace=QColor("#3A4159"),
    spellUnderline=QColor("#F87171"),
    regionTint=QColor(0x60, 0xA5, 0xFA, 30),
    tiers=(
        QColor(0x4A, 0xDE, 0x80, 30),
        QColor(0xFB, 0x92, 0x3C, 30),
        QColor(0xF8, 0x71, 0x71, 30),
    ),
    selectedAlpha=90,
    accentBorder=QColor(0x30, 0x8C, 0xC6),
    undefinedWord=QColor(0xB0, 0xB4, 0xBC, 30),
    listBackground=QColor(0x23, 0x23, 0x23),
    listBorder=QColor(0x3A, 0x3F, 0x4B),
    listText=QColor(0xDF, 0xDF, 0xDF),
    gutterBackground=QColor(0x2B, 0x2B, 0x2B),
    gutterText=QColor(0x9C, 0xA3, 0xAF),
    gutterBorder=QColor(0x3A, 0x3F, 0x4B),
    proofread=ProofreadTokens(
        tierExact=QColor(0x4A, 0xDE, 0x80),
        tierNear=QColor(0xFB, 0x92, 0x3C),
        tierFar=QColor(0xF8, 0x71, 0x71),
        tierTintAlpha=40,
        tokenLocked=QColor(0x9C, 0xA3, 0xAF),
        tokenInserted=QColor(0x4A, 0xDE, 0x80),
        tokenRejected=QColor(0xF8, 0x71, 0x71),
        originalFieldBackground=QColor(0x2B, 0x2B, 0x2B),
        originalFieldBorder=QColor(0x3A, 0x3F, 0x4B),
        originalFieldText=QColor(0x9C, 0xA3, 0xAF),
        originalFieldContextText=QColor(0x6B, 0x72, 0x80),
        previewBackground=QColor(0xFF, 0xFF, 0xFF),  # editable paper stays white
        previewBorder=QColor(0x6B, 0x72, 0x80),  # mid grey (gutterText hue)
        toggleKnob=QColor(0xFF, 0xFF, 0xFF),
    ),
    semantic=SemanticTokens(
        primary=SemanticRole(foreground=QColor("#60A5FA"), background=QColor("#172554")),
        secondary=SemanticRole(foreground=QColor("#9CA3AF"), background=QColor("#1F2937")),
        success=SemanticRole(foreground=QColor("#4ADE80"), background=QColor("#052E16")),
        info=SemanticRole(foreground=QColor("#22D3EE"), background=QColor("#164E63")),
        warning=SemanticRole(foreground=QColor("#FB923C"), background=QColor("#451A03")),
        danger=SemanticRole(foreground=QColor("#F87171"), background=QColor("#450A0A")),
    ),
)


# ******************************************************************************
#: The spell-check underline colour, a copy of the light stop's value.
#:
#: Kept at this import path for the spell-check pass and its tests; the
#: widget module re-exports it. A copy (not the stop's own ``QColor``), so
#: mutating this constant in place cannot reach the stop's value.
SpellCheckUnderlineColor: QColor = QColor(LightStop.spellUnderline)


# ******************************************************************************
def resolveTheme(palette: QPalette) -> ThemeTokens:
    """The theme tokens for a palette.

    The stop is picked by the ``Base`` role's lightness: below 0.5 the
    dark stop, at exactly 0.5 (and above) the light stop. Only the panel
    background is re-derived — from the palette's own ``Base``, so the
    opaque panel matches the document it floats over under any palette;
    every other token comes from the chosen stop unchanged.

    Args:
        palette: The palette to resolve.

    Returns:
        The :class:`ThemeTokens` for the palette's stop, with the panel
        background re-derived from its ``Base``.
    """
    base = palette.color(QPalette.ColorRole.Base)
    stop = DarkStop if base.lightnessF() < 0.5 else LightStop
    return replace(stop, listBackground=QColor(base))
