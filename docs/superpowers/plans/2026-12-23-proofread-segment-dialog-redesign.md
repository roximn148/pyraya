# Proofread Segment Dialog — Interaction-Model Redesign (Phase 1) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Rework the already-built `ProofreadSegmentDialog` interaction model — the auto-segmentation switch becomes the primary source of truth, a per-phrase `accepted` flag + `str → str` commit contract govern navigation and Commit, word review loses Skip in favour of an advancing "Accept Phrase" with immediate-apply pills / a Word-revert pill / Learn-Word-applies, and the preview paints wavy unknown-word underlines instead of the current-word wash.

**Architecture:** All changes land in the existing `src/pyraya/segment_dialog.py` and `tests/test_segment_dialog.py` — no new modules. `_PhraseState` gains an `accepted` flag; the switch widget becomes the sole source of truth (the derive-from-gaps pass is deleted); `_showPhrase` resets + re-applies the switch for unaccepted phrases on entry; word-review handlers apply corrections to the word tokens immediately; `SegmentPreviewWidget` swaps its current-word wash for a wavy underline over the unknown-word spans. Purely additive to the rest of the repo: `proofread.py`, `pyraya_widget.py`, `theme.py`, `__init__.py` stay untouched.

**Tech Stack:** PySide6 (Qt Widgets), `QTextDocument`/`QTextLayout` shaping, pytest (offscreen), uv.

**Spec:** `docs/superpowers/specs/2026-12-23-proofread-segment-dialog-design.md` (revision 2 — §6.2 switch/flag, §6.3 word review, §6.5 commit contract, §7 preview underline).

## Global Constraints

- Everything runs through `uv` from the repo root. Python ≥ 3.13. No new third-party dependencies; do not touch `uv.lock`.
- The dialog is pure UI w.r.t. the document: it queues changes, the host applies them. It never edits the document directly.
- The dialog module imports **nothing** from the engine — only the `ProofreadHost` seam (pinned by `testDialogModuleImportsNothingFromTheEngine`).
- The preview is **one shaped text run**, never per-word widgets.
- Reuse the single offscreen `QApplication` (`app` fixture); never call `QApplication.exec()`.
- Naming: `camelCase` methods, `PascalCase` classes, type hints on public APIs, Google-style docstrings. Keep `ruff check`, `ruff format`, `pyrefly check` clean.
- Conventional Commits; scope `widget` (precedent from the original build plan). **Commit execution is gated on operator preference — the operator previously said not to commit during iteration; confirm at handoff before the first `git commit`.**
- Purely additive to the rest of the repo: `proofread.py`, `pyraya_widget.py`, `theme.py`, `__init__.py` are **not modified**. No re-export, no `__all__` additions.
- The switch is the existing `ToggleSwitch` (`QAbstractButton`); the auto-seg control's objectName stays `autoSegCheck`.
- Wavy-underline colour: red `#B22222` (the light stop's `spellUnderline` value), added as a `_Phase1Palette` token `unknownUnderline`; `theme.py` untouched.

## Review Focus

Input classes the spec implies but existing pins do not cover — each line gets its test in the owning task:

1. **Re-entering an edited, unaccepted phrase** — the edits must be gone and the switch re-applied; a reasonable user expects their abandoned edits not to come back. → Task 3, `testLeavingUnacceptedPhraseDiscardsEdits`.
2. **Toggling the switch on an already-accepted phrase** — re-segmentation applies (LOCKED respected), the `accepted` flag is unchanged. → Task 2, `testSwitchToggleOnAcceptedPhraseResegments`.
3. **Accepting the last phrase** — end-stop: the flag sets, no crash, stays on the last phrase. → Task 4, `testAcceptPhraseOnLastPhraseStays`.
4. **Immediate-apply pill on a word that becomes known** — the word drops from the review list, the index clamps, the box seed reflects the applied suggestion; no crash, no phantom word. → Task 5, `testPillApplyOnBecomingKnownWordClampsNav`.
5. **Word-revert on an uncorrected word** — the revert pill is a no-op; on a corrected word it restores the original. → Task 5, `testWordRevertPillRestoresOriginal`.

## File Structure

| File | Action | Responsibility |
|------|--------|----------------|
| `src/pyraya/segment_dialog.py` | Modify | `_PhraseState.accepted`; switch-as-truth; navigation reset; word-review handlers; `_resetPhrase`; `queuedChanges`; `SegmentPreviewWidget` underline; `_Phase1Palette.unknownUnderline` |
| `tests/test_segment_dialog.py` | Modify | Rewrite the auto-seg / word-review / queue / reset / preview pins; add the accepted-flag, navigation, and underline tests |

---

### Task 1: `accepted` flag + commit contract

**Files:**
- Modify: `src/pyraya/segment_dialog.py` (`_PhraseState` ~999, `queuedChanges` ~1707)
- Test: `tests/test_segment_dialog.py`

**Interfaces:**
- Consumes: nothing (foundational).
- Produces:
  - `_PhraseState.accepted: bool = False` — a new field, added **alongside** `reviewed` for now (`reviewed` is removed in Task 4).
  - `queuedChanges() -> list[tuple[int, int, str]]` — one entry per **accepted** phrase whose rendered text differs from its original.

- [ ] **Step 1: Write the failing tests** — add to `tests/test_segment_dialog.py`:

```python
def testQueuedChangesFiltersByAccepted(app):
    d = _dialog(SAMPLE)
    assert d.queuedChanges() == []          # nothing accepted yet
    d._phraseStates[0].accepted = True      # "dogsbark loudly" renders as "dogs bark loudly"
    assert d.queuedChanges() == [(0, 15, "dogs bark loudly")]

def testAcceptedPhraseWithoutChangesIsNotQueued(app):
    d = _dialog(SAMPLE)
    d._phraseStates[2].accepted = True      # "run fox": known, rendered == original
    assert d.queuedChanges() == []
```

Also rewrite the three existing queue/commit pins for the accepted filter:

- `testQueuedChangesDerivesAcrossPhrases` — set `accepted = True` on phrases 0 and 1 (via `_phraseStates`) before asserting the two entries; **drop the correction half** (box text + old Accept-Change) — correction-joins-the-queue is re-pinned in Task 5 via Learn, and Task 4 removes the old button.
- `testCommitEnabledOnlyWhenTheQueueIsNonEmpty` — the SAMPLE dialog's Commit button is now **disabled** until a phrase is accepted: set `_phraseStates[0].accepted = True`, call `d._rederive()` (the gate refreshes there), then assert enabled.
- `testCommitAcceptsAndCancelRejects` — part 1: with nothing accepted the commit button is disabled; set `_phraseStates[0].accepted = True` + `_rederive()` before clicking Commit (Task 4 re-routes this through the real Accept-Phrase button). Part 2: after the learn, set `_phraseStates[0].accepted = True` so the final `queuedChanges() != []` assertion holds.

- [ ] **Step 2: Run to verify it fails** — `uv run pytest tests/test_segment_dialog.py -k "Accepted or QueuedChanges or Commit" -v`. Expected: FAIL (`accepted` AttributeError / old derivation / the disabled-commit assertions).

- [ ] **Step 3: Implement** — add `accepted: bool = False` to `_PhraseState` (keep `reviewed`). Rewrite `queuedChanges()`:

```python
for state in self._phraseStates:
    if not state.accepted:
        continue
    finalText = previewText(state.words, state.gaps)
    if finalText != state.original:
        queue.append((state.start, state.end, finalText))
```

`_refreshCommitGate` is unchanged (it already reads `queuedChanges()`).

- [ ] **Step 4: Run to verify it passes** — `uv run pytest tests/test_segment_dialog.py -v`. Expected: PASS (full suite green).

- [ ] **Step 5: Lint / type-check** — `uv run ruff check && uv run ruff format --check src tests && uv run pyrefly check`. Expected: clean.

- [ ] **Step 6: Commit (gated on operator preference)** — `feat(widget): gate the segment-dialog commit on the accepted flag`.

### Task 2: Auto-segmentation switch is the primary source of truth

**Files:**
- Modify: `src/pyraya/segment_dialog.py` (`_rederive` ~1390, `_onAutoSegToggled` ~1417, `_refreshAutoSegState` ~1432)
- Test: `tests/test_segment_dialog.py`

**Interfaces:**
- Consumes: `_PhraseState.accepted` (Task 1), `SpaceTokenKind.LOCKED`.
- Produces: the switch widget (`_autoSegCheck`, a `ToggleSwitch`) is the sole source of truth; `_refreshAutoSegState` is **deleted**; `_rederive` no longer derives the switch.

- [ ] **Step 1: Write the failing tests** — replace `testAutoSegDerivedStateFollowsManualTweaks` with:

```python
def testSwitchIsNotDerivedFromGaps(app):
    d = _dialog(SAMPLE)
    assert d._autoSegCheck.isChecked() is True        # default ON
    _preview(d).tokenToggled.emit(0)                  # flip gap 0 off (the house tweak pattern)
    assert _preview(d).renderedText() == "dogsbark loudly"   # the tweak took effect
    assert d._autoSegCheck.isChecked() is True        # switch stays ON — not derived

def testSwitchToggleOnAcceptedPhraseResegments(app):
    d = _dialog(SAMPLE)
    d._phraseStates[0].accepted = True
    d._autoSegCheck.setChecked(False)                 # explicit toggle on an accepted phrase
    gaps = d._phraseStates[0].gaps
    assert all(not g.on for g in gaps if g.kind is not SpaceTokenKind.LOCKED)
    assert d._phraseStates[0].accepted is True        # the flag is unchanged

def testSwitchStateCarriesAcrossNavigation(app):
    d = _dialog(SAMPLE)
    d._autoSegCheck.setChecked(False)
    _child(d, QPushButton, "navNext").click()
    assert d._autoSegCheck.isChecked() is False       # the widget holds its state
```

Rename `testAutoSegCheckboxSnapsAllTokens` → `testSwitchSnapsAllNonLockedGaps` (same assertions: OFF → every non-LOCKED gap off, ON → every one on, LOCKED untouched).

- [ ] **Step 2: Run to verify it fails** — `uv run pytest tests/test_segment_dialog.py -k "Switch or AutoSeg" -v`. Expected: FAIL (the derived pass unchecked the switch on a gap tweak).

- [ ] **Step 3: Implement** — delete `_refreshAutoSegState()` and its call in `_rederive` (so `_rederive` runs `_resetWordReviewInputs` → `_refreshWordReview` → `_refreshPreview` → `_refreshCommitGate`). `_onAutoSegToggled` and `_onTokenToggled` are unchanged; with the derivation gone, a token toggle no longer moves the switch. The initial `setChecked(True)` stays in `_buildUi` before the `toggled` wiring.

- [ ] **Step 4: Run to verify it passes** — `uv run pytest tests/test_segment_dialog.py -v`. Expected: PASS.

- [ ] **Step 5: Lint / type-check** — as Task 1 Step 5.

- [ ] **Step 6: Commit (gated)** — `feat(widget): make the auto-seg switch the source of truth`.

### Task 3: Navigation applies the switch by acceptance; unaccepted changes are discarded

**Files:**
- Modify: `src/pyraya/segment_dialog.py` (`_goToPhrase` ~1211, `_showPhrase` ~1218, `_PhraseState` field)
- Test: `tests/test_segment_dialog.py`

**Interfaces:**
- Consumes: `accepted` (Task 1), the switch-as-truth behaviour (Task 2).
- Produces: entering an **unaccepted** phrase discards its working state (words/gaps back to initial, `wordIndex` 0) and then snaps the non-LOCKED gaps to the switch's **current** state — the switch widget itself is never modified by navigation (its state carries globally, Task 2). Entering an **accepted** phrase shows it untouched (no discard, no re-apply). Word Prev/Next stays inside the phrase (unchanged). The box/pill reset on entry rides the existing `_rederive` → `_resetWordReviewInputs`.

- [ ] **Step 1: Write the failing tests**:

```python
def testLeavingUnacceptedPhraseDiscardsEdits(app):
    d = _dialog(SAMPLE)
    _preview(d).tokenToggled.emit(0)      # gap 0 off -> merged 'dogsbark' (switch stays ON)
    assert _preview(d).renderedText() == "dogsbark loudly"
    d._goToPhrase(1)                       # navigate away
    d._goToPhrase(0)                       # come back (unaccepted)
    assert _preview(d).renderedText() == "dogs bark loudly"  # discarded + switch re-applied
    assert d._autoSegCheck.isChecked() is True               # switch state carried
    assert _box(d).text() == ""                             # review inputs reset

def testEnteringAcceptedPhraseKeepsItUntouched(app):
    d = _dialog(SAMPLE)
    d._autoSegCheck.setChecked(False)      # switch OFF -> snaps phrase 0's gaps off
    d._phraseStates[0].accepted = True     # ...but phrase 0 is accepted
    d._goToPhrase(1)
    d._goToPhrase(0)
    assert d._autoSegCheck.isChecked() is False             # switch untouched
    gaps = d._phraseStates[0].gaps
    assert all(not g.on for g in gaps if g.kind is not SpaceTokenKind.LOCKED)  # kept off

def testEnteringUnacceptedPhraseAppliesTheSwitchState(app):
    d = _dialog(SAMPLE)
    d._autoSegCheck.setChecked(False)      # switch OFF
    d._goToPhrase(1)                        # leave phrase 0 (unaccepted)
    d._goToPhrase(0)                        # re-enter: discard + apply the switch (OFF)
    gaps = d._phraseStates[0].gaps
    assert all(not g.on for g in gaps if g.kind is not SpaceTokenKind.LOCKED)
    assert d._autoSegCheck.isChecked() is False             # navigation never moves the switch
```

- [ ] **Step 2: Run to verify it fails** — `uv run pytest tests/test_segment_dialog.py -k "Leaving or AcceptedPhraseKeeps or AppliesTheSwitchState" -v`. Expected: FAIL (no discard/apply-on-entry today).

- [ ] **Step 3: Implement** — rework `_showPhrase` (or a shared `_enterPhrase`): when the entered phrase is **not accepted**, discard its working state (`state.words = list(state.initialWords)`, gaps restored from `initialGapOn`, `state.wordIndex = 0`, `state.reviewed = 0` — it survives until Task 4 removes it), then snap every non-LOCKED gap to `self._autoSegCheck.isChecked()` — **the switch widget itself is never touched by navigation**; factor the snap into an `_applySwitchToGaps(state, checked)` helper shared with `_onAutoSegToggled`. Accepted phrases: leave everything as-is. The box/pill/feedback reset rides the existing `_rederive` → `_resetWordReviewInputs`. Also refresh `testPhraseStatePersistsAcrossNavigation`'s docstring — an *unedited* phrase survives navigation unchanged; accepted-phrase durability is now pinned by `testEnteringAcceptedPhraseKeepsItUntouched`.

- [ ] **Step 4: Run to verify it passes** — `uv run pytest tests/test_segment_dialog.py -v`. Expected: PASS.

- [ ] **Step 5: Lint / type-check** — as Task 1 Step 5.

- [ ] **Step 6: Commit (gated)** — `feat(widget): apply the auto-seg switch by acceptance on phrase entry`.

### Task 4: "Accept Phrase" replaces Accept Change; Skip removed

**Files:**
- Modify: `src/pyraya/segment_dialog.py` (`_acceptCurrentWord` ~1652, `_skipCurrentWord` ~1675, `_buildWordReview` ~1302, `_refreshActionEnablement` ~1596, `_resetPhrase` ~1276, `_PhraseState`)
- Test: `tests/test_segment_dialog.py`

**Interfaces:**
- Consumes: `accepted` (Task 1).
- Produces:
  - The accept button's text is **"Accept Phrase"** (objectName stays `acceptButton`); the **Skip button is removed** (`_skipButton` deleted; `testSkip...` test dropped).
  - `_acceptPhrase()` — sets `state.accepted = True`, re-derives (refreshing the commit gate), and **advances to the next phrase** (`_goToPhrase(current + 1)`), end-stop at the last (stays). It does **not** commit text.
  - `reviewed` / `reviewedCount()` removed from `_PhraseState` (nothing reads them once Skip is gone).

- [ ] **Step 1: Write the failing tests** — delete `testSkipAdvancesAndStaysAtTheEnd` (Skip is gone; its end-stop value is replaced by `testAcceptPhraseOnLastPhraseStays`), and delete/repurpose the old Accept-Change pins `testAcceptChangeAppliesBoxTextAndAdvances`, `testAcceptChangeIsPositionalWithDuplicateWords`, `testAcceptChangeWithSpacesInBoxText`, `testEmptyBoxAcceptCountsAsReviewedWithNoChange` (the positional/free-form apply behaviour is re-pinned in Task 5 via pills and Learn). Re-route `testCommitAcceptsAndCancelRejects` through the real Accept-Phrase button (replacing Task 1's direct `accepted` writes). Add:

```python
def testAcceptPhraseSetsFlagAndAdvances(app):
    d = _dialog(SAMPLE)
    d._phraseStates[0].accepted = False
    _child(d, QPushButton, "acceptButton").click()
    assert d._phraseStates[0].accepted is True     # flag set
    assert d.currentIndex() == 1                   # advanced
    assert d._phraseStates[0].accepted is True     # survived navigation

def testAcceptPhraseQueuesTheRenderedText(app):
    d = _dialog(SAMPLE)
    _child(d, QPushButton, "acceptButton").click()  # accept phrase 0, advance to 1
    # accepting the segmented phrase queues its segmented text — the whole
    # phrase's str -> str outcome, not a per-word edit
    assert d.queuedChanges() == [(0, 15, "dogs bark loudly")]

def testAcceptPhraseStaysEnabledWhenAlreadyAccepted(app):
    d = _dialog(SAMPLE)
    _child(d, QPushButton, "acceptButton").click()  # accept 0, now at 1
    d._goToPhrase(0)                                # back to the accepted phrase
    assert d._acceptButton.isEnabled() is True      # still enabled
    _child(d, QPushButton, "acceptButton").click()  # re-press re-finalises...
    assert d._phraseStates[0].accepted is True
    assert d.currentIndex() == 1                    # ...and advances again

def testAcceptPhraseOnLastPhraseStays(app):
    d = _dialog(SAMPLE)
    d._goToPhrase(2)                               # last phrase
    _child(d, QPushButton, "acceptButton").click()
    assert d.currentIndex() == 2                   # end-stop
    assert d._phraseStates[2].accepted is True

def testSkipButtonIsGone(app):
    d = _dialog(SAMPLE)
    assert d.findChild(QPushButton, "skipButton") is None
```

- [ ] **Step 2: Run to verify it fails** — `uv run pytest tests/test_segment_dialog.py -k "AcceptPhrase or SkipButton or Skip or Accept or Reviewed or Reset" -v`. Expected: FAIL.

- [ ] **Step 3: Implement** — delete `_skipCurrentWord` and its button wiring (and the `_skipButton` attribute); remove `reviewed`/`reviewedCount` (and the `reviewedCount()` assertions in the surviving tests). Rename `_acceptCurrentWord` → `_acceptPhrase`: set `state.accepted = True`, then `_goToPhrase(self._currentIndex + 1)` (end-stop clamps); the commit gate refreshes on entry. The button text becomes "Accept Phrase". Update `_refreshActionEnablement` (Accept enabled whenever `_phraseStates` is non-empty — regardless of the accepted flag or a current word; Learn unchanged until Task 5). `_resetPhrase` keeps working for now (Task 6 reworks it fully).

- [ ] **Step 4: Run to verify it passes** — `uv run pytest tests/test_segment_dialog.py -v`. Expected: PASS.

- [ ] **Step 5: Lint / type-check** — as Task 1 Step 5.

- [ ] **Step 6: Commit (gated)** — `feat(widget): replace word Accept/Skip with an advancing Accept Phrase`.

### Task 5: Word-review surface — immediate-apply pills, Word-revert pill, Learn-applies

**Files:**
- Modify: `src/pyraya/segment_dialog.py` (`_buildWordReview` ~1302 Word row, `_onPillChosen` ~1567, `_applyBoxTextToRun` ~1624, `_learnCurrentWord` ~1688, `_refreshActionEnablement` ~1596, `_refreshWordReview` ~1449)
- Test: `tests/test_segment_dialog.py`

**Interfaces:**
- Consumes: `accepted` (Task 1), the switch-as-truth (Task 2).
- Produces:
  - The Word row's bold `QLabel` (`currentWordLabel`) becomes a **pill-styled revert `QPushButton`** — objectName **`wordRevertButton`**, attribute `self._wordRevertButton`. Its text is the current word; it is **disabled when there is no current word**. Clicking it reverts the current word to its **initial (pre-correction)** tokens and seeds the original into the box. The `Word i of n` counter (`wordCounterLabel`) and Prev/Next stay on the same row.
  - A suggestion pill **applies immediately** and its row stays put (the suggestion row is *not* rebuilt on a pill click — it rebuilds on word navigation, a segmentation change, or a word dropping out), so the clicked pill keeps its exclusive tick.
  - **"+ Learn Word"** learns the box text via `host.learn` **and** writes it into the current word.
  - `_refreshActionEnablement`: Accept Phrase enabled whenever a current phrase exists; Learn enabled **iff the box is non-blank** (spec §6.3's stated gate — the old `hasWord` conjunct is dropped; with no current word the write half is a no-op but the learn still happens).
  - New helper `_coveredTokens(state, run) -> list[int]` (the token-intersection accumulation extracted from `_applyBoxTextToRun`), shared by apply and revert.

- [ ] **Step 1: Write the failing tests** — rewrite `testPillSelectionIsExclusiveAndPopulatesTheBox` (superseded by `testPillAppliesImmediatelySeedsBoxAndTicks`), `testManualEditClearsPillSelection`, `testLearnWordAddsDirectlyAndReEvaluates`, `testLearnFailureShowsInlineFeedback`, `testCurrentWordDisplayAndHighlight`, `testPillRowRebuildsPerCurrentWord`; add `testPillAppliesImmediatelySeedsBoxAndTicks`, `testPillApplyIsPositionalWithDuplicateWords` (re-pins the old Accept-Change positional pin through the pill path), `testPillApplyOnBecomingKnownWordClampsNav`, `testWordRevertPillRestoresOriginal`, `testWordRevertOnUncorrectedWordIsNoOp`. Add a `_PillMakesKnownHost` test double. Representative snippets:

```python
def testPillAppliesImmediatelySeedsBoxAndTicks(app):
    d = _dialog(SAMPLE)                       # 'bark' unknown; suggestions bark/barked/barge
    pills = _pills(d)
    assert [p.option.text for p in pills] == ["bark", "barked", "barge"]
    pills[1].click()                           # apply 'barked' to the current word
    assert _preview(d).renderedText() == "dogs barked loudly"   # applied at once
    assert _box(d).text() == "barked"                            # seeded
    assert pills[1].isChecked() is True                          # exclusive tick
    assert pills[0].isChecked() is False and pills[2].isChecked() is False
    assert [p.option.text for p in _pills(d)] == ["bark", "barked", "barge"]  # row NOT rebuilt

def testWordRevertPillRestoresOriginal(app):
    d = _dialog([(0, 5, "ab cd")], _UnknownHeavyHost())   # words ab, cd; suggestion 'ab!'
    _pills(d)[0].click()                           # apply 'ab!' -> word 'ab!'
    assert _preview(d).renderedText() == "ab! cd"
    _child(d, QPushButton, "wordRevertButton").click()   # revert
    assert _preview(d).renderedText() == "ab cd"         # original restored
    assert _box(d).text() == "ab"                       # original seeded

def testWordRevertOnUncorrectedWordIsNoOp(app):
    d = _dialog([(0, 5, "ab cd")], _UnknownHeavyHost())
    _child(d, QPushButton, "wordRevertButton").click()   # 'ab' is uncorrected
    assert _preview(d).renderedText() == "ab cd"         # unchanged
    assert _box(d).text() == ""                          # nothing seeded

def testWordRevertOnMergedRunSeedsTheMergedForm(app):
    # 'ab cd' splits to 'abcd' -> one MERGED run backed by two tokens (ab, cd).
    d = _dialog([(0, 5, "ab cd")], _MergeHost())
    assert d.currentWord() == "abcd"                     # the merged run is current
    _box(d).setText("xyz")
    _child(d, QPushButton, "learnButton").click()        # learn + apply -> collapses 'cd' to ""
    assert _preview(d).renderedText() == "xyz"           # the box text landed in the word
    _child(d, QPushButton, "wordRevertButton").click()   # revert the merged run as a unit
    assert _preview(d).renderedText() == "abcd"          # BOTH tokens restored, gap still off
    assert _box(d).text() == "abcd"                      # Reading A: merged form, never 'ab cd'

def testPillApplyOnBecomingKnownWordClampsNav(app):
    d = _dialog([(0, 5, "xy zz")], _PillMakesKnownHost())   # 'xy' suggestion 'run' is known
    assert d.currentWord() == "xy"
    _pills(d)[0].click()                                 # apply 'run' -> 'xy' drops out
    assert d.currentWord() == "zz"                       # clamped to the next word
    assert d.unknownWordCount() == 1
    assert _box(d).text() == "run"                       # the seed reflects the applied suggestion

def testLearnWordAppliesAndReEvaluates(app):
    d = _dialog(SAMPLE)
    _box(d).setText("qq")
    _child(d, QPushButton, "learnButton").click()
    assert d.host.learned == ["qq"]
    assert _preview(d).renderedText() == "dogs qq loudly"   # the box text landed in the word

def testPillApplyIsPositionalWithDuplicateWords(app):
    d = _dialog([(0, 8, "ab ab cd")], _UnknownHeavyHost())  # three unknown words
    assert d.currentWord() == "ab"
    _pills(d)[0].click()                          # suggestion 'ab!' -> first occurrence
    assert _preview(d).renderedText() == "ab! ab cd"   # the twin at index 1 is untouched
    assert d.currentWord() == "ab!"               # the corrected word, same list slot
```

`_PillMakesKnownHost`:
```python
class _PillMakesKnownHost(MockProofreadHost):
    """'xy' is unknown; its only suggestion 'run' is a known word."""
    def splitPhrase(self, text: str) -> str | None:
        return None
    def suggestions(self, word: str) -> Sequence[SuggestionOption]:
        return (SuggestionOption("run", 0),) if word == "xy" else ()
```
(isKnown inherits the mock's `_MOCK_KNOWN`, so "run" is known and "xy"/"zz" are not.)

- [ ] **Step 2: Run to verify it fails** — `uv run pytest tests/test_segment_dialog.py -k "Pill or WordRevert or Learn or CurrentWordDisplay or ManualEdit" -v`. Expected: FAIL (the Word row is still a QLabel; pills still only seed; learn does not apply).

- [ ] **Step 3: Implement** —
  1. **Word row → revert pill.** In `_buildWordReview`, replace the `currentWordLabel` `QLabel` with `self._wordRevertButton = QPushButton("", self._unknownGroup)` (objectName `wordRevertButton`, pill-styled like `SuggestionPill` but a plain `QPushButton`), wired to `self._onWordRevert`. Keep `wordCounterLabel`, `wordPrev`, `wordNext` on the same row. `_refreshWordReview` sets `self._wordRevertButton.setText(run[2])` and `setEnabled(count > 0)` (text "No unknown words", disabled, when the list is empty).
  2. **`_coveredTokens(state, run) -> list[int]`** — extract the token-intersection accumulation from `_applyBoxTextToRun` (the `pos` walk intersecting each word span with the run span); `_applyBoxTextToRun` calls it.
  3. **`_onPillChosen(text)`** — apply immediately, keep the row:
     - `run = self._currentRun()`; if `None`, no-op. `state = self._currentState()`; if `None`, no-op.
     - `self._applyBoxTextToRun(state, run, text)` (the applied word's text is now `text`).
     - **Drop-out test:** the word drops out iff `self.host.isKnown(text)` (the applied text is now a known word, so it leaves the unknown list). Otherwise it **survived** in place (still unknown).
     - **Survived → light refresh:** call a new `_refreshWordDisplay()` helper — everything `_refreshWordReview` does **except** `_rebuildSuggestions` (recompute `_unknownRuns`, clamp `wordIndex`, set the Word-row text/counter/nav, set `_currentWordSpan`, `_refreshActionEnablement`) — then `_refreshPreview` and `_refreshCommitGate`. **Leave the suggestion row untouched** so the clicked pill keeps its tick; uncheck every other pill, keep the sender checked, and seed the box with `text` under the `_settingBox` guard. (Refactor: `_refreshWordReview` becomes `_refreshWordDisplay()` + `_rebuildSuggestions()`.)
     - **Dropped out → full `_rederive()`** (rebuilds the row for the clamped-to-nearest word, resets inputs), then seed the box with `text` under the guard.
  4. **`_onWordRevert()`** — `run = self._currentRun()`; if `None`, no-op. `covered = self._coveredTokens(state, run)` (the shared span-intersection helper). Expand it rightward over the **contiguous empty tokens** that follow (`state.words[i] == ""` — the token(s) a prior correction collapsed, which `_applyBoxTextToRun` emptied) to form `group`, so a multi-token merged run reverts as a unit. If every token in `group` already equals its `initialWords` counterpart → no-op (uncorrected). Else restore `state.words[i] = state.initialWords[i]` for each `i` in `group`, `_rederive()`, **then** seed the box with the group's restored text under the `_settingBox` guard (the re-derive clears it, so the seed must come after — the same ordering as the pill path). The seed joins the group's tokens under their **current** rendering gaps: a merged run seeds the merged form (`dogsbark`, the gap being off), never the split form (Reading A, decided 2026-12-23); single-token case = that token's text.
  5. **`_learnCurrentWord`** — after `host.learn(boxText)` succeeds: clear feedback, `run = self._currentRun()`; if a run exists, `_applyBoxTextToRun(state, run, boxText)`; then `_rederive()` (the learned text is now known, so the word drops out and the index clamps). Failure path unchanged.
  6. **`_refreshActionEnablement`** — `self._acceptButton.setEnabled(bool(self._phraseStates))`; `self._learnButton.setEnabled(bool(self._manualEdit.text().strip()))`.
  7. **`testCurrentWordDisplayAndHighlight`** — change the label assertion to the revert button (`_child(d, QPushButton, "wordRevertButton").text() == "bark"`); leave the `currentWordSpan()` assertion for Task 7 to rewrite.

- [ ] **Step 4: Run to verify it passes** — `uv run pytest tests/test_segment_dialog.py -v`. Expected: PASS.

- [ ] **Step 5: Lint / type-check** — as Task 1 Step 5.

- [ ] **Step 6: Commit (gated)** — `feat(widget): apply suggestions immediately with a Word-revert pill and applying Learn`.

### Task 6: Reset Phrase restores the phrase and flips the switch back ON

**Files:**
- Modify: `src/pyraya/segment_dialog.py` (`_resetPhrase` ~1276)
- Test: `tests/test_segment_dialog.py`

**Interfaces:**
- Consumes: `accepted` (Task 1), the switch-as-truth (Task 2), the word-review surface (Task 5).
- Produces: `_resetPhrase` restores the current phrase's initial words/gaps, sets `accepted = False`, resets `wordIndex`, clears the review inputs (box under guard, pills, learn feedback), flips the global switch back **ON** (snapping the non-LOCKED gaps), and re-derives. Other phrases keep their state.

- [ ] **Step 1: Write the failing tests** — rewrite `testResetPhraseRestoresInitialState` (the old flow used Accept-Change to apply a correction; the new flow uses Learn) and add the switch-flip assertion. If a separate `testResetPhraseClearsQueue` exists, fold its queue assertion into the rewrite.

```python
def testResetPhraseRestoresInitialState(app):
    d = _dialog(SAMPLE)
    _preview(d).tokenToggled.emit(0)                    # merge to 'dogsbark'
    _box(d).setText("barked")
    _child(d, QPushButton, "learnButton").click()       # learn + apply 'barked'
    assert _preview(d).renderedText() == "barked loudly"
    d._phraseStates[0].accepted = True                  # finalise it
    _child(d, QPushButton, "resetButton").click()       # reset phrase 0
    assert _preview(d).renderedText() == "dogs bark loudly"   # tokens restored
    assert d.currentWord() == "bark"                    # word index reset
    assert _box(d).text() == ""
    assert d._phraseStates[0].accepted is False
    assert _child(d, ToggleSwitch, "autoSegCheck").isChecked() is True

def testResetPhraseFlipsAnOffSwitchBackOn(app):
    d = _dialog(SAMPLE)
    d._autoSegCheck.setChecked(False)                   # switch OFF
    _child(d, QPushButton, "resetButton").click()
    assert d._autoSegCheck.isChecked() is True          # reset flips it back ON
    gaps = d._phraseStates[0].gaps
    assert all(g.on for g in gaps if g.kind is not SpaceTokenKind.LOCKED)
```

- [ ] **Step 2: Run to verify it fails** — `uv run pytest tests/test_segment_dialog.py -k "Reset" -v`. Expected: FAIL (reset does not clear `accepted` nor flip the switch).

- [ ] **Step 3: Implement** — rework `_resetPhrase`:
```python
state = self._phraseStates[self._currentIndex]
state.words = list(state.initialWords)
for gap, on in zip(state.gaps, state.initialGapOn, strict=True):
    gap.on = on
state.accepted = False
state.wordIndex = 0
self._learnFeedback.setText("")
self._settingBox = True
try:
    self._manualEdit.clear()
finally:
    self._settingBox = False
for pill in self._pills():
    pill.setChecked(False)
self._autoSegCheck.setChecked(True)   # snaps + re-derives if it was OFF; no-op if already ON
self._rederive()
```
(The trailing `_rederive` is idempotent when the `setChecked` already re-derived.)

- [ ] **Step 4: Run to verify it passes** — `uv run pytest tests/test_segment_dialog.py -v`. Expected: PASS.

- [ ] **Step 5: Lint / type-check** — as Task 1 Step 5.

- [ ] **Step 6: Commit (gated)** — `feat(widget): Reset Phrase clears the accepted flag and restores the switch`.

### Task 7: Preview paints wavy unknown-word underlines (the wash is gone)

**Files:**
- Modify: `src/pyraya/segment_dialog.py` (`_Phase1Palette` ~403, `_PALETTE` ~421, `SegmentPreviewWidget.__init__`/`setRender`/`currentWordSpan`/`paintEvent`/`_paintCurrentWord` ~635-919, `_refreshPreview` ~1233, `_refreshWordReview` ~1449, QtGui imports ~28)
- Test: `tests/test_segment_dialog.py`

**Interfaces:**
- Consumes: the unknown-word runs `_refreshWordReview` already computes (`_unknownRuns`).
- Produces:
  - `_Phase1Palette.currentWord` is replaced by `unknownUnderline: QColor`; the `_PALETTE` construction site sets `unknownUnderline=QColor("#B22222")` (the light stop's `spellUnderline`; `theme.py` stays untouched).
  - `SegmentPreviewWidget.setRender(text, gapSpans, unknownSpans)` — the third parameter becomes `unknownSpans: Sequence[tuple[int, int]]` (the unknown-word character spans); `currentWordSpan()` is replaced by `unknownSpans()`.
  - The preview applies Qt's `SpellCheckUnderline` char format in `_PALETTE.unknownUnderline` over each unknown span on the backing document (so `layout.draw` paints the wavy underline); `_paintCurrentWord` and the wash are deleted.
  - The dialog drops `_currentWordSpan`; `_refreshPreview` passes `[(run[0], run[1]) for run in self._unknownRuns]`.

- [ ] **Step 1: Write the failing tests** — rewrite `testPreviewIsOneShapedRun` and `testCurrentWordDisplayAndHighlight`'s span assertion to `unknownSpans()`; add `testPreviewUnderlinesEveryUnknownWord` and `testCorrectingAWordRemovesItsUnderline`:

```python
def testPreviewUnderlinesEveryUnknownWord(app):
    d = _dialog(SAMPLE)                      # 'dogs bark loudly': only 'bark' is unknown
    preview = _preview(d)
    assert preview.unknownSpans() == [(5, 9)]
    cursor = QTextCursor(preview.document())
    cursor.setPosition(6)                    # inside 'bark'
    fmt = cursor.charFormat()
    assert fmt.underlineStyle() == QTextCharFormat.UnderlineStyle.SpellCheckUnderline
    assert fmt.underlineColor() == QColor("#B22222")

def testCorrectingAWordRemovesItsUnderline(app):
    d = _dialog([(0, 5, "xy zz")], _PillMakesKnownHost())   # 'xy','zz' unknown; 'xy' suggests known 'run'
    preview = _preview(d)
    assert preview.unknownSpans() == [(0, 2), (3, 5)]       # both underlined
    _pills(d)[0].click()                                     # apply 'run' -> 'xy' becomes known
    assert len(preview.unknownSpans()) == 1                  # only 'zz' remains underlined
    cursor = QTextCursor(preview.document())
    cursor.setPosition(1)                                    # inside 'run' (corrected, now known)
    assert cursor.charFormat().underlineStyle() == QTextCharFormat.UnderlineStyle.NoUnderline
```

Also update the two standalone-preview tests that pass `None` as `setRender`'s third argument (`testPreviewWrapsAtWordBoundaries`, `testPreviewFontChangeRelayouts`) to pass `[]`, and `testPreviewIsOneShapedRun`'s `currentWordSpan()` assertion to `unknownSpans()`.

Add `QTextCharFormat`, `QTextCursor` to the `PySide6.QtGui` import block, and `QTextCursor`/`QTextCharFormat`/`QColor` to the test file's imports as needed.

- [ ] **Step 2: Run to verify it fails** — `uv run pytest tests/test_segment_dialog.py -k "Unknown or Underline or OneShapedRun or CurrentWordDisplay" -v`. Expected: FAIL (`currentWordSpan`/wash still present).

- [ ] **Step 3: Implement** —
  1. **Palette:** rename the `currentWord` field to `unknownUnderline`; set `unknownUnderline=QColor("#B22222")` at the `_PALETTE` site.
  2. **Preview state:** `self._currentWord` → `self._unknownSpans: list[tuple[int, int]] = []`; `setRender`'s third parameter → `unknownSpans: Sequence[tuple[int, int]]`, stored as `self._unknownSpans = list(unknownSpans)`; `currentWordSpan()` → `unknownSpans()` returning `list(self._unknownSpans)`.
  3. **Underline pass:** in `setRender`, after `self._doc.setPlainText(text)` and before `self._relayout()`, apply the format:
```python
if self._unknownSpans:
    fmt = QTextCharFormat()
    fmt.setUnderlineStyle(QTextCharFormat.UnderlineStyle.SpellCheckUnderline)
    fmt.setUnderlineColor(_PALETTE.unknownUnderline)
    for start, end in self._unknownSpans:
        if start == end or start < 0 or end > len(text):
            continue
        c = QTextCursor(self._doc)
        c.setPosition(start)
        c.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        c.mergeCharFormat(fmt)
```
  4. **Delete the wash:** remove `_paintCurrentWord` and its call in `paintEvent` (the pen-reset before `layout.draw` stays — it is the `testPreviewRendersTheTextItself` regression guard).
  5. **Dialog:** delete `_currentWordSpan` (field + the three assignments in `_refreshWordReview`); `_refreshPreview` passes `[(run[0], run[1]) for run in self._unknownRuns]` (and `[]` on the empty-states branch).

- [ ] **Step 4: Run to verify it passes** — `uv run pytest tests/test_segment_dialog.py -v`. Expected: PASS.

- [ ] **Step 5: Lint / type-check** — `uv run ruff check && uv run ruff format --check src tests && uv run pyrefly check`. Expected: clean.

- [ ] **Step 6: Commit (gated)** — `feat(widget): paint wavy unknown-word underlines in the segment preview`.

### Task 8: Whole-suite verification, docs touch-up, and the human click-through

**Files:**
- Modify: `AGENTS.md` (the `segment_dialog.py` bullet only)
- Verify: everything above

- [ ] **Step 1: Full test suite** — `uv run pytest -v`. Expected: the whole repo green (the segment-dialog suite plus every other suite — the redesign touches nothing else, so any failure outside `test_segment_dialog.py` is a regression to hunt, not a rewrite).

- [ ] **Step 2: Lint / format / type-check** — `uv run ruff check && uv run ruff format --check src tests && uv run pyrefly check`. Expected: all clean.

- [ ] **Step 3: Update `AGENTS.md`** — the repository-layout bullet for `segment_dialog.py` describes the old model (auto-seg toggle deriving state, Accept/Skip queue, review flow). Rewrite it for the redesign: the switch as primary source of truth, the per-phrase `accepted` flag and the `str → str` commit contract, Accept Phrase (advances) with no Skip, immediate-apply pills + the Word-revert pill + Learn-applies, navigation discarding unaccepted work, and the wavy `SpellCheckUnderline` preview. Keep the "(Phase 1: not yet wired into the widget)" framing. **README.md and CHANGELOG.md stay untouched** (the module is not user-facing yet; the release bookkeeping happens when the feature ships).

- [ ] **Step 4: Human click-through (operator, on the desktop)** — the scratch viewer at `C:\Users\driyo\AppData\Local\Temp\opencode\proofread_dialog_viewer.py` still constructs `ProofreadSegmentDialog(items=SAMPLE_PHRASES, host=MockProofreadHost())`; run it (`uv run python <viewer>`) and click through the new model: toggle the switch, click a pill (word + preview update, tick), the Word-revert pill, Learn Word, Accept Phrase (advances), navigation discard/keep, Reset Phrase, the wavy underlines, and the Commit gate. This is the only step that opens a real window — automated verification stays offscreen.

- [ ] **Step 5: Commit (gated on operator preference)** — `docs(widget): describe the redesigned segment-dialog interaction model in AGENTS.md` (or fold into the Task 7 commit if the operator prefers fewer commits).

---

## Handoff Notes

- **Order matters:** Tasks 1→7 are sequential (each consumes the previous). Task 8 is verification only.
- **Suite greenness between tasks:** each task's Step 4 runs the full `test_segment_dialog.py`. A few existing tests are intentionally rewritten mid-stream (listed per task); a test touched by two tasks (e.g. `testCurrentWordDisplayAndHighlight` in Tasks 5 and 7, `testCommitAcceptsAndCancelRejects` in Tasks 1 and 4) is rewritten by the earlier task for its part and by the later task for the rest.
- **One flagged first guess** (spec §12's spirit — a one-function fix if the operator dislikes it during the click-through): the suggestion row stays **stable on a pill apply** (it rebuilds only on word navigation, a segmentation change, or a word dropping out), so the exclusive tick is observable. The Word-revert seed for a multi-token merged run is **decided** (2026-12-23, Reading A): the restored tokens joined under their **current** gaps — a merged run seeds the merged form (`dogsbark`, the gap off), never the split form — pinned by `testWordRevertOnMergedRunSeedsTheMergedForm` in Task 5.
- **Commits are gated:** the operator previously said not to commit during iteration. Every "Commit (gated)" step is a suggestion — confirm before the first `git commit`.
