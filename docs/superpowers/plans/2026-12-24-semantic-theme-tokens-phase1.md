# Semantic Theme Tokens (Phase 1) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a Bootstrap-style semantic token bundle (six roles × foreground/background × both stops) to `ThemeTokens` and re-express the auto-segmentation toggle's hard-coded colours as role reads plus one component token.

**Architecture:** `theme.py` stays the single colour source: two new internal frozen dataclasses (`SemanticRole`, `SemanticTokens`) ride the stops via one new `ThemeTokens.semantic` field; `resolveTheme` is unchanged. The toggle resolves `resolveTheme(self.palette())` per paint — the module's established pattern — and reads the semantic roles; the knob becomes `ProofreadTokens.toggleKnob`. Phase 2 (remapping the individual tokens onto role hues) is out of scope; the spec records it as direction only.

**Tech Stack:** Python ≥ 3.13, PySide6 (Qt) essentials, uv, pytest (offscreen), ruff, pyrefly.

**Spec:** `docs/superpowers/specs/2026-12-24-semantic-theme-tokens-phase1-design.md`

## Global Constraints

- Python ≥ 3.13; every command runs through `uv run`.
- Offscreen Qt platform; reuse the single `app` fixture; never `QApplication.exec()`.
- No new dependencies; no new public exports — the bundle is internal (no `pyraya/__init__.py` or `__all__` change), like `ProofreadTokens`.
- ruff: 100-char lines, sorted imports; `pyrefly check`: 0 errors.
- Naming: camelCase functions/methods/variables, PascalCase classes/constants; type hints and Google-style docstrings on public API.
- Baseline: 557 passed / 5 skipped plus the new pins (expected end state: 562 passed / 5 skipped).
- Never pixel-assert Urdu ink (the offscreen font database is empty); the toggle's inks are platform-independent — exact-hex pinning is allowed for them.
- Frozen dataclasses share `QColor` references: construct fresh `QColor`s per stop; never mutate one in place.
- CHANGELOG deferred to the release-time `ver:` step; the branch stays unmerged/unpushed.
- House commit split: implementation commit(s), then a separate `docs:` commit; Conventional Commits; no `!` marker this round (no public API contract change).

## Review Focus

The five input classes or failure modes the spec implies but no single task's prose exercises — each line names the pin that covers it:

1. **Stop swap while the dialog is open** (Base crosses the 0.5 threshold): the track must repaint at the new stop's primary, not stay on the old one. — Task 2, `testToggleSwitchFollowsThePalette` phase 2 (full swap).
2. **Base-only swap across the threshold** (the masked-role blind-spot family): the toggle carries no masked role, so its inherited palette follows. Probed 2026-12-24: an unmasked child reflects the parent's Base-only tweak at one and two nesting levels; the masked field's blind spot was specific to the field's own explicit palette record. — Task 2, phase 3 (Base-only).
3. **The hard-coded-colour scan's edges**: it must not flag the computed alpha-copy helper (`segment_dialog.py:715`, `QColor(colour.red(), ...)`) or `QColor` type references, and must catch `0x`, decimal, and string literals. — Task 2, `testDialogModuleCarriesNoHardcodedColours` (the regex and the docstring).
4. **Knob geometry invariance**: the wiring changes brush colours only; `_TOGGLE_WIDTH` / `_TOGGLE_HEIGHT` / `_TOGGLE_KNOB_MARGIN` and the knob slide must stay identical. — Task 2, knob-ink assert in `testToggleSwitchPaintsTheSemanticRoleInks` plus the diff gate (the geometry lines are untouched).
5. **Dark-start construction**: a dialog built under a dark palette paints the dark track from first paint — no light flash. — Task 2, phase 4 (the switch's own palette).

---

### Task 1: The semantic bundle on the theme stops

**Files:**
- Modify: `src/pyraya/theme.py` — dataclass region (:30-118), `LightStop` (:127-166), `DarkStop` (:174-213), module docstring (:4-15)
- Test: `tests/test_theme.py` — new test after the two stop tests (~:201); pins added to both stop tests (:175, :199)

**Interfaces:**
- Consumes: nothing (first task).
- Produces: `SemanticRole(foreground: QColor, background: QColor)`; `SemanticTokens(primary, secondary, success, info, warning, danger)` — each field a `SemanticRole`; `ThemeTokens.semantic: SemanticTokens` (field appended after `proofread`); `ProofreadTokens.toggleKnob: QColor` (field appended after `previewBorder`). Task 2 reads them as `resolveTheme(palette).semantic.<role>.foreground` and `.proofread.toggleKnob`.

- [ ] **Step 1: Write the failing tests in `tests/test_theme.py`**

Add `SemanticTokens` to the existing `from pyraya.theme import (...)` block (alphabetical: after `ProofreadTokens`, before `SpellCheckUnderlineColor`). Add the new test after `testDarkStopProofreadTokensHoldTheFirstGuesses` (the file's stop-test cluster):

```python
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
```

Add the knob pin to both existing stop tests — after the `previewBorder` assert in `testLightStopProofreadTokensHoldTheRetunedPalette` (~:175) and in `testDarkStopProofreadTokensHoldTheFirstGuesses` (~:199):

```python
    assert proofread.toggleKnob == QColor(0xFF, 0xFF, 0xFF)  # the knob stays white in both stops
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/test_theme.py -q`
Expected: FAIL — `AttributeError: 'ThemeTokens' object has no attribute 'semantic'` (and `toggleKnob` on `ProofreadTokens`); the other 9 tests keep passing.

- [ ] **Step 3: Implement the bundle in `src/pyraya/theme.py`**

Six edits, in file order:

1. Module docstring (:4-15): extend the enumeration of what the module owns with the semantic role palette (one clause, matching the existing list's cadence).
2. New dataclasses between `ProofreadTokens` (ends :67) and `ThemeTokens` (:70) — they must precede `ThemeTokens` because Python 3.13 evaluates annotations eagerly (the AGENTS.md interpreter gotcha). Both `@dataclass(frozen=True, slots=True)`, Google-style `Args:` docstrings:

```python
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
```

3. `ProofreadTokens`: add the `toggleKnob:` Args-docstring entry after `previewBorder` (:52) — white in both stops, a component surface like the editable-paper preview — and the field `toggleKnob: QColor` after `previewBorder` (:67).
4. `ThemeTokens`: add the `semantic:` Args-docstring entry after `proofread` (:96) and the field `semantic: SemanticTokens` after `proofread` (:118).
5. `LightStop`: add `toggleKnob=QColor(0xFF, 0xFF, 0xFF),` after the `previewBorder` line (:164); add the semantic block after the `proofread` block closes (:165), keyword form throughout:

```python
    semantic=SemanticTokens(
        primary=SemanticRole(foreground=QColor("#3B82F6"), background=QColor("#DBEAFE")),
        secondary=SemanticRole(foreground=QColor("#9CA3AF"), background=QColor("#F3F4F6")),
        success=SemanticRole(foreground=QColor("#4F9D4F"), background=QColor("#DCFCE7")),
        info=SemanticRole(foreground=QColor("#0891B2"), background=QColor("#CFFAFE")),
        warning=SemanticRole(foreground=QColor("#E88A1A"), background=QColor("#FEF3C7")),
        danger=SemanticRole(foreground=QColor("#C43B3B"), background=QColor("#FEE2E2")),
    ),
```

6. `DarkStop`: same two additions with the dark values — `toggleKnob=QColor(0xFF, 0xFF, 0xFF),` after `previewBorder` (:211); the semantic block after `proofread` (:212): primary `#60A5FA`/`#172554`, secondary `#9CA3AF`/`#1F2937`, success `#4ADE80`/`#052E16`, info `#22D3EE`/`#164E63`, warning `#FB923C`/`#451A03`, danger `#F87171`/`#450A0A`.

The values are the spec §3 table verbatim; the dark primary flip (`#60A5FA`, not `#3B82F6`) is the spec §3.1 accepted delta — do not "correct" it.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `uv run pytest tests/test_theme.py -q`
Expected: 11 passed (9 existing + 2 new).

- [ ] **Step 5: Run the gates**

Run: `uv run pytest -q` — expected: 559 passed / 5 skipped (557 baseline + 2 new).
Run: `uv run ruff check` — expected: clean. (The 6 markdown files `ruff format --check .` flags are pre-existing docs/plans, not ours.)
Run: `uv run pyrefly check` — expected: 0 errors.

- [ ] **Step 6: Commit**

```bash
git add src/pyraya/theme.py tests/test_theme.py
```

Commit with a message file (backticks break inline quoting): subject `feat(theme): add the semantic role token bundle to both stops` (scope precedent: `feat(theme): palette-driven theme tokens…`). Body: the six roles × foreground/background per spec §3; the dark stop's flip; `toggleKnob` as the component token; internal surface — no export; spec reference. No `!` (no public API contract change).

---

### Task 2: Wire the toggle switch to the semantic tokens

**Files:**
- Modify: `src/pyraya/segment_dialog.py` — constants + banner (:768-776), `ToggleSwitch.paintEvent` (:803-823)
- Test: `tests/test_segment_dialog.py` — scan test next to `testDialogModuleImportsNothingFromTheEngine` (:199-207); ink pin after `testSwitchSnapsAllNonLockedGaps` (:1045-1054); palette-follow after `testOriginalFieldSchemeFollowsABaseOnlyPaletteSwap` (~:1978+)

**Interfaces:**
- Consumes: Task 1's `ThemeTokens.semantic.<role>.foreground` and `ProofreadTokens.toggleKnob`, read via `resolveTheme(self.palette())` — already imported at `segment_dialog.py:58` (`from .theme import ThemeTokens, resolveTheme`); the per-paint pattern is the module's own (:411, :704, :714, :760).
- Produces: nothing downstream — Task 3 (docs) describes this wiring. No test-file import changes needed: `ToggleSwitch`, `LightStop`, `DarkStop`, `QPalette`, `QColor`, `_child`, `_dialog`, `_hasColorNear`, `_darkPalette`, and `SAMPLE` all exist in the test file already.

- [ ] **Step 1: Write the failing tests in `tests/test_segment_dialog.py`**

(a) The scan ban, next to the engine ban (same `inspect.getsource` shape; the regex targets constructor calls with a literal first argument — the computed alpha-copy at `segment_dialog.py:715` takes `colour.red()` and stays):

```python
# ******************************************************************************
def testDialogModuleCarriesNoHardcodedColours() -> None:
    """Every colour the module paints comes from a theme token: no hardcoded
    QColor constructor call (0x, decimal, or string literal). The computed
    alpha-copy helper (QColor(colour.red(), colour.green(), colour.blue(),
    alpha)) takes no literal and stays; QColor type references are not calls."""
    import inspect
    import re

    import pyraya.segment_dialog as seg

    source = inspect.getsource(seg)
    assert re.search(r"QColor\(\s*(?:0x|\d|['\"])", source) is None
```

(b) The ink pins (zero-delta guard — the light stop's role values equal the historic constants):

```python
# ******************************************************************************
def testToggleSwitchPaintsTheSemanticRoleInks(app: QApplication) -> None:
    """The switch paints the track from the semantic roles and the knob from
    the component token: checked = the primary track under the white knob,
    unchecked = the secondary track. The light stop's role values equal the
    historic constants, so this doubles as the zero-delta guard."""
    dialog = _dialog(SAMPLE)
    dialog.show()
    app.processEvents()
    toggle = _child(dialog, ToggleSwitch, "autoSegCheck")
    imageOn = toggle.grab().toImage()
    assert _hasColorNear(imageOn, LightStop.semantic.primary.foreground)
    assert _hasColorNear(imageOn, LightStop.proofread.toggleKnob)
    toggle.setChecked(False)
    imageOff = toggle.grab().toImage()
    assert _hasColorNear(imageOff, LightStop.semantic.secondary.foreground)
```

(c) The palette-follow (Review Focus 1, 2, 5):

```python
# ******************************************************************************
def testToggleSwitchFollowsThePalette(app: QApplication) -> None:
    """The switch resolves its tokens per paint, so a stop swap repaints the
    track at the new stop's primary — the historic constants were stop-blind.
    A Base-only swap across the threshold follows too (probed 2026-12-24: an
    unmasked child reflects the parent's Base-only tweak at one and two
    nesting levels), and the switch's own palette wins over the inherited one."""
    dialog = _dialog(SAMPLE)
    dialog.show()
    app.processEvents()
    toggle = _child(dialog, ToggleSwitch, "autoSegCheck")
    toggle.setChecked(True)
    assert _hasColorNear(toggle.grab().toImage(), LightStop.semantic.primary.foreground)
    # A full stop swap.
    dialog.setPalette(_darkPalette())
    app.processEvents()
    assert _hasColorNear(toggle.grab().toImage(), DarkStop.semantic.primary.foreground)
    # Base-only across the threshold — back to the light stop.
    tweaked = QPalette(dialog.palette())
    tweaked.setColor(QPalette.ColorRole.Base, QColor(0xFF, 0xFF, 0xFF))
    dialog.setPalette(tweaked)
    app.processEvents()
    assert _hasColorNear(toggle.grab().toImage(), LightStop.semantic.primary.foreground)
    # The switch's own palette: dark under a light dialog, from first paint.
    own = QPalette(toggle.palette())
    own.setColor(QPalette.ColorRole.Base, QColor(0x23, 0x23, 0x23))
    toggle.setPalette(own)
    assert _hasColorNear(toggle.grab().toImage(), DarkStop.semantic.primary.foreground)
```

Why the phases discriminate: the light↔dark primary pair differs by 37 in red (tolerance is 12, `_MARKER_SCAN_TOLERANCE`), so each positive assert fails while the track still paints the stale constant.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/test_segment_dialog.py -q -k "hardcoded or ToggleSwitch"`
Expected: `testDialogModuleCarriesNoHardcodedColours` FAILS (the three constants at :774-776 match); `testToggleSwitchFollowsThePalette` FAILS (phase 2: the dark primary never appears — the constants are stop-blind); `testToggleSwitchPaintsTheSemanticRoleInks` PASSES already (the zero-delta guard — the historic constants equal the light role values; that is its purpose).

- [ ] **Step 3: Implement the wiring in `src/pyraya/segment_dialog.py`**

Three edits; the geometry lines are untouched (Review Focus 4):

1. Replace the banner comment above the constants (:768-770 — "first-guess colours kept as module-level constants: outside the Phase 2 token bundle (a follow-up decision)") with:

```python
# ******************************************************************************
# Toggle switch (the auto-segmentation control) — fixed switch geometry; the
# track and knob inks come from the theme tokens per paint (the semantic
# roles + ProofreadTokens.toggleKnob).
```

2. Delete the three colour constants (:774-776, `_TOGGLE_ON` / `_TOGGLE_OFF` / `_TOGGLE_KNOB`). Keep `_TOGGLE_WIDTH`, `_TOGGLE_HEIGHT`, `_TOGGLE_KNOB_MARGIN`. The `QColor` import (:29) stays — the alpha-copy helper (:715) and the type references still use it.

3. In `ToggleSwitch.paintEvent` (:803-823): resolve once after the painter setup — `theme = resolveTheme(self.palette())`; replace the track brush (:813) with:

```python
        trackColor = (
            theme.semantic.primary.foreground
            if self.isChecked()
            else theme.semantic.secondary.foreground
        )
        painter.setBrush(trackColor)
```

and the knob brush (:822) with `painter.setBrush(theme.proofread.toggleKnob)`. Update the docstring to "Draw the track and the sliding knob in the resolved stop's inks." The class docstring's "accent-coloured track" wording stays (the primary role is the accent).

- [ ] **Step 4: Run the tests to verify they pass**

Run: `uv run pytest tests/test_segment_dialog.py -q`
Expected: 117 passed (114 existing + 3 new).

- [ ] **Step 5: Run the gates**

Run: `uv run pytest -q` — expected: 562 passed / 5 skipped (559 after Task 1 + 3 new).
Run: `uv run ruff check` — expected: clean.
Run: `uv run pyrefly check` — expected: 0 errors.

- [ ] **Step 6: Commit**

```bash
git add src/pyraya/segment_dialog.py tests/test_segment_dialog.py
```

Commit with a message file: subject `feat(widget): wire the auto-segmentation toggle to the semantic tokens` (scope precedent: the dialog's changes have used `widget`, e.g. `refactor(widget): move the proofread mock host…`). Body: the three constants die with the wiring; per-paint resolution follows palette swaps (the constants were stop-blind); the dark-primary flip is the spec §3.1 accepted delta; the knob is the component token; the hard-coded-colour ban extends the engine ban; the light ink pins are the zero-delta guard. No `!`.

---

### Task 3: Docs sync

**Files:**
- Modify: `AGENTS.md` — the palette-driven theming bullet, the repo-layout `theme.py` line, the "Pinned in `test_theme.py` (…)" parenthetical in that bullet, the eleventh-suite bullet
- No README change (spec §6: the bundle is an internal surface); CHANGELOG deferred to the release-time `ver:` step

**Interfaces:**
- Consumes: Tasks 1-2's landed surface (the bundle, the wiring, the pins).
- Produces: nothing — the round's documentation.

- [ ] **Step 1: Update `AGENTS.md` in four spots**

1. The palette-driven theming bullet: add the semantic bundle — six roles (`primary`, `secondary`, `success`, `info`, `warning`, `danger`), each a `SemanticRole` of `foreground`/`background`, defined for both stops; internal (not re-exported); the dark stop flips each foreground lighter and deepens its background; the auto-segmentation toggle resolves per paint and reads `semantic.primary/secondary.foreground` plus `ProofreadTokens.toggleKnob` (white both stops, a component token like the editable-paper preview); Phase 2 (remapping the individual tokens onto role hues) is direction, per the spec.
2. The repo-layout `theme.py` line: add `SemanticTokens` to the enumerated names.
3. The same bullet's "Pinned in `test_theme.py` (…)" parenthetical: add the semantic role values.
4. The eleventh-suite bullet: add the new pins — the hard-coded-colour ban (no `QColor(` literal call in the module; extends the engine ban), the toggle's role inks (the zero-delta guard), and the palette-follow (full swap, Base-only across the threshold, the switch's own palette).

- [ ] **Step 2: Verify no stale references**

Run: `grep -n "_TOGGLE_ON\|_TOGGLE_OFF\|_TOGGLE_KNOB" AGENTS.md README.md` — expected: no matches (the constants were never documented by name; this confirms it).

- [ ] **Step 3: Append the ledger**

Append the round's entry to `.superpowers/sdd/2026-12-24-proofread-segment-dialog-phase2/progress.md` (house cadence; the file is git-ignored — it is not committed).

- [ ] **Step 4: Commit**

```bash
git add AGENTS.md
```

Subject: `docs: sync the semantic token round`. Body: the four spots; README untouched (internal surface); CHANGELOG deferred.
