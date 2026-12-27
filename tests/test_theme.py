# ******************************************************************************
# Copyright (c) 2026, RoXimn. All rights reserved.
# ******************************************************************************
"""Tests for the palette-derived theme token set.

The theme module owns the stop tokens the package paints: the highlighter's
ink rules and the region tint; the tier tints, the gap markers, and the
spell-check underline ride the semantic roles, and the overlay's panel
surface and row text ride the palette. ``resolveTheme`` picks the light or
dark stop from the palette's ``Base`` role. Runs headless via the offscreen
Qt platform.
"""

import os
from collections.abc import Generator

import pytest
from PySide6.QtCore import QCoreApplication
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

from pyraya.theme import (
    DarkStop,
    LightStop,
    ProofreadTokens,
    SemanticTokens,
    SpellCheckUnderlineColor,
    TierCount,
    resolveTheme,
)


# ******************************************************************************
@pytest.fixture()
def app() -> Generator[QCoreApplication | QApplication]:
    """Provide a single offscreen QApplication for the tests."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    yield app
    app.quit()


# ******************************************************************************
def testLightStopHoldsTheLightPalette(app: QApplication) -> None:
    """The light stop holds the light-theme values.

    The light stop is the package's historic palette, converged onto the
    semantic roles in Phase 2 — every highlighter rule colour, the region
    tint, and the overlay's kept accents — so a light theme renders as the
    stop defines.
    """
    assert LightStop.ink == QColor("#1F2937")
    assert LightStop.diacritics == QColor("#BE185D")
    assert LightStop.arabicDigits == QColor("#B45309")
    assert LightStop.latin == QColor("#1D4ED8")
    assert LightStop.asciiDigits == QColor("#6D28D9")
    assert LightStop.punctuation == QColor("#2E6B2E")
    assert LightStop.whitespace == QColor("#D9D9D9")
    assert LightStop.regionTint == QColor(0x3B, 0x82, 0xF6, 30)
    assert LightStop.selectedAlpha == 90
    assert LightStop.rowTintAlpha == 30
    assert LightStop.accentBorder == QColor(0x1D, 0x4E, 0x89)
    assert LightStop.undefinedWord == QColor(0x8A, 0x8F, 0x98, 30)
    assert LightStop.listBorder == QColor(0xD0, 0xD5, 0xDD)
    assert LightStop.gutterBackground == QColor(0xF5, 0xF5, 0xF5)
    assert LightStop.gutterText == QColor(0x6B, 0x72, 0x80)
    assert LightStop.gutterBorder == QColor(0xD0, 0xD5, 0xDD)


# ******************************************************************************
def testDarkStopHoldsTheDarkPalette(app: QApplication) -> None:
    """The dark stop carries the dark-theme values for every token."""
    assert DarkStop.ink == QColor("#E5E7EB")
    assert DarkStop.diacritics == QColor("#F472B6")
    assert DarkStop.arabicDigits == QColor("#FBBF24")
    assert DarkStop.latin == QColor("#60A5FA")
    assert DarkStop.asciiDigits == QColor("#A78BFA")
    assert DarkStop.punctuation == QColor("#4ADE80")
    assert DarkStop.whitespace == QColor("#3A4159")
    assert DarkStop.regionTint == QColor(0x60, 0xA5, 0xFA, 30)
    assert DarkStop.selectedAlpha == 90
    assert DarkStop.rowTintAlpha == 30
    assert DarkStop.accentBorder == QColor(0x30, 0x8C, 0xC6)
    assert DarkStop.undefinedWord == QColor(0xB0, 0xB4, 0xBC, 30)
    assert DarkStop.listBorder == QColor(0x3A, 0x3F, 0x4B)
    assert DarkStop.gutterBackground == QColor(0x2B, 0x2B, 0x2B)
    assert DarkStop.gutterText == QColor(0x9C, 0xA3, 0xAF)
    assert DarkStop.gutterBorder == QColor(0x3A, 0x3F, 0x4B)


# ******************************************************************************
def testCurrentLineTintTokensMatchTheAgreedColours(app: QApplication) -> None:
    """The current-line wash is a fixed per-stop semi-transparent fill."""
    assert LightStop.currentLineTint == QColor(0xDA, 0xC3, 0x9B, 64)
    assert DarkStop.currentLineTint == QColor(0xEA, 0xDA, 0xC0, 18)


# ******************************************************************************
def testTierCountCoversEveryTier(app: QApplication) -> None:
    """TierCount is the number of edit-distance tiers the widgets distinguish."""
    assert TierCount == 3


# ******************************************************************************
def testSpellCheckUnderlineColorIsTheLightValue(app: QApplication) -> None:
    """The exported constant keeps the light underline colour."""
    assert SpellCheckUnderlineColor == LightStop.semantic.danger.foreground
    assert SpellCheckUnderlineColor == QColor("#C43B3B")


# ******************************************************************************
def testResolveThemeFollowsTheBase(app: QApplication) -> None:
    """resolveTheme is a pure stop selector.

    The chosen stop rides through unchanged — no token is re-derived
    (the overlay reads the palette's own Base and Text at paint time).
    """
    light = QPalette()
    light.setColor(QPalette.ColorRole.Base, QColor(0xFA, 0xFA, 0xFA))
    tokens = resolveTheme(light)
    assert tokens == LightStop

    dark = QPalette()
    dark.setColor(QPalette.ColorRole.Base, QColor(0x1A, 0x1A, 0x1A))
    tokens = resolveTheme(dark)
    assert tokens == DarkStop


# ******************************************************************************
def testStopChoiceTurnsOnBaseLightness(app: QApplication) -> None:
    """The stop is chosen by the Base role's lightness, at 0.5 the light stop.

    A mid-grey Base at exactly 0.5 lightness stays light; one step darker
    crosses into the dark stop.
    """
    atThreshold = QPalette()
    atThreshold.setColor(QPalette.ColorRole.Base, QColor(0x80, 0x80, 0x80))
    assert resolveTheme(atThreshold) == LightStop

    below = QPalette()
    below.setColor(QPalette.ColorRole.Base, QColor(0x7F, 0x7F, 0x7F))
    assert resolveTheme(below) == DarkStop


# ******************************************************************************
def testLightStopProofreadTokensHoldTheRetunedPalette(app: QApplication) -> None:
    """Light values hold the retuned palette; one table edit fine-tunes."""
    assert isinstance(LightStop.proofread, ProofreadTokens)
    proofread = LightStop.proofread
    assert proofread.tierTintAlpha == 40
    assert proofread.originalFieldBackground == QColor(0xF0, 0xF0, 0xF0)
    assert proofread.originalFieldBorder == QColor(0xCC, 0xCC, 0xCC)
    # The context ink recedes toward the light background — lighter than the
    # phrase ink, so the phrase reads as the focus.
    assert proofread.originalFieldContextText == QColor(0xA3, 0xA3, 0xA3)
    assert proofread.originalFieldContextText.lightnessF() > LightStop.ink.lightnessF()
    assert proofread.previewBorder == QColor(0x9E, 0x9E, 0x9E)
    assert proofread.toggleKnob == QColor(0xFF, 0xFF, 0xFF)  # the knob stays white in both stops
    # The current-target wash: the primary blue at a low alpha.
    assert proofread.currentWordTint == QColor(0x3B, 0x82, 0xF6, 48)


# ******************************************************************************
def testDarkStopProofreadTokensHoldTheFirstGuesses(app: QApplication) -> None:
    """Dark values reuse the dark stop's hues; one table edit fine-tunes."""
    proofread = DarkStop.proofread
    assert proofread.tierTintAlpha == 40
    assert proofread.originalFieldBackground == QColor(0x2B, 0x2B, 0x2B)
    assert proofread.originalFieldBorder == QColor(0x3A, 0x3F, 0x4B)
    # The context ink recedes toward the dark background — darker than the
    # phrase ink, so the phrase reads as the focus.
    assert proofread.originalFieldContextText == QColor(0x6B, 0x72, 0x80)
    assert proofread.originalFieldContextText.lightnessF() < DarkStop.ink.lightnessF()
    assert proofread.previewBorder == QColor(0x6B, 0x72, 0x80)  # mid grey (gutterText hue)
    assert proofread.toggleKnob == QColor(0xFF, 0xFF, 0xFF)  # the knob stays white in both stops
    # The current-target wash: the dark stop's brighter primary at a higher alpha.
    assert proofread.currentWordTint == QColor(0x60, 0xA5, 0xFA, 64)


# ******************************************************************************
def testSemanticRolesHoldTheFirstGuesses(app: QApplication) -> None:
    """Both stops carry the semantic palette's exact values; the light stop's
    foreground reads darker than its background, the dark stop's lighter —
    the Bootstrap flip."""
    assert isinstance(LightStop.semantic, SemanticTokens)
    light = LightStop.semantic
    assert light.primary.foreground == QColor("#3B82F6")
    assert light.primary.background == QColor("#DBEAFE")
    assert light.secondary.foreground == QColor("#9CA3AF")
    assert light.secondary.background == QColor("#F3F4F6")
    assert light.success.foreground == QColor("#4F9D4F")
    assert light.success.background == QColor("#DCFCE7")
    assert light.info.foreground == QColor("#0891B2")
    assert light.info.background == QColor("#CFFAFE")
    assert light.warning.foreground == QColor("#E88A1A")
    assert light.warning.background == QColor("#FEF3C7")
    assert light.danger.foreground == QColor("#C43B3B")
    assert light.danger.background == QColor("#FEE2E2")

    assert isinstance(DarkStop.semantic, SemanticTokens)
    dark = DarkStop.semantic
    assert dark.primary.foreground == QColor("#60A5FA")
    assert dark.primary.background == QColor("#172554")
    assert dark.secondary.foreground == QColor("#9CA3AF")
    assert dark.secondary.background == QColor("#1F2937")
    assert dark.success.foreground == QColor("#4ADE80")
    assert dark.success.background == QColor("#052E16")
    assert dark.info.foreground == QColor("#22D3EE")
    assert dark.info.background == QColor("#164E63")
    assert dark.warning.foreground == QColor("#FB923C")
    assert dark.warning.background == QColor("#451A03")
    assert dark.danger.foreground == QColor("#F87171")
    assert dark.danger.background == QColor("#450A0A")

    lightRoles = (
        light.primary,
        light.secondary,
        light.success,
        light.info,
        light.warning,
        light.danger,
    )
    for role in lightRoles:
        assert role.foreground.lightnessF() < role.background.lightnessF()
    darkRoles = (
        dark.primary,
        dark.secondary,
        dark.success,
        dark.info,
        dark.warning,
        dark.danger,
    )
    for role in darkRoles:
        assert role.foreground.lightnessF() > role.background.lightnessF()


# ******************************************************************************
def testResolveThemePassesTheProofreadBundleThrough(app: QApplication) -> None:
    """resolveTheme is a pure stop selector; the proofread bundle rides along."""
    light = QPalette()
    light.setColor(QPalette.ColorRole.Base, QColor("#FFFFFF"))
    dark = QPalette()
    dark.setColor(QPalette.ColorRole.Base, QColor("#232323"))
    assert resolveTheme(light).proofread is LightStop.proofread
    assert resolveTheme(dark).proofread is DarkStop.proofread
