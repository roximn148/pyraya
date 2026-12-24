# PyRaya Proofread Segment Dialog — Phase 2 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Wire `ProofreadSegmentDialog` into the `PyRaya` widget and completely replace `ProofreadDialog` — a pure str→str text transformer behind the engine adapter, theme-driven colours, and targeted RTL layout directives.

**Architecture:** The dialog stays engine-free behind the `ProofreadHost` seam; a new `EngineProofreadHost` (in `segment_host.py`) adapts the shared romanalfaz engine and the widget's learn funnel. The widget owns every document span: candidates give spans + words, the dialog's parallel `results()` list maps back onto them, differences apply through the unchanged right-to-left commit. Colours migrate from the Phase 1 palette to a nested `ProofreadTokens` bundle in `theme.py`.

**Tech Stack:** Python ≥ 3.13, PySide6 (Qt), pytest (offscreen), uv, ruff, pyrefly.

**Spec:** `docs/superpowers/specs/2026-12-24-proofread-segment-dialog-phase2-design.md`

## Global Constraints

- Run everything through `uv` (`uv run pytest`, `uv run ruff …`, `uv run pyrefly check`); tests run headless via `QT_QPA_PLATFORM=offscreen` and the single shared `QApplication` fixture — never `QApplication.exec()` in a test.
- Done-gate per task: `uv run pytest` + `uv run ruff check` + `uv run ruff format --check src tests` + `uv run pyrefly check` all clean (pyrefly's "5 warnings not shown" line is the baseline, not a failure).
- `segment_dialog.py`'s source-scan ban stands: no `romanalfaz` / `roman_input` / `RomanInputEngine` / `pyraya.proofread` imports there — engine access lives only in `segment_host.py`.
- Naming: camelCase methods/functions, PascalCase classes/constants; type hints + Google-style docstrings (reST `:class:` cross-refs) on public API; lines ≤ 100 chars (ruff).
- New modules carry the copyright banner (`# Copyright (c) 2026, RoXimn. All rights reserved.`).
- No new third-party dependencies.
- Commit style: Conventional Commits `<type>(<scope>): <summary>`; only Task 7 is breaking (`!` + `BREAKING CHANGE:` footer).
- Windows console is cp1252 — set `PYTHONIOENCODING=utf-8` only if a script prints non-ASCII; tests never print it.
- Never stage IDE/editor files.

## Review Focus

1. **Mixed accept/skip commit** — only some phrases accepted in a sweep: skipped phrases must pass through verbatim even when their rendered text would differ (e.g. an unaccepted segmentation insertion); only accepted differences are written. Pinned: Task 1 `testResultsAreParallelAndPassThroughSkippedPhrases`; Task 6's commit-as-one-undo pin.
2. **Accepted-but-unchanged phrase** — accepting a phrase whose rendered text equals its original must not enable Commit nor write anything. Pinned: Task 1 `testCommitGateStaysDisabledForUnchangedAccept`.
3. **Empty items** — zero candidates: the dialog opens gracefully (nav + Commit disabled, `results() == []`) and the widget's zero-candidate sweep still clears `hasErrors` without opening. Pinned: Task 1's extended `testEmptyItemsOpensGracefully` (the existing pin at :645 plus the `results() == []` and Commit-disabled assertions); Task 6's retargeted zero-candidates test.
4. **Engine unavailable** — the adapter degrades gracefully: no split, no suggestions, words flagged unknown, learn fails with inline feedback; no crash. Pinned: Task 2 `testEngineHostDegradesGracefullyWhenUnavailable`.
5. **No-op palette change** — re-setting the same palette must not change the dialog's geometry, state, or gate; a real swap restyles from the new stop. Pinned: Task 4 `testNoOpPaletteChangeLeavesTheDialogUnchanged` + the swap pins.

## File Structure

- **Create** `src/pyraya/segment_host.py` — `EngineProofreadHost`, the engine-backed `ProofreadHost`; one responsibility: translate seam calls into engine-wrapper calls.
- **Modify** `src/pyraya/segment_dialog.py` — contract reshape (Task 1), theme-token consumption (Task 4), layout directives (Task 5).
- **Modify** `src/pyraya/theme.py` — the `ProofreadTokens` bundle (Task 3).
- **Modify** `src/pyraya/pyraya_widget.py` — import swap, tracker retype, `_runProofreadDialog` rewrite (Task 6).
- **Modify** `src/pyraya/__init__.py` — export swap (Task 7).
- **Delete** `src/pyraya/proofread.py` (Task 7).
- **Tests:** `tests/test_segment_dialog.py` (Tasks 1, 4, 5), `tests/test_proofread.py` (Tasks 2, 6, 7), `tests/test_theme.py` (Task 3).
- **Docs:** `README.md`, `AGENTS.md`, Phase 1 spec status note (Task 8).

Task order: 1 → 2 → 3 → 4 → 5 → 6 → 7 → 8. Tasks 1-3 are mutually independent; 4 needs 3; 5 follows 4 (stylesheet machinery); 6 needs 1, 2, 4, 5; 7 needs 6; 8 needs 6, 7.

---

### Task 1: Reshape the dialog contract to str→str

**Files:**
- Modify: `src/pyraya/segment_dialog.py` — `ProofreadPhrase` (:1097-1132), `ProofreadSegmentDialog.__init__` (:1152-1182), `_buildState` (:1186-1199), `queuedChanges` (:2032-2050, deleted), `_refreshCommitGate` (:2052-2054), class docstring (:1136-1150)
- Test: `tests/test_segment_dialog.py` — `_dialog` helper (:590-594), `SAMPLE` (:597-601), every `queuedChanges()` assertion (e.g. :1281, :1384-1415)

**Interfaces:**
- Consumes: `previewText` (:321), `alignTokens` (:237), `MockProofreadHost` (:172) — all existing.
- Produces: `ProofreadSegmentDialog(items: Sequence[str], host: ProofreadHost | None = None, parent: QWidget | None = None)`; `results() -> list[str]` (parallel to `items`; Task 6 consumes it); `ProofreadPhrase` without `start`/`end`; `queuedChanges()` gone.

- [ ] **Step 1: Reshape the test suite (RED)**

Change the helper and fixture first, then the assertions:

```python
def _dialog(
    items: list[str], host: ProofreadHost | None = None
) -> ProofreadSegmentDialog:
    """Build a segment dialog over the mock host (house helper pattern)."""
    return ProofreadSegmentDialog(items, host)


SAMPLE: list[str] = ["dogsbark loudly", "e mail", "run fox"]
```

Replace every `queuedChanges()` assertion with the parallel-list equivalent (mock host: only `"dogsbark loudly"` splits → `"dogs bark loudly"`; accepting phrase 0 renders that, the other two stay verbatim). Example for the :1384-1415 block:

```python
assert dialog.results() == ["dogsbark loudly", "e mail", "run fox"]  # nothing accepted
dialog._acceptButton.click()  # phrase 0 accepted, advances to phrase 1
assert dialog.results() == ["dogs bark loudly", "e mail", "run fox"]
```

Add the Review-Focus pins:

```python
def testResultsAreParallelAndPassThroughSkippedPhrases(app: QApplication) -> None:
    """Accepted phrase 0 renders its split; skipped phrases stay verbatim."""
    dialog = _dialog(SAMPLE)
    dialog._acceptButton.click()
    assert dialog.results() == ["dogs bark loudly", "e mail", "run fox"]


def testCommitGateStaysDisabledForUnchangedAccept(app: QApplication) -> None:
    """Accepting 'e mail' (no split, no edits) changes nothing: gate stays off."""
    dialog = _dialog(SAMPLE)
    _child(dialog, QPushButton, "navNext").click()  # phrase 1
    _child(dialog, QPushButton, "acceptButton").click()
    assert dialog.results() == ["dogsbark loudly", "e mail", "run fox"]
    assert not _child(dialog, QPushButton, "commitButton").isEnabled()


def testCommitGateEnablesOnAnyDifference(app: QApplication) -> None:
    dialog = _dialog(SAMPLE)
    dialog._acceptButton.click()
    assert _child(dialog, QPushButton, "commitButton").isEnabled()
    _child(dialog, QPushButton, "navPrev").click()  # back to accepted phrase 0
    _child(dialog, QPushButton, "resetButton").click()  # clears accepted, re-derives
    assert not _child(dialog, QPushButton, "commitButton").isEnabled()
```

Keep the Phase 1 empty-items graceful-open pin; add to it `assert dialog.results() == []` and the Commit-disabled assertion.

- [ ] **Step 2: Run the reshaped suite to verify it fails**

Run: `uv run pytest tests/test_segment_dialog.py -q`
Expected: FAIL — the constructor still expects `(start, end, original)` triples (`TypeError`/`ValueError` on unpacking, or `results` missing).

- [ ] **Step 3: Reshape the contract in `segment_dialog.py`**

- `ProofreadPhrase`: delete the `start: int` / `end: int` fields and their two docstring lines.
- Constructor: `items: Sequence[str]`; docstring Args updated ("the original phrase texts; the dialog never sees document positions"); state build becomes `self._buildState(original) for original in items`.
- `_buildState(self, original: str) -> ProofreadPhrase` — drops the span arguments.
- New accessor:

```python
def results(self) -> list[str]:
    """One output per input phrase, parallel to the constructor's *items*.

    An accepted phrase yields its rendered text (:func:`previewText`); an
    unaccepted (skipped) phrase — or an accepted one whose render equals its
    original — yields its original verbatim, so the list is always full and
    the widget's difference-filter never misaligns.
    """
    return [
        previewText(state.words, state.gaps) if state.accepted else state.original
        for state in self._phraseStates
    ]
```

- `_refreshCommitGate`: `self._commitButton.setEnabled(any(out != orig for out, orig in zip(self.results(), (s.original for s in self._phraseStates))))` — same call sites (:1594, :1827 and the navigation path via `_rederive`), new computation.
- Delete `queuedChanges()` entirely.
- Class docstring: drop "(Phase 1: mock data)"; state the str→str contract and that applying output is the host's job.

- [ ] **Step 4: Run the suite to verify it passes**

Run: `uv run pytest tests/test_segment_dialog.py -q`
Expected: PASS (all ~85, reshaped).

- [ ] **Step 5: Full gate + commit**

Run: `uv run pytest -q` and the three-tool gate. Expected: green.

```bash
git add src/pyraya/segment_dialog.py tests/test_segment_dialog.py
git commit -m "feat(widget): reshape the segment dialog's contract to str-in-str-out"
```

---

### Task 2: EngineProofreadHost adapter

**Files:**
- Create: `src/pyraya/segment_host.py`
- Test: `tests/test_proofread.py` (adapter pins; reuses the local `app` fixture :24-30 and the `_sharedEngine` import :20)

**Interfaces:**
- Consumes: `RomanInputEngine.segmentPhrase` / `.hasWord` / `.suggestArabicTiers` (`roman_input.py:414/:394/:346` — all return guarded values when the engine is unavailable); `SuggestionOption(text: str, tier: int)` (`segment_dialog.py:62`); the `ProofreadHost` protocol (`segment_dialog.py:104`).
- Produces: `EngineProofreadHost(engine: RomanInputEngine, learn: Callable[[str], str | None])` implementing `splitPhrase` / `isKnown` / `suggestions` / `learn`. Task 6 constructs it. Not exported from `pyraya` yet (Task 7).

- [ ] **Step 1: Write the failing adapter tests**

In `tests/test_proofread.py` (import `from pyraya.segment_host import EngineProofreadHost` and `from pyraya.segment_dialog import SuggestionOption`):

```python
def testEngineHostSplitPhraseForwardsToTheEngine(app: QApplication) -> None:
    host = EngineProofreadHost(_sharedEngine.engine(), learn=lambda word: None)
    assert host.splitPhrase("کےمیں") == "کے میں"
    assert host.splitPhrase("کتاب") is None  # nothing to insert


def testEngineHostIsKnownForwardsToTheEngine(app: QApplication) -> None:
    host = EngineProofreadHost(_sharedEngine.engine(), learn=lambda word: None)
    assert host.isKnown("کتاب") is True
    assert host.isKnown("خلمق") is False


def testEngineHostSuggestionsMapArabicTextAndTier(app: QApplication) -> None:
    engine = _sharedEngine.engine()
    host = EngineProofreadHost(engine, learn=lambda word: None)
    options = host.suggestions("خلمق")
    assert all(isinstance(option, SuggestionOption) for option in options)
    expected = [
        SuggestionOption(text=suggestion.arabic, tier=tier)
        for suggestion, tier in engine.suggestArabicTiers("خلمق")
    ]
    assert list(options) == expected
    tiers = [option.tier for option in options]
    assert tiers == sorted(tiers)  # the wrapper's ascending order rides through


def testEngineHostLearnGatesOnTheFunnelResult(app: QApplication) -> None:
    calls: list[str] = []
    host = EngineProofreadHost(_sharedEngine.engine(), learn=calls.append)
    assert host.learn("قلم") is True
    assert calls == ["قلم"]  # exactly one funnel call per learn
    failing = EngineProofreadHost(_sharedEngine.engine(), learn=lambda word: None)
    assert failing.learn("قلم") is False


def testEngineHostDegradesGracefullyWhenUnavailable(app: QApplication) -> None:
    engine = RomanInputEngine()
    engine._alfaz = None
    engine.available = False
    host = EngineProofreadHost(engine, learn=lambda word: None)
    assert host.splitPhrase("کےمیں") is None
    assert host.isKnown("کتاب") is False
    assert list(host.suggestions("خلمق")) == []
    assert host.learn("قلم") is False
```

- [ ] **Step 2: Run to verify they fail**

Run: `uv run pytest tests/test_proofread.py -q -k EngineHost`
Expected: FAIL — `ModuleNotFoundError: No module named 'pyraya.segment_host'`.

- [ ] **Step 3: Implement `src/pyraya/segment_host.py`**

Copyright banner, module docstring (the engine-backed `ProofreadHost` the seam anticipated; the dialog module stays engine-free by design), then:

```python
class EngineProofreadHost:
    """The :class:`~pyraya.segment_dialog.ProofreadHost` over the shared engine.

    Pure forwarding: every engine wrapper already guards an unavailable
    engine (``None`` / ``False`` / ``[]``), so the adapter adds no fallbacks
    of its own. The learn callback follows the widget's funnel contract —
    the accepted word or ``None``; the seam only needs the boolean.
    """

    def __init__(
        self, engine: RomanInputEngine, learn: Callable[[str], str | None]
    ) -> None:
        ...

    def splitPhrase(self, text: str) -> str | None:
        """Forward to :meth:`RomanInputEngine.segmentPhrase`."""
        return self._engine.segmentPhrase(text)

    def isKnown(self, word: str) -> bool:
        """Forward to :meth:`RomanInputEngine.hasWord`."""
        return self._engine.hasWord(word)

    def suggestions(self, word: str) -> Sequence[SuggestionOption]:
        """Map each ``(suggestion, tier)`` pair to ``SuggestionOption(s.arabic, tier)``."""
        return [
            SuggestionOption(text=suggestion.arabic, tier=tier)
            for suggestion, tier in self._engine.suggestArabicTiers(word)
        ]

    def learn(self, text: str) -> bool:
        """The funnel's result gates the boolean; exactly one call per learn."""
        return self._learn(text) is not None
```

Imports: `from collections.abc import Callable, Sequence`; `from .roman_input import RomanInputEngine`; `from .segment_dialog import SuggestionOption`. Google-style docstrings with `Args:` on the public methods; full docstrings on each seam method (the protocol's docstrings at `segment_dialog.py:112-155` are the wording source).

- [ ] **Step 4: Run to verify they pass**

Run: `uv run pytest tests/test_proofread.py -q -k EngineHost`
Expected: PASS (5 tests).

- [ ] **Step 5: Full gate + commit**

Run: `uv run pytest -q` + the three-tool gate. Expected: green (the old-dialog tests still pass — the module is untouched).

```bash
git add src/pyraya/segment_host.py tests/test_proofread.py
git commit -m "feat(widget): add the engine-backed proofread host adapter"
```

---

### Task 3: ProofreadTokens in theme.py

**Files:**
- Modify: `src/pyraya/theme.py` — new `ProofreadTokens` dataclass (above `ThemeTokens` :29), `ThemeTokens.proofread` field, `LightStop` (:82-106) and `DarkStop` (:114-138) constructions, module docstring
- Test: `tests/test_theme.py`

**Interfaces:**
- Consumes: existing `ThemeTokens`, `LightStop`, `DarkStop`, `resolveTheme`.
- Produces: `ProofreadTokens` (frozen dataclass, 12 fields: 11 `QColor` + `tierTintAlpha: int`); `ThemeTokens.proofread: ProofreadTokens`; `LightStop.proofread` (byte-identical to the Phase 1 palette); `DarkStop.proofread` (first guesses). Tasks 4-5 consume; `theme.py`'s `__init__` re-export path is unchanged (no new package exports).

- [ ] **Step 1: Write the failing token tests**

In `tests/test_theme.py` (add `ProofreadTokens` to the existing import block :23-27):

```python
def testLightStopProofreadTokensMatchThePhase1Palette(app: QApplication) -> None:
    """The light stop carries the Phase 1 palette byte-identically."""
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
    assert proofread.originalFieldText == QColor(0x6F, 0x6F, 0x6F)
    assert proofread.previewBackground == QColor(0xFF, 0xFF, 0xFF)
    assert proofread.previewBorder == QColor(0x9E, 0x9E, 0x9E)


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
    assert proofread.previewBackground == QColor(0xFF, 0xFF, 0xFF)  # editable paper stays white
    assert proofread.previewBorder == QColor(0x6B, 0x72, 0x80)  # mid grey (gutterText hue)


def testResolveThemePassesTheProofreadBundleThrough(app: QApplication) -> None:
    """Only listBackground is re-derived; the proofread bundle rides along."""
    light = QPalette()
    light.setColor(QPalette.ColorRole.Base, QColor("#FFFFFF"))
    dark = QPalette()
    dark.setColor(QPalette.ColorRole.Base, QColor("#232323"))
    assert resolveTheme(light).proofread is LightStop.proofread
    assert resolveTheme(dark).proofread is DarkStop.proofread
```

(The palette-construction pattern follows the existing `resolveTheme` tests in the same file; `QPalette`/`QColor` are already imported there.)

- [ ] **Step 2: Run to verify they fail**

Run: `uv run pytest tests/test_theme.py -q -k roofread`
Expected: FAIL — `AttributeError: ... has no attribute 'proofread'` (the field does not exist yet).

- [ ] **Step 3: Implement the bundle in `theme.py`**

- New frozen dataclass `ProofreadTokens` **above** `ThemeTokens` (it is referenced as a field type), with the 12 fields in the order above and an `Args:` docstring naming each colour's role (tier tints, marker colours, the read-only Original-field surface, the editable-paper preview surface). Class docstring notes the unknown-word underline is NOT here — it reuses `ThemeTokens.spellUnderline`.
- `ThemeTokens`: add `proofread: ProofreadTokens` as the last field (after `gutterBorder`) + one docstring line. No default — both stops construct it explicitly.
- `LightStop`: add `proofread=ProofreadTokens(...)` with the Phase 1 construction-site values exactly as pinned in Step 1.
- `DarkStop`: add `proofread=ProofreadTokens(...)` with the first guesses as pinned in Step 1.
- Module docstring: one clause — the proofread dialog's tokens join the bundle list.
- `resolveTheme` is unchanged (`dataclasses.replace` passes the nested bundle through).

- [ ] **Step 4: Run to verify they pass**

Run: `uv run pytest tests/test_theme.py -q`
Expected: PASS. Then the full suite: `uv run pytest -q` — expected green (nothing else constructs `ThemeTokens`; the two stops are the only sites).

- [ ] **Step 5: Commit**

```bash
git add src/pyraya/theme.py tests/test_theme.py
git commit -m "feat(widget): add the proofread token bundle to the theme stops"
```

---

### Task 4: Migrate the dialog to the theme tokens

**Files:**
- Modify: `src/pyraya/segment_dialog.py` — delete `_Phase1Palette` + `_PALETTE` (:386-428) and `tierColor` (:432-446); rewire every consumption site: `_wordRevertStyleSheet` (:450-463), `_originalFieldStyleSheet` (:467-482), `SuggestionPill._refreshStyle` (:518-541), `_drawSpaceGlyph` (:606-665), `SegmentPreviewWidget` (underline :738, `paintEvent` :962-1008, `changeEvent` :825, `_paintGapMarkers` :1009), `_refreshWordRevertStyle` (:1773), the row-height probe (:1509); add `ProofreadSegmentDialog.changeEvent`.
- Test: `tests/test_segment_dialog.py`

**Interfaces:**
- Consumes: `resolveTheme`, `ThemeTokens` (`.proofread`, `.spellUnderline`) — Task 3.
- Produces: a palette-driven dialog; `ProofreadSegmentDialog.changeEvent` handles `PaletteChange`. No new public API. The light look stays byte-identical (LightStop == the old palette), so every existing pixel/style pin keeps passing.

- [ ] **Step 1: Write the failing retheme tests**

In `tests/test_segment_dialog.py` (dark-palette construction follows `test_theming.py`'s pattern — a `QPalette` with a dark `Base`):

```python
def testOriginalFieldStyleSheetFollowsThePalette(app: QApplication) -> None:
    dialog = _dialog(SAMPLE)
    field = _child(dialog, QLineEdit, "originalEdit")
    assert "f0f0f0" in field.styleSheet()
    dialog.setPalette(_darkPalette())  # test_theming.py's construction
    assert "2b2b2b" in field.styleSheet()


def testWordRevertPillSelectionFollowsTheSpellUnderline(app: QApplication) -> None:
    """The selected Word pill's outline is the stop's spellUnderline."""
    dialog = _dialog(SAMPLE)  # phrase 0's unknown word is 'bark'
    pill = _child(dialog, QPushButton, "wordRevertButton")
    pill.click()  # takes the selection
    assert "b22222" in pill.styleSheet()
    dialog.setPalette(_darkPalette())
    assert "f87171" in pill.styleSheet()


def testSuggestionPillTintFollowsThePalette(app: QApplication) -> None:
    dialog = _dialog(SAMPLE)  # phrase 0: three suggestion pills
    before = [_pill.styleSheet() for _pill in dialog._pills()]
    dialog.setPalette(_darkPalette())
    after = [_pill.styleSheet() for _pill in dialog._pills()]
    assert before != after
    # the dark exact tier is (0x4A, 0xDE, 0x80) — its components ride the tint
    assert any("222" in sheet and "128" in sheet for sheet in after)


def testNoOpPaletteChangeLeavesTheDialogUnchanged(app: QApplication) -> None:
    dialog = _dialog(SAMPLE)
    dialog._acceptButton.click()
    dialog._goToPhrase(0)
    size = dialog.size()
    results = dialog.results()
    gate = _child(dialog, QPushButton, "commitButton").isEnabled()
    dialog.setPalette(QPalette(dialog.palette()))  # an equal copy — a no-op swap
    assert dialog.size() == size
    assert dialog.results() == results
    assert _child(dialog, QPushButton, "commitButton").isEnabled() == gate
    assert dialog.currentIndex() == 0


def testAcceptedMarkerGreenFollowsThePalette(app: QApplication) -> None:
    """The preview resolves per paint: the accepted border tracks the stop."""
    dialog = _dialog(SAMPLE)
    dialog._acceptButton.click()  # phrase 0 accepted, advances to 1
    dialog._goToPhrase(0)  # back to the accepted phrase — marker on
    light = dialog._preview.grab().toImage()
    assert _hasGreenNear(light, (0x4F, 0x9D, 0x4F))  # the marker-scan helper pattern
    dialog.setPalette(_darkPalette())
    dark = dialog._preview.grab().toImage()
    assert _hasGreenNear(dark, (0x4A, 0xDE, 0x80))
```

`_hasGreenNear` / `_darkPalette` are small local helpers: the former scans for a pixel within the existing `_MARKER_SCAN_TOLERANCE` pattern's tolerance of the target RGB (the marker-scan tests are the precedent); the latter builds the dark palette. `_pills()` is the dialog's existing accessor (:1783).

- [ ] **Step 2: Run to verify they fail**

Run: `uv run pytest tests/test_segment_dialog.py -q -k "Palette or Green"`
Expected: FAIL — stylesheets are built once from `_PALETTE` and never re-applied; the preview paints the fixed palette.

- [ ] **Step 3: Migrate the consumption sites**

- Import `from .theme import ProofreadTokens, ThemeTokens, resolveTheme` (the source-scan ban does not cover `theme`).
- Delete `_Phase1Palette`, its `_PALETTE` construction, and `tierColor`.
- Thread the resolved stop through the consumers — resolve once per call from the owning widget's palette (`resolveTheme(widget.palette())`); no module-level colour constants remain:
  - `_wordRevertStyleSheet(selected: bool, theme: ThemeTokens) -> str` — outline `theme.spellUnderline` when selected (the underline colour is reused, per spec §5), border `theme.proofread.tokenLocked` otherwise. Call sites: `_refreshWordRevertStyle` (:1773) and the build-time height probe (:1509 — height is font-driven, colour irrelevant, but the signature must match).
  - `_originalFieldStyleSheet(theme: ThemeTokens) -> str` — the three surface fields off `theme.proofread`; call site `_buildUi` (:1248).
  - `SuggestionPill._refreshStyle` — resolve `theme = resolveTheme(self.palette())`; tier colour inline (0 → `proofread.tierExact`, 1 → `tierNear`, else `tierFar`); tint alpha `proofread.tierTintAlpha`.
  - `_drawSpaceGlyph(..., theme: ThemeTokens)` — the locked brush / inserted pen / rejected pen off `theme.proofread`; callers (`_LegendGlyph.paintEvent` :1082, `_paintGapMarkers` :1009) resolve from their own palette per paint.
  - `SegmentPreviewWidget`: underline colour (:738) resolves `resolveTheme(self.palette()).spellUnderline` at render time; `paintEvent` resolves the stop once — background `proofread.previewBackground`, accepted border `proofread.tokenInserted`, else `proofread.previewBorder` (per paint, the overlay's precedent — no paint hook).
- `SegmentPreviewWidget.changeEvent` (:825, exists): on `PaletteChange`, re-apply the render (re-resolving the underline) and `update()`.
- New `ProofreadSegmentDialog.changeEvent`: on `QEvent.Type.PaletteChange`, re-apply `_originalEdit`'s stylesheet, call `_refreshWordRevertStyle()`, and refresh every pill's style (`for pill in self._pills(): pill._refreshStyle()` — same-module private access, the house idiom); always `super().changeEvent(event)` after. Per-paint widgets (preview, legend glyphs) need no hook — the palette-change repaint carries them.
- A no-op swap re-applies identical stylesheets — harmless, view-only; the state-invariance pin is the contract (spec §5).

- [ ] **Step 4: Run to verify they pass**

Run: `uv run pytest tests/test_segment_dialog.py tests/test_theme.py -q`
Expected: PASS — every pre-existing light-look pin passes unchanged (LightStop is byte-identical to the old palette).

- [ ] **Step 5: Full gate + commit**

Run: `uv run pytest -q` + the three-tool gate. Expected: green.

```bash
git add src/pyraya/segment_dialog.py tests/test_segment_dialog.py
git commit -m "feat(widget): drive the segment dialog's colours from the theme tokens"
```

---

### Task 5: Targeted RTL layout directives

**Files:**
- Modify: `src/pyraya/segment_dialog.py` — `_buildUi` (Original field :1241-1249; unknown group :1297-1306), `_buildWordReview` (pill row :1528-1544; Manual Edit row :1546-1558), class docstring (:1146-1149's "direction-agnostic" clause)
- Test: `tests/test_segment_dialog.py`

**Interfaces:**
- Consumes: nothing new.
- Produces: the layout-direction pins below. No API change. The pill insert logic (:1806, pills go before the row's last item — the trailing stretch) is unchanged: under RTL the first pill lands rightmost and the row flows right-to-left naturally.

The directive (spec §6): **no wholesale flip.** The Spell Check form group goes RTL (labels right, fields left; the Word row, pill row, Manual Edit row, and Accept row mirror with it); the Manual Edit box carries the RTL flag explicitly with right-aligned inner text and the Learn button on its left; the Original Text field centers its text (RTL/LTR agnostic); everything outside the group (nav bar, segment group, preview, legend, footer) keeps its current orientation.

- [ ] **Step 1: Write the failing layout tests**

```python
def testOriginalFieldTextIsCentered(app: QApplication) -> None:
    dialog = _dialog(SAMPLE)
    field = _child(dialog, QLineEdit, "originalEdit")
    assert field.alignment() & Qt.AlignmentFlag.AlignHCenter


def testUnknownGroupAndManualEditCarryTheRtlFlag(app: QApplication) -> None:
    dialog = _dialog(SAMPLE)
    group = _child(dialog, QGroupBox, "unknownGroup")
    assert group.layoutDirection() == Qt.LayoutDirection.RightToLeft
    edit = _child(dialog, QLineEdit, "manualEdit")
    assert edit.layoutDirection() == Qt.LayoutDirection.RightToLeft  # explicit flag
    row = _child(dialog, QWidget, "suggestionRow")
    assert row.layoutDirection() == Qt.LayoutDirection.RightToLeft  # inherited


def testPillsFlowRightToLeft(app: QApplication) -> None:
    """The first suggestion pill sits rightmost; the row flows right-to-left."""
    dialog = _dialog(SAMPLE)  # phrase 0: 'bark' with three suggestions
    dialog.show()  # offscreen: resolves the geometry
    pills = dialog._pills()
    assert len(pills) == 3
    assert pills[0].geometry().x() > pills[-1].geometry().x()


def testLearnButtonSitsLeftOfTheEditBox(app: QApplication) -> None:
    dialog = _dialog(SAMPLE)
    dialog.show()
    learn = _child(dialog, QPushButton, "learnButton")
    edit = _child(dialog, QLineEdit, "manualEdit")
    assert learn.geometry().right() <= edit.geometry().left()
```

(`QLineEdit`, `QGroupBox`, `QWidget`, `QPushButton`, `Qt` imports follow the file's existing import block; if offscreen geometry does not resolve from `show()` alone, force it the way the roman-input tests force layout activation — `layout().invalidate()` + `layout().activate()` — before reading geometry.)

- [ ] **Step 2: Run to verify they fail**

Run: `uv run pytest tests/test_segment_dialog.py -q -k "Centered or Rtl or RightToLeft"`
Expected: FAIL — alignment is default, directions are LeftToRight.

- [ ] **Step 3: Apply the directives**

- `_buildUi`, after `self._originalEdit.setReadOnly(True)` (:1243): `self._originalEdit.setAlignment(Qt.AlignmentFlag.AlignHCenter)` — comment: centered reads RTL/LTR agnostic like the preview's run.
- `_buildUi`, after the unknown group's layout is set (:1305): `self._unknownGroup.setLayoutDirection(Qt.LayoutDirection.RightToLeft)` — comment: the form layout flows right-to-left per the Phase 2 directive; every row inside mirrors with it.
- `_buildWordReview`, at the Manual Edit box (:1550-1551): `self._manualEdit.setLayoutDirection(Qt.LayoutDirection.RightToLeft)` — the explicit flag pins the right-aligned inner text (the user's directive), independent of inheritance.
- Update the stale comments: row 3's "Learn Word button on the right" → left (:1546); the pill-row stretch comment (:1534) — under RTL the stretch trails on the left and the pills pack right, first pill rightmost; the class docstring's "direction-agnostic: Phase 2's RTL flip is one setLayoutDirection call" (:1146-1147) → the targeted-directive wording.
- No change to the pill insert logic (:1806), the Word row's item order, the Accept row, nav, or footer.

- [ ] **Step 4: Run the suite; fix only placement-dependent assertions**

Run: `uv run pytest tests/test_segment_dialog.py -q`
Expected: PASS after updating any assertion that pinned visual placement (coordinates/order) the flip moved — creation-order and behavior pins survive untouched. If none break, note that in the commit message.

- [ ] **Step 5: Full gate + commit**

Run: `uv run pytest -q` + the three-tool gate. Expected: green.

```bash
git add src/pyraya/segment_dialog.py tests/test_segment_dialog.py
git commit -m "feat(widget): apply the targeted RTL layout directives to the segment dialog"
```

---

### Task 6: Wire the widget to the segment dialog

**Files:**
- Modify: `src/pyraya/pyraya_widget.py` — import (:69), tracker type (:901), `_runProofreadDialog` (:1964-1978)
- Test: `tests/test_proofread.py` — import (:18) + the 13 dialog-opening widget tests; the 10 old-dialog-internal tests (:156-353) and the old import stay until Task 7

**Interfaces:**
- Consumes: `ProofreadSegmentDialog(items, host, parent)` + `results()` (Task 1); `EngineProofreadHost` (Task 2); `_ensureEngine()` (:1798), `_learnDialog(trigger, prefill) -> str | None` (:1823), `_proofreadCandidates()` (:1916), `_learnCandidateSpan()` (:1893), `_applyProofreadChanges()` (:1981 — unchanged); the overlay-sync gate (:2057) and the font push (:3956-3958) — unchanged mechanics, retyped tracker.
- Produces: the widget opens `ProofreadSegmentDialog`; `_activeProofreadDialog: ProofreadSegmentDialog | None`.

- [ ] **Step 1: Retarget the 13 dialog-opening tests (RED)**

Import (keep the old import — the 10 old-dialog tests still use it until Task 7):

```python
from pyraya.segment_dialog import ProofreadSegmentDialog
```

Swap every `monkeypatch.setattr(ProofreadDialog, "exec", ...)` to `ProofreadSegmentDialog` and adapt each test's UI legs to the new dialog's objectNames (`navPrev`/`navNext`, `acceptButton`, `resetButton`, `cancelButton`, `commitButton`, `wordRevertButton`, `learnButton`, `manualEdit`). Per-test notes:

- `testProofreadDocumentZeroCandidatesClearsFlagWithoutOpening` (:420) — patched class swap only; behavior identical.
- `testProofreadDocumentOpensDialogWithCollectedItems` (:440) — `itemCount() == 2`, `currentWord() == "خلمق"`; `_nextButton.click()` → `_child(dialog, QPushButton, "navNext").click()`.
- `testProofreadDocumentMenuActionTriggersSweep` (:481) — class swap.
- `testProofreadCommitPreservesExplicitRegionTag` (:501) — accept flow via `acceptButton`, commit via `exec` returning `Accepted`; the stored-tag assertion on the replaced span is unchanged.
- `testProofreadWordMenuOpensSingleItem` (:521) — class swap; `itemCount() == 1`.
- `testProofreadCommitAppliesQueuedChangesAsOneUndo` (:544) — the dialog side now accepts via `acceptButton`; the widget maps `results()` onto spans; the one-logical-undo assertion is unchanged (`_applyProofreadChanges` untouched).
- `testProofreadCommitAllResolvedClearsFlag` (:575) — retarget the accept/commit legs.
- `testProofreadCancelDiscardsQueue` (:597) — `cancelButton`/`Rejected` path; document untouched.
- `testProofreadLearnRoutesThroughWidgetFunnel` (:614) — retarget; add the exactly-one-funnel-call pin.
- `testProofreadLearnDifferentWordNotWrittenToSegmentOrDocument` (:646) — **premise dies**; replace with `testProofreadLearnWritesTheBoxTextNotTheFunnelReturn`: the funnel returns a word different from the box text; on success the box text is what substitutes into the slot and (after Commit) lands in the document — the funnel's return never reaches the document.
- `testProofreadDialogGetsEditorFontAtCreation` (:666) — the new dialog takes the parent's font at construction (`parent=self`); assert the captured dialog's font equals the widget's.
- `testOpenProofreadDialogFollowsALiveFontChange` (:687) — same structure; the tracked-dialog push at :3956 is unchanged.
- `testProofreadDialogCascadeDoesNotActivateTheOverlay` (:705) — the gate at :2057 is unchanged; retarget the construction + cascade legs.

The 8 dialog-free tests stay untouched (4 `hasErrors` + 4 menu/candidate).

- [ ] **Step 2: Run to verify they fail**

Run: `uv run pytest tests/test_proofread.py -q`
Expected: FAIL — the widget still constructs `ProofreadDialog`; the patched `ProofreadSegmentDialog.exec` is never captured.

- [ ] **Step 3: Rewire the widget**

- :69: replace `from .proofread import ProofreadDialog` with `from .segment_dialog import ProofreadSegmentDialog` and `from .segment_host import EngineProofreadHost`.
- :901: `self._activeProofreadDialog: ProofreadSegmentDialog | None = None`.
- `_runProofreadDialog`:

```python
def _runProofreadDialog(self, items: Sequence[tuple[int, int, str]]) -> None:
    """Construct, show, and commit the PyRaya-owned proofreading dialog."""
    host = EngineProofreadHost(
        self._ensureEngine(),
        lambda word: self._learnDialog(word, prefill=word),
    )
    dialog = ProofreadSegmentDialog([word for _, _, word in items], host, parent=self)
    dialog.setFont(QFont(self.font()))
    self._activeProofreadDialog = dialog
    try:
        if dialog.exec() == QDialog.DialogCode.Accepted:
            changes = [
                (start, end, output)
                for (start, end, original), output in zip(items, dialog.results())
                if output != original
            ]
            self._applyProofreadChanges(changes)
    finally:
        self._activeProofreadDialog = None
```

- Untouched: the menu entries and gating (:3194-3246), `_proofreadCandidates`, `_learnCandidateSpan`, `_proofreadDocument` (the zero-candidate sweep still clears `hasErrors` without opening), `_applyProofreadChanges`, the `_syncOverlay` gate, the `_applyEditorFont` push.

- [ ] **Step 4: Run to verify they pass**

Run: `uv run pytest tests/test_proofread.py -q`
Expected: PASS (the 10 old-dialog-internal tests still pass — the old module is alive until Task 7).

- [ ] **Step 5: Full gate + commit**

Run: `uv run pytest -q` + the three-tool gate. Expected: green.

```bash
git add src/pyraya/pyraya_widget.py tests/test_proofread.py
git commit -m "feat(widget): wire the proofread menu to the segment dialog"
```

---

### Task 7: Remove the old ProofreadDialog (breaking)

**Files:**
- Delete: `src/pyraya/proofread.py` (355 lines)
- Modify: `src/pyraya/__init__.py` — import (:22), `__all__` (:94)
- Test: `tests/test_proofread.py` — delete the 10 old-dialog-internal tests (:156-353), drop the old import (:18), update the module docstring (:4)

**Interfaces:**
- Consumes: nothing.
- Produces: the final public surface — `ProofreadSegmentDialog`, `ProofreadHost`, `SuggestionOption` (from `segment_dialog`), `EngineProofreadHost` (from `segment_host`); `ProofreadDialog` is gone.

- [ ] **Step 1: Delete the 10 old-dialog-internal tests**

Remove from `tests/test_proofread.py`: `testProofreadDialogShowsOriginalAndSegmentationOutcome`, `testProofreadDialogFlaggedSegmentOffersSuggestionsAndLearn`, `testProofreadDialogSuggestionsDoNotRouteThroughRomanization`, `testProofreadDialogLearnReevaluatesFlags`, `testProofreadDialogLearnDifferentWordDoesNotChangeSegment`, `testProofreadDialogNavigationAcceptSkipAndCommitState`, `testProofreadDialogAcceptAndSkipStayAtTheLastItem`, `testProofreadDialogUnchangedAcceptQueuesNothing`, `testProofreadDialogCommitAndCancelButtons`, `testProofreadDialogCheckboxResetsCheckedAtOpen`. Drop `from pyraya.proofread import ProofreadDialog` (:18) and any import that goes unused (ruff catches them — e.g. `QComboBox` if nothing else uses it). Update the module docstring to the post-removal content (segmentation wrappers, adapter pins, `hasErrors`, widget mechanics).

- [ ] **Step 2: Delete the module and swap the exports**

- `git rm src/pyraya/proofread.py`.
- `src/pyraya/__init__.py`: remove `from .proofread import ProofreadDialog` (:22); add `from .segment_dialog import ProofreadHost, ProofreadSegmentDialog, SuggestionOption` and `from .segment_host import EngineProofreadHost` (import order: ruff `I` — after `.regions`, alphabetical placement per the existing block). In `__all__`, replace `"ProofreadDialog"` with `"ProofreadSegmentDialog"`, `"ProofreadHost"`, `"SuggestionOption"`, `"EngineProofreadHost"` at the same position.
- The source-scan ban in `test_segment_dialog.py` stands unchanged (its `pyraya.proofread` ban string is now vestigial but harmless — spec §7 keeps the ban).

- [ ] **Step 3: Verify no stale references**

Run: `grep -rn "proofread import\|pyraya.proofread\|from .proofread" src tests --include="*.py"`
Expected: no hits (the segment-dialog module and its tests reference `segment_dialog` / `segment_host` only).

- [ ] **Step 4: Full gate**

Run: `uv run pytest -q` + `uv run ruff check` + `uv run ruff format --check src tests` + `uv run pyrefly check`.
Expected: green — the suite count drops by exactly the 10 deleted tests.

- [ ] **Step 5: Commit (the branch's only breaking commit)**

```bash
git add -A src/pyraya/__init__.py tests/test_proofread.py
git commit -m "feat(widget)!: replace the proofread dialog with the segment dialog

BREAKING CHANGE: ProofreadDialog is removed from the public API. Hosts use
ProofreadSegmentDialog — a str-in, parallel-str-out text transformer — with
EngineProofreadHost or a custom ProofreadHost; the widget maps results() back
onto its own document spans."
```

---

### Task 8: Docs sync

**Files:**
- Modify: `README.md` — the `## Proofread` section (:234-261, rewritten), the feature bullet (:66-68), the `hasErrors` paragraph (:228-232, verify), the Learn-section references (:106-110, :286-291), :431
- Modify: `AGENTS.md` — the proofreading bullet (:14), the learn bullet (:37), the repository-layout tree (:40), the suite listings (:107, :115-116, :121), the font-model gotcha (:167 area), the proofreading-mechanics gotcha
- Modify: `docs/superpowers/specs/2026-12-23-proofread-segment-dialog-design.md` — a status note

**Interfaces:**
- Consumes: the final state of Tasks 1-7.
- Produces: documented state accurate per the repo rule ("If you add features, update AGENTS.md and README.md").

- [ ] **Step 1: Rewrite the README's `## Proofread` section**

The section must state, in the README's established voice: the two menu entries and their gating (unchanged); that the dialog is now `ProofreadSegmentDialog` — a pure text transformer taking the candidate words and returning a positionally parallel list of results (accepted phrases render their reviewed text; skipped phrases pass through verbatim); its capabilities (segmentation preview with the auto-seg switch, word review with suggestion pills, Word-revert, Manual Edit + Learn, per-phrase Accept/Reset); that the widget maps results back onto the candidate spans and writes the differences right-to-left in one edit block (one logical undo), preserving region tags; that the engine access runs through `EngineProofreadHost` (or any `ProofreadHost` implementation); and that the overlay stays inert while the dialog is open. Drop every "re-exported `ProofreadDialog`" / old-dialog phrasing (the Segmentation-checkbox, Accept/Skip, per-segment combo descriptions). Update the feature bullet, the `hasErrors` paragraph (verify its wording still matches), and the Learn-section cross-references.

- [ ] **Step 2: Update AGENTS.md**

- Proofreading bullet (:14): rewrite for the new dialog + adapter + `results()` mapping + the old dialog's removal; keep the still-true facts (menu gating, `hasErrors` latch, candidate collection at trigger time, one-edit-block commit, tag preservation).
- Learn bullet (:37): the funnel is unchanged; add the new learn semantics — the box text always substitutes into the word's slot on success, the funnel's return only gates the boolean, exactly one funnel call per Learn click.
- Repository layout (:40): `proofread.py` out; `segment_dialog.py` marked wired; `segment_host.py` in with a one-line description.
- Suite listings + paragraphs: `test_proofread.py` (engine wrappers, adapter pins, `hasErrors`, widget mechanics — retargeted), `test_segment_dialog.py` (str→str contract, `results()` pins, RTL/layout pins, retheme pins).
- Font-model gotcha: `_activeProofreadDialog` is typed `ProofreadSegmentDialog | None`; the dialog takes the editor font at creation and follows live changes through the same tracked-dialog push.
- Proofreading-mechanics gotcha: rewrite around `results()` → span mapping → `_applyProofreadChanges`; record the pass-through contract (skipped/unchanged phrases never produce a write).

- [ ] **Step 3: Annotate the Phase 1 spec**

Add one line under its Status block: wired into the widget and reshaped (str→str contract, adapter, theming, layout directives) by `docs/superpowers/specs/2026-12-24-proofread-segment-dialog-phase2-design.md`.

- [ ] **Step 4: CHANGELOG — deliberately untouched**

The breaking-change entry lands in the new version section at release time (the maintainer's `ver:` step; spec §9). Do not add a CHANGELOG entry in this task.

- [ ] **Step 5: Commit**

```bash
git add README.md AGENTS.md docs/superpowers/specs/2026-12-23-proofread-segment-dialog-design.md
git commit -m "docs: sync the documentation with the Phase 2 proofread integration"
```

---

## Post-plan verification (not a gate step)

The Phase 1 click-through viewer (`C:\Users\driyo\AppData\Local\Temp\opencode\proofread_dialog_viewer.py`) renders the dialog for visual checks — after Task 5 it needs its items updated to the plain `list[str]` constructor form. The maintainer may use it to verify the dark-stop first guesses and the RTL rows; the spec parks dark-stop tuning as a one-table-edit follow-up.
