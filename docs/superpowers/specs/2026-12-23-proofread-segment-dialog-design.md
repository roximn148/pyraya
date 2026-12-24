# PyRaya Proofread Segment Dialog — Design Spec (Phase 1)

- **Date:** 2026-12-23
- **Status:** Agreed in-conversation 2026-12-23; **revision 2** (same day) —
  interaction-model redesign: the auto-segmentation switch becomes the primary
  source of truth (no longer derived from the gap tokens), a per-phrase
  `accepted` flag plus a `str → str` commit contract govern navigation and
  Commit, word review is reworked (no Skip, "Accept Phrase", immediate-apply
  pills, a Word-revert pill, Learn-Word-applies), and the preview paints wavy
  unknown-word underlines instead of the current-word wash.
  **Revision 3** (2026-12-24, post-implementation click-through feedback) —
  each phrase's four states (original / segmented / spell-checked /
  accepted) are owned by a `ProofreadPhrase` class; segmentation is
  **insert-only** (the `REMOVED` token kind is retired — auto-segmentation
  never removes a space, so an already-spaced phrase is a no-op); the Word row
  always shows the **original** word (option one of three: original /
  suggested / manually edited); the Manual Edit box never mutates the phrase
  directly — **Learn Word is the dual action** (teach + substitute) and the
  only path a manual word takes into the phrase; the unknown-word list is
  segmentation-derived and **stable across spell edits** (no drop-out); and the
  preview's space markers become **state-driven glyphs** — a thick green
  vertical line (accepted space), a red dashed vertical line (rejected space),
  a grey dot (locked) — visible and clickable per the acceptance × switch rule
  (§6.1, §6.2, §7).
  Wired into the widget and reshaped (str→str contract, adapter, theming,
  layout directives) by
  `docs/superpowers/specs/2026-12-24-proofread-segment-dialog-phase2-design.md`.
- **Target version:** Unreleased (Phase 1 of the proofread-dialog redesign; the
  dialog is not wired into the widget until Phase 2 — the version bump is a
  release-time `ver:` step)

## 1. Summary

A new ground-up modal dialog, `ProofreadSegmentDialog`, replacing the flat
word-walk proofreading UX with a phrase-centric, two-step correction flow:
**segmentation** (space tokens) followed by **dictionary-based word correction**
(suggestion pills, manual edit, learn). Each phrase is owned by a
`ProofreadPhrase` object that preserves its four states (§6.1.1) —
**original**, **segmented**, **spell-checked**, **accepted**. Phase 1 builds
the dialog's UI and interaction model against an
embedded **mock host** carrying fake data. A clear
**separation plane** — the `ProofreadHost` protocol — sits between the dialog UI
and everything Phase 2 will need from the parent (document, engine, learn
funnel). Phase 2 maps the dialog onto the real engine / document / Urdu. This is
final-goal code, not a throwaway: the dialog's code does not change between
phases — only what sits behind the seam does.

## 2. Context: current state

- The current `ProofreadDialog` (`src/pyraya/proofread.py`) is a flat item walk
  over `(start, end, word)` triples — word runs that by construction never
  contain spaces — with a global Segmentation checkbox, per-segment suggestion
  combos, and an Accept/Skip queue. The host applies queued changes in one edit
  block.
- Widget integration lives in `PyRaya` (`pyraya_widget.py`): `_proofreadCandidates`
  (collected at trigger time), `_proofreadDocument` / `_proofreadWord` (menu
  actions), `_applyProofreadChanges` (queue application), `_activeProofreadDialog`
  (font tracking + the overlay-inertness gate), and menu gating on
  `isSpellCheckEnabled()` / `hasErrors`.
- Engine surface: `RomanInputEngine.segmentPhrase`, `.hasWord`,
  `.suggestArabicTiers` (pinned in `tests/test_proofread.py`).
- Learn funnel: `_learnDialog` (built-in `AddWordDialog`) or a host
  `setAddWordHandler` handler.
- Every colour PyRaya paints lives in `theme.py` (`ThemeTokens`, `resolveTheme`).
- Repo conventions: camelCase methods, Google-style docstrings, type hints,
  ruff/pyrefly clean, offscreen tests.

## 3. Scope and phasing

**Phase 1 (this spec)** — build the dialog box and make it functional against
mock data:

- New module `src/pyraya/segment_dialog.py` carrying `ProofreadHost`,
  `MockProofreadHost`, `ProofreadPhrase`, `SegmentPreviewWidget`,
  `SuggestionPill`, `ProofreadSegmentDialog`, `_Phase1Palette`.
- The full interaction model (§6) and visual layout (§7), working against
  `MockProofreadHost`.
- The offscreen test suite (§8) and a scratch viewer (§9).
- **No change** to `proofread.py` / `ProofreadDialog`, the widget, `theme.py`,
  or `__init__.py`. The old dialog stays the one wired to the menu. Phase 1 is
  purely additive.

**Phase 2 (boundary only — internals are not designed here)** — mapping onto the
Urdu reality:

- An engine adapter implementing `ProofreadHost` over `RomanInputEngine`
  (`segmentPhrase` / `hasWord` / `suggestArabicTiers`) plus direct-vocabulary
  learn.
- Document phrase collection into `(start, end, text)` spans.
- The RTL / Arabic-script render pass.
- Palette → `theme.py` token migration.
- Widget integration: `_applyProofreadChanges`-style queue application, overlay
  inertness during the cascade, font propagation, menu gating, the `hasErrors`
  latch.
- Retirement of the old `ProofreadDialog` and its tests.
- Re-export of public names and `__all__` additions.

## 4. Module surface

```python
# src/pyraya/segment_dialog.py

@dataclass(frozen=True)
class SuggestionOption:
    text: str
    tier: int          # 0 = exact, 1 = edit distance 1, 2 = distance 2

class ProofreadHost(Protocol):
    def splitPhrase(self, text: str) -> str | None: ...
    def isKnown(self, word: str) -> bool: ...
    def suggestions(self, word: str) -> Sequence[SuggestionOption]: ...
    def learn(self, text: str) -> bool: ...

class MockProofreadHost:                    # satisfies ProofreadHost — fake data
    ...

class ProofreadPhrase:                      # one phrase's four preserved states
    ...                                     # (§6.1.1): original / segmented /
                                            # spell-checked / accepted — the space
                                            # tokens with their on/off states, the
                                            # word substitutions, the accepted flag,
                                            # and the derived rendered texts

class SegmentPreviewWidget(QWidget): ...    # one shaped text run + token hit-testing
class SuggestionPill(QPushButton): ...      # checkable, tier-coloured pill

class ProofreadSegmentDialog(QDialog):
    def __init__(
        self,
        items: Sequence[tuple[int, int, str]],
        host: ProofreadHost | None = None,
        parent: QWidget | None = None,
    ) -> None: ...
    def queuedChanges(self) -> list[tuple[int, int, str]]: ...

_Phase1Palette = ...                        # colour constants, clearly marked
```

- `items` are phrase spans as `(start, end, text)` — matching the existing
  `_proofreadCandidates` shape so Phase 2 collection feeds straight in.
- `host` defaults to `MockProofreadHost()`, so the dialog opens standalone in
  Phase 1.
- **Re-export / `__all__` is deferred to Phase 2** (the dialog is not wired into
  the widget yet). `MockProofreadHost` is test scaffolding and is never a public
  export.

## 5. Host plane (the separation plane)

The dialog depends only on `ProofreadHost`. The dialog module imports nothing
from the engine (pinned by a test, §8.11).

| Member | Phase 1 (mock) | Phase 2 (actual parent) |
|---|---|---|
| `splitPhrase(text) -> str \| None` | hard-coded **insert-only** outcome — an already-spaced phrase is a no-op (`None`) | adapter over `engine.segmentPhrase` (inserts spaces only; the dialog aligns original ↔ segmented text to place tokens) |
| `isKnown(word) -> bool` | fixture flags | `engine.hasWord` |
| `suggestions(word) -> Sequence[SuggestionOption]` | fixture list (tiered) | `engine.suggestArabicTiers` (arabic pathway, tiered) |
| `learn(text) -> bool` | stub (records, returns True) | direct `Vocabulary.add` — **bypassing both the built-in `AddWordDialog` and `setAddWordHandler`**; a mappability pre-check so a failed add leaves no residue; returns success, and the dialog surfaces inline feedback on failure |

- Items arrive via the constructor, not the plane: Phase 1 mock phrases; Phase 2
  the widget collects at trigger time (preserving the pinned "never scan the
  document while building the menu" contract).
- `queuedChanges()` is exposed; the host applies the queue in one edit block
  after accept (the existing host-side pattern).
- Phase 2 learn notes (not Phase 1 scope): the Arabic → vocabulary-key mechanics
  need a romanization round-trip, and whether `wordAdded` / `dictionaryChanged`
  still fire from this path is a mapping-phase decision.

## 6. Interaction model

### 6.1 The four preserved states — `ProofreadPhrase`

Each phrase is owned by a `ProofreadPhrase` object that preserves its **four
states** and derives the texts from them. The dialog holds a
`list[ProofreadPhrase]` (one per item); the internal `_PhraseState` dataclass is
retired in its favour.

#### 6.1.1 The four states

The four states are `ProofreadPhrase`'s canonical terminology —
**original / segmented / spell-checked / accepted** — and every state
reference in this spec uses those names.

1. **Original** — the phrase's text as loaded, verbatim. Never mutated.
2. **Segmented** — the original plus the spaces `splitPhrase`
   suggested. Each suggested-space position is a token carrying its own on/off
   state (accepted or rejected by the user, individually or through the global
   switch). **Segmentation only adds spaces** — it never removes or moves an
   original space (§6.1.2).
3. **Spell-checked** — the segmented state with per-word corrections
   applied (suggestion pills, Learn Word substitutions). This is what the
   preview renders: the final layered outcome of both phases.
4. **Accepted** — the `accepted` flag (§6.2). Accepting does not freeze
   bytes: the flag marks the phrase finalised, and the commit queue derives
   each accepted phrase's output (its spell-checked text) at
   `queuedChanges()` time.

The rendered text is the concatenation of the word texts + spaces per gap
state.
The preview always shows the final layered result (the spell-checked state
under the current gap states); the four states survive per phrase under the
navigation and reset contracts (§6.5).

#### 6.1.2 Insert-only token model

Segmentation respects and preserves every existing space: an already-spaced
phrase is a **no-op** — `splitPhrase` returns `None`, and `"e mail"` stays
`"e mail"` with only locked spaces. Aligning the original against the split
outcome therefore yields exactly two token kinds:

- **Locked** — an original space, rendered verbatim, never clickable.
- **Inserted** — a suggested space at a position the original had none; each
  carries an on/off state; click toggles it.

The `REMOVED` kind is retired — there is no suggested removal of an original
space anywhere in the model. Consequences: discarding **all** inserted gaps
renders exactly the original text; the aligner simplifies to insert-only
alignment (no removal branch); tokens still exist **only at suggested
positions** — no free insertion anywhere in Phase 1; `_MOCK_SPLITS` loses its
`"e mail" → "email"` entry (the mock returns `None` for it), and the merged-run
demos re-key onto toggling an inserted gap off (e.g. `"dogsbark loudly"`'s
dogs|bark insertion — off renders the merged unknown run `dogsbark`, one
reviewable word).

#### 6.1.3 Word boundaries — fixed by segmentation

Words are the word-runs of the rendered text — the maximal non-space substrings
— so a rejected (off) inserted gap merges the adjacent words into one run that
the dictionary lookup sees as a single word (merged words are spell-checked as
one run), and an accepted (on) gap splits them apart again. Runs are
positional, so there are no identity-matching problems with duplicate words.

**Word boundaries follow the rendered spaces and stay fixed as long as the
segmentation does not change.** Spell corrections replace a single word slot's
text without moving any other boundary — and substitution text is always a
single space-free word (§6.3), so a correction can never introduce whitespace
either. Two consequences:

- The unknown-word list is derived from the segmentation and is **stable across
  spell edits** — correcting a word never drops it from the list (its underline
  vanishes when it becomes known, but `Word i of n` does not shift);
  navigation only re-clamps when a segmentation change re-derives the list.
- A segmentation change (switch snap, individual gap toggle, reset, navigation
  snap) re-derives the boundaries and the word list and **resets the spell
  layer** — substitutions revert to the segmented state's words, and the
  box, tick, and word index reset. (The existing contract already resets the
  box/selection on a boundary-shifting toggle; this generalises it to the
  substitutions.)

### 6.2 Auto-segmentation switch, `accepted` flag, and marker visibility

The auto-segmentation switch is the **primary source of truth** for whether
`splitPhrase`'s suggested splits are applied — it is **no longer derived** from
the gap tokens (the old derive-from-gaps feedback loop is gone).

- A global `ToggleSwitch`, default **ON**, riding on the preview row. Its state
  **carries across phrase navigation** (one switch for the whole dialog).
- **ON** snaps every INSERTED gap to *accepted* — the space character renders —
  the fully segmented text. **OFF** snaps them to *rejected* — no space
  character — which under insert-only segmentation is exactly the **original
  text**. LOCKED gaps (original spaces) are never touched.
- **Toggling** snaps the *current* phrase's INSERTED gaps to the new state and
  persists — **even when the current phrase is already accepted** (the existing
  contract is kept: the global switch re-segments whichever phrase is on
  screen, overwriting an accepted phrase's individual on/off choices). It never
  changes any phrase's `accepted` flag, and an individual space-token click
  never moves the switch (the two are decoupled).
- Every phrase carries an **`accepted` flag** (default `False`), set **only** by
  "Accept Phrase" (§6.5) and cleared only by "Reset Phrase" (§6.5). The flag is
  the sole discriminator for what navigation does to a phrase's states (§6.5),
  for the marker-visibility rule below, and for whether it reaches the commit.

#### Marker visibility × interactivity

The preview's space markers (§7) are **state-driven glyphs** — a thick green
vertical line where a suggested space is accepted, a red dashed vertical line
where it is rejected, a grey dot at an original (locked) space. Their
visibility keys on the acceptance × switch rule:

- **Unaccepted phrase** (navigation snaps it to the switch on entry):
  - Switch **ON** → the phrase "automatically generates the spaces": a green
    line at every suggested position; a gap the user individually toggled off
    shows a red line. Both are **clickable**.
  - Switch **OFF** → the phrase is its original text: **only locked spaces**
    (grey dots) — no suggested-space markers in either state, and the suggested
    boundaries are **not clickable**. Nothing introduced is shown (an off
    switch leaves a clean original).
- **Accepted phrase** (kept intact on entry; the switch position is irrelevant
  on entry): markers are **always visible**, per the phrase's kept states —
  green where the user accepted a space, red where they rejected one. They
  show what the user did with the phrase, and a marker always explains every
  space in the accepted text. They are **clickable** regardless of the switch
  position — interactivity follows visibility uniformly.
- **Toggling the switch while viewing an accepted phrase** still snaps its gaps
  (above): snapping OFF paints red lines at every suggested position — reading
  as "the switch rejected these spaces" — which is informative; the user can
  flip back ON.

The invariant this yields: *the preview always shows the final layered result,
and an accepted phrase's markers always explain it — the switch only governs
what unaccepted phrases are currently doing.*

Hit-testing follows the same rule: a suggested boundary is clickable exactly
when its marker is visible (unaccepted: only under switch ON; accepted:
always). Locked gaps are never clickable.

### 6.3 Two-step pipeline and word review (step 2)

- **Segmentation first, dictionary-based correction second.** The spell checker
  edits the segmented state: each unknown word is offered **three options**
  — **the original word** (option one), **the suggestions** (option two), **the
  manually edited word** (option three) — and the original is preserved as
  option one irrespective of how the suggestion or manual editing goes.
- **Unknown-word list** = the unknown words of the segmentation-derived word
  list (§6.1.3), recomputed whenever a segmentation change shifts word
  boundaries. It is **stable across spell edits**: a corrected word does not
  drop out (its underline vanishes when it becomes known, but the list and the
  `Word i of n` counter hold); nav only re-clamps when segmentation changes
  re-derive the list.
- **Current-word display:** the Word row **always shows the original word** —
  the current slot's segmented text, never a substituted one — plus
  a `Word i of n` counter. The preview does **not** single out the current word
  (the wash is gone, §7); every unknown word carries the same wavy underline,
  and the counter row is the only current-word indicator.
- **Suggestion pills** (tier-coloured 0/1/2) are keyed off the **original**
  word — the suggestion list does not change under substitutions. Clicking a
  pill **applies that suggestion into the current slot now** (the spell-checked
  result updates and the preview re-renders at once) **and** seeds it into the
  Manual Edit box. The pill shows an exclusive tick. **The Word row does not
  move** — it keeps showing the original word (option one) no matter which
  suggestion is applied.
- **The "Word" row is itself a pill** that **reverts** the current slot to its
  **original** text — the slot's word as it stands in the segmented state,
  before any spell substitution — undoing any applied pill or learned
  substitution, and seeds the original into the box. A merged run (a rejected
  inserted gap) reverts to the merged form: the slot's original text under the
  current gap states (Reading A), never a split re-insertion. Clicking the pill
  also **takes the selection** — the Word row is option one of an exclusive
  selection spanning the Word pill and the suggestion pills: while selected it
  carries a highlighted 2px outline in the unknown word's underline colour, and
  the selection moves away (the outline clears) on a suggestion-pill click, a
  real Manual Edit box edit, or any review-input reset.
- **Manual Edit box** holds a **single word**: free-form typing, but
  whitespace is stripped at input — the underlying dictionary mandates
  space-free vocabulary entries, so a manual word containing a space could
  never be learned, and Learn is the only path a manual word takes into the
  phrase. Stripping at input keeps every bit of box text learnable (no
  dead-end text). **Typing in it never mutates the phrase** — no
  per-keystroke application, no Enter application: a half-typed word must
  never reach the preview, and an unlearned manual word must never slip into
  an accepted phrase unnoticed. The box feeds exactly one action:
  - **"+ Learn Word"** — the **dual action**: teaches the box text to the
    vocabulary via `host.learn(text)` (no dialog) **and** substitutes it into
    the current slot (the spell-checked text updates). It is **the only path
    a manual word takes into the phrase** — suggestions cannot compensate for
    an arbitrary manual word that may be very different from the original or
    the given suggestions. Enabled only when the box is non-empty. The learned
    word stays in the unknown-word list (no drop-out, §6.1.3) with its
    underline gone. The dictionary entry persists process-wide even if the
    phrase is later discarded (§6.5) — learning is global, while the *slot's
    text in the phrase* still obeys the accept/discard rule.
- Manual box edits clear the pill tick; box and selection reset on every word
  change (navigation, a segmentation change that resets the spell layer, or
  accept). Unapplied box text is discarded — it never reaches the phrase.
- **There is no Skip button.** Word **Prev/Next** navigation moves through the
  unknown words without applying anything; a slot is left as-is unless a pill,
  the Word-revert pill, or Learn Word touched it.

### 6.4 Progress — the `accepted` flag, not a stepper

The two-step stepper row is **removed**; the two group-box labels ("1.
Segmentation", "2. Spell Check") carry the step numbering. There is no per-word
*reviewed* counter any more (Skip is gone). A phrase's progress state is its
**`accepted` flag**: unaccepted phrases are still being worked (and their changes
are discarded on navigation, §6.5); accepted phrases are finalised. Commit is
always reachable (it is gated on the queue, §6.5), never on review progress.

### 6.5 Phrase navigation, the commit contract, footer

- **Phrase counter + Prev/Next** in the nav bar; end-stop (buttons disable at
  each end).
- **Navigation applies the switch by acceptance state:**
  - **Entering an unaccepted phrase** → the switch is applied to it (INSERTED
    gaps snapped to the switch state) and any prior working state is
    **discarded** (substitutions cleared, box/tick/word index reset — the
    spell layer restarts on the fresh segmentation). Unaccepted work is
    **not durable**.
  - **Entering an accepted phrase** → its four states are **kept** exactly as
    left (token states, substitutions, `accepted` flag); the switch is
    **not** re-applied on entry — only a toggle while it is on screen snaps
    it (§6.2).
  - **Word Prev/Next** stays inside the phrase — nothing is discarded.
- **Accept Phrase** (the repurposed "Accept Change" button) sets the current
  phrase's `accepted = True` and **advances to the next phrase** (end-stop at
  the last). Accepting does not freeze bytes — an accepted phrase's output is
  its spell-checked text, derived at commit time, so a later edit to an
  accepted phrase (navigating back and correcting it) is reflected in the
  queue. It stays **enabled** even when the phrase is already accepted
  (re-pressing re-finalises and advances). It does **not** commit text —
  changes flow through "Commit All". While the shown phrase is accepted, the
  preview panel carries the accepted marker — its border becomes the 2px
  accepted green (the accepted-marker colour), the phrase's at-a-glance
  accepted marker while cycling; it clears with the flag (Reset). The swap is
  paint-only (the frame draws inside the panel), so it never reflows the form;
  the Original Text field's outline stays fixed (the plain read-only scheme).
- **Reset Phrase** restores the current phrase's initial states — tokens back
  to their suggested defaults, substitutions cleared, review inputs reset —
  sets `accepted = False`, and flips the global switch back **ON**.
- **The commit contract:** each phrase is a pure `str → str` transform — input =
  the original, output = the spell-checked text. **The output is `None`
  until the phrase is accepted; only accepted phrases are part of the final
  commit.** `queuedChanges()` is a pure derivation, never incremental state:
  it yields one `(start, end, finalText)` entry per **accepted** phrase whose
  spell-checked text differs from its original. "Commit All" is enabled only
  when that queue is non-empty, then closes Accepted.
- **Cancel** discards everything and closes Rejected; the document and undo stack
  are untouched.

## 7. Visual layout and widget structure

Top-to-bottom layout (the sketch is LTR for the mock — everything flips with one
`setLayoutDirection` call in Phase 2):

```
┌────────────────────────────────────────────────────────────┐
│ Proofread Text                                              │
│ Phrase 2 of 5                    [ Prev ]   [ Next ]        │  nav bar
├────────────────────────────────────────────────────────────┤
│ 1. Segmentation                                             │
│ Original   [ dogsbark loudly                            ]    │  read-only
│ Preview      dogs  bark  loudly    (centred)                │  SegmentPreviewWidget
│              ~~~~~~ ~~~~~ ~~~~~   (wavy underline = unknown)│
│             Auto-Segmentation  [✓]                          │  ToggleSwitch (global)
│             ● original space   │ accepted space   ┆ rejected space │  legend
├────────────────────────────────────────────────────────────┤
│ 2. Spell Check                              Word 2 of 3     │
│   (bark)  ← Word pill (revert)   [ Prev ]  [ Next ]         │  word row
│   Suggestions: (bark✓) (barked) (barge) (dark) …            │  SuggestionPill row
│   Manual Edit   [____________________]   [+ Learn Word]     │  single word + learn
│                                       [ Accept Phrase ]     │  actions
├────────────────────────────────────────────────────────────┤
│              [ Reset Phrase ]  [ Cancel ]  [ Commit All ]   │  footer
└────────────────────────────────────────────────────────────┘
```

### Region → widget mapping

| Region | Widget / class | Notes |
|---|---|---|
| Nav bar | `QLabel` counter + two `QPushButton`s | phrase prev/next; end-stop disables at each end |
| Original | read-only `QLineEdit` | the phrase's original text verbatim; styled as a recessed read-only surface per the reference (grey-tinted background, thin light border, grey text); its outline is fixed |
| Preview | `SegmentPreviewWidget` | one shaped text run; wavy underline on unknown words — see below; painted as an editable white panel with a visible border (the reference's editable-surface scheme); while the phrase is accepted the border becomes the 2px accepted green (the accepted marker) |
| Auto-seg | `ToggleSwitch` | global; **primary source of truth** (not derived); default ON; snaps the current phrase's INSERTED gaps on click — accepted phrase included (§6.2) |
| Legend | three swatch `QLabel`s | static; grey dot (locked original space) / green line (accepted space) / red line (rejected space) |
| Spell Check group | `QGroupBox` ("2. Spell Check") | holds the word row, suggestions, Manual Edit, Accept Phrase |
| Word | pill-styled revert `QPushButton` + `Word i of n` + Prev/Next | the row **always shows the original word** (option one of three); the pill reverts the slot to it; the counter row is the only current-word indicator |
| Suggestions | row of `SuggestionPill`s | tier-coloured; keyed off the original word; click **applies the suggestion into the slot immediately** + seeds the box; exclusive tick; the Word row does not move |
| Manual Edit | `QLineEdit` + `QPushButton` | a single space-free word (whitespace stripped at input); **typing never mutates the phrase**; "+ Learn Word" is the dual action — teaches **and** substitutes (the only path a manual word takes into the phrase) |
| Actions | `QPushButton` | Accept Phrase (sets `accepted`, advances) — **no Skip** |
| Footer | three `QPushButton`s | Reset Phrase / Cancel / Commit All (Commit = primary) |

### `SegmentPreviewWidget` (the load-bearing widget)

- It renders the **entire current phrase text** (word-token texts + spaces per
  token state) as **one `QTextLayout` run**. Qt's text engine does the cursive
  joining/separating, bidi, and RTL — so when a space toggles off and two words
  merge, the merged string is shaped correctly as one run. This is the
  join/separate behaviour the design constraint requires; a row of per-word
  `QLabel`s could never re-join the script across an old boundary.
- **Centred.** Overflow → **word-wrap into multiple centred lines** (the wrap
  lands at word boundaries — the same places the script separates — so intra-word
  joining is never broken); **horizontal scroll** is the fallback for extreme
  single-line overflow.
- **Space tokens are state-driven markers painted within the run** at their
  layout-derived x-positions, under §6.2's visibility × interactivity rule:
  - **Locked** — a small grey dot (unchanged).
  - **Accepted (on) inserted space** — a **thick green vertical solid line**,
    pen width **4** (twice the red line's 2), **centred in the space it
    represents** (the rendered whitespace). The old green rounded capsule is
    gone.
  - **Rejected (off) inserted space** — the **current red line's width and
    style** (pen 2, dashed, round caps) drawn at the **character boundary
    where the space is expected**; **no space character is rendered** — the
    adjacent words merge.
  A click is hit-tested (mouse x → nearest **visible** token position; across
  wrapped lines via line-by-y, position-by-x) → toggles the token → recomputes
  the text → re-layouts → repaints. Clickability follows visibility (§6.2): a
  suggested boundary hits only while its marker is visible; the click-to-toggle
  interaction is preserved.
- **Unknown words carry a wavy spell-check underline** — Qt's `SpellCheckUnderline`
  style in red, matching the main editor's affordance. The old **current-word
  highlight rect is removed**: every unknown word shares the same underline, the
  `Word i of n` counter row is the only current-word indicator, and correcting a
  word (a pill or Learn Word makes it known) makes its underline vanish — the
  word **stays in the nav list** (§6.1.3), so the vanishing is a progress cue,
  not a removal. The preview is the **live final outcome**: segmentation and
  word corrections render immediately.
- The glyph shapes are decided (above); the exact pixel geometry (line heights,
  insets, how the pens render at small sizes) and the hit tolerance remain
  build-time tuning. A **build-time probe** verifies with an Urdu sample string
  that `QTextLayout` shapes joining/separating across a toggled space and that
  hit-testing identifies the right token.
- **Follows the font:** it renders with the effective editor font and never a
  hard-coded one. It receives the font from the dialog, which in Phase 2 gets it
  from `PyRaya.setFont`'s propagation — the same path that feeds the overlay and
  the tracked dialogs. Because font metrics drive the wrap, the centring, the
  token-marker positions, and the unknown-word underline spans, a font change
  triggers a full re-layout + repaint of the run.
- **Minimum display height anchors to the golden ratio:** the panel's minimum
  height is φ ≈ 1.618 × the render font's line height (`QFontMetrics.height()`),
  a balanced ~1.6-line panel at any base size. It is a floor, not a fixed
  height — a wrapped run taller than it always grows the panel. (`_GOLDEN_RATIO`,
  build-time tuning beside the font scale.)

### `SuggestionPill`

A checkable `QPushButton`, tier-coloured (0 green / 1 orange / 2 red), showing a
tick + emphasis when selected, keyed off the current word's **original** form.
Emits its text on click; the dialog **applies that suggestion into the current
slot immediately** (the spell-checked text updates) **and** seeds it into
Manual Edit, handling selection exclusivity. The Word row keeps showing the
original word either way.

### Direction-agnostic build rules

- Every arrangement is a box layout (`QVBoxLayout` / `QHBoxLayout`); no fixed
  geometry, no hard-coded left/right. Phase 2's RTL flip is one
  `setLayoutDirection(Qt.RightToLeft)` plus the render pass.
- Prev/Next use **text labels**, not arrow glyphs (Unicode arrows do not mirror
  in RTL; text stays unambiguous both ways).
- The dialog takes the editor font at creation (the existing `_activeProofreadDialog`
  propagation hook keeps working in Phase 2); no font is hard-coded.

### Phase 1 palette

A module-level frozen set of colour constants (tier greens/oranges/reds, the
three token-state colours, the unknown-word underline red), clearly
marked **"Phase 1 palette — migrates to `theme.py` tokens in Phase 2."** Values
tuned to the mock's look during the build. This honours the repo's theme contract
as a Phase 2 item without blocking the fast UI cycle.

## 8. Testing strategy (offscreen)

New `tests/test_segment_dialog.py`, reusing the shared offscreen `app` fixture;
no `QApplication.exec()`. The dialog is constructed with `MockProofreadHost` +
synthetic phrases. Pinned:

1. **Insert-only token semantics** — the model carries LOCKED and INSERTED only
   (no REMOVED kind exists); an inserted gap click-toggles through the
   preview's hit-test/state path; locked inert; an inserted gap's on state
   renders / discards the space character; a toggle recomputes the rendered
   text; `splitPhrase` is insert-only — `"e mail"` returns `None` (a no-op
   phrase with only locked spaces).
2. **Auto-segmentation switch** — click snaps every INSERTED gap of the current
   phrase (ON renders the spaces = the segmented text; OFF renders exactly the
   original); the switch is the **primary source of truth** (not derived from
   the gaps); an individual space-token click never moves it; its state carries
   across phrase navigation; **toggling snaps the current phrase even when it
   is accepted**.
3. **Word boundaries follow segmentation; stable across spell edits** — word
   runs derive from the rendered text (a rejected gap merges the run into one
   spell-checked word); boundaries stay fixed under substitutions; correcting a
   word never drops it from the list (`Word i of n` holds); a segmentation
   change re-derives the list, resets the spell layer, and re-clamps nav.
4. **Suggestion pills apply to the slot; the Word row holds the original** —
   click writes the suggestion into the current slot (the preview updates at
   once), seeds Manual Edit, and ticks exclusively; the Word row keeps showing
   the original word; suggestions are keyed off the original (the list does not
   change under substitutions); tier colours present.
5. **Word-revert pill** — click reverts the current slot to its original
   text (the segmented state's word) — undoing an applied pill or a learned
   substitution — and seeds the original into the box; a merged run reverts to
   the merged form under the current gap states.
6. **Learn Word is the dual action** — "+ Learn Word" teaches the box text to
   the vocabulary (mock records it) **and** substitutes it into the current
   slot; it is the only path manual text takes into the phrase; disabled on a
   blank box; the learned word stays in the list with its underline gone. The
   dictionary entry persists even if the phrase is discarded.
7. **Manual edit never mutates directly** — typing in the box changes neither
   the phrase nor the preview; the box holds a single space-free word
   (whitespace stripped at input); unapplied box text is discarded on word
   change / navigation; manual box edits clear the pill tick.
8. **Current-word display + wavy underline** — the Word row shows the original
   word + `Word i of n`; the preview paints a wavy underline under **every
   unknown word** (no current-word wash); a corrected or learned word's
   underline vanishes but the word stays in the list.
9. **Marker visibility × interactivity** — unaccepted + switch ON: a green line
   at every accepted gap, a red line at every rejected gap, all clickable;
   unaccepted + switch OFF: only grey locked dots, no suggested markers,
   boundaries not clickable; accepted: markers always visible per the kept
   states and clickable under either switch position.
10. **Navigation** — phrase prev/next end-stop (button disables at each end);
    word prev/next; entering an unaccepted phrase snaps + discards; entering an
    accepted phrase keeps all four states without re-applying the switch.
11. **Accepted flag** — "Accept Phrase" sets `accepted`, advances to the next
    phrase, stays enabled when already accepted; leaving an unaccepted phrase
    discards its changes; leaving/entering an accepted phrase keeps them.
    While the shown phrase is accepted, the preview panel's border becomes the
    2px accepted green (cleared with the flag); the swap is paint-only and
    never reflows the form, and the Original Text field's outline stays fixed.
12. **Reset Phrase** — restores the phrase's initial states (tokens at their
    suggested defaults, substitutions cleared), sets `accepted = False`, and
    flips the global switch back ON.
13. **Commit contract** — `queuedChanges()` yields entries only for **accepted**
    phrases whose spell-checked text ≠ original (unaccepted phrases are `None`,
    never committed); the queue is a pure derivation (a post-accept edit is
    reflected); Commit enabled only when non-empty; Cancel discards
    (document/undo untouched).
14. **Host-plane seam** — the dialog imports nothing from the engine; it talks
    only to `ProofreadHost`, and the mock satisfies the protocol.
15. **Font-following** — the preview renders with the editor font; a font change
    re-lays out the run (wrap, centring, and marker positions follow the new
    metrics).

## 9. Scratch viewer

A small script at `C:\Users\driyo\AppData\Local\Temp\opencode\proofread_dialog_viewer.py`
constructs `ProofreadSegmentDialog(items=SAMPLE_PHRASES, host=MockProofreadHost())`
(`SAMPLE_PHRASES` being a handful of synthetic `(start, end, text)` spans) and
shows it, for
click-through development as we build. Not committed; promotable to a demo later.
Revision 3 refreshes the viewer at build time: its `SAMPLE_PHRASES` and checklist
docstring follow the insert-only / four-state model — `"e mail"` becomes the
no-op demo (locked spaces only, nothing introduced), and the `"dogsbark loudly"`
insertion carries the merged-run and marker-glyph demos.

## 10. Constraints

- The dialog is pure UI with respect to the document: it queues changes, the host
  applies them. It never edits the document directly.
- The dialog module imports nothing from the engine — only the `ProofreadHost`
  seam.
- The preview is one shaped text run (never per-word widgets); cursive
  joining/separating must be correct when spaces toggle.
- Direction-agnostic: no hard-coded LTR; the Phase 2 RTL flip is one call plus a
  render pass.
- The Phase 1 palette is clearly marked and migrates to `theme.py` in Phase 2.
- Phase 1 changes nothing existing: the old `ProofreadDialog`, the widget,
  `theme.py`, and `__init__.py` are untouched. Purely additive.
- Conventions: camelCase methods, Google-style docstrings, type hints,
  ruff/pyrefly clean, tests on the shared offscreen `QApplication`.

## 11. Decided (operator)

- A new ground-up class (not a reshape of `ProofreadDialog`), kept as the
  definite final goal, not a throwaway.
- Mock data for Phase 1 (fast development cycle); mapping to the underlying data
  is the Phase 2 implementation.
- An intermediate construction with a clear separation plane; a mock parent
  placed with the dialog, replaced by the actual parent in Phase 2 with ease.
- A two-step pipeline (segmentation → dictionary-based correction); any
  segmentation change reflects in step 2.
- The auto-segmentation **switch** (a `ToggleSwitch`, global, default ON) is the
  **primary source of truth** for split application — not derived from the gap
  tokens; an individual space click never moves it, and its state carries across
  phrase navigation.
- Learn Word grabs the Manual Edit box's text directly (the box is free-form;
  revision 3 pins it to a single space-free word — see the revision-3
  additions); it incorporates straight into the underlying vocabulary,
  bypassing both the built-in and parent-defined dialogs, **and writes the
  edited text into the current word** (one button does both). The dictionary
  entry is global and persists; the word's text in the phrase still obeys the
  accept/discard rule.
- Suggestions carry the overlay suggestion list's styling (distance 0/1/2), with a
  highlight/tick for selection, scrollable on overflow.
- Suggestion pills **apply to the current word immediately** (and seed Manual
  Edit); the "Word" row's pill **reverts** the word to its original form.
  (Revision 3: the applied suggestion lands in the **slot** — the preview
  updates — while the Word row always shows the original word; the row does
  not move.)
- The word-review row (`Word i of n` + Prev/Next) shows which word is under
  consideration; the preview does **not** single it out (every unknown word
  carries the same wavy underline).
- Only **accepted** phrases are committed — each is a `str → str` transform whose
  output is `None` until accepted; Commit is reachable when at least one accepted
  phrase changed.
- Dialog title **"Proofread Text"**; class **`SuggestionPill`**.
- The preview uses proper text rendering (a single shaped run), not individual
  widgets — Arabic script is cursive and must join/separate to correctly form
  words when spaces toggle — centred, with horizontal scroll / line break on
  overflow.
- `SegmentPreviewWidget` follows PyRaya's font settings — it renders with the
  effective editor font and re-lays out on a change.
- Word model: words are the word-runs of the rendered text — a space toggled off
  merges the adjacent words into one that the dictionary lookup sees as a single
  word (decided 2026-12-23).
- Every phrase carries an `accepted` flag (default `False`), set **only** by
  "Accept Phrase" and cleared **only** by "Reset Phrase". Navigation applies the
  switch to unaccepted phrases and **discards unaccepted changes** on leaving;
  accepted phrases are kept on leaving and **not re-applied** on entering.
- "Accept Phrase" (repurposed "Accept Change") sets the flag, fixes the output,
  and **advances to the next phrase**; it stays enabled when already accepted.
  The **Skip** button is removed — word navigation covers moving on.
- "Reset Phrase" restores the phrase, sets `accepted = False`, and flips the
  global switch back **ON**.
- The preview paints **wavy underlines on unknown words** (Qt `SpellCheckUnderline`,
  red `#B22222`, matching the main editor), replacing the current-word wash; it is
  the **live final outcome** — segmentation and word corrections render instantly.
- The Word-revert pill reverts the current word's **token group** — the tokens the
  run covers **plus the contiguous empty tokens a prior correction collapsed** —
  restoring their initial texts, and seeds the box with the group's restored text
  **joined under the current gap states**: a merged run seeds the merged form
  (`dogsbark`, the gap being off), never the split form (`dogs bark`)
  (decided 2026-12-23). (Superseded in mechanics by revision 3: with
  insert-only segmentation and slot-fixed boundaries, revert restores the
  **current slot's original text** — a merged run still seeds the merged form
  under the current gap states, so Reading A stands.)

### Revision 3 additions (2026-12-24)

- Each phrase is owned by a `ProofreadPhrase` preserving its **four states** —
  original / segmented / spell-checked / accepted, the class's canonical
  terminology (tense-aligned past participles; decided in spec review,
  2026-12-24). The preview renders the spell-checked text; accepting is a flag
  (no byte-freezing) — the queue derives at Commit.
- Segmentation is **insert-only**: it never removes or moves an original space;
  an already-spaced phrase is a no-op (`"e mail"`). The `REMOVED` token kind is
  retired; tokens are LOCKED and INSERTED only.
- Word boundaries are defined on the segmented phrase's spaces and **stay fixed
  as long as the segmentation does not change**; spell corrections replace a
  single slot without moving boundaries. The unknown-word list is **stable
  across spell edits** (no drop-out on correction); nav re-clamps only when a
  segmentation change re-derives the list (which resets the spell layer).
- The Word row **always shows the original word** — option one of three
  (original / suggested / manually edited) — irrespective of how the suggestion
  or manual editing goes; the Word-revert pill restores the slot's original
  text.
- A suggestion pill click **applies the suggestion into the slot immediately**
  (the preview updates) and seeds the box; the Word row does not move.
- The Manual Edit box **never mutates the phrase directly** — no per-keystroke
  or Enter application, so a half-typed word never reaches the preview and an
  unlearned manual word never slips into an accepted phrase. **Learn Word is
  the dual action** (teach + substitute) and **the only path a manual word
  takes into the phrase** — suggestions cannot compensate for an arbitrary
  manual word that may be very different from the original or the given
  suggestions.
- The Manual Edit box is pinned to a **single space-free word** (whitespace
  stripped at input): the underlying dictionary mandates space-free vocabulary
  entries, so substitution text can never contain whitespace and a spell
  correction can never shift a word boundary (decided in spec review,
  2026-12-24).
- Markers are **state-driven glyphs**: a thick green vertical solid line (pen
  width 4 — twice the red line's — centred in the rendered space it
  represents) for an accepted space; the current red line (pen 2, dashed,
  round caps) at the character boundary where the space is expected for a
  rejected space (no space character drawn — the words merge); a grey dot for
  a locked space. Legend: grey dot (locked) / green line (accepted space) /
  red line (rejected space).
- **Marker visibility × interactivity**: an unaccepted phrase shows suggested
  markers only under switch ON (OFF = clean original — locked dots only,
  boundaries not clickable); an accepted phrase shows markers always (per the
  kept states) and they are clickable under either switch position —
  interactivity follows visibility uniformly.
- Toggling the switch while viewing an accepted phrase **still snaps its gaps**
  (the existing contract is kept): snapping OFF paints red lines at every
  suggested position — informative — and the user can flip back ON.
- Invariant: the preview always shows the final layered result, and an
  accepted phrase's markers always explain it — the switch only governs what
  unaccepted phrases are currently doing.

## 12. Open / first-guess (fine-tune by build)

- Exact `_Phase1Palette` colour values (tuned to the mock during the build).
- The space-token marker glyph shapes are decided (green/red vertical lines,
  grey dot — §6.2/§7); the pixel geometry (line heights, insets, how the pens
  render at small sizes) and the hit-test tolerance are build-time tuning.
- `learn(text)` failure feedback presentation (inline status vs. tooltip).
- Wavy-underline paint mechanism (Qt `SpellCheckUnderline` char format on the
  preview document vs. a custom `QPainterPath` wave) — a build-time choice.
- Whether the Word-revert pill reuses `SuggestionPill` styling or is a separate
  pill-styled button.
- The commit scope/type for the Phase 1 work (chosen at commit time; follows
  Conventional Commits).
- Re-export / `__all__` additions (deferred to Phase 2 integration).
