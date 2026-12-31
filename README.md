# PyRaya (پیرایہ)

قلم کی روانی، سوچ کی آسانی؛ اردو تحریر کا نیا پیرایہ۔

A PySide6 text editor for Urdu. Drop the widget into your app and it handles
right-to-left paragraphs, a Nastaliq font stack, and typing Urdu from a roman
keyboard.

⚠️ **Alpha** · `0.1.0a26` · Python 3.13+ · PySide6

---

## Why PyRaya exists

Urdu writers type on roman keyboards and expect Urdu script on the page. Qt
shapes Nastaliq well, then hands you the rest: paragraph direction, a font
stack that carries Nastaliq beside English, and a way to turn `salam` into
سلام. PyRaya does that work. Type a roman word, choose the Urdu spelling from
a list, and the page stays in Urdu the whole time.

![Typing a Roman-Urdu sentence; each word converts to Arabic script from a live suggestion list](./docs/demo-roman-input.gif)

*Interactive realtime conversion of each typed Urdu word from Roman-script input to Arabic-script.*

## Install

No package is published yet. In a clone of this repository, `uv sync` builds a
virtual environment with the pinned dependencies, and `uv run pyraya` (or
`uv run python -m pyraya`) opens the demo window.

## Sixty seconds

```python
import sys

from PySide6.QtWidgets import QApplication

from pyraya import PyRaya

app = QApplication(sys.argv)
editor = PyRaya()
editor.show()

sys.exit(app.exec())
```

Run it and a right-aligned editor opens, cursor at the top right. Type
`salam` and a small line with a suggestion list appears; press space and the
selected Urdu word lands in the document, in Urdu script.

## Fonts

The editor font is one `QFont` per widget. Set it at construction with the
keyword-only `font` argument, or change it later with `setFont`:

```python
from PySide6.QtGui import QFont

editor = PyRaya(font=QFont("Jameel Noori Nastaleeq", 18))
editor.setFont(QFont("Noto Nastaliq Urdu", 20))  # returns True when accepted
```

`setFont` is the single editor-font pathway and a deliberate, heavy
operation — not an incidental raw widget-font assignment. An accepted font
reflows the document, updates the roman-input overlay (line edit and
suggestion list, with fresh metrics and re-placement), pushes the font into
the built-in dialogs' content surfaces (at creation and while either is
open — the learn dialog's word field and roman preview, the proofreading
dialog's preview, Original field, pills, and Manual Edit box; their chrome
keeps the app/UI font), and repoints the gutter when it has no override. A
host-installed learn dialog (`setAddWordHandler`) is host-owned and never
receives this propagation. The
whole `QFont` is preserved (family stack,
point size, weight, style). A font with no family, or with no installed
family on a platform with a font database, is rejected before any state
change and `setFont` returns `False`. Font changes are view/layout-only: they
never edit the document, enter the undo stack, mark it modified, bump the
document revision, emit `regionsChanged`, or change region tags.

Parent-widget and application font changes do not propagate into PyRaya: set
the editor font explicitly through `setFont`. A `FontChange` arriving from
another pathway (for example a stylesheet) is not propagated and logs a
warning pointing to `PyRaya.setFont(...)`. The constructor raises
`ValueError` for an invalid `font` or `gutterFont`; `setFont` and
`setGutterFont` return `False` instead.

The gutter follows the editor font by default. Give it an independent font
with `setGutterFont(QFont(...))`; `setGutterFont(None)` clears the override so
it follows the editor font again. `gutterFont()` returns the effective font
(the override, or the editor font when there is none).

## Features at a glance

- Right-to-left paragraphs, right-aligned from the first keystroke.
- With word wrap off (`NoWrap`), the line box grows to the widest line, so
  right- and center-aligned overflow stays inside the document instead of
  being crammed off its left edge, and the view opens at the RTL start — the
  right side — with the horizontal scrollbar resting all the way to the right.
- Toggle line wrap with `setLineWrapEnabled(bool)` / `isLineWrapEnabled()` — a
  boolean facade over Qt's `LineWrapMode` — and observe every change with the
  change-only `lineWrapChanged(bool)` signal, so a host's "Word Wrap" menu
  item or toolbar button stays in sync. See
  [Watching state changes](#watching-state-changes).
- Nastaliq and Latin on one line, from one font stack. Shaping language
  (and locale-specific glyph forms) comes from the host application's
  global locale; PyRaya does not set or modify it.
- Spaces and tabs drawn as visible marks — on by default, toggled with
  `setShowWhitespace(bool)` / `isShowWhitespace()`, and observed through the
  change-only `whitespaceChanged(bool)` signal. See
  [Watching state changes](#watching-state-changes).
- Spans tagged Native or Roman Urdu; Roman-Urdu text gets a faint
  tint, Native text carries no tint. The wash can be turned off without
  affecting the regions. See [Regions](#regions).
- Typed Latin marks and digits land in their Urdu forms inside a
  Roman-Urdu span; digits commit a roman-input word like punctuation.
  See [Character substitution](#character-substitution).
- Roman input: type `salam`, pick سلام, keep writing. See
  [Roman input](#roman-input).
- A wavy underline under words the dictionary does not know. See
  [Spell check](#spell-check).
- Proofread the word under the cursor or the whole document: segment
  run-together words, pick suggestions, or learn words into the shared
  dictionary. See [Proofread](#proofread).
- Unknown words can be learned into the shared dictionary, from the
  proofreading dialog, the `+ [..]` suggestion row, or the context
  menu's "Add to dictionary" entry. See [Learn a word](#learn-a-word).
- Select text and press a bracket or quote — it is enveloped with its
  matching pair. See [Auto-wrap](#auto-wrap).
- Light and dark themes: the document and the suggestion list follow your
  application's palette, recolouring live on a palette change. See
  [Theming](#theming).
- Fixed editor styles selected by `EditorStyle`: `Plain` (the simple theme,
  default) or `Notebook` — parchment paper, ruled lines, notebook ink, and
  an optional margin rule. See [Editor styles](#editor-styles).
- The caret's line is washed with a fixed translucent tint — warm amber on
  the light stop, warm sepia on the dark one — painted full-width beneath
  the glyphs in every style. See [Theming](#theming).
- Word offsets for analysis: `wordRuns(text)` and `editor.wordRuns()`.
  See [Word runs](#word-runs).
- A line-number gutter on the right edge, in Eastern or Western digits,
  off by default. See [Line-number gutter](#line-number-gutter).
- One editor font propagated to the document, roman-input overlay, the
  built-in dialogs' content surfaces, and gutter. See [Fonts](#fonts).

## Regions

A region kind marks a character span with intent, and there are two kinds:
`RegionType.Native` for English and other Latin text, `RegionType.RomanUrdu`
for Urdu written in roman letters. Kinds are stored as a tag on the document's
characters — a stored tag wins, and untagged text *acts as* Roman Urdu (it
gets the Roman-Urdu tint and takes roman input). Native text carries no tint;
nothing else changes for it.

Tag a span three ways. Select text and use the right-click menu ("Region:
Native", "Region: Roman Urdu"), or with a selection press `Ctrl+1` for Native
or `Ctrl+2` for Roman Urdu, or call the API:

```python
from pyraya import RegionType

editor.setRegionType(RegionType.Native, 0, 12)  # tag characters 0 through 11
editor.regions()  # every tagged span as TextRegion(start, end, kind)
editor.clearRegions()  # every character resolves to the seed kind again
```

The tags live in the document itself, so they survive edits and undo. Each
method that changes regions emits `regionsChanged` once when it finishes.
`seedRegionKind()` answers the kind untagged text resolves to; the seed is
read-only. `setRegionColor(kind, color)` recolors one kind's tint, inside
this widget only — it touches no document state and repaints the tint
immediately.

A document's text and region tags travel together as one JSON snapshot, so a
host can save it and restore it into a fresh widget:

```python
snapshot = editor.toJson()        # one JSON string: text + regions
editor.setJson(snapshot)          # validates, then replaces text and tags
```

The snapshot is versioned (`{"version": 1, "text": ..., "regions": ...}`).
The `regions` block stores the resolved tagging — every character covered,
untagged text carried as the seed kind — as a first span kind plus the start
offsets where the kinds alternate. `setJson` validates the whole snapshot
before touching the document (a non-`str` raises `TypeError`, anything
malformed raises `ValueError` and leaves the document untouched), replaces the
text, and writes an explicit tag over every span. The load is a replacement,
not an edit: afterwards the undo stack is empty and the document is not
modified. `toJson` is view-only. The text is a plain JSON field, so a host
that wants only the text can read it and discard the regions.

The region background wash has its own view-only switch, on by default:

```python
editor.setRegionWashEnabled(False)  # stop painting region backgrounds
editor.isRegionWashEnabled()  # False
editor.setRegionWashEnabled(True)  # paint the current tints again
```

Turning the wash off clears the painted backgrounds while keeping text
colours, selection, spell-check underlines, and stored region tags intact —
regions still exist and behave as before, they are simply not tinted.
`setRegionColor` and palette changes still update the stored tint while the
wash is off, and enabling it again reveals that current colour. Toggling
never records an undo step, marks the document modified, bumps its revision,
or emits `regionsChanged`. The demo application toggles the wash with
`Ctrl+W`.

## Character substitution

A fixed per-region table rewrites typed Latin characters to their Urdu
equivalents the moment they enter the document, inside a Roman Urdu span:
the full stop, comma, question mark, and semicolon become their
Arabic-script forms, and the digits 0–9 become the Eastern Arabic-Indic
digits. The colon is deliberately untouched — Urdu has no dedicated colon
codepoint and conventionally keeps the Latin one. Native spans pass every
character through, and the table is fixed (no host API): it is part of the
region model, not a per-widget setting.

The substitution is region-scoped, not feature-scoped: it holds whether or
not the roman-input overlay is on, and whether or not the overlay is
active. A typed mark or digit with no overlay active lands directly in the
document in its Urdu form, tagged with the region kind. With the overlay
active, a digit is a committing key like punctuation: it terminates the
word and commits, landing in its Urdu form as the separator. The four
mapped marks and the ten digits are the whole table; Latin letters are not
in it, so they still seed the overlay as before.

```python
from pyraya import RegionType, substituteChar

substituteChar(".", RegionType.RomanUrdu)  # "۔"
substituteChar("5", RegionType.RomanUrdu)  # "۵"
substituteChar("5", RegionType.Native)  # None — passes through
```

## Roman input

The overlay is on by default. Type a roman letter inside a Roman Urdu region
and a small line appears over the nearest Urdu word: your roman letters are
edited in that line while the document keeps its Urdu script. A suggestion
list sits under the line, or above it when the bottom is crowded. Green rows
match the word exactly, orange rows are one edit away, red rows two, and five
rows fit at a time with the list scrolling so the picked row stays visible.
A `+ [..]` learn row always ends the list for a non-empty typed word, whether
or not it matched.
The lookup is capped to the dictionary's longest word, so a long typed word
stays fast; the cap affects only the lookup, so the full word still commits.

A left click on a visible suggestion row commits that row directly — the
clicked word, not the highlighted one — with the same result as moving to
it and pressing `Enter`. Space or any punctuation key commits the selected
word, and a typed Urdu mark such as ۔ or ، goes with it. A digit commits
too, landing in its Eastern Arabic-Indic form as the separator (see
[Character substitution](#character-substitution)). Enter does not start
a new line; `Ctrl+Enter` does. `Ctrl+Up` and `Ctrl+Down` commit the
selected word without any separator and move the cursor one line up or
down.
Esc closes the overlay, and `Ctrl+Esc` closes it and turns assist mode
off, so typing and clicking stop opening it until `Ctrl+Space` brings it
back, over the word under the cursor or empty at the cursor. Two quick
Esc presses turn assist mode off as well, whether or not the overlay is
shown. Replacing or clearing the whole document (`setPlainText` / `clear`)
dismisses the overlay and returns focus to the editor. Turning the feature off
restores plain typing:

```python
editor.setRomanInputEnabled(False)  # roman letters type into the document
editor.setAssistEnabled(False)  # the overlay stops opening on its own
```

## Spell check

The underline is on by default. Any Arabic-script word inside a Roman Urdu
region that the romanalfaz dictionary does not know gets a wavy red
underline, so unknown words are visible without interrupting the flow. It is
display only: nothing corrects, nothing suggests, nothing enters the undo
stack, and Native-region text is never underlined. A *word* is a maximal run
of Arabic-script letters and combining marks: digits (`دوست۵` ends at
`دوست`), punctuation, and symbols are boundaries, and the invisible joiners
a copied word may carry (ZWNJ, ZWJ, LRM, RLM, ALM) neither split a word nor
form one. The ranges cover the Arabic block, its supplement, Extended-A, and
the presentation forms, so a word pasted from a PDF is still one word. The
switch is independent of roman input, so you can run the underline alone:

```python
editor.setSpellCheckEnabled(False)  # hide the underlines
```

The widget also exposes a read-only `hasErrors` Qt property (`Property(bool)`)
with a `hasErrorsChanged(bool)` notify signal. The highlighter raises it when
it underlines an unknown word; a proofread commit clears it before writing and
recomputes it from a full-document scan afterwards, a learn recomputes it as
well, and a document sweep that finds no unknowns clears it.

### Error list for hosts

`PyRaya.errorRuns()` is a generator of the spell-check errors in document
order: each item is a `(start, end)` pair of absolute document offsets for an
unknown RomanUrdu word run (Native-tagged spans are exempt). It yields nothing
while spell check is off or the dictionary is unavailable, reads the live
document and dictionary lazily as it advances (no list is cached, and the
engine's cold load waits for the first pull), and touches no document state.
Call `list(editor.errorRuns())` when you need indexing or random access, or
walk it and stop early.

`errorRunsInvalidated()` is a coarse invalidation hint: the list *may* have
changed, so re-fetch it. It fires on any document change (typing, undo/redo,
whole-document replacement, region tag writes and their undo/redo), on
`setSpellCheckEnabled`, and on any mutation of any vocabulary the engine
consults — including a direct `localDictionary().add(...)` call, which
`dictionaryChanged` does not announce. It may fire when the list is identical,
and while spell check is off it stays silent for document and dictionary
changes (only the toggle itself emits). PyRaya keeps no cursor, selection,
highlight, or scroll state for the list — the host owns walking, indexing,
and debouncing:

```python
def refreshErrors():
    errors = list(editor.errorRuns())
    # ... update the host's error panel ...

editor.errorRunsInvalidated.connect(refreshErrors)
```

## Proofread

The right-click context menu proofreads unknown words, one at a time or in
one sweep:

- **Proofread word** works on the unknown word under the cursor (no
  selection; Native-tagged spans are exempt).
- **Proofread document** collects every unknown word in the document's
  spell-check scope at the moment it is chosen — opening the menu never scans
  the document.

Both entries are offered only while spell check is enabled, and the document
entry only while `hasErrors` is true.

The document sweep is also exposed programmatically: `PyRaya.proofreadDocument()`
is a zero-argument `@Slot()` method gated the same way (spell check on,
`hasErrors` true), so a host can connect it to a toolbar button, menu item, or
shortcut. The word-level trigger stays in the context menu — it is
cursor-specific.

The dialog reviews one phrase at a time, in two steps:

1. **Segmentation.** Run-together Urdu words are split where the engine
   suggests a space. The preview marks each suggested space; click a marker
   to turn that space on or off. Segmentation only inserts spaces — it never
   removes one. You can also move a boundary: Ctrl+left-click a
   suggested-space marker to arm it (its glyph paints in the primary
   colour), then press Left/Right to shift the word boundary one
   character at a time in the direction you see it. Enter keeps the
   moved position and ends the gesture (Esc ends it too); a word never
   shrinks to nothing. Three buttons
   help: **Revert** puts the phrase back to its original text, **Clear**
   removes all suggested spaces (merging the words), and **Re-segment**
   re-runs the engine over your corrected text. The switch beside the
   Original field sets whether new suggestions start on or off. The
   preview's border shows the phrase's state: plain, amber while you have
   edits, green once accepted.
2. **Spell check.** The phrase's unknown words are corrected one at a
   time. Pick a suggestion pill and it applies at once, put the word back
   with the Word pill, or type a word in the Manual Edit box and press
   **+ Learn Word** to teach it to the dictionary and drop it into the
   phrase — the dialog then moves to the next unknown word, and stays put
   on the last one. A word the dictionary already knows is editable too:
   double-click it in the preview and the pills and the box work on it.

Throughout the review the **Original Text** field shows the phrase inside a
short snippet of its document surroundings — the neighbouring words greyed
out — because the dialog hides the document while it is open. The field's
label carries the current phrase's one-based row and column — "Original
Text [2:5]" — and the editor cursor follows the review: it sits collapsed
at the current phrase's start and scrolls into view as Prev/Next and Accept
Phrase move between phrases. Closing the dialog leaves the cursor on the
phrase being reviewed — the commits never move it — so the spot is ready to
edit straight away.

The dialog is **non-modal**: the host application keeps working while it is
open (the on-screen keyboard stays usable), while `PyRaya` itself is
disabled — no interaction reaches the editor — and is restored when the
dialog closes. The suggestion row scrolls horizontally when the pills
overflow, so changing them never changes the dialog's width or height, and
its label carries the live pill count — "Suggestions (N):".

**Accept Phrase** fixes the current phrase and moves on; **Revert** restores
it. Editing an accepted phrase changes its outcome, so you must accept it
again. Prev/Next stop at the ends of the list. Once at least one phrase is
accepted, **Commit** enables and its label shows the count — "Commit (2)"
with two accepted. Accepting a phrase whose text you did not change is
absorbed silently, so only real changes are written. **Cancel** leaves the
document untouched. The "Proofread word" trigger is the exception: it
reviews a single phrase, so there Accept Phrase commits directly and Commit
stays disabled.

On commit the widget writes the accepted changes back into the document as
one logical undo, keeping the stored region tags, and leaves the editor
cursor where the dialog navigation put it (shifted past any commits before
it). The dialog takes its colours from the theme and its content font
from the editor, and the roman-input overlay stays quiet while it is open.
For hosts, `ProofreadDialog` is a pure text transformer — it answers
`results()` with one output per input phrase, in order — and engine access
runs through `EngineProofreadHost`; any `ProofreadHost` implementation works.

## Word runs

The words in a text can be enumerated without touching the document:

```python
from pyraya import wordRuns

text = "کام دوست، ٹھیک"
for start, end in wordRuns(text):
    print(start, end, text[start:end])

for start, end in editor.wordRuns():  # absolute document offsets
    ...
```

Each run is a pair of offsets, not a substring — the caller slices. A run is
a maximal stretch of Arabic-script letters and combining marks: digits,
punctuation, and symbols end it, and the invisible joiners a copied word may
carry (ZWNJ, ZWJ, LRM, RLM, ALM) neither split a word nor form one.
`wordRuns(text)` takes a plain string, so a long text is one linear pass with
no document or `QApplication`; `editor.wordRuns()` adds each block's position
to give document offsets. Both only read: no edit, no undo step.

## Learn a word

Words the dictionary does not know can be added to it. Inside the
proofread dialog, "+ Learn Word" teaches the word straight to the
dictionary — no dialog opens — and substitutes it into the phrase; a
word that cannot be mapped is refused with inline feedback. Or commit
the `+ [..]` row in the roman-input suggestion list, or pick "Add to
dictionary" over an unknown word in the context menu: both open the
learn dialog, its field holding the word being learned, so OK is live
at once. A live roman preview sits under it, and OK is enabled only
while the field holds a mappable word. Accepting
adds the word to the dictionary
— its underline clears, and it becomes suggestable from roman input;
cancelling writes nothing at all and adds nothing, so the word under the
cursor stays exactly as it was. The `+ [..]` row produces Arabic only:
cancelling it never inserts the typed roman, in any position.

The dictionary is shared by every widget in the process, so a word
learned in one editor is known to all of them. Saving it to disk is the
host application's job: it polls `localDictionary().isModified()` and
calls `Vocabulary.save` on the shared Vocabulary — PyRaya never writes
the file. A host can replace the learn dialog with its own through
`setAddWordHandler` (the `+ [..]` row and the context menu's "Add to
dictionary" entry; the proofread dialog's Learn Word always adds
directly), and each successful learn emits `wordAdded`:

```python
if editor.localDictionary().isModified():
    editor.localDictionary().save("dictionary.sym")
```

Restoring a saved dictionary at startup is likewise the host's job, and
it must be handed over in one piece. An attached `Vocabulary` recompiles
the whole lookup index on every `add`, so loading a stored dictionary one
word at a time is quadratic — seconds of frozen UI for a few dozen words.
Load it standalone first, then install it:

```python
from romanalfaz.engine import Vocabulary

loaded = Vocabulary.load("dictionary.sym")
editor.setLocalDictionary(loaded)  # one pass; every widget sees it
```

`setLocalDictionary` replaces rather than merges. Pass a Vocabulary that
holds every word the session should know; the shared engine is rebuilt
lazily, and the editor you called it on re-highlights immediately so its
spell-check underlines follow the new dictionary. Other editors pick up
the new underlines on their next re-highlight.

## Auto-wrap

Select some text and press one of the trigger keys — `( ) [ ] { }`, `"`
or `'` — and the selection is enveloped with the matching pair: the
opening mark lands before the first selected character, the closing mark
after the last, and the cursor rests after the closing mark with no
selection. The selection itself is never replaced — its text and
character formats ride along — and each mark is tagged with the region
kind a character typed at its landing position would carry, so a span
straddling a Native / Roman Urdu boundary tags each mark at its own
edge. With no selection every trigger types as its plain character, and
the curly quote forms (`" "`, `' '`) are never triggers — they pass
through as ordinary typing.

The feature is on by default; one undo step restores the pre-wrap text
(the write is one logical edit, though Qt counts its two inserts in
`availableUndoSteps`), and it emits no signal — it is a typing-like write. The active pair set is configurable at
runtime:

```python
editor.setAutoWrapEnabled(False)  # off until asked
editor.setWrapPairs({"parentheses", "square-brackets"})
editor.isAutoWrapEnabled()
```

`setWrapPairs` takes the names from the module table `WrapPairs`
(`pyraya.wrapping`) — ten bracket pairs (parentheses, square, curly,
guillemets, single-guillemets, angle brackets, floor brackets, ceiling
brackets, black brackets, and fullwidth parentheses) and five quote
pairs (the double and single curly forms, and the low and mixed double
and single forms) — and raises `ValueError` for an unknown name. The
default set is the five pairs `DefaultWrapPairs` names: parentheses,
square, curly, and the straight double and single quotes.

## Line-number gutter

The gutter is off by default. Enable it with:

```python
editor.setGutterEnabled(True)
```

Configure the digit set (Eastern by default):

```python
editor.setGutterFormat(DigitSet.Western)
```

The gutter follows the editor font by default (`setFont`). Set an
independent gutter font override, or clear it with `None`:

```python
editor.setGutterFont(QFont("Arial", 14))  # returns True when accepted
editor.setGutterFont(None)  # back to following the editor font
```

Query the current settings:

```python
editor.isGutterEnabled()  # bool
editor.gutterFormat()  # DigitSet
editor.gutterFont()  # QFont — effective font (override or editor font)
```

`setGutterFont` rejects an invalid or uninstalled font before any state
change and returns `False`. An override set while the gutter is disabled is
stored and applied when the gutter is enabled; an editor font change leaves
an overridden gutter's font and width untouched.

The gutter reserves a right margin, paints the line numbers on a `GutterArea`
child widget (sibling of the viewport), and dynamically adjusts its width as
the largest visible line number crosses powers of ten — the total line count
never drives it. Colours come from the theme stop; no public colour API. The
demo app toggles the gutter with `Ctrl+L`.

The paint padding around the line numbers is a `GutterArea`-only setting
(`GutterArea.setGutterPadding` / `gutterPadding`, seeded 4 px): paint-only,
never part of the width formula.

## Watching state changes

Signals report this editor's own state to its host, so a UI can follow
without polling: `assistModeChanged(bool)` whenever assist mode actually
flips — the setter, `Ctrl+Space`, `Ctrl+Esc`, the double `Esc`, and
re-enabling roman input, which resets the mode to on —
`spellCheckChanged(bool)` when the underline switch flips,
`regionWashChanged(bool)` when the region background wash switch flips,
`lineWrapChanged(bool)` when the line-wrap mode flips,
`whitespaceChanged(bool)` when the visible-whitespace switch flips,
`dictionaryChanged(vocabulary)` when `setLocalDictionary` installs a
dictionary or a learned word changes the shared one, carrying the Vocabulary
now in effect, and `hasErrorsChanged(bool)` when the `hasErrors` property
flips. All of them fire on an actual change only, so echoing a value back
into the setter never loops. `errorRunsInvalidated()` is the exception: it is
a coarse hint that `errorRuns()` may have changed, and may fire even when the
list is identical (see "Error list for hosts").

The dictionary is process-wide but each signal is local to the editor
that emitted it: a host running several editors forwards
`dictionaryChanged` (or `wordAdded`) to the others itself.

```python
editor.assistModeChanged.connect(assistAction.setChecked)
editor.spellCheckChanged.connect(spellAction.setChecked)
editor.regionWashChanged.connect(washAction.setChecked)
editor.lineWrapChanged.connect(wrapAction.setChecked)
editor.whitespaceChanged.connect(whitespaceAction.setChecked)
editor.hasErrorsChanged.connect(proofreadAction.setEnabled)
editor.dictionaryChanged.connect(lambda vocabulary: vocabulary.save("dictionary.sym"))
```

## Keyboard shortcuts

**In the document:**

| Key | Action |
| --- | --- |
| `Ctrl+1` | Tag the current selection as a Native region |
| `Ctrl+2` | Tag the current selection as a Roman Urdu region |
| `Ctrl+Space` | Turn assist mode on and open the overlay over the word under the cursor — or, with no such word, an empty overlay at the cursor |
| `Ctrl+Esc` | Turn assist mode off and close a shown overlay |
| two quick `Esc` | Turn assist mode off — a single `Esc` in the document does nothing, but two within a short interval turn it off, whether or not the overlay is shown |
| `Left` / `Right` | Move the cursor in visual (screen) order — the document is right-to-left, so the keys are remapped |
| `( )` `[ ]` `{ }` `"` `'` with a selection | Envelop the selection with the matching pair — see [Auto-wrap](#auto-wrap) |

**In the roman-input overlay** (open over a word; see [Roman input](#roman-input)):

| Key | Action |
| --- | --- |
| `Up` / `Down` | Move the highlighted suggestion, with wraparound |
| `Space` | Commit the selected word and a space |
| `Enter` | Commit the selected word, no newline |
| `Ctrl+Enter` | Commit the selected word and a newline |
| Typed punctuation | Commit the word and the mark — ASCII punctuation and the Urdu separator marks (؟ ، ؛ ۔ ٫ ٬ ؜) |
| Typed digit | Commit the word and the digit, in its Eastern Arabic-Indic form (0–9 → ۰–۹) |
| `Left` at the left edge / `Right` at the right edge | Move to the adjacent word without writing |
| `Ctrl+Up` / `Ctrl+Down` | Commit the selected word without a separator, and move the cursor one line up or down |
| `Esc` | Close the overlay; assist mode stays on |
| `Ctrl+Esc` | Close the overlay and turn assist mode off |

The standard Qt editing shortcuts (undo, redo, Home/End, ...) work as
usual, and `Ctrl+Space`, `Ctrl+Esc`, and two quick `Esc` presses work
whether or not the overlay is open.

## Theming

The document, the roman-input suggestion list, and the proofread dialog
resolve their colours from the widget's effective `QPalette`, so they
follow a light or dark theme with no configuration. A `setPalette` on the
widget, or an application palette swap, repoints the document's ink, the
region tint, the spell-check underline, the suggestion panel's tier tints
and border, and the proofread dialog's colours — view-only, no document
edit, no `regionsChanged`.

Two stops are shipped: a light stop (the palette PyRaya has always painted,
retuned in place) and a dark stop. The stop is chosen
by the palette's `Base` role's lightness — below 0.5 the dark stop, at or
above the light stop. The suggestion panel's background is resolved from the
palette's own `Base` at paint time, so the opaque panel matches the document
it floats over under either theme.

The current-line wash is a fixed per-stop token too (`currentLineTint`):
Qt paints the caret's visual line full-width — over the Plain/Notebook paper
and beneath the glyphs — as one extra selection, so it follows a palette
change with no configuration and has no runtime colour setter.

`setRegionColor(kind, color)` pins that kind's tint: a later palette change
no longer repoints it. The region wash switch never pins it: with the wash
off, a palette change still updates the stored tint shown when the wash is
re-enabled. Host-installed highlighter rules (`setRules`, `addRule`) survive
a theme change; only the default rules follow the new stop.

The demo app uses the Fusion style and toggles between the light and dark
palettes with `Ctrl+D`. Its window stacks the editor above a bottom row of
three font buttons — `Arial 12`, `Jalebi Mono 14`, `Calibri 10` — and each
click calls `setFont` with its font, so the dynamic font path (reflow,
overlay metrics and placement, gutter) can be exercised live. `Ctrl+L`
toggles the gutter, `Ctrl+T` cycles through the editor styles
(`Plain` → `Notebook` → `Plain`), `Ctrl+W` toggles the region background
wash, `F6` toggles word wrap, and `F7` toggles visible whitespace. `F3`
and `F4` move the cursor to the previous and next spell-check error: each
walks `errorRuns()` lazily from the cursor position, wraps around at the
document ends, scrolls the landing cursor (at the error's start) into
view, and prints the error's bounds and text to stdout — a small sample
host for the error-list API.

## Editor styles

The editor's look is a fixed style chosen from `EditorStyle`:

```python
from pyraya import EditorStyle

editor.setEditorStyle(EditorStyle.Notebook)  # parchment notebook look
editor.editorStyle()  # EditorStyle.Notebook
editor.setEditorStyle(EditorStyle.Plain)  # the simple theme (default)
```

A style is always active: `Plain` is the default and the existing simple
themed implementation, unchanged. Styles are defined at PyRaya design time —
colours, ink, rules, and textures are not configurable at runtime; the only
choice is which named style to set. The palette's light/dark stop picks the
matching Notebook palette and texture automatically.

`Notebook` paints the following, light and dark:

| Element | Light | Dark |
| --- | --- | --- |
| Page (paper, fallback fill) | `#F5F1E8` | `#1E1B18` |
| Primary text ink | `#2C2825` | `#EAE4D7` |
| Horizontal rules | `#DFD8C8` | `#322D28` |
| Vertical margin rule | `#D97E75` | `#8C4743` |

The paper is a packaged parchment texture tiled across the whole text area
(viewport and gutter, including the empty space below the last line),
anchored to the document so it scrolls with the text. A stop without a
texture falls back to the flat page colour. One 1 px rule sits at each
visual line's baseline — wrapped lines included — and never below the last
line. The highlighter's primary ink rule uses the notebook ink; other syntax
colours keep the stop's values. With the gutter shown, the gutter takes the
same paper and rules and its 1 px left border becomes the vertical margin
rule; with the gutter off there is no vertical rule. Overlays and dialogs are
untouched.

The two methods are named `editorStyle()` and `setEditorStyle(...)` so they do
not shadow `QWidget.style()` and `QWidget.setStyle(QStyle)`. Switching styles
is view-only: no undo step, no modified flag, no `regionsChanged`; a no-op
call changes nothing. The style's primary ink is highlighter content, so an
ink-affecting switch re-highlights like a theme change; background-only
palette changes repaint without a document edit. No public colour or texture
setter exists — the fixed style tables live in `pyraya/theme.py`.

## Repository layout

```text
pyraya/
├── pyproject.toml            # project metadata and tool configs
├── uv.lock                   # pinned dependencies
├── LICENSE.txt               # MIT
├── AGENTS.md                 # behavior contracts and test conventions
├── src/
│   └── pyraya/
│       ├── pyraya_widget.py  # the PyRaya widget and its highlighter
│       ├── gutter.py         # line-number gutter: digits, GutterArea
│       ├── regions.py        # region model: kinds, spans, seed, stored-tag property
│       ├── roman_input.py    # roman-input engine and overlay widgets
│       ├── proofread_dialog.py # the proofread dialog: two-step phrase correction
│       ├── proofread_host.py   # the engine-backed proofread host adapter
│       ├── theme.py          # palette-derived theme tokens and EditorStyle
│       ├── notebook.py       # Notebook paper/texture painting helpers
│       ├── wrapping.py       # bracket and quote pairs for auto-wrap
│       ├── wide_layout.py    # guarded bridge to the private NoWrap line-box width
│       ├── parchment-light.jpeg # Notebook paper texture (light stop)
│       ├── parchment-dark.jpeg  # Notebook paper texture (dark stop)
│       ├── qamoos.sym        # shipped Urdu dictionary
│       ├── __init__.py       # public API and the thin main() entry point
│       ├── __main__.py       # python -m pyraya entry point
│       ├── _demo.py          # the demo application (private, lazily imported)
│       └── py.typed          # typing marker
├── tests/
│   └── fixtures/             # reference documents for the large-document tests
└── docs/
    └── superpowers/          # design specs and implementation plans
```

## Where the details live

This page covers what PyRaya does and how to switch things on. The behavior
contracts, edge cases, and test coverage live in `AGENTS.md`, and the design
history under `docs/superpowers/`. Every public class, method, and constant
documents itself in its docstring, and `pyraya/__init__.py` lists the whole
public surface.

## License

PyRaya is MIT licensed; see `LICENSE.txt`. It is written by RoXimn and runs on
PySide6 with romanalfaz behind the roman-input features.
