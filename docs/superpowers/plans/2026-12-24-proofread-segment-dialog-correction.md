# Proofread Segment Dialog — Revision 3 Correction Pass Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fold the operator's three click-through problem reports and spec revision 3 into the already-built `ProofreadSegmentDialog`: segmentation becomes insert-only (the `REMOVED` token kind is retired), the preview's space markers become state-driven glyphs governed by an acceptance × switch visibility rule, the unknown-word list becomes stable across spell edits with the Word row anchored to the original word, and the Manual Edit box is pinned to a single space-free word.

**Architecture:** All changes land in `src/pyraya/segment_dialog.py` and `tests/test_segment_dialog.py` — no new modules, no other file touched. The token model drops to LOCKED/INSERTED; `_PhraseState` is renamed to the public `ProofreadPhrase` (canonical owner of the four preserved states); the word list is derived from the **segmented** text (stable across substitutions) while the preview's underlines are derived from the **spell-checked** text; a segmentation change resets the spell layer. Purely additive to the rest of the repo.

**Tech Stack:** PySide6 (Qt Widgets), `QTextDocument`/`QTextLayout` shaping, pytest (offscreen), uv.

**Spec:** `docs/superpowers/specs/2026-12-23-proofread-segment-dialog-design.md` (revision 3 — §6.1.1 four states, §6.1.2 insert-only, §6.1.3 fixed boundaries, §6.2 marker visibility, §6.3 word review, §7 glyphs/legend/palette, §8 testing pins).

## Global Constraints

- Everything runs through `uv` from the repo root. Python ≥ 3.13. No new third-party dependencies; do not touch `uv.lock`.
- The dialog is pure UI w.r.t. the document: it queues changes, the host applies them. It never edits the document directly.
- The dialog module imports **nothing** from the engine — only the `ProofreadHost` seam (pinned by `testDialogModuleImportsNothingFromTheEngine`).
- The preview is **one shaped text run**, never per-word widgets.
- Reuse the single offscreen `QApplication` (`app` fixture); never call `QApplication.exec()`.
- Naming: `camelCase` methods, `PascalCase` classes, type hints on public APIs, Google-style docstrings. Keep `ruff check`, `ruff format`, `pyrefly check` clean (the lint gate: `uv run ruff check && uv run ruff format --check src tests && uv run pyrefly check`).
- Conventional Commits; scope `widget` (precedent from the original build plan). Each task ends in its own commit.
- Purely additive to the rest of the repo: `proofread.py`, `pyraya_widget.py`, `theme.py`, `__init__.py`, README, CHANGELOG are **not modified**. No re-export, no `__all__` additions.
- The switch is the existing `ToggleSwitch`; the auto-seg control's objectName stays `autoSegCheck`.
- Wavy-underline colour stays red `#B22222` (`_Phase1Palette.unknownUnderline`); `theme.py` untouched.
- The four `ProofreadPhrase` states are canonically named **original / segmented / spell-checked / accepted** (spec §6.1.1); docstrings and comments use those names.
- Substitution text is always a **single space-free word** (the dictionary mandates space-free vocabulary entries) — the Manual Edit box strips whitespace at input.

## Review Focus

Input classes the spec implies but no existing pin covers — each line gets its test in the owning task:

1. **A segmentation change with pending substitutions** (gap toggle / switch snap on a phrase whose words were corrected) — the spell layer resets: substitutions revert to the segmented state's words, box/tick/word-index reset, the list re-derives cleanly over the new boundaries. A reasonable user expects no stale correction sitting on a merged or split word. → Task 3, `testSegmentationChangeResetsTheSpellLayer`.
2. **A pill or Learn that makes a word known** — the word stays in the review list (no drop-out), `Word i of n` does not shift, the nav index does not move, and only its underline vanishes. → Task 3, `testCorrectingAWordDoesNotDropItFromTheList`.
3. **Clicking a suggested boundary while the switch is OFF on an unaccepted phrase** — nothing happens: the marker is hidden and the boundary is inert (a clean original). → Task 2, `testSwitchOffHidesAndInertsSuggestedBoundaries`.
4. **Whitespace typed or pasted into the Manual Edit box** — it is stripped at input; the box holds a single space-free word; Learn stays enabled on the stripped text (no dead-end text). → Task 4, `testManualEditBoxStripsWhitespaceAtInput`.
5. **Re-entering an accepted phrase after editing an unaccepted one** — the accepted phrase's four states are kept intact and the switch is not re-applied; the unaccepted phrase's edits are discarded. → Task 3, `testAcceptedPhraseKeepsAllFourStatesOnReentry`.

## File Structure

| File | Action | Responsibility |
|------|--------|----------------|
| `src/pyraya/segment_dialog.py` | Modify | `SpaceTokenKind` (drop REMOVED); `gapRenders`; `alignTokens` (insert-only); `_MOCK_SPLITS`; `_drawSpaceGlyph` / `_paintGapMarkers` / `_LegendGlyph` / legend row / `_Phase1Palette` (state-driven markers); `setRender` (+ `showSuggested`); `_PhraseState` → `ProofreadPhrase`; word-list derivation + display split; `_onTokenToggled` / `_onAutoSegToggled` spell-layer reset; `_onPillChosen` / `_learnCurrentWord` no-drop-out; Manual Edit whitespace stripping |
| `tests/test_segment_dialog.py` | Modify | Rewrite the REMOVED / aligner / glyph pins; add the visibility, stable-list, spell-layer-reset, and box-stripping pins; re-key the `"e mail"` and `_MergeHost` fixtures |

---

### Task 1: Insert-only token model + state-driven space markers

**Files:**
- Modify: `src/pyraya/segment_dialog.py` — `SpaceTokenKind` (~75), `gapRenders` (~207), `_MOCK_SPLITS` (~169), `alignTokens` (~243), `_Phase1Palette` (~405), `_drawSpaceGlyph` (~573), `_paintGapMarkers` (~911), `_LegendGlyph` (~957), the legend row (~1145)
- Test: `tests/test_segment_dialog.py`

**Interfaces:**
- Consumes: nothing (foundational).
- Produces:
  - `SpaceTokenKind` enum — members `LOCKED`, `INSERTED` only (`REMOVED` deleted).
  - `gapRenders(gap: SpaceToken) -> bool` — `LOCKED` → `True`; `INSERTED` → `gap.on`.
  - `alignTokens(original: str, split: str | None) -> tuple[list[str], list[SpaceToken]]` — insert-only alignment; the mid-word removal branch is gone.
  - `_MOCK_SPLITS` — `{"dogsbark loudly": "dogs bark loudly"}` (the `"e mail" → "email"` entry is deleted; `splitPhrase("e mail")` returns `None`).
  - `_drawSpaceGlyph(painter: QPainter, kind: SpaceTokenKind, on: bool, center: QPointF, height: float, width: float) -> None` — `on` selects the inserted marker (True = accepted green line, False = rejected red line); `LOCKED` ignores it.
  - `_Phase1Palette.tokenRejected: QColor` — renamed from `tokenRemoved`, value `#E85D75` unchanged; `tokenInserted` (green `#4F9D4F`) and `tokenLocked` (grey) unchanged.
  - `_LegendGlyph(kind: SpaceTokenKind, on: bool, parent: QWidget | None)` — the legend glyph now carries the inserted on/off state.
  - `GapSpan` is **unchanged**: `(start, end, kind)`.

- [ ] **Step 1: Write the failing tests** — rewrite/add in `tests/test_segment_dialog.py`:

```python
def testSpaceTokenKindHasNoRemoved() -> None:
    """REMOVED is retired: segmentation is insert-only (spec §6.1.2)."""
    assert {k.name for k in SpaceTokenKind} == {"LOCKED", "INSERTED"}

def testAlignTokensIsInsertOnly() -> None:
    """A split that only inserts spaces yields INSERTED/LOCKED; an
    already-spaced phrase is a no-op (every gap LOCKED)."""
    words, gaps = alignTokens("dogsbark loudly", "dogs bark loudly")
    assert words == ["dogs", "bark", "loudly"]
    assert [g.kind for g in gaps] == [SpaceTokenKind.INSERTED, SpaceTokenKind.LOCKED]
    assert all(g.on for g in gaps)
    # no-op: split is None -> every gap LOCKED, text unchanged
    words2, gaps2 = alignTokens("e mail", None)
    assert words2 == ["e", "mail"]
    assert [g.kind for g in gaps2] == [SpaceTokenKind.LOCKED]
    assert previewText(words2, gaps2) == "e mail"

def testPreviewTextHonoursInsertOnlyStates() -> None:
    """LOCKED always renders; INSERTED renders when on, merges when off."""
    locked = SpaceToken(SpaceTokenKind.LOCKED, False, " ")
    insertedOn = SpaceToken(SpaceTokenKind.INSERTED, True, " ")
    insertedOff = SpaceToken(SpaceTokenKind.INSERTED, False, " ")
    assert previewText(["a", "b"], [locked]) == "a b"
    assert previewText(["a", "b"], [insertedOn]) == "a b"
    assert previewText(["a", "b"], [insertedOff]) == "ab"
    assert gapRenders(locked) is True
    assert gapRenders(insertedOff) is False
```

Also update these existing pins (assertions reflect the insert-only model):
- `testMockHostSatisfiesTheProtocol` — add `assert host.splitPhrase("e mail") is None`.
- `testPreviewDrawsAllThreeSpaceShapes` — three **state-driven** glyphs: a LOCKED span (grey dot), an INSERTED on span (`GapSpan(3, 4, INSERTED)`, green line), an INSERTED off span (`GapSpan(7, 7, INSERTED)`, red line); assert `_imageHasColor` for `_PALETTE.tokenLocked`, `_PALETTE.tokenInserted`, `_PALETTE.tokenRejected`.
- `testDialogRemovedGapIsZeroLengthInPreview` → rename `testDialogOffInsertedGapIsZeroLengthInPreview`: build SAMPLE, `_preview(dialog).tokenToggled.emit(0)` (dogs|bark off), assert `spans[0].start == spans[0].end` and `spans[0].kind is SpaceTokenKind.INSERTED`.
- `_MergeHost` fixture → insert-only: `splitPhrase` returns `"ab cd" if text == "abcd" else None`; `isKnown` stays `False`.
- Re-key the two `_MergeHost` tests onto original `"abcd"` (toggling the gap off produces the merged run): `testWordNavigationEndStopAndDropOutClamp` (list starts at 2 — `"ab"`, `"cd"` — toggling off shrinks it to 1, `"abcd"`, index clamps) and `testWordRevertOnMergedRunSeedsTheMergedForm` (toggle off first, then learn `"xyz"`, then revert restores both tokens and seeds `"abcd"`). These two are rewritten again in Task 3; here they only need to pass under the current word-review model.
- `testPillRowRebuildsPerCurrentWord` — the "no unknown words" navigation now goes to phrase 2 (`"run fox"`, two `navNext` clicks), not `"e mail"`.
- `testQueuedChangesDerivesAcrossPhrases` — phrase 1 (`"e mail"`) is now a no-op, so accepting it queues nothing; expected queue is `[(0, 15, "dogs bark loudly")]` (update the comment: phrase 1 no-op, phrase 2 known/unchanged).

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/test_segment_dialog.py -x -q`
Expected: FAIL — `SpaceTokenKind.REMOVED` / `tokenRemoved` references error, or the insert-only assertions fail.

- [ ] **Step 3: Implement the model + glyph changes**

In `src/pyraya/segment_dialog.py`:
1. Delete `SpaceTokenKind.REMOVED`. Simplify `gapRenders` to `if gap.kind is SpaceTokenKind.LOCKED: return True` / `return gap.on`.
2. `alignTokens`: delete the removal branch (the `if oi < m and original[oi].isspace():` block inside the word loop). The word loop consumes original characters directly (`cur.append(original[oi]); oi += 1`, with the existing `cur.append(ch)` mock-leniency fallback). Insert-only alignment: a split whitespace run whose original counterpart is non-empty is LOCKED (renders the original whitespace verbatim); a split-only run is INSERTED. Under the insert-only contract the word branch never meets original whitespace, so no skip is added.
3. `_MOCK_SPLITS`: delete the `"e mail"` entry.
4. `_Phase1Palette`: rename field `tokenRemoved` → `tokenRejected` (and the `_PALETTE(...)` construction site); value unchanged.
5. `_drawSpaceGlyph(painter, kind, on, center, height, width)`: LOCKED → grey dot (unchanged); INSERTED + `on` → green **solid vertical line, pen width 4**, drawn at `center.x()` from `center.y() - height/2` to `center.y() + height/2` (the old rounded capsule is gone); INSERTED + off → red **dashed vertical line, pen 2, round caps** (the old REMOVED glyph's style) at `center.x()`. The `width` argument is no longer used to size a shape (lines are vertical at the centre); keep the parameter for the legend's fixed glyph.
6. `_paintGapMarkers`: pass `on = span.start < span.end` to `_drawSpaceGlyph` (for INSERTED, rendering ⟺ on; LOCKED ignores it).
7. `_LegendGlyph.__init__(self, kind, on, parent)`; its `paintEvent` passes `on` through. The legend row builds three entries: `(LOCKED, True, "Original Space")`, `(INSERTED, True, "Accepted Space")`, `(INSERTED, False, "Rejected Space")` (replacing the old "Inserted Space (ON)" / "Removed Split (OFF)" / "Original Space (Locked)" labels).

- [ ] **Step 4: Run the tests to verify they pass**

Run: `uv run pytest tests/test_segment_dialog.py -q`
Expected: PASS (the whole segment-dialog file green).

- [ ] **Step 5: Lint gate**

Run: `uv run ruff check && uv run ruff format --check src tests && uv run pyrefly check`
Expected: exit 0.

- [ ] **Step 6: Commit**

```bash
git add src/pyraya/segment_dialog.py tests/test_segment_dialog.py
git commit -m "feat(widget): insert-only segmentation and state-driven space markers"
```

---

### Task 2: Marker visibility × interactivity

The preview's suggested-space markers (and their clickability) are governed by one per-phrase boolean — **`showSuggested = accepted or switchOn`** (spec §6.2). An unaccepted phrase shows suggested markers only under switch ON (OFF = a clean original, boundaries inert); an accepted phrase shows them always and is clickable under either switch position. The dialog owns click gating; the preview owns drawing.

**Files:**
- Modify: `src/pyraya/segment_dialog.py` — `SegmentPreviewWidget.setRender` (~658), `_paintGapMarkers` (~911), `ProofreadSegmentDialog._refreshPreview` (~1233), `_onTokenToggled` (~1424)
- Test: `tests/test_segment_dialog.py`

**Interfaces:**
- Consumes: Task 1's `_drawSpaceGlyph(painter, kind, on, ...)`, `_paintGapMarkers`, `SpaceTokenKind`.
- Produces:
  - `SegmentPreviewWidget.setRender(text: str, gapSpans: Sequence[GapSpan], unknownSpans: Sequence[tuple[int, int]], showSuggested: bool = True) -> None` — the fourth parameter gates INSERTED-marker drawing; the dialog always passes it.
  - The dialog's `_refreshPreview` computes `showSuggested = state.accepted or self._autoSegCheck.isChecked()` and passes it to `setRender`.
  - `_onTokenToggled(index)` returns early (inert) for an INSERTED gap when `not showSuggested`; the LOCKED guard is unchanged.
  - `SegmentPreviewWidget` stores the flag (`self._showSuggested`); `_paintGapMarkers` skips INSERTED spans while it is False (locked dots always draw).

- [ ] **Step 1: Write the failing tests**

```python
def testSwitchOffHidesAndInertsSuggestedBoundaries(app: QApplication) -> None:
    """Review Focus 3: unaccepted + switch OFF -> clean original, boundaries inert."""
    dialog = _dialog(SAMPLE)  # phrase 0: INSERTED gap 0 (dogs|bark)
    _child(dialog, ToggleSwitch, "autoSegCheck").setChecked(False)  # snaps gaps off
    preview = _preview(dialog)
    assert preview.renderedText() == "dogsbark loudly"  # the inserted space is gone
    image = preview.grab().toImage()
    assert not _imageHasColor(image, _PALETTE.tokenInserted)  # no green accepted marker
    assert not _imageHasColor(image, _PALETTE.tokenRejected)  # no red rejected marker
    _click(preview, preview.gapPos(0).toPoint())  # click the suggested boundary
    assert preview.renderedText() == "dogsbark loudly"  # inert: nothing changed

def testSwitchOnShowsAcceptedAndRejectedMarkers(app: QApplication) -> None:
    """Unaccepted + switch ON: green at an accepted gap, red at a rejected one."""
    dialog = _dialog(SAMPLE)
    preview = _preview(dialog)
    assert _imageHasColor(preview.grab().toImage(), _PALETTE.tokenInserted)  # gap on
    preview.tokenToggled.emit(0)  # gap 0 off -> rejected
    assert _imageHasColor(_preview(dialog).grab().toImage(), _PALETTE.tokenRejected)
    preview.tokenToggled.emit(0)  # still clickable under switch ON
    assert _preview(dialog).renderedText() == "dogs bark loudly"

def testAcceptedPhraseShowsMarkersUnderEitherSwitch(app: QApplication) -> None:
    """Accepted phrase: markers visible + clickable even with the switch OFF."""
    dialog = _dialog(SAMPLE)
    _child(dialog, ToggleSwitch, "autoSegCheck").setChecked(False)  # snaps phrase 0 off
    dialog._phraseStates[0].accepted = True
    dialog._goToPhrase(1)
    dialog._goToPhrase(0)  # re-enter accepted: kept, switch not re-applied
    assert _child(dialog, ToggleSwitch, "autoSegCheck").isChecked() is False
    assert _imageHasColor(_preview(dialog).grab().toImage(), _PALETTE.tokenRejected)  # gap off
    _preview(dialog).tokenToggled.emit(0)  # clickable despite switch OFF
    assert _preview(dialog).renderedText() == "dogs bark loudly"
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/test_segment_dialog.py -k "SwitchOff or SwitchOnShows or AcceptedPhraseShows" -q`
Expected: FAIL — `setRender` takes three arguments (TypeError), or the markers/clicks behave as before the visibility rule.

- [ ] **Step 3: Implement the visibility rule**

In `src/pyraya/segment_dialog.py`:
1. `SegmentPreviewWidget.__init__`: add `self._showSuggested = True`. `setRender` gains `showSuggested: bool = True`, stores it, and re-renders as before.
2. `_paintGapMarkers`: skip an INSERTED span while `not self._showSuggested` (continue); LOCKED spans always draw their dot.
3. `_refreshPreview`: compute `showSuggested = state.accepted or self._autoSegCheck.isChecked()` and pass it as the fourth `setRender` argument (the empty-phrases branch may keep the default).
4. `_onTokenToggled`: after the LOCKED guard, add `if not (state.accepted or self._autoSegCheck.isChecked()): return` — an INSERTED boundary is inert while its marker is hidden.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `uv run pytest tests/test_segment_dialog.py -q`
Expected: PASS.

- [ ] **Step 5: Lint gate**

Run: `uv run ruff check && uv run ruff format --check src tests && uv run pyrefly check`
Expected: exit 0.

- [ ] **Step 6: Commit**

```bash
git add src/pyraya/segment_dialog.py tests/test_segment_dialog.py
git commit -m "feat(widget): gate space-marker visibility and clickability on acceptance x switch"
```

---

### Task 3: `ProofreadPhrase` + the stable word-review model

The word list becomes **stable across spell edits**: it is derived from the **segmented** text and re-derived only when the segmentation changes, while the preview's underlines are derived from the **spell-checked** text on every render. The Word row is anchored to the **original** word. A segmentation change resets the spell layer. `_PhraseState` is renamed to the public `ProofreadPhrase` (spec §6.1.1 — the four states' canonical owner).

**Files:**
- Modify: `src/pyraya/segment_dialog.py` — `_PhraseState` (~989), `_buildState` (~1066), `_refreshPreview` (~1233), `_discardPhraseEdits` (~1278), `_onTokenToggled` (~1424), `_onAutoSegToggled` (~1438), `_refreshWordDisplay` (~1470), `_prevWord` / `_nextWord` (~1508), `currentWord` (~1524), `_onPillChosen` (~1585), `_onWordRevert` (~1616), `_coveredTokens` (~1693), `_learnCurrentWord` (~1744), and every `_PhraseState` type annotation
- Test: `tests/test_segment_dialog.py`

**Interfaces:**
- Consumes: Task 1's insert-only `alignTokens` / `SpaceTokenKind`; Task 2's `showSuggested` plumbing.
- Produces:
  - `ProofreadPhrase` — the public class renamed from `_PhraseState`; fields unchanged (`start`, `end`, `original`, `split`, `words`, `gaps`, `initialWords`, `initialGapOn`, `accepted`, `wordIndex`). The dialog's list attribute stays `_phraseStates`; only the class name and annotations change.
  - The word list `_unknownRuns` is derived as `unknownWordRuns(previewText(state.initialWords, state.gaps), host)` — the **segmented** text — and re-derived **only** on a segmentation change (gap toggle, switch snap, phrase navigation, reset).
  - The preview's unknown spans are derived as `unknownWordRuns(previewText(state.words, state.gaps), host)` — the **spell-checked** text — inside `_refreshPreview`, independent of `_unknownRuns`.
  - `currentWord()` returns the list entry's text — the **original** (segmented) word — never a substituted one.
  - `_coveredTokens(state, run)` computes token spans over `state.initialWords` + `state.gaps` (segmented coordinates), not `state.words`.

- [ ] **Step 1: Write the failing tests** — add to `tests/test_segment_dialog.py`:

```python
def testSegmentationChangeResetsTheSpellLayer(app: QApplication) -> None:
    """Review Focus 1: a gap toggle reverts substitutions and re-derives the list."""
    dialog = _dialog(SAMPLE)  # 'bark' unknown; suggestions bark/barked/barge
    _pills(dialog)[1].click()  # apply 'barked' -> rendered 'dogs barked loudly'
    assert _preview(dialog).renderedText() == "dogs barked loudly"
    _preview(dialog).tokenToggled.emit(0)  # segmentation change (dogs|bark off)
    assert _preview(dialog).renderedText() == "dogsbark loudly"  # substitution reverted
    assert dialog.currentWord() == "dogsbark"  # list re-derived over the new boundary
    assert _box(dialog).text() == ""  # inputs reset
    assert all(not p.isChecked() for p in _pills(dialog))  # tick cleared

def testCorrectingAWordDoesNotDropItFromTheList(app: QApplication) -> None:
    """Review Focus 2: a known-ifying correction keeps the word in the list."""
    dialog = _dialog([(0, 5, "xy zz")], _PillMakesKnownHost())  # 'xy' -> the known 'run'
    assert dialog.unknownWordCount() == 2  # 'xy', 'zz'
    _pills(dialog)[0].click()  # apply 'run' (known) to 'xy'
    assert dialog.unknownWordCount() == 2  # 'xy' stays — no drop-out
    assert dialog.currentWord() == "xy"  # the Word row holds the original
    assert len(_preview(dialog).unknownSpans()) == 1  # only 'zz' underlined ('run' known)

def testWordRowHoldsTheOriginalUnderPillApply(app: QApplication) -> None:
    """The Word row never moves under a suggestion apply (spec §6.3)."""
    dialog = _dialog(SAMPLE)
    assert _child(dialog, QPushButton, "wordRevertButton").text() == "bark"
    _pills(dialog)[1].click()  # apply 'barked'
    assert _child(dialog, QPushButton, "wordRevertButton").text() == "bark"  # original
    assert _preview(dialog).renderedText() == "dogs barked loudly"  # the slot changed

def testAcceptedPhraseKeepsAllFourStatesOnReentry(app: QApplication) -> None:
    """Review Focus 5: an accepted phrase's four states survive re-entry."""
    dialog = _dialog(SAMPLE)
    _pills(dialog)[1].click()  # apply 'barked' to phrase 0
    dialog._phraseStates[0].accepted = True
    dialog._goToPhrase(1)
    dialog._goToPhrase(0)  # re-enter the accepted phrase
    assert dialog._phraseStates[0].accepted is True
    assert _preview(dialog).renderedText() == "dogs barked loudly"  # substitution kept
    assert dialog.currentWord() == "bark"  # the Word row holds the original
```

Update these existing pins:
- `testPillApplyOnBecomingKnownWordClampsNav` → rename `testPillApplyOnBecomingKnownWordStaysInList`: applying the known `'run'` to `'xy'` keeps `unknownWordCount() == 2`, leaves `currentWord() == "xy"` (no clamp), and seeds the box with `"run"`.
- `testPillApplyIsPositionalWithDuplicateWords` — after the apply, `currentWord() == "ab"` (the original), not `"ab!"`; the rendered text is still `"ab! ab cd"`.
- `testLearnWordAppliesAndReEvaluates` — the learned word **stays** in the list: after learning `"qq"`, `currentWord() == "bark"` (the original, no drop-out), `unknownWordCount() == 1`, the rendered text is `"dogs qq loudly"`, and no unknown span covers the corrected word.
- `testWordNavigationEndStopAndDropOutClamp` and `testWordRevertOnMergedRunSeedsTheMergedForm` — reworked onto the segmented-text list and the spell-layer reset (the merged run is reached by toggling the re-keyed `_MergeHost`'s inserted gap off; `currentWord()` reports the segmented word).

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/test_segment_dialog.py -q`
Expected: FAIL — substitutions survive a gap toggle, corrected words drop out, or `currentWord()` reports the substituted text.

- [ ] **Step 3: Implement the stable word-review model**

In `src/pyraya/segment_dialog.py`:
1. **Rename** `_PhraseState` → `ProofreadPhrase` (class + every annotation). Keep the `_phraseStates` attribute name. Update the class docstring to name the four states (original / segmented / spell-checked / accepted).
2. **Split list derivation from display.** Add `_deriveWordList(state)`: sets `self._unknownRuns = unknownWordRuns(previewText(state.initialWords, state.gaps), self.host)` and clamps `state.wordIndex` (`min(wordIndex, count-1)`, else 0). `_refreshWordDisplay` reads the stored `_unknownRuns` (Word row text = `self._unknownRuns[state.wordIndex][2]`, the original word) and no longer recomputes runs.
3. **Underlines from the spell-checked text.** `_refreshPreview` computes its unknown spans as `unknownWordRuns(previewText(state.words, state.gaps), self.host)` — independent of `_unknownRuns`.
4. **Segmentation change resets the spell layer.** In the gap-toggle and switch-snap handlers (`_onTokenToggled`, `_onAutoSegToggled`), after the gap state changes: restore `state.words = list(state.initialWords)`, reset `state.wordIndex = 0`, clear the box + pill ticks, then `_deriveWordList` and refresh. (Phrase navigation keeps this for unaccepted phrases via `_discardPhraseEdits`; an accepted phrase keeps its words/gaps/wordIndex but still gets its box/tick reset and list re-derived.)
5. **Spell edits do not re-derive.** `_onPillChosen`, `_onWordRevert`, `_learnCurrentWord`, and word Prev/Next refresh the display, suggestions, preview, and commit gate from the stored list — they never call `_deriveWordList` and never drop a word. `_onPillChosen` drops its `host.isKnown(text)` drop-out branch entirely.
6. **Covered tokens over the segmented structure.** `_coveredTokens` accumulates token spans over `state.initialWords` (+ rendering gaps), so a run's segmented-coordinate span intersects the right tokens regardless of substitutions.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `uv run pytest tests/test_segment_dialog.py -q`
Expected: PASS.

- [ ] **Step 5: Lint gate**

Run: `uv run ruff check && uv run ruff format --check src tests && uv run pyrefly check`
Expected: exit 0.

- [ ] **Step 6: Commit**

```bash
git add src/pyraya/segment_dialog.py tests/test_segment_dialog.py
git commit -m "feat(widget): stable word list, original-word anchor, and spell-layer reset"
```

---

### Task 4: Manual Edit box pinned to a single space-free word

The Manual Edit box holds exactly one word: whitespace typed or pasted is **stripped at input** (no dead-end text — the box never shows a two-word state the commit path cannot honour). The dictionary mandates space-free vocabulary entries, so every substitution text is a single token; Learn Word is the dual action (teach the host dictionary AND write the box text into the current word's slot) and is the only path a manually typed word takes into the phrase.

**Files:**
- Modify: `src/pyraya/segment_dialog.py` — `_onManualTextChanged` (~1655), `_learnCurrentWord` (~1744), the box-text seeding in `_onPillChosen`
- Test: `tests/test_segment_dialog.py`

**Interfaces:**
- Consumes: Task 3's stable list (no drop-out) and spell-layer model.
- Produces:
  - `_onManualTextChanged` strips all whitespace from the box text at input (`"".join(text.split())`) and re-seeds the box with the stripped text (a guarded `setText` only when the stripped text differs — never fight the user mid-word).
  - Learn Word enabled iff the stripped box text is non-blank; the learned word is the stripped text; the substitution writes it into the current word's slot; no drop-out, no list change. The box **keeps the applied text** after a successful Learn (the spec resets the box only on navigation, a segmentation change, or accept — §6.3 — and Learn is not a word change; this mirrors the pill path's box-seeding symmetry).

- [ ] **Step 1: Write the failing tests**

```python
def testManualEditBoxStripsWhitespaceAtInput(app: QApplication) -> None:
    """Review Focus 4: the box holds a single space-free word."""
    dialog = _dialog(SAMPLE)  # phrase 0's only unknown word is 'bark' (current)
    box = _box(dialog)
    box.setText("run away")  # user pastes two words
    assert box.text() == "runaway"  # whitespace stripped at input
    _child(dialog, QPushButton, "learnButton").click()  # dual action
    # the substitution lands in the CURRENT word's slot ('bark')
    assert _preview(dialog).renderedText() == "dogs runaway loudly"
    assert dialog.currentWord() == "bark"  # no drop-out; still phrase word 1
    # the box keeps the applied text: the spec resets it only on navigation,
    # a segmentation change, or accept (§6.3) — Learn is not a word change
    assert _box(dialog).text() == "runaway"

def testLearnWordIsTheOnlyManualPathIntoThePhrase(app: QApplication) -> None:
    """Typing in the box never mutates the phrase; Learn does."""
    dialog = _dialog(SAMPLE)
    box = _box(dialog)
    box.setText("barged")
    assert _preview(dialog).renderedText() == "dogs bark loudly"  # untouched
    _child(dialog, QPushButton, "learnButton").click()
    assert _preview(dialog).renderedText() == "dogs barged loudly"
```

Update these existing pins if they assert whitespace-bearing box text or drop-out on learn:
- `testLearnWordAppliesAndReEvaluates` (Task 3 already reworks it) — confirm the learned word is written into the slot and the list is unchanged.
- Any pin seeding the box with a multi-word string must be re-keyed to a single word.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/test_segment_dialog.py -k "ManualEdit or OnlyManualPath" -q`
Expected: FAIL — the box retains whitespace, or learn does not write/teach both.

- [ ] **Step 3: Implement the stripping**

In `src/pyraya/segment_dialog.py`:
1. `_onManualTextChanged`: `stripped = "".join(text.split())`; when `stripped != text`, re-set the box to `stripped` (block the textChanged re-entry with a guard flag). The existing enable/disable logic then runs on the stripped text.
2. `_learnCurrentWord`: the substitution writes `"".join(boxText.split())` into the current word's slot (via the same slot-write path as `_onPillChosen`), teaches the host, and refreshes preview/display/commit gate — no list re-derivation, no drop-out, and the box **keeps the applied text** (the spec's reset list is navigation / segmentation change / accept only; the tick is already cleared by the manual edit that typed the text).
3. `_onPillChosen` seeding: seeding the box from a pill keeps the single-word contract (pills are always single words already).

- [ ] **Step 4: Run the tests to verify they pass**

Run: `uv run pytest tests/test_segment_dialog.py -q`
Expected: PASS (whole file green).

- [ ] **Step 5: Lint gate**

Run: `uv run ruff check && uv run ruff format --check src tests && uv run pyrefly check`
Expected: exit 0.

- [ ] **Step 6: Commit**

```bash
git add src/pyraya/segment_dialog.py tests/test_segment_dialog.py
git commit -m "feat(widget): pin the Manual Edit box to a single space-free word"
```

---

## Final verification (after Task 4)

- [ ] **Whole-repo suite:** `uv run pytest` — expected: all green (the segment-dialog file grew; every other suite must stay untouched and passing; previous baseline: 502 passed, 5 skipped).
- [ ] **Lint gate:** `uv run ruff check && uv run ruff format --check src tests && uv run pyrefly check` — expected: exit 0.
- [ ] **Viewer refresh (spec §9):** update `C:\Users\driyo\AppData\Local\Temp\opencode\proofread_dialog_viewer.py` — SAMPLE_PHRASES keyed to the insert-only model (`"e mail"` is now a no-op demo; the dogs|bark insertion carries the merged-run and marker demos), and the click-through checklist covers the Review Focus rows: switch-OFF clean original, accepted-phrase markers under either switch, stable word list across a known-ifying correction, box whitespace-stripping, spell-layer reset on a gap toggle. Run it (`uv run python <viewer>`) and click through before presenting the branch for finishing.
- [ ] **Ledger:** append the correction-pass round to `.superpowers/sdd/2026-12-23-proofread-segment-dialog-redesign/progress.md` (git-ignored).
- [ ] **Spec/README untouched check:** `git status --short` must show only `src/pyraya/segment_dialog.py`, `tests/test_segment_dialog.py`, and the plan file as changed.

## Out of scope

- `proofread.py`, `pyraya_widget.py`, `theme.py`, `__init__.py`, README, CHANGELOG — untouched (Phase 1).
- No document writes, no engine imports, no re-exports, no `__all__` additions.
- Wiring the dialog into the widget, the Phase 2 host contract, and the real-dictionary integration remain future work.
