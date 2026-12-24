# PyRaya Proofread Segment Dialog — Design Spec (Phase 2)

- **Date:** 2026-12-24
- **Status:** Agreed in-conversation 2026-12-24. Amends one Phase 1 clause —
  "the dialog's code does not change between phases — only what sits behind the
  seam does": the dialog's **public contract is reshaped** (str→str items and
  results, §2) and **targeted layout directives** are applied (§6). The
  separation plane, the seam, and the Phase 1 interaction model remain in force.
- **Target version:** Unreleased (lands on `feat/proofread`; the version bump
  is a release-time `ver:` step — timing is the maintainer's call)

## 1. Summary

Phase 2 wires `ProofreadSegmentDialog` into the `PyRaya` widget and completely
replaces `ProofreadDialog`. The old dialog contributes nothing to the new
dialog or workflow beyond the parent widget's wiring points. Four workstreams:

1. **Contract reshaping** — the dialog becomes a pure text transformer: strictly
   a `list[str]` in, a positionally parallel `list[str]` out; the widget owns
   every document span (§2, §4).
2. **Engine adapter** — `EngineProofreadHost` in a new `segment_host.py` wires
   the existing `ProofreadHost` seam to the shared engine and the learn funnel
   (§3). The dialog module stays engine-free (the source-scan ban stands).
3. **Theming** — the Phase 1 palette migrates to a nested `ProofreadTokens`
   bundle in `theme.py`; the unknown-word underline reuses `spellUnderline`
   (§5).
4. **Layout directives** — targeted, no wholesale RTL flip: centered Original
   Text, RTL pill rows, RTL Manual Edit with the Learn button on the left (§6).

## 2. Workflow contract — strictly str → str

- Constructor: `ProofreadSegmentDialog(items: Sequence[str], host: ProofreadHost
  | None = None, parent: QWidget | None = None)`. `items` are the original
  phrase texts; the dialog never sees document positions. `host` keeps defaulting
  to a fresh `MockProofreadHost` (the test seam stays valid; the widget always
  passes the adapter explicitly).
- `ProofreadPhrase` loses `start`/`end`; it keeps the text states (original /
  segmented / spell-checked), the `accepted` flag, and the word index.
- New accessor `results() -> list[str]`: the **full list parallel to `items`** —
  every input phrase gets a corresponding output: an accepted phrase yields its
  rendered text (`previewText(words, gaps)`); an unaccepted (skipped) phrase
  yields its original verbatim. A phrase the user never accepted, or accepted
  without changing anything, is returned unchanged — it never produces a
  document write. `queuedChanges()` is retired with the spans;
  difference-filtering is the widget's job (§4).
- Commit gate ("Commit All"): enabled iff at least one output differs from its
  input. Empty `items` opens gracefully as in Phase 1 (nav + Commit disabled).
- Accept/reject stay plain `QDialog` semantics (Commit → accept, Cancel →
  reject); the dialog declares no new signals, and it never writes to any
  document — applying output is the widget's job.
- Unaffected public API: `itemCount()`, `currentIndex()`, `currentWord()`,
  `unknownWordCount()`.

## 3. Engine adapter — `segment_host.py`

- New module `segment_host.py` with `EngineProofreadHost` — the engine-backed
  `ProofreadHost` implementation the seam's docstring anticipated. Placement
  rationale: `segment_dialog.py`'s source-scan ban (no `romanalfaz` /
  `roman_input` / `RomanInputEngine` / `pyraya.proofread` imports) is
  deliberate; `pyraya_widget.py` is already 4131 lines; the adapter is
  independently testable.
- Constructor: `EngineProofreadHost(engine: RomanInputEngine, learn: Callable[[str], str | None])`
  — the widget passes `self._ensureEngine()` and its learn-funnel lambda.
- Seam mapping — pure forwarding; the engine wrappers already handle an
  unavailable engine gracefully (guarded `None` / `False` / `[]`):
  - `splitPhrase(text)` → `engine.segmentPhrase(text)`.
  - `isKnown(word)` → `engine.hasWord(word)`.
  - `suggestions(word)` → `SuggestionOption(text=suggestion.arabic, tier=tier)`
    for each `(suggestion, tier)` pair of `engine.suggestArabicTiers(word)` —
    ascending tier order; the wrapper's dedup and cap apply unchanged.
  - `learn(text)` → `learn(text) is not None` (the bool seam).
- **Learn semantics (new; supersedes the old "a differently-returned learned
  word is not written" contract):** the dialog's dual action always writes the
  box text into the word's slot; the funnel's return value only gates the bool
  (`False` → the existing "Could not learn word" feedback). The funnel is
  called exactly once per Learn click.
- `EngineProofreadHost` is exported from `pyraya`.

## 4. Widget wiring

- Import swap: `from .proofread import ProofreadDialog` → the segment dialog +
  adapter. `_activeProofreadDialog` retypes to
  `ProofreadSegmentDialog | None` — tracking around `exec()`, the overlay-sync
  gate (`_syncOverlay` early-return while open), the `_applyEditorFont` push,
  and the explicit `setFont` at the open site all keep working unchanged.
- `_proofreadCandidates()`, `_learnCandidateSpan()`, and the menu entries with
  their gating: unchanged — they still produce `(start, end, word)` spans.
- `_runProofreadDialog(items)`: constructs
  `EngineProofreadHost(self._ensureEngine(), lambda word: self._learnDialog(word, prefill=word))`;
  passes `[word for _, _, word in items]` to the dialog; on `Accepted`, maps
  outputs back onto spans —
  `changes = [(start, end, out) for (start, end, original), out in zip(items, dialog.results()) if out != original]`
  — the parallel list guarantees every phrase maps to its own span, and skipped
  phrases or accepted-but-unchanged ones come back equal to their originals,
  so the filter drops them and the document is never touched for them. The
  filtered differences apply through the **unchanged** `_applyProofreadChanges`
  (right-to-left, one edit block, region-tag preservation, `hasErrors`
  clear-then-re-raise, `_committing` guard).
- The empty sweep (zero candidates) still clears `hasErrors` without opening
  anything — Phase 1 behavior unchanged.

## 5. Theming — `ProofreadTokens`

- New frozen dataclass `ProofreadTokens` in `theme.py`, nested as a single
  `ThemeTokens` field `proofread`. Nested, not flat: twelve dialog fields must
  not bloat the existing 19-field bundle.
- Fields (mirroring the Phase 1 palette, minus the underline): `tierExact`,
  `tierNear`, `tierFar`, `tierTintAlpha`, `tokenLocked`, `tokenInserted`,
  `tokenRejected`, `originalFieldBackground`, `originalFieldBorder`,
  `originalFieldText`, `previewBackground`, `previewBorder`.
- The unknown-word underline **reuses `ThemeTokens.spellUnderline`** — the
  LightStop value (`#B22222`) is byte-identical to the dialog's current
  `unknownUnderline`; the DarkStop value (`#F87171`) follows the theme.
  `_PALETTE.unknownUnderline` dies.
- **LightStop values = the current `_Phase1Palette` construction-site values** —
  the light look is byte-identical.
- **DarkStop first guesses** (principles: reuse the dark stop's existing hues;
  one table edit fine-tunes — the existing dark-stop precedent): markers and
  tiers take the DarkStop tier hues without alpha — `tierExact`/`tokenInserted`
  `(0x4A, 0xDE, 0x80)`, `tierNear` `(0xFB, 0x92, 0x3C)`, `tierFar` and
  `tokenRejected` `(0xF8, 0x71, 0x71)`; `tokenLocked` `#9CA3AF` unchanged;
  the read-only surface mirrors the gutter family — background
  `0x2B2B2B`, border `0x3A3F4B`, text `0x9CA3AF`; the preview panel **stays
  white** (the editable-paper semantic is approved and fixed; the border is a
  first-guess mid grey). `tierTintAlpha` stays 40 in both stops.
- `resolveTheme` is otherwise unchanged — only `listBackground` is re-derived;
  the proofread bundle passes through.
- Dialog mechanics: `_Phase1Palette` / `_PALETTE` / `tierColor()` die in
  `segment_dialog.py`; the preview resolves `resolveTheme(self.palette()).proofread`
  **per paint** (the overlay's precedent — no paint-event hook); stylesheet
  widgets (pills, the Original field, the legend) re-apply from a
  `changeEvent(PaletteChange)` hook; a no-op retheme changes nothing — no
  geometry, queue, or document change (the `test_theming.py` no-op precedent).

## 6. Layout directives — targeted, no wholesale flip

- **Original Text field:** text centered (`setAlignment(Qt.AlignHCenter)`) —
  reads RTL/LTR agnostic, like the preview (whose run is already
  `AlignHCenter`).
- **Pill rows** (the Word-pill row and the suggestion row): RTL
  `layoutDirection` on the row containers → pills flow right-to-left.
- **Manual Edit row:** the edit box carries `setLayoutDirection(RightToLeft)`
  (inner text right-aligned) and sits right; the **Learn Word button sits left**
  — an RTL row container with creation order [edit, learn] yields edit-right /
  learn-left naturally.
- **Everything else** (counters, nav, switch row, preview, legend, Accept/Reset,
  footer): current orientation — the dialog is **not** flipped wholesale.
- Test impact: creation order is unchanged → list-order assertions survive; RTL
  changes visual placement, so coordinate-dependent assertions update during
  implementation.

## 7. Old-implementation removal (breaking)

- Delete `src/pyraya/proofread.py` (355 lines) and its import. The old dialog
  contributes nothing beyond the wiring points (§4).
- `__init__.py`: remove `ProofreadDialog` from the imports and `__all__`; add
  `ProofreadSegmentDialog`, `ProofreadHost`, `SuggestionOption`,
  `EngineProofreadHost`. `AddWordDialog` stays (`roman_input.py` — the learn
  funnel is unchanged). The token/gap types (`GapSpan`, `SpaceToken`,
  `SpaceTokenKind`) stay module-level in `segment_dialog` — the protocol needs
  only `SuggestionOption`.
- The engine wrappers (`segmentPhrase`, `suggestArabicTiers`, `hasWord`) stay
  in `roman_input.py` — the adapter consumes them.
- Commit convention: `feat(widget)!` + `BREAKING CHANGE:` footer (an exported
  name is removed). The landing version bump is a `ver:` step — timing is the
  maintainer's call.

## 8. Tests

- `test_proofread.py` (35 tests) retarget map: the 4 engine-wrapper tests stay
  untouched; the 10 old-dialog-internal tests die with the dialog; the 21
  widget-mechanics tests retarget — the `exec` monkeypatch moves to
  `ProofreadSegmentDialog` with its actual button objectNames, and
  `testProofreadLearnDifferentWordNotWrittenToSegmentOrDocument`'s premise dies
  → replaced by the new-semantics pins (box text always substitutes into the
  slot; the funnel is called once; the document is written only on Commit).
- New adapter pins (same suite): each seam method forwards correctly (including
  the `suggestion.arabic` + tier mapping); the unavailable-engine grace is
  inherited from the wrappers (already pinned there) and the forwarding is
  pinned against the engine.
- `test_segment_dialog.py` reshaping: SAMPLE items become word lists;
  `queuedChanges()` assertions become `results()` parallel-list assertions;
  pins for the Manual Edit RTL alignment, the pill-row direction, and the
  centered Original field.
- `test_theme.py`: `ProofreadTokens` pins — LightStop byte-identical to the old
  `_Phase1Palette` values, DarkStop values present, `resolveTheme` pass-through.
- Dialog retheme pins: a palette change repaints/restyles from the new tokens; a
  no-op retheme changes nothing.
- Gate: full `uv run pytest` + `ruff check` + `ruff format --check` +
  `pyrefly check` all clean.

## 9. Docs

- **README:** rewrite the `## Proofread` section for the new flow (the str→str
  workflow, the dialog's capabilities, the commit mechanics); update the feature
  bullet, the `hasErrors` paragraph, and the Learn-section references; the
  signal example stays valid.
- **AGENTS.md:** the proofreading bullet, the learn bullet, the layout entries
  (`proofread.py` out; `segment_dialog.py` marked wired; `segment_host.py` in),
  the suite listings, the tenth-suite paragraph (retarget), the eleventh-suite
  paragraph (contract reshaping), the font-model gotcha (the retyped tracker),
  and the proofreading-mechanics gotcha (rewritten).
- **CHANGELOG:** the entry with the breaking-change note lands in the new
  version section at release time.
- **Phase 1 spec:** a status note pointing here (the dialog is now wired; the
  contract is reshaped).

## 10. Open

- **DarkStop first guesses** — the maintainer verifies in the viewer; one table
  edit tunes.
- **Engine-unavailable defaults** — inherited graceful wrapper behaviour; menu
  gating makes the path near-unreachable. Pinned, not a maintainer decision.
- **Demo hook** — the old demo never had one; default: none.
- **Remaining rows' orientation** (footer/nav) — untouched per "no wholesale
  flip"; individual rows can flip later if the viewer says so.
- `segment_dialog.__all__` — optional addition; the package-level exports cover
  the public surface.

## 11. Handoff

The implementation plan is produced via the `writing-plans` skill; the
execution method is chosen at that point.
