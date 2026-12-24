# PyRaya Proofread — Final-Review Corrections Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Apply the corrections from the final review of `feat/proofread` — one Major documentation defect, the Minor code/polish findings, the Nits, the test-execution infrastructure, and the hardening notes — in five independently stoppable phases, leaving the branch merge-ready.

**Architecture:** Each phase is a coherent, shippable increment. Phase 1 is the pre-merge must-fix set (docs accuracy + the highest-value Minors, each behind its own regression test). Phases 2-3 are polish and cleanup. Phases 4-5 are opt-in infrastructure and hardening. Code fixes follow TDD (failing test first); doc fixes are edit-and-verify; infra tasks are config-and-measure.

**Tech Stack:** Python ≥ 3.13, PySide6 (Qt), pytest (offscreen), uv, ruff, pyrefly.

**Spec:** The final review report of `feat/proofread` (2026-12-24). Every task quotes its finding inline (file:line, issue, fix), so this plan is self-contained.

## Global Constraints

- Run everything through `uv` (`uv run pytest`, `uv run ruff …`, `uv run pyrefly check`); tests run headless via `QT_QPA_PLATFORM=offscreen` and the single shared `QApplication` fixture — never `QApplication.exec()` in a test.
- Done-gate per task: `uv run pytest` + `uv run ruff check` + `uv run ruff format --check src tests` + `uv run pyrefly check` all clean (pyrefly's "5 warnings not shown" line is the baseline, not a failure).
- `segment_dialog.py`'s source-scan ban stands: no `romanalfaz` / `roman_input` / `RomanInputEngine` / `pyraya.proofread` imports there — engine access lives only in `segment_host.py` / `pyraya_widget.py`.
- `segment_dialog.py` carries zero stylesheets and no hardcoded `QColor(` literals (the computed alpha-copy idiom `QColor(c.red(), c.green(), c.blue(), alpha)` is the sanctioned exception). Pinned by `testDialogModuleCarriesNoHardcodedColours` / `testNoWidgetInTheDialogCarriesAStylesheet`.
- Naming: camelCase methods/functions, PascalCase classes/constants; type hints + Google-style docstrings (reST `:class:` cross-refs) on public API; lines ≤ 100 chars (ruff).
- No new third-party dependencies EXCEPT pytest-xdist in Phase 4, which is a DEV-only addition and requires updating `pyproject.toml` + `uv lock` (AGENTS.md rule). Every other task adds no dependency.
- Commit style: Conventional Commits `<type>(<scope>): <summary>`. Scopes per AGENTS.md: `widget`, `roman`, `highlight`, `tests`, `docs`, `build`; theme.py changes follow the branch's existing `fix(theme)`/`feat(theme)` precedent.
- No version bump (changes accumulate under CHANGELOG `[Unreleased]`); never stage IDE/editor files.
- Where a fix changes a documented behaviour contract, update `AGENTS.md` so the documented state stays accurate.

## Review Focus

These are the failure modes the corrections must NOT introduce or break. Each is pinned by the named task's test.

1. **results() positional-parallel contract** — the alignTokens fix must preserve "one output per input phrase, skipped/accepted-but-unchanged passes through verbatim"; the str→str contract and the widget's `output != original` filter must keep aligning. Pinned: Task 1.2.
2. **Commit as one logical undo, right-to-left** — the dialog-lifecycle and pill fixes must not disturb the RTL single-`QTextCursor`-edit-block commit or its one-undo semantics. Pinned: Task 1.3.
3. **Per-paint theme resolution** — the punctuation and palette-staleness fixes must keep every colour resolved per paint (no stale cached colour); a no-op retheme still bumps nothing. Pinned: Tasks 2.1, 2.2.
4. **Test isolation** — the Phase 4 reset-scoping/markers must not leak learned-dictionary state across tests (the autouse reset is load-bearing). Pinned: Task 4.3's analysis gate.
5. **Cascade overlay gate** — the dialog-lifecycle and hardening fixes must keep `_syncOverlay` inert while a proofread cascade is open. Pinned: Task 1.3.

## File Structure

- **Modify** `src/pyraya/segment_dialog.py` — alignTokens (1.2), SuggestionPill.sizeHint (1.4), _WordPillButton mute (1.5), changeEvent palette (2.2), wheelEvent (3.1), cleanup Nits (3.2).
- **Modify** `src/pyraya/pyraya_widget.py` — _runProofreadDialog deleteLater (1.3), stale-span tripwire (5.1), _learnCandidateSpan engine guard (5.2).
- **Modify** `src/pyraya/theme.py` — DarkStop.punctuation (2.1).
- **Modify** `tests/test_segment_dialog.py`, `tests/test_proofread.py`, `tests/test_theme.py` — the regression tests.
- **Modify** `CHANGELOG.md` (1.1), `README.md` (2.3).
- **Modify** `pyproject.toml` + `uv.lock` (4.1 xdist dep, 4.2 markers config).
- **Modify** `AGENTS.md` — only where a fix changes a documented contract (flagged inline).

---

## Phase 1 — Pre-merge must-fix

### Task 1.1: CHANGELOG accuracy (Major + two Minors)

**Files:** Modify `CHANGELOG.md` — the `[Unreleased]` proofread bullet (:29-43), the "combos" wording (:91), and a new semantic-convergence entry.

- [ ] **Step 1: Rewrite the stale proofread entry (Major).** Replace the `ProofreadDialog` bullet with a description of `ProofreadSegmentDialog`: a str→str phrase transformer behind `EngineProofreadHost`; per-phrase "Accept Phrase"/"Reset Phrase"; an auto-segmentation toggle switch (source of truth) plus per-marker toggles; suggestion pills + Manual Edit + Learn Word; `results()` returns one output per input phrase (skipped/unchanged pass through verbatim); "Commit All" enables only when an output differs; "Cancel" leaves the document untouched. Note the `ProofreadDialog` removal as the breaking change. Source wording from `README.md:250-289`.
- [ ] **Step 2: Fix "the dialog's combos" (:91).** Change to "the dialog's suggestion pills" — there is no `QComboBox`.
- [ ] **Step 3: Add the semantic-convergence entry (Minor).** Under `[Unreleased]` → `### Changed`: the six-role semantic-token bundle (`primary`/`secondary`/`success`/`info`/`warning`/`danger`, foreground+background, both stops); `listBackground`/`listText` dropped, `rowTintAlpha` added; the exported `SpellCheckUnderlineColor` now resolves to the danger role's `#C43B3B` (a value change from the historic firebrick recorded in `[0.1.0a14]`).
- [ ] **Step 4: Verify + commit.** `git add CHANGELOG.md && git commit -m "docs: sync the changelog with the segment dialog and semantic convergence"`.

### Task 1.2: alignTokens trailing-whitespace crash (Minor → latent crash)

**Files:** Modify `src/pyraya/segment_dialog.py:215-232` (the `split is None` branch of `alignTokens`); test beside `testAlignTokensNoneSplitIsAllLocked` in `tests/test_segment_dialog.py`.

**The defect:** for an original with trailing whitespace and `split is None` (e.g. `"run fox "`), the None branch appends a LOCKED gap after the last word (the `if words:` guard checks only that a word *precedes*, not that one *follows*), yielding `len(gaps) == len(words)`. `_showPhrase()` then calls `previewText`, which raises `ValueError` and aborts dialog construction. The split branch avoids this with its `pending` buffer.

- [ ] **Step 1: Write the failing test (RED).**
```python
def testAlignTokensNoneSplitDropsTrailingWhitespace() -> None:
    words, gaps = alignTokens("run fox ", None)
    assert words == ["run", "fox"]
    assert len(gaps) == len(words) - 1
    assert previewText(words, gaps) == "run fox"
```
- [ ] **Step 2: Run it to verify it fails.** `uv run pytest tests/test_segment_dialog.py::testAlignTokensNoneSplitDropsTrailingWhitespace -q`. Expected: FAIL.
- [ ] **Step 3: Fix the None branch.** Mirror the split branch's `pending` pattern: buffer a whitespace run; commit the buffered gap only when a following word is appended AND a word precedes it (drop leading and trailing runs). Keep the LOCKED kind and original whitespace text.
- [ ] **Step 4: Run the test + suite.** `uv run pytest tests/test_segment_dialog.py -q`. Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "fix(widget): drop edge whitespace in the alignTokens None branch"`.

### Task 1.3: Proofread dialog lifecycle leak (Minor → unbounded memory growth)

**Files:** Modify `src/pyraya/pyraya_widget.py:2139-2140` (the `finally` of `_runProofreadDialog`); test beside `testProofreadDialogCascadeDoesNotActivateTheOverlay` in `tests/test_proofread.py`.

**The defect:** `ProofreadSegmentDialog(..., parent=self)` is parent-owned; the `finally` only clears `_activeProofreadDialog`, never `deleteLater()`s the dialog, and no `WA_DeleteOnClose` is set. Each open leaves the full hidden widget tree parent-owned.

- [ ] **Step 1: Write the failing test (RED).** Reuse the monkeypatched-`exec` pattern; assert that after close + `processEvents`, no `ProofreadSegmentDialog` child remains.
- [ ] **Step 2: Run it to verify it fails.** Expected: FAIL — `findChildren` still returns the dialog.
- [ ] **Step 3: Fix.** In the `finally`, after `self._activeProofreadDialog = None`, call `dialog.deleteLater()`.
- [ ] **Step 4: Run the test + suite.** `uv run pytest tests/test_proofread.py -q`. Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "fix(widget): delete the proofread dialog after it closes"`.

### Task 1.4: Suggestion-pill tick reflow (Minor → visual jitter)

**Files:** Modify `src/pyraya/segment_dialog.py` — add a `sizeHint` override to `SuggestionPill` (:676-735); base `_PillButton.sizeHint` (:447-460), `_syncLabel` :709-712. Test beside `testSuggestionPillSelectedShowsTick`.

**The defect:** `_syncLabel` rewrites text to `"✓ " + option.text` on `toggled`, and `_PillButton.sizeHint` measures `horizontalAdvance(self.text())` — checking a pill grows its width and reflows siblings.

- [ ] **Step 1: Write the failing test (RED).**
```python
def testSuggestionPillCheckDoesNotReflowWidth(app: QApplication) -> None:
    pill = SuggestionPill(SuggestionOption("test", 0))
    width = pill.sizeHint().width()
    pill.setChecked(True)
    assert pill.sizeHint().width() == width
    assert pill.text().startswith("✓")
```
- [ ] **Step 2: Run it to verify it fails.** Expected: FAIL — checked width is larger.
- [ ] **Step 3: Fix.** Override `sizeHint` in `SuggestionPill` to always reserve the tick's advance (compute from `"✓ " + self.option.text` regardless of check state). Keep the tick in `.text()`.
- [ ] **Step 4: Run the test + suite.** `uv run pytest tests/test_segment_dialog.py -q`. Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "fix(widget): reserve the suggestion pill tick width against reflow"`.

### Task 1.5: Disabled Word-revert pill paints at full strength (Minor)

**Files:** Modify `src/pyraya/segment_dialog.py:771-778` (`_WordPillButton._borderColour`; add `_textColour` override). Muted idiom: `_PrimaryActionButton._muted` (:809-813) + `_MUTED_ALPHA` (:354). Test beside `testWordRevertPillSelectionFollowsTheDangerRole`.

- [ ] **Step 1: Write the failing test (RED).**
```python
def testDisabledWordPillMutes(app: QApplication) -> None:
    pill = _WordPillButton("word")
    pill.setEnabled(True)
    border, text = pill._borderColour(), pill._textColour()
    pill.setEnabled(False)
    assert pill._borderColour() != border
    assert pill._textColour() != text
```
- [ ] **Step 2: Run it to verify it fails.** Expected: FAIL — colours identical enabled vs disabled.
- [ ] **Step 3: Fix.** Route `_borderColour` and a new `_textColour` override through an `isEnabled()` mute at `_MUTED_ALPHA` (alpha-copy idiom — no new `QColor(` literal form).
- [ ] **Step 4: Run the test + suite.** `uv run pytest tests/test_segment_dialog.py -q`. Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "fix(widget): mute the disabled word-revert pill"`.

**Phase 1 exit gate:** done-gate clean → branch merge-ready.

---

## Phase 2 — Polish (remaining Minors)

### Task 2.1: DarkStop punctuation contrast (Minor)

**Files:** Modify `src/pyraya/theme.py:198` (`DarkStop.punctuation`, currently `#2E6B2E`, identical to the light stop); the pin in `tests/test_theme.py` (:78).

- [ ] **Step 1: Update the pin (RED).** Change the dark-stop punctuation expectation to a brighter sibling-consistent green; run `uv run pytest tests/test_theme.py -q` → FAIL on the pin.
- [ ] **Step 2: Change the value (GREEN).** Set `DarkStop.punctuation` to the chosen green; pin test PASS.
- [ ] **Step 3: Commit.** `git commit -m "fix(theme): lighten the dark-stop punctuation ink for contrast"`.

### Task 2.2: App-level palette swap leaves painted widgets stale (Minor, narrow reachability)

**Files:** Modify `src/pyraya/segment_dialog.py:1556-1583` (`ProofreadSegmentDialog.changeEvent` + docstring :1566-1568). Test beside `testNoOpPaletteChangeLeavesTheDialogUnchanged`.

- [ ] **Step 1: Investigate (gate).** Reproduce offscreen: app-level `setPalette` while the dialog is open, `processEvents`, sample a painted surface. If it does not reproduce, only correct the docstring claim and stop.
- [ ] **Step 2: (If reproduces) RED test + fix.** Deferred `QTimer.singleShot(0, ...)` repaint of content surfaces on `PaletteChange`; keep no-op retheme a no-op.
- [ ] **Step 3: Run + commit.** `fix(widget): repaint the proofread dialog on an app-level palette swap` (or docstring-only correction).

### Task 2.3: README phrasing Nits (Nit)

**Files:** Modify `README.md:517-519` ("re-derived"), `README.md:538,568` (`LICENSE` → `LICENSE.txt`).

- [ ] **Step 1:** Fix the panel-background wording ("resolved from the palette's own `Base` … at paint time").
- [ ] **Step 2:** Fix the LICENSE references to `LICENSE.txt`.
- [ ] **Step 3:** Verify + commit. `git commit -m "docs: sync the README panel wording and license filename"`.

---

## Phase 3 — Cleanup Nits

### Task 3.1: wheelEvent zero-delta handling (Nit)

**Files:** Modify `src/pyraya/segment_dialog.py:1258-1270` (`SegmentPreviewWidget.wheelEvent`). Test beside `testPreviewScrollsOnExtremeOverflow`.

**The defect:** `angleDelta().y() == 0` computes `step = max(1, 0) = 1`, nudges `_scrollOffset` 1px toward 0 in an arbitrary direction, and swallows the event.

- [ ] **Step 1: RED test.** Zero-`angleDelta` wheel leaves `_scrollOffset` unchanged (passed to `super()`).
- [ ] **Step 2: Run → FAIL.**
- [ ] **Step 3: Fix.** Treat `delta == 0` as pass-through to `super().wheelEvent(event)`.
- [ ] **Step 4: Run + suite → PASS.**
- [ ] **Step 5: Commit.** `fix(widget): pass through zero-delta wheel events in the preview`.

### Task 3.2: Cleanup Nits (dead code, redundant work, constant reuse)

**Files:** Modify `src/pyraya/segment_dialog.py`.

- [ ] **Step 1: Legend inset constant reuse (:1415).** Use `_GLYPH_V_INSET` instead of hard-coded `6.0`.
- [ ] **Step 2: Word-revert unreachable loop (:2370-2373).** Delete the unreachable rightward empty-token extension + correct the docstring (or mark as unreachable-under-invariants defence).
- [ ] **Step 3: Unused `ProofreadPhrase.split` field (:1448, :1633).** Drop it (YAGNI) or document as a reserved hook.
- [ ] **Step 4: `_resetPhrase` double derive (:1929-1931).** Guard the explicit tail so Reset does not double host `isKnown` calls.
- [ ] **Step 5: `_rederive` on word navigation (:2076-2090).** Avoid recomputing preview + commit gate on word-only navigation.
- [ ] **Step 6: Verify + commit.** `git commit -m "refactor(widget): clean up proofread-dialog nits"`.

---

## Phase 4 — Test-execution infrastructure

> Root cause: `RomanInputEngine()` ~240-280ms + the autouse `shared_engine` reset nulling it per test. `test_roman_input.py` (39.6s, pre-existing) dominates; new proofread suites are fast. Not a branch regression.

### Task 4.1: pytest-xdist parallelization (decision-gated)

- [ ] **Step 1: Confirm the dependency decision with the user** (adds a dev dep). If declined, skip to 4.2.
- [ ] **Step 2: Add `pytest-xdist`** to the dev group; `uv lock` + `uv sync`. Commit `build:`.
- [ ] **Step 3: Verify `uv run pytest -n auto -q`** passes with lower wall-time; fall back to 4.2/4.3 if unstable.
- [ ] **Step 4: Document** the parallel option in `AGENTS.md` (Testing).

### Task 4.2: slow/engine markers (dependency-free)

- [ ] **Step 1: Register markers** `engine`, `slow` in `[tool.pytest.ini_options]`.
- [ ] **Step 2: Tag engine-heavy tests** `@pytest.mark.engine` (mechanical, no behaviour change).
- [ ] **Step 3: Verify** `-m "not engine"` is a fast subset and the full suite still passes.
- [ ] **Step 4: Commit.** `test: add engine/slow markers for a fast dev-loop subset`.

### Task 4.3: Engine-reset scoping analysis (investigation-gated, correctness-sensitive)

- [ ] **Step 1: Analyze** which tests mutate the shared dictionary vs read-only.
- [ ] **Step 2: Decide (gate).** Only narrow the autouse reset if provably safe (suite green repeatedly); otherwise abandon — correctness over speed.
- [ ] **Step 3: (Only if cleared) Verify + commit.**

---

## Phase 5 — Hardening (defensive tripwires, optional)

### Task 5.1: Stale-span tripwire at commit (hardening note)

**Files:** Modify `src/pyraya/pyraya_widget.py:2116-2140` (`_runProofreadDialog`).

- [ ] **Step 1: Confirm the hardening decision with the user.** If out of scope, skip and record.
- [ ] **Step 2: RED test** — a document change during the cascade must not write at stale offsets.
- [ ] **Step 3: Run → FAIL.**
- [ ] **Step 4: Fix.** Capture `document().revision()` at trigger; re-check before `_applyProofreadChanges`; skip + feedback if changed.
- [ ] **Step 5: Run + suite → PASS.**
- [ ] **Step 6: Commit.** `fix(widget): guard the proofread commit against a mid-cascade document change`.

### Task 5.2: Engine-unavailable menu consistency (hardening note)

**Files:** Modify `src/pyraya/pyraya_widget.py:2015-2035` (`_learnCandidateSpan`), mirroring the highlighter's `available` guard (:723-725).

- [ ] **Step 1: Confirm the hardening decision with the user.**
- [ ] **Step 2: RED test** — with the engine unavailable, the menu does not offer "Add to dictionary"/"Proofread word" over a word.
- [ ] **Step 3: Run → FAIL.**
- [ ] **Step 4: Fix.** Gate the cursor-candidate menu entries on the engine's `available` flag.
- [ ] **Step 5: Run + suite → PASS.**
- [ ] **Step 6: Commit.** `fix(widget): keep the learn/proofread menu inert when the engine is unavailable`.

---

## Decision gates

Tasks 4.1 (dev dependency), 4.3 (correctness-sensitive reset scoping), 5.1, and 5.2 (optional hardening) carry explicit decision gates — confirm each with the maintainer before implementing. Phases 1-3 (and 4.2) are unconditional.