# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

This file records changes starting from the baseline version `0.1.0a8` onward;
earlier releases (`0.1.0a1` through `0.1.0a7`) are all incorporated
into this release version.

## [Unreleased]

## [0.1.0a26] - 2026-12-31

### Added

- Document JSON serialization — `PyRaya.toJson()` / `PyRaya.setJson(data)`:
  save and restore a document's text together with its complete region
  tagging as a version-1 JSON envelope, so hosts can preserve region
  information across saves. `toJson` is view-only; `setJson` validates the
  whole snapshot before touching the document (a non-`str` raises
  `TypeError`, malformed content raises `ValueError` and leaves the
  document untouched), replaces the text, writes an explicit region tag
  over every span, and loads as a pristine document (empty undo stack, not
  modified).
- Host-facing spell-check error list — `PyRaya.errorRuns()` lazily yields
  the `(start, end)` offsets of unknown-word runs in document order (the
  same scope as the "Proofread document" sweep; empty while spell check is
  off or the engine is unavailable), and `errorRunsInvalidated()` is a
  coarse invalidation hint fired whenever the list may have changed —
  edits, undo/redo, the spell-check toggle, dictionary mutations including
  direct `localDictionary()` writes — even when the list itself is
  unchanged. The widget caches no list and never moves the cursor; walking,
  indexing, and debouncing are the host's job.
- Visible-whitespace toggle — `PyRaya.setShowWhitespace(bool)` /
  `isShowWhitespace()` (on by default) and the change-only
  `whitespaceChanged(bool)` signal expose the document's
  `ShowTabsAndSpaces` option to the host. The toggle is view-only: no undo
  step, modified flag, revision bump, or other signal. The demo flips it
  with `F7`.
- Demo: `F3` / `F4` jump to the previous / next spell-check error — a
  small sample host for the `errorRuns()` API: each press walks the list
  lazily from the cursor, wraps around at the document ends, scrolls to
  the landing cursor, and prints the error's bounds and text to stdout.
- Demo: Save / Load buttons at the right end of the bottom row persist and
  restore the document as a JSON file (through `toJson` / `setJson`), with
  a failed write or an unreadable / malformed file reported in a message
  box.

### Changed

- The proofread dialog now follows the editor cursor: the cursor rests
  collapsed at the shown phrase's start and scrolls into view as Prev/Next
  and Accept Phrase move between phrases. Closing the dialog leaves the
  cursor on the phrase being reviewed, and commits never move it — the
  cursor is mapped through the applied changes, so it stays at the edited
  phrase's start. The Original Text label carries the phrase's one-based
  row:column (`Original Text [2:5]`), and the dialog emits a new
  `phraseShown(int)` signal whenever a phrase is shown.
- The demo application lives in the private `pyraya._demo` module:
  importing `pyraya` no longer defines or loads the demo (`main()`
  imports it lazily), and `python -m pyraya` now runs the demo alongside
  the unchanged `pyraya` console script. No public API change.
- An armed boundary marker now highlights itself by painting its glyph in
  the primary role's colour (resolved per paint), instead of drawing a
  separate triangle badge above it; the glyph reverts to its normal
  colour as soon as the marker is disarmed.
- While moving a word boundary, Enter (or Return) now keeps the moved
  position and ends the gesture instead of accepting the phrase and
  advancing to the next one; Esc ends the gesture as before.

## [0.1.0a25] - 2026-12-29

### Added

- Public line-wrap toggle: `PyRaya.setLineWrapEnabled(bool)` and
  `isLineWrapEnabled()` — a boolean facade over `setLineWrapMode` /
  `lineWrapMode` for wiring a "Word Wrap" menu item or toolbar button.
  Turning wrap off routes through the `setLineWrapMode` override, so it
  inherits the wide `NoWrap` line-box sync and the RTL-start scroll anchor.
- `PyRaya.lineWrapChanged(bool)` — a change-only signal emitted from the
  `setLineWrapMode` chokepoint, so it reports every path that flips the mode
  (the raw enum, `setLineWrapEnabled`, or a host shortcut). Hosts connect it
  to keep their wrap toggle in sync; Qt exposes no wrap-change signal of its
  own.
- Left-click commits a roman-input suggestion row: clicking a visible row
  commits that row — the clicked word, not the highlighted one — with the
  bare Enter semantics (no separator), the `+ Learn` row included. The click
  is hit-tested against the list's live geometry, so a scrolled, truncated,
  or flipped list commits the row actually rendered at the press point; the
  press is consumed (the document never sees it and the matching release is
  inert), while the overlay stays mouse-transparent and every other press —
  the word/line-edit area, the gap, anywhere outside the list, the right
  button — passes through unchanged.

### Fixed

- Under `NoWrap`, right-aligned and center-aligned overflowing text is no
  longer crammed left of the document origin. Qt computes text alignment
  inside the document layout's private line-box width, which it keeps at the
  viewport width — so a line wider than the viewport (natural under `NoWrap`)
  landed at a negative offset. PyRaya now widens that line box to
  `max(viewport, widest natural line + 2 × margin)` whenever `NoWrap` is
  active, keeping every alignment inside the document. The widening runs
  through a guarded bridge to the layout's private `setTextWidth` / `textWidth`
  accessors (resolved once at runtime, 64-bit only) and degrades gracefully to
  stock `QPlainTextEdit` behaviour when the symbols are unavailable. The sync
  is view/layout-only — no edit, undo step, modified flag, document revision
  bump, or `regionsChanged`.
- Turning `NoWrap` on now anchors the view to the RTL start — the right side —
  instead of snapping to the end of the text. Qt re-lays the document out and
  keeps the caret visible, so with the caret at the text end (the RTL left
  edge) the wide line scrolled its left side into view and the mirrored
  horizontal scrollbar rested at its maximum. PyRaya now parks the scrollbar at
  its minimum when `NoWrap` is entered, so the first characters (the right
  side) are on screen and the thumb sits all the way to the right. View-only —
  a scrollbar position never edits, re-highlights, or signals the document.
- The roman-input overlay's suggestion list no longer loses rows or collapses
  to zero height. The overlay's size hint budgeted the line edit at its size
  hint, but the layout allocates the line edit its *minimum* size hint, which
  can exceed the size hint (a style/font quirk); the resulting 1-px deficit
  starved the list, and the row quantisation then dropped a whole row — or,
  for a single-row list, hid it entirely. The overlay now budgets the line
  edit at the height the layout actually allocates it, so the list keeps its
  whole rows.

### Changed

- The proofread dialog is now **non-modal**: the host application keeps
  working while it is open (the on-screen keyboard stays usable), while
  `PyRaya` itself is disabled so no interaction reaches the editor, and its
  pre-open enabled state is restored when the dialog closes. The dialog is
  parented to the editor's parent (a sibling), so disabling `PyRaya` does not
  disable it, and it takes the editor font via a new optional `editorFont`
  constructor parameter. A second open while one is active is a no-op.
- The proofread dialog's suggestion row scrolls horizontally when the pills
  overflow, so changing them never changes the dialog's width or height (the
  scrollbar's extent is reserved in the row's height), and its label carries
  the live pill count — "Suggestions (N):".
- The roman-input suggestion list now always offers its trailing `+ [..]`
  learn row for a non-empty typed word when the engine is available — the
  exact-match (tier-0) filter is gone, so a word with an exact match keeps
  its learn row after the suggestions.

## [0.1.0a24] - 2026-12-28

### Fixed

- Whole-document replacement (`setPlainText` / `clear`) now dismisses an active
  or view-suspended roman-input overlay, drops its cached anchor/word state,
  resets the overlay's line-edit text and suggestion rows, and returns focus to
  the editor. Previously the `_replacingText` guard swallowed the replacement
  signals and left the stale overlay visible with focus in `RomanLineEdit`;
  typing and committing could then write the old word into the new document at
  the previous offsets.

## [0.1.0a23] - 2026-12-28

### Added

- `PyRaya.proofreadDocument()` — a public, `@Slot()`-decorated entry point to
  the document-level proofread flow, so a host can open the proofread dialog
  from its own toolbar button, menu item, or shortcut instead of only the
  right-click menu. Gated to spell check on and `hasErrors` True (no errors,
  no dialog), which also skips the whole-document candidate scan on a clean
  document; the word-level trigger stays in the context menu.

## [0.1.0a22] - 2026-12-28

### Fixed

- Current-line highlight heap corruption during document replacement: the
  wash slot now skips the replacement window (the `_replacingText` guard
  `_syncOverlay` already carries), and `setPlainText` / `clear` re-arm it
  once the new document settles. `clear` is overridden to arm the guard
  itself, since `QPlainTextEdit::clear` bypasses `setPlainText`.

## [0.1.0a21] - 2026-12-28

### Added

- Design-time editor styles selected by the exported `EditorStyle` enum:
  `Plain` (the default — the existing simple themed implementation) and
  `Notebook`. Select with `setEditorStyle(...)` and read with
  `editorStyle()` — named to avoid colliding with `QWidget.style()` and
  `QWidget.setStyle(QStyle)`. `Notebook` paints the parchment tiles
  (`parchment-light.jpeg` / `parchment-dark.jpeg`, shipped in the package)
  across the viewport and gutter, flat page colour when a stop names no
  texture, one 1 px rule per visual line (wrapped lines included) aligned
  exactly across the viewport and the gutter on one shared baseline,
  notebook primary ink on the highlighter's primary rule, and — only with
  the gutter shown — the gutter border as the vertical margin rule. Styles
  are fixed at design time and not runtime-configurable; the light/dark
  stop follows the palette. Switching styles is view-only (no undo step,
  modified flag or `regionsChanged`); a no-op call changes nothing.
- Current-line highlight: the caret's visual line is washed with a fixed
  translucent fill — warm amber `rgba(218, 195, 155, 0.25)` on the light
  stop, warm sepia `rgba(234, 218, 192, 0.07)` on the dark one — painted
  full-width beneath the glyphs across every editor style, as Qt's own
  full-width extra selection. View-only: no document edit, undo step,
  modified flag, or signal; the colour is a fixed per-stop token with no
  runtime setter.
- Region background wash on/off switch: `setRegionWashEnabled(bool)` /
  `isRegionWashEnabled()` (on by default) and the change-only
  `regionWashChanged(bool)` signal. Turning the wash off clears the painted
  region backgrounds while preserving foreground inks, underlines, and all
  stored region tags; turning it on repaints the current tints. The switch
  is view-only (no undo step, modified flag, revision bump, or
  `regionsChanged`) and independent of `setRegionColor`, palette changes,
  and editor styles.
- The demo application cycles through the fixed editor styles with
  `Ctrl+T` (`Plain` → `Notebook` → `Plain`), toggles the region background
  wash with `Ctrl+W`, and toggles word wrap with `F6`.

## [0.1.0a20] - 2026-12-26

### Added

- The proofread dialog's segmentation is now manually adjustable:
  Ctrl+left-click a suggested-space marker that is on to arm it (a
  badge appears above it), then Left/Right shift the word boundary
  one character per press in the direction you see it. A word never
  collapses to zero characters. Each step reverts earlier
  corrections, re-derives the unknown list, and clears the phrase's
  acceptance — a boundary move is an edit.
- The dialog carries explicit segmentation ops: **Revert** (replacing
  Reset Phrase) re-seeds the phrase from its original text, honouring
  the auto-segmentation switch, and discards corrections; **Clear**
  removes all suggested spaces — merging the words they separated —
  while keeping corrections; **Re-segment** clears first and then
  re-runs the engine over the corrected text, so every suggested space
  is new. The preview panel's border reports the phrase's state (plain,
  amber while in progress, green once accepted), and the navigation
  counter shows how many phrases are accepted.
- Known words are editable: double-click one in the preview to make it
  the review target — the suggestion pills, Word-revert, and Learn all
  operate on it — and a translucent tint marks the current review
  target over its run.
- Learn Word in the proofread dialog now advances to the next unknown
  word in the phrase (the box reseeds with it); on the last unknown word
  it stays put with the learned text in the box. A refused learn still
  changes nothing.
- The "Proofread word" trigger now commits through "Accept Phrase": the
  dialog closes Accepted and the reviewed change is written to the
  document through the unchanged commit path. "Commit" stays
  disabled for this trigger — over a single phrase it is the redundant
  path.

### Fixed

- A word learned while the proofread dialog is open now reaches the
  segmentation: a phrase's token structure re-derives from the live
  dictionary when an unaccepted phrase is entered and on Revert —
  instead of keeping the load-time snapshot.
- "Commit" now enables as soon as a phrase is accepted — even an
  unchanged one — instead of only while some output differs from its
  original, so accepting a word no longer leaves the button disabled (it
  read as broken). No-op accepts (input == output) are absorbed silently
  at commit, so only real changes reach the document.

### Changed

- The dialog's state model is now a working copy: the phrase renders and
  the spell checker reads `workingWords` — seeded from the original
  verbatim, with corrections applied over it — and the unknown word list
  derives from it, re-deriving only on a segmentation change (a
  corrected word stays reachable until then through Word-revert and the
  known-word double-click). Acceptance is outcome-based: an accepted
  phrase loses its acceptance only when an edit changes the phrase's
  outcome (a no-op edit leaves it standing); Revert and a boundary move
  clear it unconditionally.
- The auto-segmentation switch is now a landing-time preference:
  flipping it mid-edit records intent only — nothing on screen changes —
  and it is read when an unaccepted phrase is entered and by Revert.
- The controls are regrouped around what they act on — Revert and the
  switch beside the Original field, Clear and Re-segment on the Preview
  row, Cancel and Commit in the footer — the space legend now reads
  Original,/On,/Off, and the commit button is now labelled "Commit" and
  mirrors the accepted count ("Commit (N)" while N phrases are accepted,
  "Commit" at rest) instead of the static "Commit All". The count is the
  same one the navigation counter reports.

## [0.1.0a19] - 2026-12-25

### Fixed

- The `hasErrors` flag no longer goes stale after a proofread commit or a
  learned word: both recompute it from a document-wide candidate scan, so
  the "Proofread document" entry stays offered while an unknown word
  survives in an untouched block, and learning the last unknown word now
  clears it.

## [0.1.0a18] - 2026-12-25

### Added

- One canonical editor `QFont` per widget: `PyRaya.setFont(font)` validates
  the font and propagates an accepted font through the document, the
  roman-input overlay (`RomanLineEdit` and `SuggestionList`, with fresh
  metrics and re-placement), the built-in learn-word dialog and the
  proofreading dialog (at creation and while open — a host-installed
  `setAddWordHandler` dialog is host-owned and never receives propagation),
  and the gutter when it has no override. A seeded overlay recomputes its
  four-character width baseline. Rejected
  fonts leave all state untouched and return `False`; an accepted font
  returns `True`. The call is documented as a deliberate heavy propagating
  operation, and font changes remain view/layout-only (no document edit,
  undo step, modified flag, revision bump, region-tag change, or
  `regionsChanged`).
- Proofreading: `ProofreadDialog` (exported from `pyraya`) resolves
  unknown words one phrase at a time or across the whole document. "Proofread
  word" and "Proofread document" in the context menu open the same dialog over
  candidate spans. The dialog is a pure text transformer: it takes the
  candidate phrases — never document positions — and answers `results()` with
  one output per input phrase, in the same order. An accepted phrase renders
  its reviewed text; a skipped phrase, or one accepted without changes, comes
  back verbatim, so only phrases you actually changed reach the document.
  Each phrase is reviewed in two steps: segmentation (an auto-segmentation
  toggle switch applies the engine's suggested spaces at once and clicking a
  marker toggles a single one — segmentation only inserts, never removes) and
  dictionary-based word correction (the Word pill, suggestion pills via
  `RomanInputEngine.suggestArabicTiers`, and a Manual Edit box seeded with the
  word; "+ Learn Word" teaches the word straight to the dictionary and
  substitutes it into the phrase). "Accept Phrase" fixes the current phrase and
  moves on, "Reset Phrase" restores it, and Prev/Next stop at the ends.
  "Commit All" enables only while at least one accepted phrase differs from
  its original, then maps the results back onto the candidate spans and writes
  the differences right-to-left in one edit block (one logical undo), keeping
  the stored region tags; Cancel leaves the document untouched. Engine access
  runs through `EngineProofreadHost` (any `ProofreadHost` implementation
  works). The editor's roman-input overlay stays inert while the dialog
  cascade is open, so a learn commit's re-highlight never activates it over
  the word the menu parked the cursor on.
- `PyRaya.hasErrors`: a read-only declarative Qt `Property(bool)` with a
  `hasErrorsChanged(bool)` notify signal. The highlighter raises it when it
  underlines an unknown word; a proofread commit clears it before writing
  (re-raising it if unknowns survive), and a document sweep with no
  candidates clears it.
- Keyword-only constructor parameters `PyRaya(..., font=..., gutterFont=...)`
  apply a host editor font once through the same path (no default-then-host
  double application) and optionally set a gutter override at construction.
- The demo window (`uv run pyraya`) stacks the editor above a bottom row of
  three font buttons (`Arial 12`, `Jalebi Mono 14`, `Calibri 10`): each
  click calls `PyRaya.setFont` with its font, so the dynamic font path —
  reflow, overlay metrics and placement, gutter — can be exercised live.

### Changed

- The gutter now follows the editor font by default: with no override, an
  editor font change updates the gutter's paint font, width, and margins,
  and a hidden `GutterArea` receives the current effective font when
  re-enabled. `setGutterFont` accepts `QFont | None`, rejects invalid or
  uninstalled fonts through the same validation gate as `setFont` (returning
  `True` when accepted, `False` without changing state), stores a copy of an
  override, and treats `None` as clearing it; `gutterFont()` returns the
  effective font (the override or the editor font). An editor font change
  leaves an overridden gutter's font and width untouched; an override set
  while the gutter is disabled is stored and applied when enabled.
- A `FontChange` event arriving from outside `PyRaya.setFont` (for example a
  stylesheet or Qt internals) now logs a warning pointing to
  `PyRaya.setFont(...)`; it performs no corrective propagation. Parent-widget
  and application font changes do not propagate into PyRaya.
- `romanalfaz` upgraded 0.2.0a1 → 0.3.0a4. The 0.3.x line reworks
  segmentation and suggestions: `RomanAlfaz.segmentWords(phrase,
  maxSegmentLength=None)` inserts only missing spaces, preserving every
  original code point, and returns `None` when there is nothing to insert;
  `suggest` / `getExactMatches` / `getBestMatch` take a `script` argument
  with a `Script` enum (`ROMAN` / `ARABIC`), the arabic pathway looking up
  the normalized arabic dictionary directly and ordering frequency-tied
  candidates by Urdu alphabetical collation instead of Unicode code point,
  so tied candidates read alphabetically in the overlay list and the
  proofreading dialog. `RomanInputEngine.segmentPhrase` and the new
  `RomanInputEngine.suggestArabicTiers` wrap the two surfaces, and PyRaya's
  proofreading dialog consumes both. The engine constructs `RomanAlfaz`
  with `includeBuiltIn=False`, so the bundled `UrduWords5k.sym` baseline
  never seeds the index and PyRaya's engine stays qamoos-only (pinned by
  `testEngineSeedsNoBundledBaseline`). The upgrade also brings a
  precompiled default index (faster cold start, silent fallback to a
  rebuild), memoized `suggest()` hot paths, per-vocabulary mutation deltas
  instead of full recompiles, and a positive-integer frequency fence at
  `Vocabulary` construction (`qamoos.sym` is fence-clean).
- The context menu's "Add to dictionary" entry now shares the candidate
  gate of the word-level proofread entries: it appears only while spell
  check is enabled, the engine is available, and the cursor rests on an
  unknown word (previously it appeared for any unknown word, regardless of
  the spell-check flag). It opens the learn dialog (the built-in
  `AddWordDialog` or a host-installed handler), as does the overlay's
  `+ [..]` row; the proofreading dialog's Learn action adds straight to
  the dictionary.
- Theming converged onto a six-role semantic-token bundle: each stop now
  defines `primary`, `secondary`, `success`, `info`, `warning`, and `danger`
  roles, every one a `foreground` accent ink plus a `background` surface tint
  (the dark stop flips each foreground lighter and deepens its background;
  `secondary`'s foreground is the zero-delta exception, `#9CA3AF` in both
  stops). The suggestion panel's `listBackground` / `listText` tokens are
  gone — the panel reads the palette's own `Base` / `Text` at paint time —
  and a `rowTintAlpha` knob (30 in both stops) drives the tier tints; the
  tier tints, the three gap markers, the spell-check underline, and the
  dialog's paint sites read the role foregrounds directly. The exported
  `SpellCheckUnderlineColor` keeps its import path but re-sources from the
  historic firebrick `#B22222` to the danger role's foreground `#C43B3B`
  (light stop).

### Fixed

- A fresh `PyRaya()` no longer starts with its document marked modified: the
  initial alignment merge is performed with document signals blocked and the
  modified flag cleared, so host dirty-tracking starts from a clean widget.
- The dark stop's punctuation rule ink lightens from `#2E6B2E` to `#4ADE80`
  (the Tailwind green-400 hue shared by the dark stop's other ink rules,
  equal to `semantic.success.foreground`), raising its contrast on dark
  surfaces; the light stop keeps `#2E6B2E`.

### Removed

- `PyRaya.setFontFamily` and `PyRaya.setFontSize` are removed in favour of
  `PyRaya.setFont(font)`. This is a breaking change for hosts that called
  either method; construct the desired `QFont` and call `setFont` (or pass
  `font=` at construction). `setFontFamily`'s boolean "installed" return is
  now `setFont`'s boolean acceptance result.

## [0.1.0a17] - 2026-12-08

### Changed

- The preferred font stack now leads with `Jalebi Mono`, followed by
  `Kawkab Mono`, `Mehr Nastaliq Web`, and `Jameel Noori Nastaleeq` (the
  default is the first installed entry, `Jalebi Mono`).
- The default highlighter no longer applies the diacritics rule to Arabic
  diacritical marks (U+064B–U+065F); the rule is disabled and the marks
  paint in the default ink. The `diacritics` token remains available in
  `ThemeTokens` for re-enabling.

## [0.1.0a16] - 2026-11-20

### Removed

- The widget no longer sets the Urdu (Pakistan) locale or enables the
  'locl' OpenType feature on the document font. Shaping language is a
  host-application concern: Qt derives the HarfBuzz language from the
  application's global `QLocale` default, which a widget locale does not
  affect, so neither setting produced the Urdu localized glyph forms.
  Hosts that need locale-specific glyphs (such as the URD `locl` digits)
  must set the global locale themselves. PyRaya now leaves it untouched.
  This is a breaking change for hosts that relied on the widget configuring
  it; the two settings-only tests were removed.

## [0.1.0a15] - 2026-11-16

### Added

- Selection enveloping (auto-wrap): pressing a trigger key over a selection
  whose two ends resolve to the same region kind envelops it with the
  matching bracket or quote pair — `( ) [ ] { }` each trigger with their
  own pair, `"` envelopes in " ", `'` in ' ' (the curly forms pass through
  as normal typing). Enveloping is restricted to same-kind selections
  (the `_selectionEndsShareKind` gate); a selection straddling a Native /
  RomanUrdu boundary does not envelope, and the trigger types as its plain
  character instead. The quote pairs are not BiDi-mirrored, so in a
  RomanUrdu region their opening and closing marks are swapped (the closing
  mark at the selection's start, the opening mark at its end), while
  mirrored pairs and every other region write the marks as listed. On by
  default (`setAutoWrapEnabled`); the active pair set is a
  runtime-configurable subset of the new fixed `WrapPairs` table
  (`pyraya.wrapping`, re-exported as `WrapPair` / `WrapPairs` /
  `DefaultWrapPairs`) via `setWrapPairs` — ten bracket pairs and five quote
  pairs, the five keyboard-reachable pairs enabled by default. The selection
  is never replaced — its text and character formats ride along — each mark
  is tagged with the region kind resolved at its own landing position, the
  write is one edit block (one logical undo step), and it emits no signal.
  Pinned in `tests/test_auto_wrap.py`.
- Line-number gutter: a host-configurable right-edge gutter
  (`setGutterEnabled`, `isGutterEnabled`), one number per document line
  in Eastern or Western digits (`DigitSet`), coloured by the theme stop
  (`gutterBackground`, `gutterText`, `gutterBorder`). The gutter is a
  `GutterArea` child widget (sibling of the viewport), reserves a right
  margin via `setViewportMargins`, and dynamically adjusts its width as
  the largest visible line number crosses powers of ten. The digit
  conversion reuses `regions.substituteText`; the gutter font is
  independent of the document font (`setGutterFont` / `gutterFont`), and
  the paint padding around the numbers is a `GutterArea`-only variable
  (`GutterArea.setGutterPadding` / `gutterPadding`, seeded 4 px, negative
  ignored) that insets the paint band on both sides of the centred
  numbers — paint-only, never part of the width formula (pinned by
  `tests/test_gutter.py`: `testGutterPaddingIsConfigurable`,
  `testGutterPaddingDoesNotShiftTheCentredNumbers`).
  Off by default; the demo toggles it with `Ctrl+L`.
- Urdu locale and the 'locl' OpenType localized-forms font feature: the
  widget is constructed with the Urdu (Pakistan) locale, and the document
  font enables the 'locl' feature through every font write — so HarfBuzz
  applies the Urdu letter forms to any font in the stack that carries the
  localized forms (a font without the feature ignores it). Pinned in
  `tests/test_pyraya.py` (`testUrduLocaleIsSet`,
  `testLoclFeatureIsSetOnTheDocumentFont`).

### Changed

- The preferred font stack now leads with `Kawkab Mono`, `Mehr Nastaliq
  Web`, and `Jameel Noori Nastaleeq` (the default is the first installed
  entry, `Kawkab Mono`).
- `romanalfaz >= 0.2.0a1`: a normalization-data release with no API
  change. `LIGATURE_MAP` in `urduspell` now covers the full Arabic
  presentation-form ligature set — 448 entries decompose to
  base-character sequences, 57 honorific/phrase ligatures map to `""`
  and are stripped, and 14 non-Urdu ligatures pass through untouched —
  and `URDU_VARIANT_MAP` folds bare U+0623/U+0625 to U+0627, so all
  eight U+FEF5–FEFC lam-alef ligatures normalize to lam-alef.

## [0.1.0a14] - 2026-11-11

### Added

- Palette-driven theming: every colour PyRaya paints — the highlighter's
  ink rules, the spell-check underline, the region tint, and the
  roman-input suggestion list's tier tints, selected-row emphasis, and
  panel — now lives in one module (`pyraya.theme`) as a frozen
  `ThemeTokens` bundle per stop (`LightStop`, `DarkStop`), resolved from
  the effective `QPalette` by `resolveTheme`. The stop is picked by the
  palette's `Base` role's lightness (below 0.5 the dark stop, at or above
  the light stop); only the suggestion panel's background is re-derived
  from the palette's own `Base`, so the opaque panel matches the document
  it floats over. A `setPalette` on the widget, or an application palette
  swap, repoints the document's ink, the region tint, the spell-check
  underline, and the suggestion panel — view-only, no document edit, no
  `regionsChanged`; a no-op retheme bumps neither the document's revision
  nor the undo stack. `LightStop` is the package's historic palette, so a
  light theme renders exactly as before; `DarkStop` is a first-guess dark
  palette, fine-tuned by one table edit. `setRegionColor` pins a kind's
  tint against a later theme change; host-installed highlighter rules
  (`setRules`, `addRule`) survive a theme change. No new exported names:
  `RegionColors` and `SpellCheckUnderlineColor` keep their import paths and
  light values. Pinned in `test_theme.py` (stop values, `TierCount`,
  `resolveTheme`) and `test_theming.py` (widget-level retheme, pin, host-
  rule survival, no-op retheme bumps nothing, dark-start construction,
  light/dark/light round trip).
- The demo (`uv run pyraya`) now uses the Fusion style and toggles the
  light and dark palettes with `Ctrl+D`.

## [0.1.0a13] - 2026-11-10

### Added

- `PyRaya.assistModeChanged(bool)`, `PyRaya.spellCheckChanged(bool)`, and
  `PyRaya.dictionaryChanged(vocabulary)`: the widget now reports its own
  state changes to its host instead of leaving it to poll. Assist mode
  announces every real flip — `setAssistEnabled`, `Ctrl+Space`, `Ctrl+Esc`
  in the document and on the overlay, the double-Esc tap, and
  `setRomanInputEnabled(True)` resetting the mode to on; the spell-check
  switch announces its new value; the dictionary signal carries the
  `Vocabulary` now in effect and fires from `setLocalDictionary` and from
  a learned word (before `wordAdded`). All three fire on an actual change
  only, so a host echoing a value back into the setter cannot loop, and
  each is local to the emitting widget: the dictionary is process-wide,
  but forwarding a change to other instances is the host's job.
- A roman-input commit whose word is the one already standing under the
  overlay no longer rewrites it: the word is left exactly as it is — same
  text, same tags — the cursor moves to its end, and only the typed
  separator is written (a bare commit — Enter, Ctrl+Up/Down — writes
  nothing at all: no undo step, no modification flag, no
  `regionsChanged`). Re-committing an existing word is the normal
  "learn the word that is already here" path, and rewriting the word over
  itself cost two undo steps and dirtied the document for no visible
  change. The comparison covers the word only, so a separator commit
  still lands — one undo step, beside the document's own whitespace — and
  a commit whose word differs from the span replaces it as before.
- `PyRaya.setLocalDictionary(vocabulary)`: install a host's persisted
  dictionary in one pass. A `romanalfaz` Vocabulary recompiles the whole
  lookup index on every mutation once it is attached, so the previous
  natural host loop — `for word, count in stored.items():
  localDictionary().add(...)` — paid a full rebuild per word (~0.2 s each;
  66 stored words froze a host's first file open for ~12 s). Build or
  `Vocabulary.load` the dictionary standalone, then hand it over: the
  shared holder swaps it and discards the cached engine, so the next lookup
  attaches the whole vocabulary at a constant cost, independent of its
  word count. The swap is application-wide and replaces rather than
  merges; every widget sees it through `localDictionary()` (which now reads
  the holder dynamically instead of a construction-time cached reference),
  and the calling widget is re-highlighted so its spell-check underlines
  follow immediately.

## [0.1.0a12] - 2026-11-10

### Fixed

- The context menu now describes what was right-clicked. The menu resolves
  the "Add to dictionary" candidate, the region actions and the selection
  state from the document cursor, and Qt never moves the cursor on a
  right-click, so the menu reported wherever the cursor had last been left.
  A context-menu request now places the cursor at the clicked point first —
  Windows pattern: a click inside the selection keeps the selection and the
  cursor, any other click collapses the selection and moves the cursor.
- A right-click no longer re-opens the roman-input overlay over the cursor's
  word: only a left-button release reconciles the overlay now.
- Cancelling the learn dialog from the `+ [..]` row no longer replaces the
  Arabic word under the cursor with the typed roman. A cancel is now no
  edit at all: the word stays, no separator is written, the word is not
  re-tagged, no undo step is added, and no signal fires — the overlay is
  dismissed exactly like a plain Esc.
- The shipped qamoos dictionary counts are corrected: `ملیں` is re-ranked
  from 998 to 3998, and the misspelling `شائد` (26) is merged into the
  correct spelling `شاید` (3387 → 3413). The misspelling `شائد` is no
  longer a known word, so it now gets the spell-check underline and the
  Add-to-dictionary action, and the frequency ranks of `ملیں` and `شاید`
  shift, which can change suggestion ordering and learn behavior for
  these words.

### Changed

- Cancelling the `+ [..]` row at a bare cursor no longer commits the typed
  roman. The suggestion overlay produces Arabic only; the typed roman is
  discarded with the overlay, as it already was on a plain Esc. Hosts that
  relied on the roman-as-is fallback should type roman with the feature
  off (`setRomanInputEnabled(False)`) or in a `Native` region instead.

## [0.1.0a11] - 2026-11-04

### Changed

- `romanalfaz >= 0.1.0a12`: a surface release — copyright-header and
  docstring reformatting, a comment moved inside `LIGATURE_MAP`, an
  explicit `strict=False` on a `zip` call, and `raise ... from e`
  exception chaining; no API or behavioural change (every fact
  documented for a11 holds).
- `[build-system] requires` raised from `uv_build>=0.12.6,<0.13.0` to
  `uv_build>=0.13.7,<0.14.0`, matching romanalfaz 0.1.0a12's own
  build pin.

## [0.1.0a10] - 2026-11-04

### Changed

- Python 3.13: `requires-python = ">=3.13"`, pinned interpreter 3.13, ruff
  `target-version = "py313"`, pyrefly `python-version = "3.13"`.
- `romanalfaz >= 0.1.0a11`: the engine pins `DistanceAlgorithm.DAMERAU_OSA_FAST`
  via `symspellpy[editdistpy]` (symspellpy >= 6.10.1); no API change.
- PySide6 6.12.0: the floor is raised from `>=6.11.2` to `>=6.12.0`. The
  offscreen suite, the latency harness, `ruff`, and `pyrefly` all pass on
  6.12.0; the 6.11.2 `QDialogButtonBox` wiring gotcha (the explicit handler
  is load-bearing) was re-verified on 6.12.0 and is unchanged.
- `pyside6` metapackage → `pyside6-essentials`: the direct dependency is now
  `pyside6-essentials>=6.12.0` instead of `pyside6>=6.12.0`. pyraya imports
  only `PySide6.QtCore`, `PySide6.QtGui`, and `PySide6.QtWidgets`, all of
  which `pyside6-essentials` provides (byte-identical `PySide6/__init__.py`
  and `.pyi` stubs, and the `.pyd` binaries), so the metapackage's
  transitive `pyside6-webengine` (Windows wheel ~250 MB), `pyside6-pdf`
  (~9 MB), and `pyside6-addons` (~90 MB) no longer install. The offscreen
  suite, the latency harness, `ruff`, and `pyrefly` all pass with
  essentials alone.

### Removed

- `pydantic` dependency: declared in the initial skeleton but never imported;
  re-add it when the roadmap work that reserved it lands.

## [0.1.0a9] - 2026-11-03

### Added

- Learn-word feature: one application-wide shared `Vocabulary` and `RomanAlfaz`
  engine borrowed by every `PyRaya` widget (`localDictionary()`,
  `romanEngine()`), `learnRomanWord` with mappability pre-validation, the
  `wordAdded` signal, a `setAddWordHandler` host hook, the built-in
  `AddWordDialog` with live mappability feedback, a right-click "Add to
  dictionary" action over unknown RomanUrdu words, and a `+ [word]` learn row
  for typed words with no exact match.
- Region-scoped 1:1 character substitution: `RegionSubstitutions` with
  `substituteChar` / `substituteText` maps typed Latin punctuation (full stop,
  comma, question mark, semicolon) and ASCII digits to their Eastern
  Arabic-Indic / Arabic-script forms in `RomanUrdu` regions; `Native` regions
  pass characters through unchanged.
- Overlay input cap: the typed word is capped at the collective vocabulary's
  longest word plus search depth and margin, read fresh from the
  `maxRomanWordLength` statistic on every suggestion call.
- `PyRaya.wordRuns()` and the module-level `wordRuns(text)`: a whole-text
  word-run walk sharing the point-query scan, so the point query and the
  whole-text walk cannot diverge.
- Double-tap Esc turns assist mode off; a single plain Esc only dismisses the
  overlay.
- Ctrl+Up / Ctrl+Down commit-and-navigate on the active overlay: commits the
  selected word bare and moves the document cursor one line up or down.

### Changed

- Commit semantics: a plain Enter commits the word without a newline (the
  resync is suppressed); Ctrl+Enter commits the word plus a newline.
- Esc split: a plain Esc dismisses the active overlay only (assist stays on);
  Ctrl+Esc turns assist mode off, from the overlay or the document.
- The roman engine's default Vocabulary is the bundled `qamoos.sym`, replacing
  the bundled `UrduWords5k.sym`.
- All `PyRaya` widgets borrow one shared engine and one shared `Vocabulary`:
  a single `Vocabulary.add` triggers exactly one `recompileLookup` regardless
  of widget count, and the dictionary cold load happens at most once per
  process.
- The Urdu word class is derived from Unicode general categories over
  `ArabicScriptRanges` (`ArabicScriptWordChars`, `ArabicScriptSeparators`)
  instead of a hand-maintained list; the default ink rule is built from the
  same ranges, and presentation forms and the Arabic supplement are covered.
- The `+ [word]` learn-row label elides input above 8 characters.
- The RomanUrdu region tint is recoloured to a faint blue.
- `romanalfaz` upgraded 0.1.0a7 → 0.1.0a10: a9 is a performance release; a10
  adds the `minRomanWordLength` / `maxRomanWordLength` vocabulary statistics.

### Fixed

- `AddWordDialog`'s button handler takes `QDialogButtonBox.clicked`'s single
  `button` argument.
- The `+ Learn` dialog seeds its field with the word under the cursor.
- The spell-check pass is routed through `wordRuns`.

## [0.1.0a8] - 2026-10-23

### Added

- Region model re-derivation (public API break): regions now record *intent*
  instead of appearance — region kinds are stored as a custom integer
  property (`RegionKindProperty`) on the document's character formats and
  resolved in two steps: a stored tag wins, untagged characters take the
  widget's read-only seed kind (`SeedRegionKind`, `seedRegionKind()`). New
  public surface: `seedRegionKind()`, the `regionsChanged` signal, and the
  per-widget, view-only region palette (`RegionColors`, `regionColors()`,
  `setRegionColor`).
- An opt-in latency test harness (`PYRAYA_LATENCY=1`) with committed reference
  fixtures and coarse per-row budgets.

### Changed

- The existing region API (`regions()`, `setRegionType`, `clearRegions`, the
  right-click region menu, `Ctrl+1` / `Ctrl+2`) now operates on the stored-kind
  model.
- The region palette is per widget and view-only: every widget copies the
  module-level `RegionColors` default at construction and owns it, and
  recolouring repaints the tint in the text layouts directly without bumping
  the document revision.
- Tag writes are format-only and recorded as one undo step each; a batch
  `clearRegions` replays its span removals inside one edit block.
- Performance: run-based region span reconstruction and recolour, a
  block-local word path, uniform-run merged layout writes for the tint wash
  and spell-check underline, coalesced per-keystroke overlay sync, and spell
  candidates resolved from block format runs.
- The README was overhauled for human readers.

### Fixed

- Alignment reaches every paragraph; region palette copies are deep.
- Every writing commit emits `regionsChanged`.
- Deep-tier suggestions clamp to the row palette.
- Cursor-only keys in the overlay keep the highlighted suggestion.
- Recolouring repaints the default-kind wash immediately.
- `setAlignment` no longer leaves the document selected.
