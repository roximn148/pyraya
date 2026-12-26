# PyRaya Proofread Segmentation Working-Copy Model — Implementation Plan

- **Date:** 2026-12-26
- **Spec:** `docs/superpowers/specs/2026-12-26-proofread-segmentation-working-copy-design.md`
- **Branch:** `feat/proofread-segmentation-editing` (builds on the committed
  segmentation-editing work; tree clean at plan time).
- **Primary file:** `src/pyraya/proofread_dialog.py` (the dialog is internal —
  no widget wiring, no new exports, no theme-token additions).
- **Test file:** `tests/test_proofread_dialog.py`.
- **Conventions:** Conventional Commits (`feat(widget)` / `fix(widget)` /
  `test(widget)` / `docs`), TDD per task, `uv run pytest -n auto` /
  `uv run ruff check` / `uv run ruff format` / `uv run pyrefly check` green at
  every commit boundary. Lines ≤ 100. No `QColor(` literal in the dialog module
  (the source-scan pin stands).

## How to read this plan

Eight phases, each a coherent, committable slice. Every task names the exact
functions/members it touches, the test that proves it, and the existing pins it
alters. Phases are ordered so the dialog stays constructible and the suite stays
runnable after each commit. Within a phase, do the tasks in order.

**Ground rules (apply everywhere):**

- The working copy is `ProofreadPhrase.workingWords`; the Word-revert restore
  source is `ProofreadPhrase.segmentedWords`. Both always share the same token
  structure (same length as `gaps` + 1). Spell edits mutate `workingWords` only;
  segmentation rebuilds both.
- **Outcome** = `previewText(state.workingWords, state.gaps)`. It is recomputed,
  never stored. There is no dirty flag.
- Every commit keeps `ruff check`, `ruff format`, `pyrefly check` clean and the
  full suite green (or, mid-phase, the dialog tests green with the phase's own
  test edits landing in the same commit).

---

## Decisions (resolve the spec's flagged open items; overridable at review)

These are the plan's binding choices. Each is flagged so a reviewer can reverse
it cheaply before build.

- **D1 — Acceptance invalidation is uniform and outcome-based.** *Any* operation
  (spell edit **or** segmentation op) clears `accepted` **iff** it changes the
  outcome: capture `before = previewText(workingWords, gaps)` before the edit,
  and after, `if state.accepted and previewText(...) != before: state.accepted
  = False`. A no-op edit (identical suggestion, Clear with nothing to clear)
  raises no flag. This honours spec §5's "any edit that leaves `previewText`
  equal to its pre-edit value raises no flag" across the board, rather than
  giving Revert/Clear/Re-segment an unconditional clear. *Alternative if the
  user prefers:* Revert/Clear/Re-segment clear `accepted` unconditionally (they
  are explicit "redo this phrase" gestures); the check then applies only to
  spell writes. One-line difference per op.
- **D2 — Gap toggle and boundary shift keep resetting the spell layer.** Both
  already reset it (gap toggle: structure change; boundary shift: its step
  geometry reads the baseline rendering, so corrections revert first — spec
  §2.2/§2.3 of the editing spec, pinned by `testStepRevertsTheSpellLayerAndReDerives`).
  Clear/Re-segment are the ops that **keep** corrections (spec §4). So
  "segmentation keeps corrections" applies to Clear/Re-segment only; the two
  finer-grained gestures keep their current reset. Consequence: at a gap toggle
  or boundary shift, `workingWords == segmentedWords` after the reset, so the
  word-list basis choice is moot there — it only bites for Clear/Re-segment.
- **D3 — The word list derives from `workingWords`; covered tokens walk
  `workingWords`.** `_deriveWordList` reads `previewText(workingWords, gaps)`
  (spec §7). For index consistency, `_coveredTokens` (the unknown-word flow)
  walks `workingWords`, exactly as the known-word double-click already walks
  `state.words`. `_coveredTokensIn` is unchanged (it takes the list it walks).
  Word-revert restores `workingWords[i] = segmentedWords[i]` over the covered
  indices. Because `workingWords` and `segmentedWords` share structure, the
  indices align.
- **D4 — The switch becomes read-only intent.** `_onAutoSegToggled` no longer
  re-derives or snaps the current phrase; the switch's `isChecked()` is read
  only at an un-accepted phrase's **landing** (`_showPhrase`) and at **Revert**.
  A mid-edit flip changes nothing on screen until the next landing/revert. The
  `toggled` connection is dropped (the `ToggleSwitch` still holds state); the
  stale-acceptance boundary check in `_onAutoSegToggled` is deleted (D1's
  general rule replaces it). `_applySwitchToGaps` is kept (landing/revert use
  it).
- **D5 — Nav counter appends `(N accepted)` whenever the dialog holds ≥ 1
  phrase**, where N counts `accepted` phrases; refreshed on every acceptance
  change and on navigation. Format: `Document Phrase {i} of {n} ({k} accepted)`.
  (Shown even at `(0 accepted)` for a literal, unambiguous read; a conditional
  form is a one-line tweak if preferred.)
- **D6 — Three-state border via a new private enum + `setBorderStyle`.**
  `PhrasePreviewWidget.setAcceptedMarker(bool)` and `_acceptedMarker` are
  replaced by `setBorderStyle(_PreviewBorderState)` with a module-private
  `_PreviewBorderState(Enum)` of `PLAIN / IN_PROGRESS / ACCEPTED`. The dialog
  computes the state in `_refreshPreview` and pushes it. Paint resolves the
  colour per state per paint (success / warning foregrounds / `previewBorder`).
- **D7 — Marker visibility tracks existence; the `showSuggested` gate dies.**
  `setRender` loses its `showSuggested` parameter; marker painting, the
  double-click territory gate, and `_isArmable` drop the hidden-INSERTED
  branches. An INSERTED gap is clickable/armable whenever it exists and is `on`
  (boundary shift also needs `on`). The gap-toggle gate becomes "INSERTED only"
  (no `accepted or switchOn` clause).
- **D8 — Revert replaces Reset Phrase.** `_resetPhrase` and the footer Reset
  button are deleted; the footer is Cancel · Commit All. Revert sits by the
  Original field and honours the switch (D4).

---

## Phase 1 — State model rename (`ProofreadPhrase`)

Pure structural rename + dead-field removal. No behaviour change yet.

### Task 1.1 — Rename members and drop `initialGapOn`

- `ProofreadPhrase` (line ~1733): `words` → `workingWords`; `initialWords` →
  `segmentedWords`; delete `initialGapOn`. Update the dataclass docstring to the
  working-copy / narrowed-baseline wording (spec §3): `workingWords` = "the
  working copy's word tokens, corrections applied — what the Preview renders and
  the spell checker reads"; `segmentedWords` = "the Word-revert restore source —
  the words as the current segmentation last produced them, before corrections
  applied since."
- `_buildState` (~1975): build `workingWords=list(words)`,
  `segmentedWords=list(words)`; drop `initialGapOn`.
- `_rebuildSegmentation` (~1987): assign `workingWords` / `segmentedWords` from
  the fresh build; drop `initialGapOn`.
- Replace **every** remaining `state.words` → `state.workingWords` and
  `state.initialWords` → `state.segmentedWords` across the module. Known sites:
  `_gapSpans`, `_renderedSpanOfTokens`, `_resetSpellLayer`, `_deriveWordList`,
  `_coveredTokens`, `_onWordRevert`, `_revertSeed`, `_boundaryStep` (the
  geometry block ~2724–2762), `_onAutoSegToggled` (the `previousWords` compare),
  `results`, `_refreshPreview`, `_applyBoxTextToRun`, `_applyBoxTextToTokens`.
  Use a careful find/replace, then read each hit.
- **Test:** the existing state-model pins keep passing after the rename (they
  read through the dialog, not the field names). Add one structural pin:
  `testPhraseCarriesWorkingCopyAndNarrowedBaseline` — a built phrase has
  `workingWords` and `segmentedWords` equal on landing, `len(gaps) ==
  len(workingWords) - 1`, and no `initialGapOn` attribute
  (`not hasattr(state, "initialGapOn")`).
- **Commit:** `refactor(widget): rename proofread phrase state to working copy`

## Phase 2 — Marker visibility tracks existence (kill `showSuggested`)

### Task 2.1 — Drop the `showSuggested` parameter and hidden branches

- `PhrasePreviewWidget.setRender` (~1039): remove the `showSuggested` parameter
  and the `self._showSuggested` field; remove it from the `__init__` default and
  the FontChange re-call (~1209).
- `_paintGapMarkers` (~1356–1390) and the double-click territory gate
  (~1634–1646): delete the `if span.kind is INSERTED and not self._showSuggested`
  skip branches — a marker draws / is territory iff its token exists.
- `_refreshPreview` (~2248): drop the `showSuggested = ...` line and the
  fourth `setRender` argument.
- `_isArmable` (~2627): drop the `(state.accepted or self._autoSegCheck.isChecked())`
  clause — armable iff `INSERTED and on`.
- `_onTokenToggled` (~2570): drop the `if not (state.accepted or
  self._autoSegCheck.isChecked()): return` gate — an INSERTED gap toggles
  whenever it exists (LOCKED still returns).
- **Tests (rewrite):**
  - `testSwitchOffHidesAndInertsSuggestedBoundaries` → becomes
    `testSwitchOffLandingShowsRedDashedMarkers` (a switch-OFF landing renders
    red-dashed INSERTED markers; the text is still the original, off gaps merge).
  - `testSwitchOnShowsAcceptedAndRejectedMarkers` →
    `testInsertedMarkersShowOnAndOffShapes` (on = green, off = red dashed, by
    existence, not phrase state).
  - `testAcceptedPhraseShowsMarkersUnderEitherSwitch` → fold into the two above
    (delete; marker visibility no longer keys on acceptance).
  - `testHiddenMarkerIsNotDoubleClickTerritory`,
    `testKnownWordUnderHiddenMarkerIsDoubleClickSelectable` → delete (no hidden
    markers exist); replace with
    `testOffInsertedMarkerIsStillDoubleClickSelectable` if coverage is wanted.
  - `testStepDropsTheArmWhenTheMarkerWouldHide` → delete (an armable marker can
    no longer hide); keep the arm-drop pins that ride on real segmentation
    changes.
  - `testArmRefusesLockedAndOffMarkers` → keep, minus any `showSuggested`
    premise.
- **Commit:** `fix(widget): render gap markers by existence, not phrase state`

## Phase 3 — Three-state preview border

### Task 3.1 — `_PreviewBorderState` + `setBorderStyle`

- Add module-private `_PreviewBorderState(Enum)` (`PLAIN`, `IN_PROGRESS`,
  `ACCEPTED`) near the other private enums.
- `PhrasePreviewWidget`: replace `_acceptedMarker` + `setAcceptedMarker` with
  `_borderState: _PreviewBorderState = PLAIN` and `setBorderStyle(state)`
  (silent on no-change, like the old setter). `paintEvent` (~1553–1562) resolves
  per state per paint: `ACCEPTED` → 2px `semantic.success.foreground`;
  `IN_PROGRESS` → 2px `semantic.warning.foreground`; `PLAIN` → 1px
  `proofread.previewBorder`. No `QColor(` literal.
- `_refreshPreview` (~2228): compute the state and push it:
  ```
  outcome = previewText(state.workingWords, state.gaps)
  if state.accepted:            border = ACCEPTED
  elif outcome != state.original: border = IN_PROGRESS
  else:                         border = PLAIN
  self._preview.setBorderStyle(border)
  ```
  (The empty-dialog branch sets `PLAIN`.)
- **Tests (rewrite):**
  - `testPreviewOutlineSwapsWithTheAcceptedMarker`,
    `testAcceptedMarkerOutlinesThePreviewPanel`,
    `testAcceptedMarkerGreenFollowsThePalette` → rewrite against
    `setBorderStyle` / the three states; add
    `testInProgressBorderIsWarningColoured` and
    `testBorderIsPlainForAnUnchangedUnacceptedPhrase`, and keep a
    `testBorderColorFollowsThePalette` covering all three states.
- **Commit:** `feat(widget): three-state proofread preview border`

## Phase 4 — Acceptance invalidation (D1)

### Task 4.1 — Outcome-change helper + wire the spell-write chokepoints

- Add `_invalidateAcceptanceIfOutcomeChanged(self, state, before: str) -> None`
  (D1's one-liner).
- `_applyBoxTextToRun` (~3271) and `_applyBoxTextToTokens` (~3254): capture
  `before = previewText(state.workingWords, state.gaps)` at entry, apply the
  write, then call the helper at exit. These are the only two spell-write paths
  (pill, Learn, known-word commit all route through them), so wiring them covers
  every spell edit.
- `_onTokenToggled`: capture `before` before the flip, call the helper after
  (D2 keeps the spell-layer reset; the helper adds the acceptance invalidation
  the current code lacks).
- Delete the old staleness check in `_onAutoSegToggled` (the
  `wasAccepted`/`previousWords` block) — it dies with Phase 5's switch rewrite;
  if Phase 5 lands later, leave a `# TODO(phase 5)` and delete there.
- **Tests (new):**
  - `testSpellEditOnAcceptedPhraseInvalidatesAcceptance` (pill apply and Learn,
    one each, on an accepted phrase → `accepted` False, border IN_PROGRESS).
  - `testIdenticalSuggestionEditDoesNotInvalidateAcceptance` (no-op edit →
    `accepted` stays True, border stays ACCEPTED).
  - `testGapToggleOnAcceptedPhraseInvalidatesAcceptance`.
  - `testResultsUnaffectedByInvalidation` (an invalidated phrase's `results()`
    entry falls back to its original verbatim — the commit gate reads it).
- **Commit:** `feat(widget): invalidate acceptance on any outcome-changing edit`

## Phase 5 — Switch becomes landing-time intent (D4) + segmentation ops (D8)

### Task 5.1 — `_onAutoSegToggled` stops restructuring

- Reduce `_onAutoSegToggled` to recording intent: drop the rebuild/snap/derive
  body. Simplest: disconnect `toggled` in `_buildWordReview` (~2514) and delete
  the handler, **or** keep a no-op handler. Prefer disconnect + delete (YAGNI);
  the `ToggleSwitch` keeps its checked state for `isChecked()` readers.
- **Tests (rewrite/delete):** `testSwitchSnapsAllNonLockedGaps`,
  `testSwitchToggleOffDoesNotReDeriveSegmentation`,
  `testSwitchToggleOnAcceptedPhraseClearsFlagWhenSegmentationChanges`,
  `testSwitchToggleOnAcceptedPhraseKeepsFlagWhenSegmentationUnchanged`,
  `testLearnedWordReachesSegmentationOnSwitchToggle`,
  `testSwitchToggleOffSnapsAcceptedPhraseGaps`,
  `testKnownTargetDroppedBySwitchToggle`,
  `testResetAndSwitchToggleDropTheArm` (split: the switch half dies, the
  reset/arm halves move to the Revert/landing pins) → replace with
  `testMidEditSwitchFlipChangesNothingOnScreen` (flip the switch on an open
  phrase; gaps, preview, and acceptance are untouched) and
  `testSwitchReadAtLandingForUnacceptedPhrase` (a fresh un-accepted landing
  applies the switch to its gaps).

### Task 5.2 — Revert (replaces Reset)

- Delete `_resetPhrase` (~2347) and the footer Reset button (~2157–2160); the
  footer is Cancel · Commit All.
- Add `_revertPhrase()`: re-seed the working copy from `original` honouring the
  switch — `self._rebuildSegmentation(state)` (fresh structure from the
  original), `self._applySwitchToGaps(state, self._autoSegCheck.isChecked())`,
  `state.accepted = False` (D1: a revert that changes the outcome invalidates;
  use the helper if a bare no-op revert should not — D8 says Revert invalidates,
  so set False directly), `state.wordIndex = 0`, clear the learn feedback,
  `_clearKnownTarget()`, `_dropArm()`, `_deriveWordList(state)`, `_rederive()`.
- Wire a new Revert button (placed by the Original field, Task 7.2) to it.
- **Tests:** delete `testResetPhraseRestoresInitialState`,
  `testResetPhraseFlipsAnOffSwitchBackOn`, `testKnownTargetDroppedByReset`,
  `testResetAndSwitchToggleDropTheArm`'s reset half → add
  `testRevertReseedsFromOriginalHonouringSwitch`,
  `testRevertDiscardsCorrections`, `testRevertInvalidatesAcceptance`,
  `testRevertClearsKnownTargetAndArm`, `testSkipButtonIsGone` stays, add
  `testResetButtonIsGone`.

### Task 5.3 — Clear and Re-segment

- Add `_clearPhrase()`: remove every INSERTED gap from the working copy
  (merge the word tokens it separated — rebuild `workingWords` by concatenating
  across removed gaps, keep LOCKED gaps and their positions, keep corrections in
  `workingWords`); re-derive `segmentedWords` to the merged structure holding the
  pre-correction text (merge `segmentedWords` the same way); `state.accepted =
  False` (D1 helper); `_clearKnownTarget()`, `_dropArm()`, `_deriveWordList`,
  `_rederive()`. Implement the merge as a small helper
  `_collapseInsertedGaps(state)` that rewrites `workingWords`/`segmentedWords`/
  `gaps` in lockstep.
- Add `_resegmentPhrase()`: call `_clearPhrase()`'s collapse (on the working
  copy), then re-run `self.host.splitPhrase(clearedWorkingText)` and
  `alignTokens` over it — every produced gap is INSERTED and starts `on`; keep
  corrections (the algorithm is insert-only over the corrected text), so
  `segmentedWords = workingWords` after the re-run (corrections bake into the
  baseline); `state.accepted = False`; `_deriveWordList`, `_rederive()`.
- Wire Clear + Re-segment buttons (preview row, Task 7.2).
- **Tests:** `testClearRemovesAllInsertedGapsKeepingCorrections`,
  `testClearInvalidatesAcceptance`, `testClearOnNoInsertedGapIsANoop` (D1: no
  invalidation), `testResegmentReRunsAlgorithmAfterClear`,
  `testResegmentGapsAreAllNewAndOn`, `testResegmentBakesCorrectionsIntoBaseline`
  (Word-revert after Re-segment restores the corrected form),
  `testResegmentInvalidatesAcceptance`,
  `testWordRevertUndoesOnlyCorrectionsSinceLastSegmentation`.

### Task 5.4 — Landing reads the switch; nav counter (D5)

- `_showPhrase` (~2195): keep the un-accepted rebuild + `_applySwitchToGaps`
  (already there); the accepted branch is unchanged. Update the counter text to
  D5's format via a helper `_counterText()` = `Document Phrase {i} of {n}
  ({k} accepted)`, where `k = sum(s.accepted for s in self._phraseStates)`.
- Call `_counterText()` refresh wherever acceptance changes: `_acceptPhrase`
  (~3281), `_invalidateAcceptanceIfOutcomeChanged` (after clearing), and the
  segmentation ops. Simplest: refresh the counter inside `_rederive()` (it runs
  on every surface refresh) — but `_rederive` also runs on word navigation, so
  guard: recompute `k` each time (cheap). Put the counter refresh at the top of
  `_refreshPreview` or a dedicated `_refreshCounter()` called from `_rederive`
  and `_acceptPhrase`.
- **Tests:** `testDialogTitleDefaultsAndCounter` (update to the new format),
  `testCounterCountsAcceptedPhrases`, `testCounterRefreshesOnAcceptAndInvalidate`.

- **Commit (Phases 5.1–5.4 together, or split):**
  `feat(widget): landing-time switch, revert/clear/re-segment, accepted counter`

## Phase 6 — Word list from the working copy (D3)

### Task 6.1 — Re-base the word list and covered tokens

- `_deriveWordList` (~2788): read `previewText(state.workingWords, state.gaps)`
  (was `initialWords`). Update its docstring (the list is the working copy's
  unknown runs; re-derived on segmentation change, never on a spell edit).
- `_coveredTokens` (~3242): walk `state.workingWords` (was `initialWords`) via
  `_coveredTokensIn(state, run, state.workingWords)`. Update the docstring
  (rendered/working coordinates).
- `_onWordRevert` (~3070): restore `state.workingWords[i] =
  state.segmentedWords[i]` over the covered indices (was `initialWords`).
- `_boundaryStep` (~2742–2762): the geometry block mutates
  `state.segmentedWords` (was `initialWords`) — the baseline the step moves
  characters across; keep the early spell-layer revert (D2) and the
  `state.words != state.initialWords` snapshot guard as
  `workingWords != segmentedWords`.
- **Tests (rewrite):** `testTokenToggleMergesAndSplitsTheWordList`,
  `testCorrectingAWordDoesNotDropItFromTheList` (still true between
  segmentation changes), `testWordRevertPillRestoresOriginal`,
  `testWordRevertOnMergedRunSeedsTheMergedForm`,
  `testStepRevertsTheSpellLayerAndReDerives`,
  `testWordNavigationEndStopAndSegmentationChangeResetsSpellLayer` → adjust to
  the working-copy basis. Add
  `testCorrectedWordLeavesTheListAtTheNextSegmentationChange` and
  `testWordListIsStableAcrossSpellEdits`.
- **Commit:** `fix(widget): derive the proofread word list from the working copy`

## Phase 7 — Layout and chrome

### Task 7.1 — Legend relabel

- The legend row (~2116–2124): the INSERTED glyphs relabel `"Accepted,"` →
  `"On,"` and `"Rejected"` → `"Off,"`; the LOCKED glyph keeps `"Original,"`.
  Prefix stays `"Spaces:"`.
- **Tests:** `testLegendReadsTheShortenedSpacesLine` (update the expected
  words), `testLegendTextMarkerGapIsHalved` / font pins unaffected.

### Task 7.2 — Move the controls

- Original-field section (~2051–2069): add the Revert button and the
  auto-seg switch (label + `ToggleSwitch`) beside/below the `_OriginalField`.
  Remove `_autoSegCheck` from the preview row.
- Preview row (~2084–2092): `"Preview"` label + stretch + **Re-segment** and
  **Clear** buttons (right end).
- Footer (~2154–2171): drop Reset; Cancel · Commit All remain.
- Keep object names stable where pins reference them (`autoSegCheck`,
  `resetButton` dies; add `revertButton`, `clearButton`, `resegmentButton`).
- **Tests:** update `testAcceptPhraseRidesTheLegendRow` (unchanged — Accept
  still rides the legend row), add `testRevertAndSwitchSitByTheOriginalField`,
  `testClearAndResegmentSitOnThePreviewRow`, `testFooterHasNoResetButton`, and
  keep `testNoWidgetInTheDialogCarriesAStylesheet`, `testOriginalFieldTextIsCentered`,
  `testPillsFlowLeftToRight`, `testLearnButtonSitsRightOfTheEditBox`.

### Task 7.3 — Font/chrome propagation for the new buttons

- The new Revert/Clear/Re-segment buttons are chrome (app/UI font), not content
  surfaces — confirm they are **not** added to any `applyEditorFont` content list
  (they inherit the base like Cancel/Commit). No `ToggleSwitch` font change.
- **Test:** extend `testApplyEditorFontReachesContentNotChrome` to assert the
  new buttons keep the app font.

- **Commit:** `feat(widget): regroup proofread controls and relabel the legend`

## Phase 8 — Docs and bookkeeping

### Task 8.1 — AGENTS.md / README.md / CHANGELOG.md

- `AGENTS.md`: rewrite the **Proofreading** bullet's segmentation clauses — the
  working-copy model (`workingWords`/`segmentedWords`), landing-time switch,
  Revert/Clear/Re-segment, three-state border, existence-based markers, the
  accepted counter, and the generalised acceptance invalidation. Update the
  Gotchas entries that describe the old `showSuggested` gate, `_resetPhrase`,
  `initialWords`/`initialGapOn`, and the switch's mid-edit re-derivation.
- `README.md`: the proofread-dialog feature paragraph — same reshape at user
  level (no contract detail).
- `CHANGELOG.md`: an Unreleased entry under the dialog's feature list (version
  bump stays a release-time `ver:` step).
- **Commit:** `docs: record the proofread working-copy segmentation model`

---

## Verification (run at the end and at each commit boundary)

```
uv run pytest -n auto          # full suite green
uv run ruff check              # clean
uv run ruff format --check     # clean (or run ruff format)
uv run pyrefly check           # clean at the 5-warning baseline
```

Plus the dialog-module source-scan pins still pass: no `romanalfaz` /
`roman_input` / `RomanInputEngine` / `pyraya.proofread` import, and no
hard-coded `QColor(` literal (`testDialogModuleImportsNothingFromTheEngine`,
`testDialogModuleCarriesNoHardcodedColours`).

## Out of scope (spec §12)

Hand word-split/merge beyond Clear's merge and boundary nudge; drag-to-move;
double-click jump-navigation; any new commit button; document-side changes;
preserving in-progress edits across navigation.