# ******************************************************************************
# Copyright (c) 2026, RoXimn. All rights reserved.
# ******************************************************************************
"""Tests for the palette-derived theme token set.

The theme module owns every colour the package paints: the highlighter's
ink rules, the spell-check underline, the region tint, and the roman-input
overlay's tier tints and panel. ``resolveTheme`` picks the light or dark
stop from the palette's ``Base`` role and re-derives the panel background
from that role. Runs headless via the offscreen Qt platform.
"""

import os
from collections.abc import Generator
from dataclasses import replace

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

    The light stop is the package's historic palette, retuned in place —
    every highlighter rule colour, the spell-check underline, the region
    tint, and the overlay's tints and panel — so a light theme renders as
    the stop defines.
    """
    assert LightStop.ink == QColor("#1F2937")
    assert LightStop.diacritics == QColor("#BE185D")
    assert LightStop.arabicDigits == QColor("#B45309")
    assert LightStop.latin == QColor("#1D4ED8")
    assert LightStop.asciiDigits == QColor("#6D28D9")
    assert LightStop.punctuation == QColor("#2E6B2E")
    assert LightStop.whitespace == QColor("#D9D9D9")
    assert LightStop.spellUnderline == QColor("#B22222")
    assert LightStop.regionTint == QColor(0x3B, 0x82, 0xF6, 30)
    assert LightStop.tiers == (
        QColor(0x4F, 0x9D, 0x4F, 30),
        QColor(0xE8, 0x8A, 0x1A, 30),
        QColor(0xC4, 0x3B, 0x3B, 30),
    )
    assert LightStop.selectedAlpha == 90
    assert LightStop.accentBorder == QColor(0x1D, 0x4E, 0x89)
    assert LightStop.undefinedWord == QColor(0x8A, 0x8F, 0x98, 30)
    assert LightStop.listBackground == QColor(0xFF, 0xFF, 0xFF)
    assert LightStop.listBorder == QColor(0xD0, 0xD5, 0xDD)
    assert LightStop.listText == QColor(0x00, 0x00, 0x00)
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
    assert DarkStop.punctuation == QColor("#2E6B2E")
    assert DarkStop.whitespace == QColor("#3A4159")
    assert DarkStop.spellUnderline == QColor("#F87171")
    assert DarkStop.regionTint == QColor(0x60, 0xA5, 0xFA, 30)
    assert DarkStop.tiers == (
        QColor(0x4A, 0xDE, 0x80, 30),
        QColor(0xFB, 0x92, 0x3C, 30),
        QColor(0xF8, 0x71, 0x71, 30),
    )
    assert DarkStop.selectedAlpha == 90
    assert DarkStop.accentBorder == QColor(0x30, 0x8C, 0xC6)
    assert DarkStop.undefinedWord == QColor(0xB0, 0xB4, 0xBC, 30)
    assert DarkStop.listBackground == QColor(0x23, 0x23, 0x23)
    assert DarkStop.listBorder == QColor(0x3A, 0x3F, 0x4B)
    assert DarkStop.listText == QColor(0xDF, 0xDF, 0xDF)
    assert DarkStop.gutterBackground == QColor(0x2B, 0x2B, 0x2B)
    assert DarkStop.gutterText == QColor(0x9C, 0xA3, 0xAF)
    assert DarkStop.gutterBorder == QColor(0x3A, 0x3F, 0x4B)


# ******************************************************************************
def testTierCountCoversEveryTier(app: QApplication) -> None:
    """TierCount covers every tier both stops define."""
    assert TierCount == 3
    assert TierCount == len(LightStop.tiers) == len(DarkStop.tiers)


# ******************************************************************************
def testSpellCheckUnderlineColorIsTheLightValue(app: QApplication) -> None:
    """The exported constant keeps the light underline colour."""
    assert SpellCheckUnderlineColor == LightStop.spellUnderline
    assert SpellCheckUnderlineColor == QColor("#B22222")


# ******************************************************************************
def testResolveThemeFollowsTheBase(app: QApplication) -> None:
    """resolveTheme re-derives only the panel background from the Base.

    Every other token comes from the chosen stop; the panel background
    follows the palette's own Base, so the opaque panel matches the
    document it floats over under any palette.
    """
    light = QPalette()
    light.setColor(QPalette.ColorRole.Base, QColor(0xFA, 0xFA, 0xFA))
    tokens = resolveTheme(light)
    assert tokens == replace(LightStop, listBackground=QColor(0xFA, 0xFA, 0xFA))

    dark = QPalette()
    dark.setColor(QPalette.ColorRole.Base, QColor(0x1A, 0x1A, 0x1A))
    tokens = resolveTheme(dark)
    assert tokens == replace(DarkStop, listBackground=QColor(0x1A, 0x1A, 0x1A))


# ******************************************************************************
def testStopChoiceTurnsOnBaseLightness(app: QApplication) -> None:
    """The stop is chosen by the Base role's lightness, at 0.5 the light stop.

    A mid-grey Base at exactly 0.5 lightness stays light; one step darker
    crosses into the dark stop.
    """
    atThreshold = QPalette()
    atThreshold.setColor(QPalette.ColorRole.Base, QColor(0x80, 0x80, 0x80))
    assert resolveTheme(atThreshold) == replace(LightStop, listBackground=QColor(0x80, 0x80, 0x80))

    below = QPalette()
    below.setColor(QPalette.ColorRole.Base, QColor(0x7F, 0x7F, 0x7F))
    assert resolveTheme(below) == replace(DarkStop, listBackground=QColor(0x7F, 0x7F, 0x7F))


# ******************************************************************************
def testLightStopProofreadTokensHoldTheRetunedPalette(app: QApplication) -> None:
    """Light values hold the retuned palette; one table edit fine-tunes."""
    assert isinstance(LightStop.proofread, ProofreadTokens)
    proofread = LightStop.proofread
    assert proofread.tierExact == QColor(0x4F, 0x9D, 0x4F)
    assert proofread.tierNear == QColor(0xE8, 0x8A, 0x1A)
    assert proofread.tierFar == QColor(0xC4, 0x3B, 0x3B)
    assert proofread.tierTintAlpha == 40
    assert proofread.tokenLocked == QColor(0x9C, 0xA3, 0xAF)
    assert proofread.tokenInserted == QColor(0x4F, 0x9D, 0x4F)
    assert proofread.tokenRejected == QColor(0xE8, 0x5D, 0x75)
    assert proofread.originalFieldBackground == QColor(0xF0, 0xF0, 0xF0)
    assert proofread.originalFieldBorder == QColor(0xCC, 0xCC, 0xCC)
    assert proofread.originalFieldText == QColor(0x55, 0x55, 0x55)
    # The context ink recedes toward the light background — lighter than the
    # phrase ink, so the phrase reads as the focus.
    assert proofread.originalFieldContextText == QColor(0xA3, 0xA3, 0xA3)
    assert proofread.originalFieldContextText.lightnessF() > (
        proofread.originalFieldText.lightnessF()
    )
    assert proofread.previewBackground == QColor(0xFF, 0xFF, 0xFF)
    assert proofread.previewBorder == QColor(0x9E, 0x9E, 0x9E)
    assert proofread.toggleKnob == QColor(0xFF, 0xFF, 0xFF)  # the knob stays white in both stops


# ******************************************************************************
def testDarkStopProofreadTokensHoldTheFirstGuesses(app: QApplication) -> None:
    """Dark values reuse the dark stop's hues; one table edit fine-tunes."""
    proofread = DarkStop.proofread
    assert proofread.tierExact == QColor(0x4A, 0xDE, 0x80)
    assert proofread.tokenInserted == QColor(0x4A, 0xDE, 0x80)
    assert proofread.tierNear == QColor(0xFB, 0x92, 0x3C)
    assert proofread.tierFar == QColor(0xF8, 0x71, 0x71)
    assert proofread.tokenRejected == QColor(0xF8, 0x71, 0x71)
    assert proofread.tokenLocked == QColor(0x9C, 0xA3, 0xAF)
    assert proofread.tierTintAlpha == 40
    assert proofread.originalFieldBackground == QColor(0x2B, 0x2B, 0x2B)
    assert proofread.originalFieldBorder == QColor(0x3A, 0x3F, 0x4B)
    assert proofread.originalFieldText == QColor(0x9C, 0xA3, 0xAF)
    # The context ink recedes toward the dark background — darker than the
    # phrase ink, so the phrase reads as the focus.
    assert proofread.originalFieldContextText == QColor(0x6B, 0x72, 0x80)
    assert proofread.originalFieldContextText.lightnessF() < (
        proofread.originalFieldText.lightnessF()
    )
    assert proofread.previewBackground == QColor(0xFF, 0xFF, 0xFF)  # editable paper stays white
    assert proofread.previewBorder == QColor(0x6B, 0x72, 0x80)  # mid grey (gutterText hue)
    assert proofread.toggleKnob == QColor(0xFF, 0xFF, 0xFF)  # the knob stays white in both stops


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
    """Only listBackground is re-derived; the proofread bundle rides along."""
    light = QPalette()
    light.setColor(QPalette.ColorRole.Base, QColor("#FFFFFF"))
    dark = QPalette()
    dark.setColor(QPalette.ColorRole.Base, QColor("#232323"))
    assert resolveTheme(light).proofread is LightStop.proofread
    assert resolveTheme(dark).proofread is DarkStop.proofread
