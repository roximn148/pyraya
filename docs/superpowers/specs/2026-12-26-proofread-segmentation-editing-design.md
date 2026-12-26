# PyRaya Proofread Segmentation Editing — Design Spec

- **Date:** 2026-12-26
- **Status:** Agreed in-conversation 2026-12-26. Adds three interaction layers to
  `ProofreadDialog` / `PhrasePreviewWidget` on top of the Phase 1/2 contracts
  (str→str, the `ProofreadHost` seam, insert-only segmentation, the stable
  unknown-word list, the accepted-flag staleness rule). No contract the earlier
  phases pinned is retired; the dialog stays a pure text transformer and talks
  only to its seam.
- **Target version:** Unreleased (version bump is a release-time `ver:` step).

## 1. Summary

The proofread dialog's segmentation is algorithm-fixed and its spell review only
reaches *unknown* words. Two gaps follow: a reviewer cannot nudge a word boundary
to a neighbouring character, and a word the dictionary already knows is
unreachable for correction. A third gap is visual: the wavy underline encodes
*status* ("this word is unknown"), not *focus* ("this is the word under review"),
so once known words become editable there is no way to tell which word is being
edited without reading and matching manually.

Three additions, all riding existing contracts:

1. **Boundary shift (arm-and-step).** Ctrl+left-click arms a *visible* INSERTED
   gap marker; Left/Right step the boundary one character per press in the
   **visual** direction; Esc or a click elsewhere disarms. Plain left-click keeps
   toggling on/off, unchanged.
2. **Known-word edit (select-to-edit).** Double-click a known word to make it the
   review target: it seeds the revert pill, the suggestion pills, and the Manual
   Edit box. The existing revert / suggestion / Learn-word trio commits the edit —
   no new button.
3. **Current-target marker.** A translucent background tint over the word run
   under review — the one visual answer to "which word am I editing?", across
   both unknown (navigation) and known (double-click) targets.

## 2. Boundary shift — arm-and-step

### 2.1 Arming

- **Gesture:** Ctrl+left-click on a gap marker. Plain left-click is untouched
  (it still toggles an INSERTED gap on/off).
- **Armable gaps:** an INSERTED gap whose marker is *visible* and *rendering*:
  - visible — `showSuggested` (the phrase is accepted, or the auto-seg switch is
    ON). A hidden marker (unaccepted phrase under the switch OFF) is not armable.
  - rendering — the gap is ON (`gap.on`). An OFF gap has no whitespace to move;
    its re-enable path is the existing plain-click toggle, not a shift. A
    Ctrl+click on an OFF marker is inert.
  - LOCKED gaps are never armable (an original space is fixed).
- **Badge:** the armed marker carries an inverted-triangle badge (apex down)
  painted above it, in the primary role's foreground (`semantic.primary.foreground`
  — no new token; the badge is a role-coloured affordance, resolved per paint).
  The badge is clamped to stay inside the widget (a first-line marker's badge
  clamps to the top edge rather than clipping away).
- **Exclusivity:** one gap is armed at a time; a valid Ctrl+click re-arms
  elsewhere. A Ctrl+click that lands on no armable marker disarms.
- **Disarming:** Esc, or any plain left-click in the preview (the click's other
  effect is swallowed — a disarm click does not also toggle), or the preview
  losing focus while armed (FocusOut). Arming gives the preview keyboard focus
  (StrongFocus while armed, NoFocus otherwise) so Left/Right/Esc reach it.

### 2.2 Stepping

- **Keys:** Left / Right step the armed boundary **one character** per press.
- **Direction is visual:** the boundary moves in the direction of the key —
  "shifting the space to the left moves it to the left." The character adjacent
  to the boundary on the side the boundary moves toward crosses over to the other
  word. In the RTL preview, Left hands the screen-left word's boundary-adjacent
  character to the screen-right word; Right does the mirror.
- **Geometry, not indices:** which character crosses is read off the shaped
  layout's rendered geometry (`cursorToX` of the gap's two flanking characters),
  never a naive string-index increment — the preview's `stepEdgeChar(gapIndex,
  direction)` returns the logical position (in the rendered text) of the crossing
  character, direction- and script-agnostically. The dialog maps that position to
  the structural mutation below.
- **Structural mutation** (the dialog applies it to the segmentation *baseline*,
  `initialWords` — a manual shift is a structural edit, so it folds into the
  baseline the spell layer resets to):
  - crossing character at the gap's end position → it is the right word's first
    character; it moves to the left word's end (`words[g] += ch`,
    `words[g+1] = words[g+1][1:]`).
  - crossing character at the gap's start − 1 → it is the left word's last
    character; it moves to the right word's start (`words[g] = words[g][:-1]`,
    `words[g+1] = ch + words[g+1]`).
  - the gap's own whitespace text is unchanged (the space stays; a character
    crosses it).
- **Hard stops (refused steps, arm kept):**
  - a step that would collapse a word to zero characters (the donating token has
    length 1);
  - either flanking word token empty in the working words (the rendered geometry
    is unreliable across an empty token — the step is refused, not guessed);
  - the layout cannot answer (`stepEdgeChar` returns `None`).
  A refused step is silent (the marker simply does not move); no feedback UI.
- **The arm survives a step** (the gap index is stable — a step moves characters,
  it never adds/removes a token), and the badge follows the marker. If after a
  step the marker would become invisible (`showSuggested` false — e.g. the step
  cleared `accepted` under the switch OFF), the arm drops.

### 2.3 Integration contract — every step is a segmentation change

A step runs the same pipeline as a gap toggle / switch snap:

1. mutate the baseline (above);
2. clear the phrase's `accepted` flag — the word boundaries changed, so the
   acceptance is stale and explicit re-acceptance is required (mirrors the ON
   toggle's staleness rule; see §6 provenance);
3. reset the spell layer (`words = initialWords`, `wordIndex = 0`) — prior
   corrections are relative to the old structure and are discarded;
4. re-derive the unknown-word list over the new baseline and clamp the index;
5. drop any pending known-word target (§3);
6. refresh the whole review surface.

### 2.4 Scope boundary

Boundary shift only — no splitting one word into two, no merging two words
(turning a gap off already covers delete/merge). A step never changes the token
count, the gap count, or any gap's on/off state.

## 3. Known-word edit — select-to-edit

### 3.1 The gesture

- **Double-click a known word** in the preview to make it the review target. The
  preview hit-tests the double-click against its rendered word runs
  (`renderedWordRuns`) and emits the run's span; a double-click landing in a gap
  marker's hit zone is ignored (marker territory stays a marker gesture).
- **Known-only:** the dialog checks `host.isKnown(runText)`; an unknown word's
  double-click is inert — unknown words are reached by the established Word-row /
  Prev/Next navigation, which stays untouched. (The run-correspondence bridge to
  jump navigation to an unknown word exists but is deliberately not built —
  YAGNI; the wavy underline + Word row already mark unknowns.)
- **No gate on the unknown count:** the gesture works in any phrase, whatever its
  unknown list holds.
- **Transient:** navigation always wins. Any phrase navigation, word navigation,
  segmentation change (gap toggle, switch snap, boundary step, reset), or a new
  double-click replaces or drops the target.

### 3.2 Seeding and commit — reusing the existing trio

On double-click of known word *W* (covered word tokens *T*):

- **Revert pill** seeds with *W* (the run's text at selection — the word's
  canonical form for this edit session);
- **Suggestion pills** fill from `host.suggestions(W)` — all tiers, tier 0 first
  (for a known word, tier 0 is *W* itself);
- **Manual Edit box** seeds with *W* (under the `_settingBox` guard);
- **Current-target tint** (§4) marks *W*'s run in the preview.

Commit paths (no new button):

- **Suggestion click (any tier):** applies the suggestion's text to the covered
  tokens (first token takes the text, the rest empty — the existing
  `_applyBoxTextToRun` shape, over the target's tokens). The target persists; the
  clicked pill keeps its exclusive tick; the tint rides the slot.
- **Live re-run:** while the target is active, a real Manual Edit box edit
  re-runs suggestions live — the row rebuilds from `host.suggestions(boxText)`.
  (The unknown-word flow keeps its stable-list contract: no live re-run there.)
- **Word revert:** restores the covered tokens to *W* and reseeds the box with
  *W*; the target persists; the pill takes the selection.
- **Learn Word:** if the typed word is not in the dictionary, Learn is the only
  commit path — `host.learn(boxText)` teaches the dictionary and writes the word
  to the covered tokens. On success the box keeps the text and the target
  persists (end-stop semantics, mirroring the unknown-word learn); on failure the
  inline feedback shows and nothing changes.

### 3.3 What the target does *not* change

The unknown-word list, `wordIndex`, and the Word-row counter / Prev/Next stay
bound to the unknown list while a known target is active; clicking Prev/Next
drops the target and resumes unknown navigation. (The counter reading the unknown
count while the pill shows a known word is an accepted v1 simplification — the
tint is the primary "what am I editing" signal.)

## 4. Current-target marker — the tint

- **One target at a time;** the tint marks it. Sources: Prev/Next (unknown,
  index-based) or double-click (known). Navigation wins over a known selection.
- **Form:** a translucent background wash over the word run's rect, painted
  **beneath the glyphs** (the standard focused-item idiom; consistent with
  PyRaya's region-tint vocabulary; a wash tolerates Nastaliq descender/ascender
  overflow that a box or edge would clip).
- **Geometry:** per-line decomposition — the span's character range intersected
  with each layout line's range (`QTextLine.textStart`, with the next line's
  `textStart` as the boundary; the last line ends at the text length), the x
  extent `min..max` of the line's `cursorToX` at the clipped ends (RTL-safe, the
  `tokenAt` idiom), the y band the line's full height. Painted before the run so
  the glyphs sit on top.
- **Rides the slot:** a suggestion click or Learn repaints the tint on the same
  covered tokens; Learn-success advancing to the next unknown moves it; phrase
  entry re-derives and marks the first unknown; a dropped known selection or no
  target means no tint.
- **Colour:** a new `ProofreadTokens.currentWordTint` token (a pre-alpha'd
  `QColor`), one value per stop, resolved per paint — the dialog module keeps its
  no-hardcoded-colour pin.

## 5. Theme token

`ProofreadTokens` gains `currentWordTint: QColor` — the current-target wash, one
value per stop:

- **Light:** primary blue `#3B82F6` at alpha 48 — `QColor(0x3B, 0x82, 0xF6, 48)`.
- **Dark:** the dark stop's brighter primary `#60A5FA` at alpha 64 —
  `QColor(0x60, 0xA5, 0xFA, 64)` (a dark surface needs more alpha for the same
  perceptual weight).

The values are tunable in one place (the stop table); the contract is the token's
existence, both stops, and per-paint resolution. The armed badge needs no token
(it reads `semantic.primary.foreground`).

## 6. Provenance of the decisions

- **User-confirmed:** boundary-shift-only scope; select-to-edit double-click for
  known words with navigation untouched; arm-and-step with Ctrl+left-click;
  visual direction; INSERTED-only / no-zero-length / step-reverts-spell-layer;
  known-word commit reuses the existing trio (Learn is the only path when no
  suggestion fits); **no gate** on the unknown count; navigation wins over a
  known selection; a boundary shift drops a pending selection; the marker is a
  background tint.
- **Derived / recommendation (folded in, overridable):**
  - a boundary shift that changes word boundaries **clears the `accepted` flag**
    (mirrors the ON-toggle staleness rule) — flagged twice in conversation, not
    objected to;
  - only ON (rendering) INSERTED gaps are armable (an OFF gap has no space to
    move);
  - a refused step is silent;
  - the known target persists after a successful Learn (end-stop semantics);
  - the manual shift folds into the segmentation baseline, so it is transient
    across phrase re-entry (consistent with gap toggles being snapped on re-entry).
- **Parked (resolved here, YAGNI):** double-clicking an *unknown* word is inert
  (no navigation jump) — the run-correspondence bridge is noted in §3.1 as a
  future extension.

## 7. Out of scope

- Splitting / merging words (turning a gap off covers delete/merge).
- Drag-to-move boundaries (the interaction is select + step arrows).
- Jumping navigation to an unknown word on double-click.
- Any new commit button for known words.
- Document-side changes: the dialog stays str→str; the widget wiring is
  untouched (the feature is internal to the dialog and the theme).