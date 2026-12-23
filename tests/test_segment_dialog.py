# ******************************************************************************
# Copyright (c) 2026, RoXimn. All rights reserved.
# ******************************************************************************
"""Tests for the proofread segment dialog (Phase 1: the mock-data phase).

Runs headless via the offscreen Qt platform so no window is opened.
"""

import os
from collections.abc import Generator

import pytest
from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication

from pyraya.segment_dialog import (
    MockProofreadHost,
    ProofreadHost,
    SpaceToken,
    SpaceTokenKind,
    SuggestionOption,
    SuggestionPill,
    alignTokens,
    gapRenders,
    previewText,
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
def testAlignTokensInsertsAndLocks() -> None:
    """An inserted space becomes an INSERTED token; an original space stays LOCKED."""
    words, gaps = alignTokens("dogsbark loudly", "dogs bark loudly")
    assert words == ["dogs", "bark", "loudly"]
    assert [g.kind for g in gaps] == [SpaceTokenKind.INSERTED, SpaceTokenKind.LOCKED]
    assert all(g.on for g in gaps)
    assert previewText(words, gaps) == "dogs bark loudly"


# ******************************************************************************
def testAlignTokensRemovedSpaceInsideOneSplitWord() -> None:
    """A removed space splits the word token pair around one REMOVED token."""
    words, gaps = alignTokens("e mail", "email")
    assert words == ["e", "mail"]
    assert [g.kind for g in gaps] == [SpaceTokenKind.REMOVED]
    # default on = the space is gone; toggled off restores the original text
    assert previewText(words, gaps) == "email"
    gaps[0].on = False
    assert previewText(words, gaps) == "e mail"


# ******************************************************************************
def testAlignTokensNoneSplitIsAllLocked() -> None:
    """No split outcome: the original's words, every gap LOCKED and rendering."""
    words, gaps = alignTokens("run fox", None)
    assert words == ["run", "fox"]
    assert [g.kind for g in gaps] == [SpaceTokenKind.LOCKED]
    assert previewText(words, gaps) == "run fox"


# ******************************************************************************
def testPreviewTextHonoursEveryState() -> None:
    """INSERTED renders when on; REMOVED renders when off; locked always renders."""
    locked = SpaceToken(SpaceTokenKind.LOCKED, False, " ")  # on is irrelevant
    insertedOn = SpaceToken(SpaceTokenKind.INSERTED, True, " ")
    insertedOff = SpaceToken(SpaceTokenKind.INSERTED, False, " ")
    removedOn = SpaceToken(SpaceTokenKind.REMOVED, True, " ")  # space gone
    removedOff = SpaceToken(SpaceTokenKind.REMOVED, False, " ")  # space restored
    assert previewText(["a", "b"], [locked]) == "a b"
    assert previewText(["a", "b"], [insertedOn]) == "a b"
    assert previewText(["a", "b"], [insertedOff]) == "ab"
    assert previewText(["a", "b"], [removedOn]) == "ab"
    assert previewText(["a", "b"], [removedOff]) == "a b"
    assert gapRenders(locked) is True
    with pytest.raises(ValueError):
        previewText(["a", "b"], [])


# ******************************************************************************
def testMockHostSatisfiesTheProtocol() -> None:
    """The mock implements the seam: splits, lookups, tiered suggestions, learn."""
    host = MockProofreadHost()
    assert isinstance(host, ProofreadHost)
    assert host.splitPhrase("dogsbark loudly") == "dogs bark loudly"
    assert host.splitPhrase("run fox") is None
    assert host.isKnown("dogs") is True
    assert host.isKnown("bark") is False
    tiers = [s.tier for s in host.suggestions("bark")]
    assert tiers == [0, 1, 2]
    assert [s.text for s in host.suggestions("bark")] == ["bark", "barked", "barge"]
    assert host.suggestions("run") == ()
    # learn records, succeeds, and re-evaluates as known (instance-level)
    assert host.learn("bark") is True
    assert host.learned == ["bark"]
    assert host.isKnown("bark") is True
    other = MockProofreadHost()
    assert other.isKnown("bark") is False  # no cross-instance leak


# ******************************************************************************
def testDialogModuleImportsNothingFromTheEngine() -> None:
    """The seam is the only dependency: no engine imports anywhere in the module."""
    import inspect

    import pyraya.segment_dialog as seg

    source = inspect.getsource(seg)
    for banned in ("romanalfaz", "roman_input", "RomanInputEngine", "pyraya.proofread"):
        assert banned not in source


# ******************************************************************************
def testSuggestionPillIsCheckableAndEmitsItsText(app: QApplication) -> None:
    """A pill is checkable, shows its text, and emits chosen on click."""
    pill = SuggestionPill(SuggestionOption("barked", 1))
    assert pill.isCheckable() is True
    assert pill.text() == "barked"
    fired: list[str] = []
    pill.chosen.connect(fired.append)
    pill.click()
    assert fired == ["barked"]
    assert pill.isChecked() is True


# ******************************************************************************
def testSuggestionPillSelectedShowsTick(app: QApplication) -> None:
    """Selection shows a tick prefix; unchecking restores the plain text."""
    pill = SuggestionPill(SuggestionOption("barge", 2))
    pill.click()
    assert pill.text().endswith("barge")
    assert pill.text().startswith("✓")
    pill.setChecked(False)
    assert pill.text() == "barge"


# ******************************************************************************
def testSuggestionPillTierColoursDiffer(app: QApplication) -> None:
    """The three tiers carry distinct colours (green / orange / red)."""
    styles = [SuggestionPill(SuggestionOption(f"w{t}", t)).styleSheet() for t in (0, 1, 2)]
    assert len(set(styles)) == 3
    assert all(styles)
