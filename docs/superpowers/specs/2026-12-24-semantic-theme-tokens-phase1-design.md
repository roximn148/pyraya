# PyRaya Semantic Theme Tokens — Design Spec (Phase 1)

- **Date:** 2026-12-24
- **Status:** Agreed in-conversation 2026-12-24. Two-phase direction agreed
  with the maintainer: Phase 1 introduces the semantic token bundle and wires
  the auto-segmentation toggle to it (this spec); Phase 2 remaps the existing
  individual tokens onto role-based hues (direction only, section 7 — its own
  design round).
- **Target version:** Unreleased (lands on `feat/proofread`; the version bump
  is a release-time `ver:` step — timing is the maintainer's call)

## 1. Summary

Introduce a Bootstrap-style **semantic token bundle** on `ThemeTokens` — six
roles, each with a foreground and a background colour, defined for both stops
— and re-express the auto-segmentation toggle's three hard-coded colours as
role reads plus one component token. The bundle is the seed of the scheme
homogenization agreed for Phase 2 (section 7); Phase 1 changes the toggle's
render by design (one flagged delta, section 3.3) and nothing else.

## 2. The bundle (theme.py)

Two new frozen dataclasses, internal like `ProofreadTokens` (no new
`pyraya/__init__.py` export, no new `__all__` entry):

- **`SemanticRole`** — `foreground: QColor` (the role's accent ink: usable as
  a solid fill and as text on a plain surface) and `background: QColor` (the
  role's subtle surface tint).
- **`SemanticTokens`** — six role fields: `primary`, `secondary`, `success`,
  `info`, `warning`, `danger`.

`ThemeTokens` gains one field `semantic: SemanticTokens`, appended after
`proofread` (the bundle order reads: editor colours, tiers, surfaces,
proofread, semantic). `resolveTheme` is unchanged — the bundle rides the
stop as-is; per-paint resolution via `resolveTheme(self.palette())` gives
every consumer palette-swap tracking for free.

**Role semantics.** The dark stop flips each role's foreground lighter and
deepens its background, Bootstrap-style. Foregrounds are mid-lightness inks
that read on their own stop's surfaces; backgrounds are subtle washes, never
text carriers.

## 3. Values (first guesses, house-tunable by one table edit)

Seeded from hues the package already paints, so Phase 1's only rewired
consumer (the toggle) lands at ~zero delta except where flagged:

| Role      | Light fg  | Light bg  | Dark fg   | Dark bg   |
|-----------|-----------|-----------|-----------|-----------|
| primary   | #3B82F6   | #DBEAFE   | #60A5FA\* | #172554   |
| secondary | #9CA3AF   | #F3F4F6   | #9CA3AF   | #1F2937   |
| success   | #4F9D4F   | #DCFCE7   | #4ADE80   | #052E16   |
| info      | #0891B2   | #CFFAFE   | #22D3EE   | #164E63   |
| warning   | #E88A1A   | #FEF3C7   | #FB923C   | #451A03   |
| danger    | #C43B3B   | #FEE2E2   | #F87171   | #450A0A   |

### 3.1 The one flagged delta

Today's ON track is #3B82F6 in both themes. Dark primary fg #60A5FA (the
package's dark-blue family) lightens the dark-mode track slightly — chosen
so the palette flips per stop like Bootstrap's. A strict-zero alternative
(#3B82F6 in both stops) was offered and declined; the maintainer accepted
the flip. Secondary fg stays #9CA3AF in both stops for the same zero-delta
reason (the package's dark greys already live at #9CA3AF).

### 3.2 Seeding rationale

The Phase 2 remap will re-derive each individual token against this table:

- primary = the toggle's historic ON hue and the light region tint's hue
  family;
- success = the light stop's marker-green family, dark = its tier-green
  family;
- warning = the amber rules' family, dark = its tier-orange family;
- danger = the light stop's marker-red family, dark = its tier-red and
  underline family;
- secondary = the gutter-text grey the toggle's OFF track already uses;
- info = the one hue with no existing home, taken as a cyan family distinct
  from primary blue.

### 3.3 No alpha is defined in Phase 1

The alpha-tinted tokens (`regionTint`, the three `tiers`, `undefinedWord`)
stay individual until Phase 2, which derives them from role hues as alpha
copies — the existing pattern in `_SuggestionPill._fillColour`
(`QColor(r, g, b, alpha)` builds a copy; a frozen dataclass sharing the same
`QColor` reference would leak a mutation into the role).

## 4. Toggle wiring (segment_dialog.py)

`ToggleSwitch.paintEvent` resolves `resolveTheme(self.palette())` per paint
(the module's existing per-paint token pattern) and reads:

- track ON → `semantic.primary.foreground`;
- track OFF → `semantic.secondary.foreground`;
- knob → `proofread.toggleKnob`.

The three module constants `_TOGGLE_ON` / `_TOGGLE_OFF` / `_TOGGLE_KNOB` die
with the wiring; the module's `QColor` import stays (the pill alpha-copy and
tier-colour helpers still use it). The module banner comment above the
constants ("first-guess colours kept as module-level constants: outside the
Phase 2 token bundle") is replaced by the token reads.

**The knob is a component token, not a role.** New field
`ProofreadTokens.toggleKnob` (#FFFFFF both stops), fitting the bundle's
existing component-surface pattern — `previewBackground` stays white in both
stops for the same reason (editable paper stays white; a knob is the same
class of surface). Bootstrap's `light`/`dark` contextual roles were
considered and declined: the semantic set stays true roles.

The toggle gains palette-swap tracking it did not have before (the
constants were stop-blind): a stop change repaints the track at the new
stop's role hues on the next repaint, via the existing per-paint pattern.

## 5. Tests

`tests/test_theme.py`:

- exact-value pins for all 24 role colours, per stop (matching the suite's
  existing byte-exact style);
- relational pins — light stop: each role's fg lightness < bg lightness;
  dark stop: fg > bg (the `lightnessF()` pattern the suite already uses);
- the `toggleKnob` pin (#FFFFFF both stops).

`tests/test_segment_dialog.py`:

- a source-scan pin that `segment_dialog.py` carries **no `QColor(` call
  literals** — extends the module's existing engine-ban scan and enforces
  the theme contract (the colourless `QColor` type references in signatures
  are not literals; the scan targets constructor calls);
- a toggle pixel pin — the painted track/knob inks at the light stop
  (grab/paint read-back, matching the suite's pixel-pin style);
- a palette-follow pin — a dark-stop repaint shifts the track toward the
  dark primary hue (exact hex is allowed here: the track is
  platform-independent, unlike Urdu ink).

Baseline stays 557 passed / 5 skipped plus the new pins; `ruff check` and
`pyrefly check` clean.

## 6. Docs

- **AGENTS.md**: theming bullet — the semantic bundle, its six roles, the
  fg/bg contract, the dark-stop flip, and the toggle's role reads;
  repo-layout `theme.py` line — the bundle; eleventh-suite bullet — the new
  pins.
- **README.md**: untouched — the bundle is an internal surface (no export,
  no host-facing name).
- **CHANGELOG.md**: deferred to the release-time `ver:` step (house cadence).

## 7. Phase 2 — direction only (pinned here so the seed table is not read as final)

Remapping the existing individual tokens onto role-based hues is the next
round; this spec fixes no values for it and no code for it. Its open
questions, for its own design round:

- **The exception list.** The maintainer's "exceptions are only there for
  few" — the few are still to be named (candidates: the paper white, the
  knob, the greyed context ink, possibly the syntax ink rules).
- **Alias-vs-direct-read depth.** Two approaches were weighed and deferred:
  (A) legacy fields survive as names but are built from the role values at
  stop construction (small blast radius, old names stand); (B) mapped legacy
  fields die and consumers read `semantic.<role>.*` directly at paint sites
  (role-first code, rewrites across ~5 test suites). The two-phase decision
  implies Phase 1 = A-lite (only the toggle is rewired); Phase 2 picks the
  depth.
- **Value convergence.** The "Converge values" decision (agreed 2026-12-24)
  stands: mapped colours shift to role hues, byte-identical pins are
  rewritten, and AGENTS.md's "historic palette, retuned in place" wording
  changes with them.
- **Alpha-tint derivation.** `regionTint` / `tiers` / `undefinedWord` derive
  from role hues as alpha copies (never in-place mutation of a shared
  `QColor`).
- **Public constants.** `SpellCheckUnderlineColor` and `RegionColors` read
  from `LightStop`; convergence changes their values — the `!`-marker and
  `BREAKING CHANGE:`-footer question at commit time is the maintainer's.

## 8. Commit plan

Implementation (`feat` scope per house style: theme surface + toggle wiring
+ tests) then a separate `docs:` commit (AGENTS.md), matching the recent
rounds' split. No `!` marker in Phase 1 — the bundle is internal (no
exported name changes); the public-constant question belongs to Phase 2.
