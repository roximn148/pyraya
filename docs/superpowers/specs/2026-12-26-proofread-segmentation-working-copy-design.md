# PyRaya Proofread Segmentation Working-Copy Model — Design Spec

- **Date:** 2026-12-26
- **Status:** Agreed in-conversation 2026-12-26. Reshapes the `ProofreadDialog`
  segmentation model on top of the Phase 1/2 contracts and the
  segmentation-editing spec (`2026-12-26-proofread-segmentation-editing-design.md`,
  boundary shift / known-word edit / tint). It **revises** three contracts the
  editing spec rests on — the `showSuggested` marker gate (§2 of this spec
  removes it), the `initialWords` baseline (§3 narrows and renames it), and the
  acceptance-staleness rule (§6 generalises it) — and leaves the editing
  interactions themselves (boundary shift, known-word edit, tint) standing, with
  their references updated. The dialog stays a pure text transformer (str→str,
  the `ProofreadHost` seam, insert-only segmentation).
- **Target version:** Unreleased (version bump is a release-time `ver:` step).

## 1. Summary

The auto-segmentation switch is overloaded: it is at once a *landing-time
preference* (how a freshly-landed phrase is seeded) and a *mid-edit restructure
gesture* (its ON transition re-derives the current phrase). That overload makes
the segmentation state ambiguous — `ProofreadPhrase.initialWords` is "initial" yet
re-derived on every rebuild, and `words` never says "working copy."

This spec pulls the two jobs apart and makes the working copy explicit:

1. **The switch becomes a landing-time preference.** It is read when an
   un-accepted phrase lands and at revert; flipping it mid-edit only records
   intent for the next landing and never touches the current phrase.
2. **Three explicit working-copy actions replace the mid-edit gesture** —
   **Revert** (re-seed from the original), **Clear** (remove suggested spaces),
   **Re-segment** (Clear + re-run the algorithm) — each invalidating acceptance.
3. **The state model is renamed and the baseline narrowed** — `workingWords`
   (the working copy), `segmentedWords` (the Word-revert restore source only).
4. **Pending work becomes visible** — a computed three-state preview border
   (plain / warning / success) and an accepted-count in the nav bar.

## 2. Marker visibility tracks existence

The `showSuggested` gate (`accepted or switchOn`) is **removed**. A gap marker
renders purely from the gap's existence and state:

- **LOCKED** (an original space) — orange dot, always visible.
- **INSERTED, on** — green solid, visible.
- **INSERTED, off** — red dashed, visible.

There is no "visual hiding": a marker is drawn iff its token exists. A
switch-OFF landing therefore shows red-dashed marks at the suggested splits (the
*text* is still the original — off gaps merge in the render — so the border stays
plain, §5). Consequences for the gates that referenced `showSuggested`:

- `PhrasePreviewWidget.setRender` loses its `showSuggested` parameter; marker
  painting drops the hidden-INSERTED branches.
- `_isArmable` (boundary shift) keeps its real constraints — INSERTED, `on`
  (rendering, there is whitespace to move), not LOCKED — and drops only the
  `showSuggested` clause.
- `_onTokenToggled` (a plain marker click) is no longer inert under "unaccepted +
  switch OFF": an INSERTED gap is clickable whenever it exists.

The legend's middle glyph therefore reads as gap-state, not phrase-state; its
wording ("Accepted," / "Rejected") is refreshed to "On," / "Off," in §10.

## 3. State model — `ProofreadPhrase`

The phrase carries a **working copy** and a **narrowed baseline**:

| Member | Role |
| --- | --- |
| `original` | the phrase's text as loaded, verbatim. Revert re-seeds from it. |
| `workingWords` | the working copy's word tokens, corrections applied — what the Preview renders and the spell checker reads. *(renamed from `words`)* |
| `gaps` | the working copy's space tokens (LOCKED / INSERTED, each `on`/`off`). |
| `segmentedWords` | the Word-revert restore source — the words as the current segmentation last produced them, before corrections applied since. *(renamed from `initialWords`, role narrowed)* |
| `accepted` | whether the phrase's outcome is finalised for the output. |
| `wordIndex` | the current word's index into the unknown-word list. |

`initialGapOn` is **removed** — it is write-only today (no reader), and Reset
(which restored it) is gone (§9).

**The baseline's single remaining job** is the Word-revert pill: it restores a
corrected unknown word's pre-correction tokens from `segmentedWords`
(`workingWords[i] = segmentedWords[i]`). It is re-derived from the *new
segmentation result* at every segmentation change (landing, revert, Clear,
Re-segment) — prior seedings are discarded, never carried across (§7).

## 4. Segmentation operations

Three explicit actions, each a working-copy operation that **invalidates
acceptance** (the user must explicitly re-accept before the outcome travels
back):

- **Revert** — re-seeds the working copy from `original`, honouring the switch
  (segmented when the switch is ON, plain when OFF), and **discards** word
  corrections. Re-seeds the baseline from the original's fresh segmentation.
  Replaces the Reset Phrase button (§9).
- **Clear** — removes **all** INSERTED (suggested) space tokens from the working
  copy; the removed spaces' on/off state is irrelevant (they are gone, not
  merely switched off). LOCKED gaps and word corrections survive. Because the
  token model interleaves words and gaps (`len(gaps) == len(words) - 1`),
  removing an INSERTED gap merges the word tokens it separated.
- **Re-segment** — Clear, then re-runs the segmentation algorithm over the
  cleared working text. Because Clear left only LOCKED gaps, **every** suggested
  gap the re-run produces is new and starts **ON**. Keeps word corrections (the
  algorithm is insert-only over the corrected text). Re-derives the baseline
  from the new segmentation.

The switch (§1) is no longer a restructure gesture: its ON transition does not
re-derive the current phrase.

## 5. Preview border — computed, three-state

The preview panel's border becomes a **three-state** marker, resolved per paint
from the phrase's state (paint-only, draws inside the widget's rect, never
reflows):

- **accepted** → 2px `semantic.success.foreground` (unchanged).
- **not accepted AND outcome ≠ original** → 2px `semantic.warning.foreground`
  (in-progress, unsaved).
- **else** → plain 1px `previewBorder`.

**Outcome** = `previewText(workingWords, gaps)`. **In-progress is computed, never
stored** — there is no dirty flag:

> dirty = `(not accepted) AND (previewText(workingWords, gaps) ≠ original)`

Seeding counts: a switch-ON landing whose algorithm suggested splits already has
outcome ≠ original, so it is in-progress **on arrival** — the user can accept it
immediately if the initial segmentation is what they want. "No change" (plain
border) is a switch-OFF landing, or any gesture that returns the outcome to the
original (Clear with no corrections, toggling every suggested gap off, Word-
revert of the only correction). A gesture matters only insofar as it changes the
outcome.

## 6. Acceptance — a mark, not a lock

`accepted` marks "this phrase's outcome is finalised and will travel back." It
is **not immutable**: the working state means working state.

- **Any outcome-changing edit invalidates acceptance** — the border goes
  green → warning and the user must explicitly re-accept. This covers spell
  edits (a suggestion applied, a manual word, Learn) *and* segmentation
  operations (Revert / Clear / Re-segment / gap toggle / boundary shift), which
  already cleared it under the editing spec's staleness rule (§2.3) — now
  generalised: the rule is no longer "boundaries changed," it is "the outcome
  changed."
- **A no-op edit does not invalidate** — applying a suggestion identical to the
  current word, or any edit that leaves `previewText(workingWords, gaps)` equal
  to its pre-edit value, raises no flag (there is no changed outcome to
  re-accept).
- `results()` is unchanged: an accepted phrase yields its rendered text, an
  un-accepted one its original verbatim — so an un-accepted phrase's edits never
  travel back, which is exactly what the warning border announces.

## 7. Word list — the segmentation's product

The unknown-word list is a product of **segmentation**, re-derived on a
segmentation change — landing, revert, Clear, Re-segment, a gap toggle, a
boundary shift — **never on a spell edit**. Navigation does not shift mid-review.

`_deriveWordList` reads `previewText(workingWords, gaps)` (the working copy, not
the old segmented baseline), so a corrected word leaves the list at the next
segmentation change and stays reachable meanwhile through Word-revert and the
known-word double-click.

**Spell-check never touches segmentation** — structurally, not by convention:
the Manual Edit box strips whitespace (every bit of box text stays a single
space-free word, learnable), and suggestions are single words, so no spell edit
can introduce a space and drift a boundary. Spell-check rewrites individual
segments' text; boundaries are segmentation's.

## 8. Navigation — re-seed on entry

Unchanged in mechanism, now with a stated reason: an **un-accepted** phrase
re-derives its segmentation from the live dictionary on every entry (the
structure tracks words learned mid-session) and applies the switch's current
state; an **accepted** phrase is kept intact. An in-progress phrase is transient
by design — closing the dialog discards it — so preserving working-copy edits
across navigation would be state the dialog has to manage and eventually lose
anyway.

## 9. Counter, footer, and layout

- **Nav counter** reads `Document Phrase X of Y (N accepted)`, where N counts the
  phrases carrying `accepted`, refreshed whenever acceptance changes (accept,
  invalidate).
- **Reset Phrase is removed.** Revert takes over its "start this phrase over"
  role. The footer is Cancel · Commit All.
- **Layout:** Revert and the auto-seg switch sit by the **Original Text** field
  (the switch is a seeding preference, grouped with the original it seeds from).
  **Re-segment** and **Clear** take the switch's former spot — the Segmentation
  group's preview row — as the mid-edit actions beside the preview they reshape.

## 10. Theme and legend

No new theme token. The border reads the existing `semantic.success.foreground`
and `semantic.warning.foreground` per paint; the no-hardcoded-`QColor(`-literal
pin stands. The legend's middle/last glyphs are relabelled from the phrase-state
reading ("Accepted," / "Rejected") to the gap-state reading ("On," / "Off,"),
matching §2 — the orange LOCKED glyph keeps "Original,".

## 11. Provenance of the decisions

- **User-confirmed:** working copy = what the Preview shows and spell-check
  edits, seeded from the original verbatim; Revert re-seeds from the original,
  honours the switch, discards corrections, sits by the Original Text field, and
  replaces Reset Phrase; Clear strips suggested spaces and Re-segment re-runs the
  algorithm, both over the working copy, both keeping corrections; the switch is
  a landing-time preference (mid-edit flips record intent only); Revert / Clear /
  Re-segment never touch the original and all invalidate acceptance; the
  baseline is dropped for word-list derivation (navigation is for unknown words,
  known words edited by double-click); un-accepted phrases re-seed on every
  entry; in-progress phrases carry a `role.warning` highlight, accepted ones
  `role.success`; seeding changes count as changed (a good initial segmentation
  is one click from committed); a per-phrase dirty signal raised whenever the
  outcome changed for any reason; accepted is not immutable — editing invalidates
  acceptance; the counter is appended with "(N accepted)"; markers correspond to
  existence (on/off/locked) with no visual hiding; the word list is a product of
  segmentation and spell-check affects only individual segments (the space-free
  word invariant enforces it); Clear removes all INSERTED tokens (removed
  spaces' on/off is irrelevant); Re-segment segments after clearing so all
  suggested gaps are new and ON; the narrowed baseline (`segmentedWords`) is kept
  for Word-revert, based on the new segmentation result, not prior seedings.
- **Derived / recommendation (folded in, overridable):** the dirty signal is
  **computed**, not stored (drift-free; the Clear-with-no-corrections and
  Word-revert edge cases fall out right); a **no-op edit does not invalidate**
  acceptance; the **stable-list contract is kept** (re-derive on segmentation
  change, never on a spell edit) so navigation does not shift mid-review.
- **Reconciliation flagged for review** (implementation-level, decided in the
  plan): whether a **gap toggle** and a **boundary shift** keep or reset the
  spell layer now that Clear / Re-segment keep corrections — the editing spec
  reset them (§2.3 step 3); this spec's "segmentation keeps corrections" leaning
  says keep, but both are flagged rather than silently changed.

## 12. Out of scope

- Splitting one word into two or merging two words by hand (Clear's merge covers
  delete/merge at suggested splits; boundary shift covers nudging).
- Drag-to-move boundaries, jumping navigation to an unknown word on
  double-click, any new commit button.
- Document-side changes: the dialog stays str→str; the widget wiring is
  untouched (the feature is internal to the dialog and the theme).
- Preserving in-progress working-copy edits across navigation (an in-progress
  phrase is transient by design, §8).