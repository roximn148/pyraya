# Semantic Theme Tokens (Phase 2) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Converge the theme's individual colour tokens onto the semantic roles and the host palette — drop the tier tints, the three gap markers, `spellUnderline`, `listBackground`, and `listText` from the stops; consumers read `semantic.<role>.foreground` or the palette directly; `resolveTheme` becomes a pure stop selector.

**Architecture:** Hybrid depth (the design round's decision): mapped tokens die and their widgets read the roles/palette at paint sites; unmapped tokens keep their individual definitions. Most of the convergence is pixel-neutral (the tier hues and the inserted marker already equal the role values byte-for-byte; `Base`/`Text` equal `listBackground`/`listText` under both standard palettes — probed 2026-12-24). Three surfaces shift deliberately: the locked dot and Word-pill outline grey → warning orange (both stops), and the rejected marker / spell underline / Word outline rose-and-firebrick → danger red (light stop).

**Tech Stack:** Python ≥ 3.13, PySide6 (Qt) essentials, uv, pytest (offscreen), ruff, pyrefly.

**Spec:** `docs/superpowers/specs/2026-12-24-semantic-theme-tokens-phase1-design.md` §7 (direction) — the finalised mapping lives in this plan's Global Constraints (design round 2026-12-24, chat-approved).

## Global Constraints

- Python ≥ 3.13; every command runs through `uv run`. Offscreen Qt platform; reuse the single `app` fixture; never `QApplication.exec()`.
- No new dependencies. No new public exports: `ThemeTokens`/`ProofreadTokens` fields are internal; `SpellCheckUnderlineColor` and `RegionColors` keep their names (the former re-sources to the danger role — value #B22222 → #C43B3B in light).
- **No `!` marker this round**: the exported names are unchanged; the value convergence is spec-sanctioned (§7 "Converge values"), and the maintainer approved proceeding with the lean recorded in the design round.
- The finalised mapping (design round 2026-12-24):
  - **Die → role reads**: `tiers` + `tierExact/Near/Far` → `semantic.success/warning/danger.foreground` (tints stay alpha copies at the existing alphas: 30 overlay rows via the new `rowTintAlpha`, 40 dialog pills via `tierTintAlpha`); `tokenInserted` → `success.foreground`; `tokenRejected` → `danger.foreground`; `tokenLocked` → `warning.foreground`; `spellUnderline` → `danger.foreground`.
  - **Die → palette reads**: `listBackground` → `QPalette.ColorRole.Base` (the overlay panel base); `listText` → `QPalette.ColorRole.Text` (the suggestion rows' text).
  - **Keep individual**: the seven highlighter ink rules, the three gutter tokens, `regionTint`, `accentBorder`, `undefinedWord`, `toggleKnob`, `listBorder`, `previewBorder` (probed: no palette role matches their values, and partial dark palettes leave Mid/Dark/Shadow/Midlight light — palette-derived borders would paint light greys on dark panels), `originalFieldBackground/Border/ContextText`, `selectedAlpha`, `tierTintAlpha`.
- Alpha copies are computed fresh (`QColor(c.red(), c.green(), c.blue(), alpha)`) — never mutate a frozen dataclass's shared `QColor` in place.
- ruff: 100-char lines, sorted imports; `pyrefly check`: 0 errors; `ruff format` clean.
- **The full suite is red between Tasks 1–4 by design** (the surgery is atomic across modules): each task's gate is its own suite; the first full-suite-green gate lands at Task 4's completion.
- Baseline: 568 passed / 5 skipped. The convergence rewrites pins inside existing tests (no test functions are added or removed except the one rename in Task 3); expected end state: **569 passed / 5 skipped** (one new pin: the row-text-follows-Text-role discriminator, Task 2).
- CHANGELOG deferred to the release-time `ver:` step; README untouched (internal surface); the branch stays unmerged/unpushed.
- House commit split: implementation commits per task (Conventional Commits, scopes `theme`/`roman`/`widget`/`highlight` — Phase 1 precedent: `507c16b feat(theme)`), then a separate `docs:` commit. Commit with message files (backticks break inline quoting).

## Review Focus

The five input classes or failure modes the convergence implies but no single task's prose exercises — each line names the pin that covers it:

1. **Partial host palette** (dark `Base` only; Mid/Dark/Shadow/Midlight unset — probed: they stay light): the panel still paints the host's `Base` and the kept border tokens still paint the dark stop's literals. — Task 2, the rewritten composite pin (tint over `#232323` Base); the kept `DarkStop.listBorder` edge pin at `test_roman_input.py:843-848` proves the border tokens survived.
2. **Custom Base within the same stop** (e.g. #FAFAFA light): `resolveTheme`'s re-derivation is gone, so the no-op retheme guard must still hold on direct token equality — a Base-only palette change must not re-highlight. — Task 1, the rewritten pure-selector pins; Task 4, `testNoOpPaletteChangeBumpsNothing` (test_theming.py) must still pass.
3. **Zero-shift regression**: tier tints, the inserted marker, the panel base, and the row text must paint byte-identical colours after the rewire (role/Base/Text values equal the old tokens) — a silent drift back to hard-coded hues would ship unnoticed. — Tasks 2–3, every rewritten pin reads the role/palette value (never a literal), so any drift fails.
4. **The shifted surfaces discriminate**: the locked dot (grey → warning orange, both stops), the rejected marker / spell underline / Word outline (light rose #E85D75 / firebrick #B22222 → #C43B3B) — the rewritten pins must fail against the pre-wiring paint. — Task 3's rewritten pins (the old values differ from the asserted role values).
5. **Row text follows the host, not the stop**: under a custom `Text` role the suggestion rows must paint the host's ink (the old code painted the stop literal). — Task 2, the new `testSuggestionListRowTextFollowsThePaletteTextRole` discriminator.

---

### Task 1: The theme surgery — die the mapped fields, re-source the constant, pure selector

**Files:**
- Modify: `src/pyraya/theme.py` — module docstring (:4-16), `ProofreadTokens` (:30-67), `ThemeTokens` (:109-158), `LightStop` (:167-213), `DarkStop` (:221-267), `SpellCheckUnderlineColor` (:270-276), `resolveTheme` (:280-298), the `dataclasses` import (:18)
- Test: `tests/test_theme.py` — rewrite the pins inventoried below; the `replace` import (:15) dies if unused after the rewrite

**Interfaces:**
- Consumes: nothing (first task; the semantic bundle from Phase 1 is in place).
- Produces: `ThemeTokens` without `spellUnderline`/`tiers`/`listBackground`/`listText`, with the new `rowTintAlpha: int` (30 both stops); `ProofreadTokens` without `tierExact`/`tierNear`/`tierFar`/`tokenLocked`/`tokenInserted`/`tokenRejected`; `SpellCheckUnderlineColor == LightStop.semantic.danger.foreground` (#C43B3B); `resolveTheme(palette)` returns the chosen stop unchanged. Tasks 2–4 read these.

- [ ] **Step 1: Rewrite the failing pins in `tests/test_theme.py`**

Delete the pins for the dead fields and rewrite the rest (line numbers are pre-surgery):

1. :59 `LightStop.spellUnderline == QColor("#B22222")` — delete. Add `assert LightStop.rowTintAlpha == 30` in its place's neighbourhood.
2. :61-67 the `LightStop.tiers` tuple pin — delete.
3. :69 `listBackground` pin, :71 `listText` pin — delete.
4. :87 `DarkStop.spellUnderline`, :89-95 `DarkStop.tiers`, :97 `listBackground`, :99 `listText` — delete. Add `assert DarkStop.rowTintAlpha == 30`.
5. :109 `TierCount == len(LightStop.tiers) == len(DarkStop.tiers)` — rewrite to `assert TierCount == 3`.
6. :115-116 `SpellCheckUnderlineColor` pins — rewrite to `assert SpellCheckUnderlineColor == LightStop.semantic.danger.foreground` and `assert SpellCheckUnderlineColor == QColor("#C43B3B")`.
7. :130 / :135 / :147 / :151 the four `resolveTheme(...) == replace(Stop, listBackground=...)` pins — rewrite to pure-selector equality: `assert resolveTheme(<light palette>) == LightStop`, `== DarkStop` for the dark/base-only-dark/threshold-below cases, `== LightStop` for the exactly-0.5 case. Update each test's docstring (the re-derivation clause dies).
8. :159-161 `tierExact/Near/Far` light pins, :163-165 `tokenLocked/Inserted/Rejected` light pins, :180-185 the dark equivalents — delete.
9. :255-262 `testResolveThemePassesTheProofreadBundleThrough` — the two `is` asserts survive unchanged; rewrite the docstring ("Only listBackground is re-derived; …") to "resolveTheme is a pure stop selector; the proofread bundle rides along."
10. The `from dataclasses import replace` import (:15) — delete if no other use remains (ruff will flag).

Do not touch the role-value pins (`testSemanticRolesHoldTheFirstGuesses` et al.) or the kept-token pins (gutter, `regionTint`, `accentBorder`, `undefinedWord`, the Original-field surfaces, `toggleKnob`, `selectedAlpha`, `tierTintAlpha`).

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/test_theme.py -q`
Expected: FAIL — the `rowTintAlpha` asserts raise `AttributeError` (field not yet added); the rewritten constant pin fails (#B22222 vs #C43B3B); the pure-selector pins fail (the old `resolveTheme` re-derives `listBackground`, so equality with the bare stop is False).

- [ ] **Step 3: Perform the surgery in `src/pyraya/theme.py`**

Ten edits, in file order:

1. Module docstring (:4-16): drop the "re-derives the panel background" clause from the `resolveTheme` sentence; update the ownership enumeration (the spell-check underline, tier tints, and list surfaces are no longer individual tokens — the semantic roles and the host palette carry them); change "The light stop is the package's historic palette, retuned in place" to wording that records the convergence (e.g. "historic palette, converged onto the semantic roles in Phase 2").
2. `ProofreadTokens` (:30-67): delete the six dead fields and their `Args:` lines; keep `tierTintAlpha` (docstring unchanged — the pill tints still ride it); rewrite the class docstring's first paragraph — the unknown-word underline and the three markers now read the semantic roles directly (`danger.foreground`, `success.foreground`, `warning.foreground`), so they are deliberately not in this bundle.
3. `ThemeTokens` (:109-158): delete `spellUnderline`, `tiers`, `listBackground`, `listText` fields + `Args:` lines; add `rowTintAlpha: int` (placed with the overlay knobs, next to `selectedAlpha`) + `Args:` line ("The alpha the suggestion rows' tier tints are painted at").
4. `LightStop` (:167-213): delete `spellUnderline=` (:175), the `tiers=(...)` tuple (:177-181), `listBackground=` (:185), `listText=` (:187); add `rowTintAlpha=30,`. In the `proofread=` block delete `tierExact/tierNear/tierFar` (:192-194) and `tokenLocked/tokenInserted/tokenRejected` (:196-198); keep `tierTintAlpha=40` and the rest.
5. `DarkStop` (:221-267): the same deletions (dark `spellUnderline` :229, `tiers` :231-235, `listBackground` :239, `listText` :241, proofread `tierExact/Near/Far` :246-248, `tokenLocked/Inserted/Rejected` :250-252); add `rowTintAlpha=30,`.
6. `SpellCheckUnderlineColor` (:270-276): `QColor(LightStop.spellUnderline)` → `QColor(LightStop.semantic.danger.foreground)`; update the docstring (a copy of the danger role's foreground; the light value is #C43B3B after the Phase 2 convergence).
7. `resolveTheme` (:280-298): body becomes `return DarkStop if base.lightnessF() < 0.5 else LightStop`; rewrite the docstring (pure stop selector — no token is re-derived; the overlay reads the palette's `Base`/`Text` itself).
8. The import (:18): `from dataclasses import dataclass, replace` → `from dataclasses import dataclass`.
9. Grep the module for the dead names (`spellUnderline|tiers|listBackground|listText|tierExact|tierNear|tierFar|tokenLocked|tokenInserted|tokenRejected`) — every hit outside the deleted lines is a missed reference.
10. Leave `TierCount` (:23-25) and its docstring untouched.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `uv run pytest tests/test_theme.py -q`
Expected: PASS — the whole file green.

- [ ] **Step 5: Run the task gate**

Run: `uv run ruff check src/pyraya/theme.py tests/test_theme.py` — clean.
NOTE: `uv run pytest -q` (full suite) is RED by design until Tasks 2–4 land — `roman_input.py`, `segment_dialog.py`, `pyraya_widget.py`, and four test files still reference the dead fields. Do not "fix" them here.

- [ ] **Step 6: Commit**

```bash
git add src/pyraya/theme.py tests/test_theme.py
```

Commit with a message file: subject `feat(theme): converge the individual tokens onto the semantic roles`. Body: the ten dead fields (tiers + markers + underline + list surface/text) die per the Phase 2 hybrid mapping; `rowTintAlpha` (30) joins the overlay knobs; `SpellCheckUnderlineColor` re-sources to the danger role (#C43B3B light — the spec §7 value convergence); `resolveTheme` is a pure stop selector; the kept tokens (gutter, regionTint, accentBorder, undefinedWord, borders, knob, Original-field surfaces) are listed as the exceptions. Reference the plan. No `!` (no exported name changes).

---

### Task 2: Rewire the suggestion list to the roles and the palette

**Files:**
- Modify: `src/pyraya/roman_input.py` — `SuggestionList.paintEvent` (:840-899), the `PySide6.QtGui` import block (add `QPalette` if absent), the paint docstring (:840-846)
- Test: `tests/test_roman_input.py` — rewrite the composite pin (:850-856); add the row-text discriminator after the dark-stop paint test (~:857)

**Interfaces:**
- Consumes: Task 1's `ThemeTokens.rowTintAlpha` (30), `ThemeTokens.semantic.<role>.foreground`, the dead fields' absence. The overlay already imports `TierCount, resolveTheme` (:62) and resolves tokens per paint.
- Produces: nothing downstream — the overlay's contract is its own; Task 5 (docs) describes it. `QPalette` becomes imported in the module.

- [ ] **Step 1: Rewrite the failing pins in `tests/test_roman_input.py`**

(a) The composite pin (:850-856) — the tier-1 row now paints the warning role's foreground at `rowTintAlpha` over the palette's `Base` (the dark palette built at :832-834 sets `Base` #232323):

```python
    # A text-free point inside row 1 (tier 1, unselected): the tier-1 role
    # tint composites over the palette's Base.
    fg = DarkStop.semantic.warning.foreground
    tint = QColor(fg.red(), fg.green(), fg.blue(), DarkStop.rowTintAlpha)
    expected = _composite(tint, QColor(0x23, 0x23, 0x23))
```

Keep the tolerance-12 channel asserts (:854-856) unchanged. (`QColor` is already imported — the palette construction at :833 uses it.)

(b) The new discriminator (Review Focus 5) — the rows' text reads the palette's `Text` role, not a stop literal. Follow the dark-stop test's render shape (`_makeOverlay` → `setPalette` → `QPixmap` fill → `listWidget.render` → image scan); use a light-stop list with a custom `Text` (#FF0000) and assert a pixel within the marker-scan tolerance exists near #FF0000 (the suite's existing scan pattern — a drawn glyph keeps pure-core pixels). Pre-wiring this fails: the old code paints the stop's `listText` (#000000), never #FF0000. Name: `testSuggestionListRowTextFollowsThePaletteTextRole`.

Grep the file for the dead names (`listBackground|listText|\.tiers`) — the :853 hit is the only one (verified at plan time).

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/test_roman_input.py -q`
Expected: FAIL — every overlay paint test errors (`'ThemeTokens' object has no attribute 'tiers'` / `listBackground` / `listText` — the paint path still reads them); `testSuggestionListRowTextFollowsThePaletteTextRole` fails (no #FF0000 pixel).

- [ ] **Step 3: Rewire `SuggestionList.paintEvent` in `src/pyraya/roman_input.py`**

Five edits:

1. Ensure `QPalette` is imported from `PySide6.QtGui` (add to the existing import block if absent; ruff `I` keeps it sorted).
2. The panel base (:862): `painter.setBrush(tokens.listBackground)` → `painter.setBrush(self.palette().color(QPalette.ColorRole.Base))`.
3. The row colour selection (:878-881): after `tokens = resolveTheme(self.palette())` (:849), build the tier mapping once:

```python
        semantic = tokens.semantic
        tierForegrounds = (
            semantic.success.foreground,
            semantic.warning.foreground,
            semantic.danger.foreground,
        )
```

and replace :879 with:

```python
            if undefined:
                color = tokens.undefinedWord
            else:
                fg = tierForegrounds[row.tier]
                color = QColor(fg.red(), fg.green(), fg.blue(), tokens.rowTintAlpha)
```

The selected-row re-copy at :880-881 (same hue at `tokens.selectedAlpha`) is unchanged — it now re-copies the role tint.
4. The row text (:891): `painter.setPen(QPen(tokens.listText))` → `painter.setPen(QPen(self.palette().color(QPalette.ColorRole.Text)))`.
5. The paint docstring (:840-846): the panel's opaque base and the rows' text now read the host palette (`Base` / `Text`) instead of stop tokens — update the wording; the per-paint resolution sentence stays.

Leave untouched: `tokens.undefinedWord` (:879, :886), `tokens.accentBorder` (:884), `tokens.listBorder` (:898), `tokens.selectedAlpha` (:881) — all kept. Grep the module for the dead names to confirm no other read site.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `uv run pytest tests/test_roman_input.py -q`
Expected: PASS — the whole file green (the tier-tint and panel pins are zero-shift: the role/Base/Text values equal the old tokens under the standard palettes).

- [ ] **Step 5: Run the task gate**

Run: `uv run ruff check src/pyraya/roman_input.py tests/test_roman_input.py` — clean.
NOTE: the full suite is still RED (Tasks 3–4 pending). Do not fix `segment_dialog.py` / `pyraya_widget.py` here.

- [ ] **Step 6: Commit**

```bash
git add src/pyraya/roman_input.py tests/test_roman_input.py
```

Commit with a message file: subject `feat(roman): read the suggestion list from the roles and the palette`. Body: the panel base reads `QPalette.Base` and the row text `QPalette.Text` (the stop literals die — probed byte-identical under both standard palettes); the tier tints read `semantic.success/warning/danger.foreground` at `rowTintAlpha` (zero shift — the hues already equalled the roles); the composite pin and the new Text-role discriminator. No `!`.

---

### Task 3: Rewire the proofread dialog to the roles

**Files:**
- Modify: `src/pyraya/segment_dialog.py` — `_PillButton._borderColour` (:412), `SuggestionPill._tierColour` (:710-717), `_WordPillButton._borderColour` (:769), `_drawSpaceGlyph` (:920-949), the preview accepted border (:1294), the preview underline (:1025 + docstring :1011)
- Test: `tests/test_segment_dialog.py` — the pin inventory below; one test rename

**Interfaces:**
- Consumes: Task 1's dead-field absence; the Phase 1 semantic bundle (`semantic.<role>.foreground`) — the module already resolves `resolveTheme(self.palette())` per paint and carries the alpha-copy idiom.
- Produces: nothing downstream — Task 5 (docs) describes it. The `_PrimaryActionButton` round's reads (`semantic.primary.*`) are untouched.

- [ ] **Step 1: Rewrite the failing pins in `tests/test_segment_dialog.py`**

Mapping key: `tokenInserted` → `LightStop/DarkStop.semantic.success.foreground` (same values — name-only rewrites); `tokenRejected` → `semantic.danger.foreground` (light shifts #E85D75 → #C43B3B); `tokenLocked` → `semantic.warning.foreground` (light shifts #9CA3AF → #E88A1A); `spellUnderline` → `semantic.danger.foreground` (light shifts #B22222 → #C43B3B); `tierExact/Near/Far` → `semantic.success/warning/danger.foreground` (same values — name-only).

1. :256-258 (`testSuggestionPillTierColoursDiffer`) — the three tier pins → the three role foregrounds.
2. :568-570 (glyph-presence pins) — inserted → success fg; rejected → danger fg; locked → warning fg.
3. :635-649 (glyph-row ink pins) — the same mapping on every `tokenInserted`/`tokenRejected` read.
4. :699, :735-737, :1253, :1269, :1470, :1474, :1479 — every `tokenInserted` read → `semantic.success.foreground` (name-only).
5. :1256, :1275, :1293 — every `tokenRejected` read → `semantic.danger.foreground`.
6. :1357-1358 (`testWordRowPillHighlightFollowsTheClickSelection`) — `red = LightStop.spellUnderline` → `red = LightStop.semantic.danger.foreground`; `grey = LightStop.proofread.tokenLocked` → `grey = LightStop.semantic.warning.foreground`. Update the :1363 comment ("the plain grey outline" → the warning-orange outline). Discrimination is safe: danger red (#C43B3B, G=59) vs warning orange (#E88A1A, G=138) — Δ79 green, far beyond the tolerance-12 scan.
7. :1388 — `fmt.underlineColor() == QColor("#B22222")` → `QColor("#C43B3B")` (the preview underline now paints the danger role).
8. :532 — the comment explains the marker-scan tolerance against the #B22222 underline's anti-aliasing; update the colour and, if the "~29" fringe figure no longer holds for #C43B3B, re-probe and restate (the tolerance itself must still exclude the fringe).
9. :2133-2141 — rename `testWordRevertPillSelectionFollowsTheSpellUnderline` → `testWordRevertPillSelectionFollowsTheDangerRole`; docstring "the stop's spellUnderline" → the danger role's foreground; :2139 → `LightStop.semantic.danger.foreground` (#C43B3B), :2141 → `DarkStop.semantic.danger.foreground` (same #F87171).
10. :2150-2151 (`testSuggestionPillTintFollowsThePalette`) — `tierExact` reads → `semantic.success.foreground` (name-only, both stops).

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/test_segment_dialog.py -q`
Expected: FAIL — the paint paths error on the dead fields (`tokenLocked` etc.), and the shifted pins (rejected/locked/underline/Word-outline) assert values the pre-wiring paint never produces.

- [ ] **Step 3: Rewire `src/pyraya/segment_dialog.py`**

Six edits:

1. `_PillButton._borderColour` (:412): `resolveTheme(self.palette()).proofread.tokenLocked` → `resolveTheme(self.palette()).semantic.warning.foreground` (the base default mirrors the mapping; every current subclass overrides it).
2. `SuggestionPill._tierColour` (:710-717): the three tier reads → `semantic.success/warning/danger.foreground`. `_fillColour` (:721-722) and `_borderColour` (:727) are unchanged — they consume `_tierColour()` and `tierTintAlpha`, both of which survive.
3. `_WordPillButton._borderColour` (:769): `theme.spellUnderline if self._selected else theme.proofread.tokenLocked` → `theme.semantic.danger.foreground if self._selected else theme.semantic.warning.foreground`.
4. `_drawSpaceGlyph` (:920-949): the three marker reads → `theme.semantic.warning/success/danger.foreground` respectively (LOCKED dot, INSERTED-accepted bar, INSERTED-rejected bar); drop the local `proofread = theme.proofread` binding (:920) if no other use remains in the function; update the `Args:` docstring line for `theme` if it names the markers' old home.
5. The preview accepted border (:1294): `theme.proofread.tokenInserted` → `theme.semantic.success.foreground`.
6. The preview underline (:1025): `resolveTheme(self.palette()).spellUnderline` → `.semantic.danger.foreground`; the docstring at :1011 ("wavy spell-check underline in the stop's ``spellUnderline``") → "in the danger role's foreground".

Then grep the module for the dead names (`tierExact|tierNear|tierFar|tokenLocked|tokenInserted|tokenRejected|spellUnderline`) — zero hits expected (the `QColor` import stays: the alpha-copy idiom and type references still use it, and the hard-coded-colour ban is untouched — every new read goes through `resolveTheme`).

- [ ] **Step 4: Run the tests to verify they pass**

Run: `uv run pytest tests/test_segment_dialog.py -q`
Expected: PASS — 124 passed (the rename swaps one test for one test).

- [ ] **Step 5: Run the task gate**

Run: `uv run ruff check src/pyraya/segment_dialog.py tests/test_segment_dialog.py` — clean.
NOTE: the full suite is still RED (Task 4 pending).

- [ ] **Step 6: Commit**

```bash
git add src/pyraya/segment_dialog.py tests/test_segment_dialog.py
```

Commit with a message file: subject `feat(widget): read the dialog's markers and tiers from the semantic roles`. Body: the three gap markers, the tier tints, the Word-pill outline, and the preview underline move onto `semantic.success/warning/danger.foreground`; the deliberate shifts (locked dot and Word outline grey → warning orange both stops; rejected marker and underline rose/firebrick → #C43B3B light); the pins rewritten to the role values (zero-shift pins are name-only); the Word-outline test renamed. No `!`.

---

### Task 4: Rewire the highlighter underline and dissolve the blanking helper

**Files:**
- Modify: `src/pyraya/pyraya_widget.py` — the underline read (:769), `_paintableTokens` (:424-435) + its call site (:589) + the retheme docstring reference (:574), the `replace` import (:22, if unused after), the `SpellCheckUnderlineColor` comment (:129, if stale)
- Test: `tests/test_theming.py` — the pin at :242; `tests/test_spellcheck.py` — verification only (its pin survives)

**Interfaces:**
- Consumes: Task 1's re-sourced `SpellCheckUnderlineColor` (#C43B3B) and the dead `spellUnderline` field's absence; the semantic bundle via `self._tokens.semantic`.
- Produces: nothing downstream — the first task whose completion turns the full suite green; Task 5 (docs) describes it.

- [ ] **Step 1: Rewrite the failing pin in `tests/test_theming.py`**

:242 — `ranges == [(0, 4, DarkStop.spellUnderline)]` → `ranges == [(0, 4, DarkStop.semantic.danger.foreground)]` (same value #F87171 — name-only). Touch nothing else: the no-op retheme pins (`testNoOpPaletteChangeBumpsNothing` and siblings) must survive the helper's death unchanged (Review Focus 2), and `test_spellcheck.py:109` (`color == SpellCheckUnderlineColor`) survives because both sides now carry the danger role — verify, do not edit.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/test_theming.py tests/test_spellcheck.py -q`
Expected: FAIL — the highlighter's underline pass still reads the dead `spellUnderline` token (`AttributeError` on paint); the rewritten :242 pin errors the same way.

- [ ] **Step 3: Rewire `src/pyraya/pyraya_widget.py`**

Four edits:

1. :769 — `runFormat.setUnderlineColor(self._tokens.spellUnderline)` → `runFormat.setUnderlineColor(self._tokens.semantic.danger.foreground)`.
2. Delete `_paintableTokens` (:424-435) and rewrite the call site (:589) to `if tokens == self._tokens:`. Update the retheme docstring at :574: with the re-derivation gone, two palettes resolving to the same stop produce identical token bundles, so the direct equality keeps the no-op guard — the blanking existed only because `resolveTheme` re-derived `listBackground` from `Base`.
3. The `replace` import (:22) — grep the file for other `replace(` uses; if :435 was the only one, delete the import (ruff will flag either way).
4. The comment at :129 — check whether it cites the old source ("the spell-check underline colour"); update if stale.

Grep the module for the dead names (`spellUnderline|listBackground|listText|_paintableTokens`) — zero hits expected. The `SpellCheckUnderlineColor` import (:90) and re-export (:100) stay — the constant survives, re-sourced in Task 1.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `uv run pytest tests/test_theming.py tests/test_spellcheck.py -q`
Expected: PASS.

- [ ] **Step 5: Run the full gates (first green since Task 1)**

Run: `uv run pytest -q` — expected: **569 passed / 5 skipped** (568 baseline + Task 2's new discriminator).
Run: `uv run ruff check` — clean. Run: `uv run ruff format --check src tests` — clean. Run: `uv run pyrefly check` — 0 errors.

- [ ] **Step 6: Commit**

```bash
git add src/pyraya/pyraya_widget.py tests/test_theming.py
```

Commit with a message file: subject `feat(highlight): read the spell underline from the danger role`. Body: the underline pass reads `semantic.danger.foreground` (the constant re-sourced in the theme task carries the same value); `_paintableTokens` dies with `resolveTheme`'s re-derivation — the no-op retheme guard is direct token equality now; the dark-stop pin is a name-only rewrite. No `!`.

---

### Task 5: Docs sync

**Files:**
- Modify: `AGENTS.md` — the palette-driven theming bullet, the repo-layout `theme.py` line (verify), the palette-driven theming gotcha, the suite bullets (theme / roman-input / spell-check / eleventh-suite)
- Append (git-ignored, not committed): `.superpowers/sdd/2026-12-24-proofread-segment-dialog-phase2/progress.md`
- No README change expected (internal surface — verify); CHANGELOG deferred to the release-time `ver:` step

**Interfaces:**
- Consumes: Tasks 1–4's landed surface.
- Produces: nothing — the round's documentation.

- [ ] **Step 1: Update `AGENTS.md`**

1. **The palette-driven theming bullet**: record the Phase 2 convergence — the hybrid mapping (tier tints, the three markers, `spellUnderline`, `listBackground`, `listText` die; consumers read `semantic.<role>.foreground` or the palette's `Base`/`Text` directly); `resolveTheme` is now a pure stop selector (no re-derivation — the panel reads the host's `Base` itself); `rowTintAlpha` (30) joins the overlay knobs; `SpellCheckUnderlineColor` re-sources to the danger role (light #C43B3B); the "historic palette, retuned in place" wording changes to the converged wording; list the kept exceptions (the highlighter ink rules, the gutter tokens, `regionTint`, `accentBorder`, `undefinedWord`, `toggleKnob`, `listBorder`, `previewBorder`, the Original-field surfaces).
2. **The repo-layout `theme.py` line**: verify the enumerated names still hold (`ThemeTokens`, `ProofreadTokens`, `SemanticTokens`, `SemanticRole`, `LightStop`, `DarkStop`, `TierCount`, `SpellCheckUnderlineColor`, `resolveTheme` — all survive); change only if stale.
3. **The palette-driven theming gotcha**: the "resolveTheme re-derives only the panel background" sentence becomes the pure-selector statement (the overlay reads the palette's `Base`/`Text` per paint); the no-op retheme guard is direct token equality (the blanking helper is gone); and the sentence "RegionColors and SpellCheckUnderlineColor both read from LightStop, so the light-theme pins … keep passing byte-identical" splits — `RegionColors` keeps byte-identical, `SpellCheckUnderlineColor` re-sources to #C43B3B.
4. **The suite bullets**: the `test_theme.py` parentheticals (dead-field pins gone; `rowTintAlpha`, the pure-selector pins, the re-sourced constant); the roman-input bullet (the composite pin now composites the role tint over `Base`; the new `testSuggestionListRowTextFollowsThePaletteTextRole`); the eleventh-suite bullet (the glyph/Word-outline/underline pins rewritten to the role values; `testWordRevertPillSelectionFollowsTheDangerRole` renamed); the spell-check bullet (the underline constant's value).
5. Grep `AGENTS.md` and `README.md` for the dead names (`spellUnderline|tokenLocked|tokenInserted|tokenRejected|tierExact|tierNear|tierFar|listBackground|listText`) — every hit is a stale mention to fix (README is expected clean — internal surface; verify).

- [ ] **Step 2: Verify the gates once more**

Run: `uv run ruff check` — clean. (Markdown files under `docs/` are outside ruff's source scope; the plan file itself may be flagged by `ruff format --check .` as pre-existing — same exemption as Phase 1's note.)

- [ ] **Step 3: Append the ledger**

Append the round's entry to `.superpowers/sdd/2026-12-24-proofread-segment-dialog-phase2/progress.md` (house cadence; Phase 1 precedent; the file is git-ignored — it is not committed): the mapping decisions (hybrid depth, the three shifts, the kept exceptions with the border probe's reasoning), the task chain, the commit hashes, the gate results.

- [ ] **Step 4: Commit**

```bash
git add AGENTS.md
```

Commit with a message file: subject `docs: sync the Phase 2 semantic convergence`. Body: the theming bullet, the gotcha, and the suite bullets; README untouched (internal surface); CHANGELOG deferred.
