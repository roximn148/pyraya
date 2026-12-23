# PyRaya Proofread Segment Dialog — Design Spec (Phase 1)

- **Date:** 2026-12-23
- **Status:** Agreed in-conversation 2026-12-23
- **Target version:** Unreleased (Phase 1 of the proofread-dialog redesign; the
  dialog is not wired into the widget until Phase 2 — the version bump is a
  release-time `ver:` step)

## 1. Summary

A new ground-up modal dialog, `ProofreadSegmentDialog`, replacing the flat
word-walk proofreading UX with a phrase-centric, two-step correction flow:
**segmentation** (space tokens) followed by **dictionary-based word correction**
(suggestion pills, manual edit, learn). Phase 1 builds the dialog's UI and
interaction model against an embedded **mock host** carrying fake data. A clear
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
  `MockProofreadHost`, `SegmentPreviewWidget`, `SuggestionPill`,
  `ProofreadSegmentDialog`, `_Phase1Palette`.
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
| `splitPhrase(text) -> str \| None` | hard-coded outcome | adapter over `engine.segmentPhrase` (inserts spaces only; the dialog aligns original ↔ segmented text to place tokens) |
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

### 6.1 The preview as the state model

The segmented preview **is** the working state — a token stream, not a separate
bookkeeping layer:

```
[word] [space-token] [word] [space-token] [word]
```

- **Words are the word-runs of the currently rendered text** — the maximal
  non-space substrings. A space toggled off means no space: the adjacent words
  become one, and the dictionary-lookup phase sees them as a single word;
  toggled on, they split apart again. A correction applies to the word under
  review. Runs are positional, so there are no identity-matching problems with
  duplicate words.
- **Space tokens** come in three kinds, derived by aligning original text against
  the split outcome:
  - **Locked** — an original space, never clickable.
  - **Inserted** — a suggested space; default ON; click toggles it on/off.
  - **Removed** — a suggested removal of an original space; default ON (= the
    space is gone); click toggles.
- Final phrase text = concatenation of word tokens + spaces per token state.
  `queuedChanges()` is a pure derivation, never incremental state.
- Tokens exist **only at suggested positions** — no free insertion anywhere in
  Phase 1. The current engine (`segmentWords`) only inserts, so removed tokens
  are model-complete but engine-silent.

### 6.2 Auto-segmentation checkbox

- A simple `QCheckBox`, default checked; clicking snaps all suggestion tokens
  (checked → all applied, unchecked → original text).
- Individual space-token clicks fine-tune independently. The checkbox's checked
  state is **derived** — checked only while every suggestion token is on (a
  manual tweak unchecks it; re-checking re-applies everything).

### 6.3 Two-step pipeline and word review (step 2)

- **Segmentation first, dictionary-based correction second.** Any segmentation
  change — the auto-seg checkbox or an individual space-token toggle — recomputes
  step 2 live: the unknown-word list follows the currently displayed preview, so
  it always reflects what the user sees.
- **Unknown-word list** = the unknown words of the currently displayed preview
  text (recomputed whenever a token toggle shifts word boundaries). If the
  current word drops out, nav moves to the nearest.
- **Current-word display:** the group box shows the current word's text
  prominently plus a `Word i of n` counter; the preview highlights the current
  word (a highlight rect behind its character range).
- **Suggestion pills** (styled as the overlay's `SuggestionList`, tier-coloured
  0/1/2): clicking a pill **selects** it (exclusive — highlight + tick) and
  **writes that suggestion into the Manual Edit box**. It does not touch the word
  directly. Pills sit in a scrollable container (horizontal scroll on overflow).
- **Manual Edit box** is free-form ("enter whatever he wants to be added"). It
  feeds two independent actions:
  - **Accept Change** — writes the box text into the current word-run (a
    document correction) and advances to the next unknown word. A run merged
    because the space between two words is off is corrected as the single word
    it now is.
  - **Learn Word** — adds the box text directly to the vocabulary via
    `host.learn(text)` (no dialog, no document change). Enabled only when the box
    is non-empty. After learning, `isKnown` re-evaluation may remove the current
    word from the list (nav moves to the nearest if so).
- Manual box edits clear the pill selection; box and selection reset on every
  word change (navigation, accept/skip, or a token toggle that shifts boundaries).
- **Skip** advances only (marks reviewed). **Prev/Next word** moves without
  reviewing. A word counts as *reviewed* only when Accept or Skip is pressed on
  it.

### 6.4 Stepper — status, not a gate

Two steps: ① **Segment** ② **Correct words**. Navigation is never blocked;
Commit is always reachable.

- ① done = the phrase has no suggestions, or word review has started (first
  Accept/Skip).
- ② done = every unknown word reviewed; shows a `reviewed/total` count while
  active.
- Highlight follows the first unfinished step.
- The count is advisory: it is relative to the unknown-word list as it stands,
  and a segmentation change shifts word boundaries, so the list — and thus the
  total — is re-derived.

### 6.5 Phrase navigation, footer, queue

- **Phrase counter + Prev/Next** in the nav bar; end-stop (buttons disable at
  each end).
- **Reset Phrase** restores the current phrase's initial state (tokens → pill-on,
  corrections cleared, review flags reset).
- **Commit All** derives the queue across all phrases — entries only for phrases
  whose final text differs from the original — then closes Accepted. Enabled only
  when the derived queue is non-empty (at least one edit).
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
│  (1) Segment  ───────  (2) Correct Words        2 of 5      │  stepper
├────────────────────────────────────────────────────────────┤
│ Original   [ dogsbarkloudly                            ]    │  read-only
│ Preview         ␣dogs␣bark␣loudly␣   (centred)              │  SegmentPreviewWidget
│            [✓] Auto-segmentation                            │  checkbox
│            ■ original space   ■ inserted   ■ removed        │  legend
├────────────────────────────────────────────────────────────┤
│ Unknown words                              Word 2 of 3      │
│   "bark"        [ Prev ]  [ Next ]                          │  current word
│   Suggestions: (bark✓) (barked) (barge) (dark) …            │  SuggestionPill row
│   Manual edit  [____________________________]               │  free-form
│   [ Learn Word ]        [ Skip ]   [ Accept Change ]        │  actions
├────────────────────────────────────────────────────────────┤
│              [ Reset Phrase ]  [ Cancel ]  [ Commit All ]   │  footer
└────────────────────────────────────────────────────────────┘
```

### Region → widget mapping

| Region | Widget / class | Notes |
|---|---|---|
| Nav bar | `QLabel` counter + two `QPushButton`s | phrase prev/next; end-stop disables at each end |
| Stepper | two status `QLabel`s | non-interactive; done-active-pending + `reviewed/total` on ② |
| Original | read-only `QLineEdit` | the phrase's original text verbatim |
| Preview | `SegmentPreviewWidget` | one shaped text run — see below |
| Auto-seg | `QCheckBox` | default checked; snap-all on click; derived checked state |
| Legend | three swatch `QLabel`s | static; explains the three token states |
| Unknown words | `QGroupBox` | holds current-word display, word nav, suggestions, Manual Edit, actions |
| Current word | `QLabel` (emphasised) + `Word i of n` | the "which word" display |
| Suggestions | `QScrollArea` → row of `SuggestionPill`s | tier-coloured, scrollable, selection tick + highlight |
| Manual Edit | `QLineEdit` | free-form; feeds Accept and Learn |
| Actions | three `QPushButton`s | Learn Word / Skip / Accept Change |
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
- **Space tokens are markers painted within the run** at their layout-derived
  x-positions, coloured per state (inserted / removed / locked). A click is
  hit-tested (mouse x → nearest token position; across wrapped lines via
  line-by-y, position-by-x) → toggles the token → recomputes the text →
  re-layouts → repaints. The click-to-toggle interaction is preserved; only the
  implementation changed from per-token widgets.
- **The current word** is highlighted by painting a highlight rect behind its
  character range in the same layout.
- The exact marker glyph (underline / box / ␣) and hit tolerance are build-time
  tuning. A **build-time probe** verifies with an Urdu sample string that
  `QTextLayout` shapes joining/separating across a toggled space and that
  hit-testing identifies the right token.
- **Follows the font:** it renders with the effective editor font and never a
  hard-coded one. It receives the font from the dialog, which in Phase 2 gets it
  from `PyRaya.setFont`'s propagation — the same path that feeds the overlay and
  the tracked dialogs. Because font metrics drive the wrap, the centring, the
  token-marker positions, and the current-word highlight rect, a font change
  triggers a full re-layout + repaint of the run.

### `SuggestionPill`

A checkable `QPushButton`, tier-coloured (0 green / 1 orange / 2 red), showing a
tick + emphasis when selected. Emits its text on click; the dialog handles
selection exclusivity and populating Manual Edit.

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
three token-state colours, current-word highlight, stepper states), clearly
marked **"Phase 1 palette — migrates to `theme.py` tokens in Phase 2."** Values
tuned to the mock's look during the build. This honours the repo's theme contract
as a Phase 2 item without blocking the fast UI cycle.

## 8. Testing strategy (offscreen)

New `tests/test_segment_dialog.py`, reusing the shared offscreen `app` fixture;
no `QApplication.exec()`. The dialog is constructed with `MockProofreadHost` +
synthetic phrases. Pinned:

1. **Token semantics** — inserted/removed click-toggle through the preview's
   hit-test/state path; locked inert; suggestions default on; a toggle
   recomputes the rendered text.
2. **Auto-segmentation checkbox** — click snaps all tokens; derived checked state
   (checked only while all-on).
3. **Two-step reflection** — a token toggle or auto-seg flip recomputes the
   unknown-word list; word boundaries follow the displayed preview.
4. **Suggestion pills** — click selects exclusively (tick + emphasis) and
   populates Manual Edit; tier colours present.
5. **Manual Edit dual-feed** — Accept applies the box text to the word token and
   advances; Learn adds the box text to the vocabulary (mock records it) with no
   document change.
6. **Current-word display** — word text + `Word i of n`; the preview highlights
   the current word.
7. **Navigation** — phrase prev/next end-stop (button disables at each end); word
   prev/next; current word dropping out moves to the nearest.
8. **Review flow** — Accept/Skip advance and mark reviewed; stepper status
   (① done when word review starts or the phrase has no suggestions; ② shows
   `reviewed/total`).
9. **Reset Phrase** — restores the phrase's initial state.
10. **Derived queue** — `queuedChanges()` yields entries only where final text ≠
    original; Commit enabled only when non-empty; Cancel discards (document/undo
    untouched).
11. **Host-plane seam** — the dialog imports nothing from the engine; it talks
    only to `ProofreadHost`, and the mock satisfies the protocol.
12. **Font-following** — the preview renders with the editor font; a font change
    re-lays out the run (wrap, centring, and token positions follow the new
    metrics).

## 9. Scratch viewer

A small script at `C:\Users\driyo\AppData\Local\Temp\opencode\proofread_dialog_viewer.py`
constructs `ProofreadSegmentDialog(items=SAMPLE_PHRASES, host=MockProofreadHost())`
(`SAMPLE_PHRASES` being a handful of synthetic `(start, end, text)` spans) and
shows it, for
click-through development as we build. Not committed; promotable to a demo later.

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
- Auto-segmentation is a simple checkbox.
- Learn Word grabs the Manual Edit box's text directly (the box is free-form);
  it incorporates straight into the underlying vocabulary, bypassing both the
  built-in and parent-defined dialogs.
- Suggestions carry the overlay suggestion list's styling (distance 0/1/2), with a
  highlight/tick for selection, scrollable on overflow.
- Pill selection updates the word in Manual Edit (not the word directly).
- The unknown-words section shows which word is under consideration.
- Commit is reachable when there is at least one edit.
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

## 12. Open / first-guess (fine-tune by build)

- Exact `_Phase1Palette` colour values (tuned to the mock during the build).
- The space-token marker glyph (underline / box / ␣) and hit-test tolerance.
- `learn(text)` failure feedback presentation (inline status vs. tooltip).
- Whether Accept with an empty box counts as reviewed (proposal: yes — no change,
  advance).
- The commit scope/type for the Phase 1 work (chosen at commit time; follows
  Conventional Commits).
- Re-export / `__all__` additions (deferred to Phase 2 integration).
