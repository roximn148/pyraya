# Proofread Segment Dialog (Phase 1) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a new, ground-up `ProofreadSegmentDialog` — a phrase-centric, two-step proofreading UI (segmentation, then dictionary-based word correction) working against an embedded mock host with fake data.

**Architecture:** One new module `src/pyraya/segment_dialog.py`. A `ProofreadHost` protocol is the separation plane between the dialog UI and everything Phase 2 needs from the parent (document/engine); `MockProofreadHost` carries the Phase 1 fake data. Two purpose-built widgets: `SegmentPreviewWidget` (the phrase rendered as **one shaped text run** — a single-block `QTextDocument` whose block layout *is* the one `QTextLayout`: centred, word-wrapped, hit-tested space-token markers, current-word highlight, editor-font-following) and `SuggestionPill` (checkable tier-coloured pill). The dialog owns per-phrase state (word tokens + space tokens), derives the review list from the rendered text's word-runs (**Model A**), and exposes a derived `queuedChanges()`. Purely additive — the old `ProofreadDialog`, the widget, `theme.py`, and `__init__.py` are untouched.

**Tech Stack:** PySide6 (Qt Widgets), `QTextDocument`/`QTextLayout` for shaping, pytest (offscreen), uv.

**Spec:** `docs/superpowers/specs/2026-12-23-proofread-segment-dialog-design.md`

## Global Constraints

- Everything runs through `uv` from the repo root. Python ≥ 3.13. No new third-party dependencies; do not touch `uv.lock`.
- The dialog is pure UI with respect to the document: it queues changes, the host applies them. It never edits the document directly.
- The dialog module imports **nothing** from the engine — only the `ProofreadHost` seam. Pinned by a test (Task 1).
- The preview is **one shaped text run**, never per-word widgets; cursive joining/separating must be correct when spaces toggle.
- **Model A:** words are the word-runs of the rendered text — a space toggled off merges the adjacent words into one the dictionary lookup sees as a single word; toggled on splits them.
- Reuse the single offscreen `QApplication` (per-module `app` fixture, house pattern from `tests/test_proofread.py`); never call `QApplication.exec()` in a test.
- Naming: `camelCase` methods, `PascalCase` classes, type hints on public APIs, Google-style docstrings, copyright banner header on the new module. Keep `ruff check`, `ruff format`, `pyrefly check` clean (scope: `src tests`).
- Conventional Commits; the dialog feature uses scope `widget` (precedent: `feat(widget): add the proofreading dialog with queue-based commit`).
- Phase 1 is purely additive: `src/pyraya/proofread.py`, `src/pyraya/pyraya_widget.py`, `src/pyraya/theme.py`, and `src/pyraya/__init__.py` are **not modified**. No re-export, no `__all__` additions (deferred to Phase 2). `MockProofreadHost` is test scaffolding, never public.
- Direction-agnostic build rules: box layouts only, no fixed geometry, Prev/Next use text labels (no arrow glyphs). The Phase 2 RTL flip is one `setLayoutDirection` call plus a render pass — out of Phase 1 scope.
- Grounded Qt facts (probed on this machine, PySide6 6.12.0): `QTextLayout` does **not** wrap on its own (`createLine()` with `WrapMode.WordWrap` yields one unbounded line; no width setter exists); a single-block `QTextDocument` with `setTextWidth` + `WordWrap` wraps at word boundaries and its `block.layout()` is exactly one `QTextLayout` run; `QTextLine.cursorToX(pos)` returns an `(x, y)` tuple; the offscreen platform has an **empty font database** — never assume a specific font in tests.

## Review Focus

Input classes the spec implies but no pin covers directly — each line gets its test in the owning task:

1. **Empty `items` list** — the dialog must open gracefully (nav disabled, empty preview, Commit disabled), not crash on phrase 0 of 0. → Task 5, `testEmptyItemsOpensGracefully`.
2. **Phrase with no unknown words** — word nav, Accept/Skip/Learn disable, current-word display shows an empty state; no crash, no phantom `Word 1 of 0`. → Task 6, `testPhraseWithoutUnknownWordsDisablesWordReview`.
3. **Duplicate words in one phrase** (`"dogs dogs bark"`) — corrections are positional: Accept Change writes to the *current occurrence's* run, never to an identical earlier/later word. → Task 8, `testAcceptChangeIsPositionalWithDuplicateWords`.
4. **Manual Edit box text containing spaces** — the box is free-form ("enter whatever he wants"); a multi-word box text accepted into a word-run must re-derive cleanly (the run splits), no crash, queue reflects the final text. → Task 8, `testAcceptChangeWithSpacesInBoxText`.
5. **`host.learn` returns False** — inline feedback (no dialog, no crash), the word stays unknown, no residue in the queue. → Task 8, `testLearnFailureShowsInlineFeedback`.

Also adopted from spec §12 (open items resolved here, each with a test): Accept with an **empty box** counts as reviewed (no change, advance) — Task 7; marker glyph first guess = state-coloured underline under rendered gap whitespace, hollow marker at zero-length spans for off gaps — Task 4; `_Phase1Palette` first-guess values aligned to the light stop's tier hues — Task 2.

---

## File Structure

| File | Action | Responsibility |
|------|--------|----------------|
| `src/pyraya/segment_dialog.py` | Create | The whole feature: `ProofreadHost`, `MockProofreadHost`, `_Phase1Palette`, `SuggestionOption`, `SpaceTokenKind`, `SpaceToken`, `alignTokens`, `previewText`, `gapRenders`, `SuggestionPill`, `SegmentPreviewWidget`, `ProofreadSegmentDialog` |
| `tests/test_segment_dialog.py` | Create | The Phase 1 suite — the 12 pins of spec §8 plus the Review Focus tests |

---

### Task 1: Host seam, mock data, and preview derivation

**Files:**
- Create: `src/pyraya/segment_dialog.py`
- Test: `tests/test_segment_dialog.py`

**Interfaces:**
- Consumes: nothing (base task).
- Produces:
  - `SuggestionOption` — `@dataclass(frozen=True)`: `text: str`, `tier: int` (0 = exact, 1 = distance 1, 2 = distance 2). Spec §4 verbatim.
  - `SpaceTokenKind(Enum)`: `LOCKED`, `INSERTED`, `REMOVED`.
  - `SpaceToken` — `@dataclass` (mutable): `kind: SpaceTokenKind`, `on: bool`, `text: str` (the whitespace run this token contributes when it renders — LOCKED/REMOVED carry the original's whitespace verbatim; INSERTED carries the split outcome's).
  - `ProofreadHost(Protocol, runtime_checkable)`: `splitPhrase(text: str) -> str | None`; `isKnown(word: str) -> bool`; `suggestions(word: str) -> Sequence[SuggestionOption]`; `learn(text: str) -> bool`.
  - `MockProofreadHost` — implements `ProofreadHost` with the fixture data below; `learned: list[str]` records every learn; `learn` also marks the word known (instance-level copy of the fixture set) so the re-evaluation path is observable.
  - `gapRenders(gap: SpaceToken) -> bool` — LOCKED → True; INSERTED → `gap.on`; REMOVED → `not gap.on`.
  - `alignTokens(original: str, split: str | None) -> tuple[list[str], list[SpaceToken]]` — the token-stream derivation (algorithm below). Invariant: `len(gaps) == len(words) - 1` (both empty when the phrase is one word).
  - `previewText(words: Sequence[str], gaps: Sequence[SpaceToken]) -> str` — raises `ValueError` when `len(gaps) != len(words) - 1`; joins word tokens with each gap's text when `gapRenders(gap)`.

**Mock fixture data (pinned — tests depend on these exact values):**

```python
_MOCK_KNOWN = frozenset({"dogs", "loudly", "mail", "email", "run", "fox"})
_MOCK_SUGGESTIONS: dict[str, tuple[SuggestionOption, ...]] = {
    "bark": (
        SuggestionOption("bark", 0),
        SuggestionOption("barked", 1),
        SuggestionOption("barge", 2),
    ),
}
_MOCK_SPLITS: dict[str, str] = {
    "dogsbark loudly": "dogs bark loudly",  # inserted space between dogs/bark
    "e mail": "email",  # removed space between e/mail
}
```

`splitPhrase` returns `_MOCK_SPLITS.get(text)` else `None`; `isKnown` checks the known set; `suggestions` returns `_MOCK_SUGGESTIONS.get(word, ())`.

**Alignment algorithm (pinned — the whitespace-edge decisions are not derivable):**

`alignTokens` walks the original against the split outcome:

- `split is None`: words = the original's maximal non-space runs; each whitespace run between consecutive words becomes one LOCKED token carrying it verbatim (so an untouched phrase renders exactly the original).
- Otherwise: walk the split outcome's structure (word runs and whitespace runs). A whitespace run in the split outcome is classified against the original's whitespace at the same position: both non-empty → LOCKED (renders the *original's* whitespace verbatim); split-only → INSERTED. A split-outcome word consumes its characters from the original; wherever original whitespace is skipped mid-consumption (the split outcome removed it), the current word token closes there and a REMOVED token + a new word token take its place (this is how `"e mail"` → `"email"` yields words `["e", "mail"]` + one REMOVED token). Gaps commit only when a following word exists (a leading/trailing whitespace run is dropped — Phase 1 phrases carry no edge whitespace; Phase 2's document collection trims). All tokens default `on=True` (INSERTED = space present, REMOVED = space gone).
- Phase 1 phrases carry no leading/trailing whitespace and the mock splits preserve code points; the consumption loop falls back to the split outcome's own character when the original is exhausted (mock leniency).

- [ ] **Step 1: Write the failing tests**

Create `tests/test_segment_dialog.py` with the house header (copyright banner, module docstring, `os`/`pytest` imports, and the per-module `app` fixture copied verbatim from `tests/test_proofread.py:24-30`), then the Task 1 tests:

```python
from pyraya.segment_dialog import (
    MockProofreadHost,
    ProofreadHost,
    SpaceToken,
    SpaceTokenKind,
    SuggestionOption,
    alignTokens,
    gapRenders,
    previewText,
)


def testAlignTokensInsertsAndLocks() -> None:
    """An inserted space becomes an INSERTED token; an original space stays LOCKED."""
    words, gaps = alignTokens("dogsbark loudly", "dogs bark loudly")
    assert words == ["dogs", "bark", "loudly"]
    assert [g.kind for g in gaps] == [SpaceTokenKind.INSERTED, SpaceTokenKind.LOCKED]
    assert all(g.on for g in gaps)
    assert previewText(words, gaps) == "dogs bark loudly"


def testAlignTokensRemovedSpaceInsideOneSplitWord() -> None:
    """A removed space splits the word token pair around one REMOVED token."""
    words, gaps = alignTokens("e mail", "email")
    assert words == ["e", "mail"]
    assert [g.kind for g in gaps] == [SpaceTokenKind.REMOVED]
    # default on = the space is gone; toggled off restores the original text
    assert previewText(words, gaps) == "email"
    gaps[0].on = False
    assert previewText(words, gaps) == "e mail"


def testAlignTokensNoneSplitIsAllLocked() -> None:
    """No split outcome: the original's words, every gap LOCKED and rendering."""
    words, gaps = alignTokens("run fox", None)
    assert words == ["run", "fox"]
    assert [g.kind for g in gaps] == [SpaceTokenKind.LOCKED]
    assert previewText(words, gaps) == "run fox"


def testPreviewTextHonoursEveryState() -> None:
    """INSERTED renders when on; REMOVED renders when off; locked always renders."""
    locked = SpaceToken(SpaceTokenKind.LOCKED, False, " ")  # on is irrelevant
    insertedOn = SpaceToken(SpaceTokenKind.INSERTED, True, " ")
    insertedOff = SpaceToken(SpaceTokenKind.INSERTED, False, " ")
    removedOn = SpaceToken(SpaceTokenKind.REMOVED, True, " ")  # space gone
    removedOff = SpaceToken(SpaceTokenKind.REMOVED, False, " ")  # space restored
    assert previewText(["a", "b"], [locked]) == "a b"
    assert previewText(["a", "b"], [insertedOn]) == "a b"
    assert previewText(["a", "b"], [insertedOff]) == "ab"
    assert previewText(["a", "b"], [removedOn]) == "ab"
    assert previewText(["a", "b"], [removedOff]) == "a b"
    assert gapRenders(locked) is True
    with pytest.raises(ValueError):
        previewText(["a", "b"], [])


def testMockHostSatisfiesTheProtocol() -> None:
    """The mock implements the seam: splits, lookups, tiered suggestions, learn."""
    host = MockProofreadHost()
    assert isinstance(host, ProofreadHost)
    assert host.splitPhrase("dogsbark loudly") == "dogs bark loudly"
    assert host.splitPhrase("run fox") is None
    assert host.isKnown("dogs") is True
    assert host.isKnown("bark") is False
    tiers = [s.tier for s in host.suggestions("bark")]
    assert tiers == [0, 1, 2]
    assert [s.text for s in host.suggestions("bark")] == ["bark", "barked", "barge"]
    assert host.suggestions("run") == ()
    # learn records, succeeds, and re-evaluates as known (instance-level)
    assert host.learn("bark") is True
    assert host.learned == ["bark"]
    assert host.isKnown("bark") is True
    other = MockProofreadHost()
    assert other.isKnown("bark") is False  # no cross-instance leak


def testDialogModuleImportsNothingFromTheEngine() -> None:
    """The seam is the only dependency: no engine imports anywhere in the module."""
    import inspect

    import pyraya.segment_dialog as seg

    source = inspect.getsource(seg)
    for banned in ("romanalfaz", "roman_input", "RomanInputEngine", "pyraya.proofread"):
        assert banned not in source
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/test_segment_dialog.py -v`
Expected: collection FAIL — `ModuleNotFoundError: No module named 'pyraya.segment_dialog'`.

- [ ] **Step 3: Implement the seam, mock, and derivations in `src/pyraya/segment_dialog.py`**

Create the module with the copyright banner and a docstring stating the phase boundary (Phase 1 UI against mock data; Phase 2 maps the seam onto the engine/document). Implement `SuggestionOption`, `SpaceTokenKind`, `SpaceToken`, `ProofreadHost` (`@runtime_checkable` Protocol), `MockProofreadHost` (instance-level `_known` copy so learns do not leak), `gapRenders`, `alignTokens` (the pinned algorithm above), and `previewText`. Google-style docstrings on every public name; type hints throughout.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `uv run pytest tests/test_segment_dialog.py -v`
Expected: 6 PASS.

- [ ] **Step 5: Commit**

```bash
git add src/pyraya/segment_dialog.py tests/test_segment_dialog.py
git commit -m "feat(widget): add the proofread segment dialog host seam and preview derivation"
```

---

### Task 2: Phase 1 palette and the suggestion pill

**Files:**
- Modify: `src/pyraya/segment_dialog.py` (append)
- Test: `tests/test_segment_dialog.py` (append)

**Interfaces:**
- Consumes: `SuggestionOption` (Task 1).
- Produces:
  - `_Phase1Palette` — `@dataclass(frozen=True)` of `QColor` constants with defaults, module-level instance `_PALETTE = _Phase1Palette()`, carrying the banner comment **"Phase 1 palette — migrates to `theme.py` tokens in Phase 2."** (spec §7). Fields (first-guess values, tuned to the mock during the build — spec §12): `tierExact=QColor(0x4F, 0x9D, 0x4F)`, `tierNear=QColor(0xE8, 0x8A, 0x1A)`, `tierFar=QColor(0xC4, 0x3B, 0x3B)` (the light stop's tier hues, `theme.py:92-96`), `tierTintAlpha=40`, `tokenLocked=QColor(0x9C, 0xA3, 0xAF)`, `tokenInserted=QColor(0x4F, 0x9D, 0x4F)`, `tokenRemoved=QColor(0xE8, 0x8A, 0x1A)`, `currentWord=QColor(0x3B, 0x82, 0xF6, 60)`, `stepDone`/`stepActive`/`stepPending` (grey/blue/muted greys).
  - `tierColor(tier: int) -> QColor` — module helper: 0 → `tierExact`, 1 → `tierNear`, anything else → `tierFar`.
  - `SuggestionPill(QPushButton)` — `__init__(self, option: SuggestionOption, parent: QWidget | None = None)`; `option: SuggestionOption` attribute; `chosen = Signal(str)` carrying the option text; object name `"suggestionPill"`. Checkable; text = `option.text`; tier stylesheet (background = tier colour at `tierTintAlpha`, 1 px border in the tier colour); when checked, the text gains a `✓ ` prefix and the border thickens/emphasis (selection highlight + tick, spec §6.3). Clicking emits `chosen(option.text)` (the dialog owns exclusivity and Manual Edit population — spec §7).

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_segment_dialog.py` (imports add `SuggestionPill`, `QApplication` already present via the fixture):

```python
def testSuggestionPillIsCheckableAndEmitsItsText(app: QApplication) -> None:
    """A pill is checkable, shows its text, and emits chosen on click."""
    pill = SuggestionPill(SuggestionOption("barked", 1))
    assert pill.isCheckable() is True
    assert pill.text() == "barked"
    fired: list[str] = []
    pill.chosen.connect(fired.append)
    pill.click()
    assert fired == ["barked"]
    assert pill.isChecked() is True


def testSuggestionPillSelectedShowsTick(app: QApplication) -> None:
    """Selection shows a tick prefix; unchecking restores the plain text."""
    pill = SuggestionPill(SuggestionOption("barge", 2))
    pill.click()
    assert pill.text().endswith("barge")
    assert pill.text().startswith("✓")
    pill.setChecked(False)
    assert pill.text() == "barge"


def testSuggestionPillTierColoursDiffer(app: QApplication) -> None:
    """The three tiers carry distinct colours (green / orange / red)."""
    styles = [
        SuggestionPill(SuggestionOption(f"w{t}", t)).styleSheet() for t in (0, 1, 2)
    ]
    assert len(set(styles)) == 3
    assert all(styles)
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/test_segment_dialog.py -k SuggestionPill -v`
Expected: FAIL — `ImportError: cannot import name 'SuggestionPill'`.

- [ ] **Step 3: Implement `_Phase1Palette`, `tierColor`, and `SuggestionPill`**

Append to `src/pyraya/segment_dialog.py`. The pill's stylesheet is built from `tierColor(self.option.tier)`; keep the checked-state emphasis in one `_refreshStyle()` helper so `toggled`/`text()` stay in sync.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `uv run pytest tests/test_segment_dialog.py -v`
Expected: 9 PASS.

- [ ] **Step 5: Commit**

```bash
git add src/pyraya/segment_dialog.py tests/test_segment_dialog.py
git commit -m "feat(widget): add the tier-coloured suggestion pill"
```

---

### Task 3: The segment preview widget — rendering

**Files:**
- Modify: `src/pyraya/segment_dialog.py` (append)
- Test: `tests/test_segment_dialog.py` (append)

**Interfaces:**
- Consumes: `_PALETTE` (Task 2, for the current-word highlight colour used in Task 4's paint).
- Produces `SegmentPreviewWidget(QWidget)`:
  - `__init__(self, parent: QWidget | None = None) -> None`; object name `"segmentPreview"`.
  - `setRender(self, text: str, gapSpans: Sequence[tuple[int, int]], currentWord: tuple[int, int] | None) -> None` — stores the state and re-lays out. `gapSpans` holds one `(start, end)` character span per gap **in the rendered text**: a rendering gap's whitespace span (`start < end`); an off gap is zero-length at its boundary (`start == end`). `currentWord` is the character span to highlight (`None` for none).
  - `renderedText(self) -> str` — the text last passed to `setRender` (test surface).
  - `currentWordSpan(self) -> tuple[int, int] | None` (test surface).
  - `gapSpans(self) -> list[tuple[int, int]]` (test surface).
  - `setFont(self, font: QFont) -> None` — override: stores via `super().setFont`, updates the document's default font, forces a re-layout (`doc.size()`), repaints. `changeEvent` handles the Qt font-cascade path (`QEvent.Type.FontChange`) through the same `_applyFont()` helper — a parent font change reaches the preview without an explicit `setFont` call. A font change re-lays out the run because font metrics drive wrapping, centring, marker positions, and the highlight rect (spec §7).
  - Internal: one `QTextDocument` (single block — the block's `layout()` *is* the one `QTextLayout` run), default text option `AlignHCenter` + `WrapMode.WordWrap`, `setTextWidth(width())` refreshed on `resizeEvent`; `document()` accessor for tests. Grounded fact: `QTextLayout` alone cannot wrap — the document does it; a word wider than the width stays on one overflowing line (the Task 4 horizontal-scroll fallback).

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_segment_dialog.py` (imports add `SegmentPreviewWidget`):

```python
def testPreviewIsOneShapedRun(app: QApplication) -> None:
    """The whole phrase is one block whose layout is one QTextLayout run."""
    preview = SegmentPreviewWidget()
    preview.resize(400, 100)
    preview.setRender("dogs bark loudly", [(4, 5), (9, 10)], (5, 9))
    doc = preview.document()
    blocks = []
    blk = doc.firstBlock()
    while blk.isValid():
        blocks.append(blk)
        blk = blk.next()
    assert len(blocks) == 1
    layout = blocks[0].layout()
    assert layout is not None
    # QTextDocument never populates QTextLayout.text() for a block's layout
    # (probed on PySide6 6.12); the block's text is what the run renders.
    assert blocks[0].text() == "dogs bark loudly"
    assert preview.renderedText() == "dogs bark loudly"
    assert preview.currentWordSpan() == (5, 9)
    assert preview.gapSpans() == [(4, 5), (9, 10)]


def testPreviewWrapsAtWordBoundaries(app: QApplication) -> None:
    """A narrow widget wraps the phrase into multiple centred lines."""
    preview = SegmentPreviewWidget()
    preview.resize(120, 200)
    preview.setRender("dogs bark loudly and more words to wrap", [(4, 5), (9, 10), (16, 17), (20, 21), (25, 26), (31, 32), (34, 35)], None)
    doc = preview.document()
    doc.size()  # force layout
    layout = doc.firstBlock().layout()
    assert layout is not None
    assert layout.lineCount() > 1


def testPreviewFontChangeRelayouts(app: QApplication) -> None:
    """A font change re-lays out the run with the new metrics."""
    from PySide6.QtGui import QFont

    preview = SegmentPreviewWidget()
    preview.resize(120, 400)
    small = QFont("Arial", 8)
    preview.setFont(small)
    preview.setRender("dogs bark loudly and more words to wrap", [(4, 5), (9, 10), (16, 17), (20, 21), (25, 26), (31, 32), (34, 35)], None)
    doc = preview.document()
    doc.size()
    linesSmall = doc.firstBlock().layout().lineCount()
    preview.setFont(QFont("Arial", 24))
    doc.size()
    linesBig = doc.firstBlock().layout().lineCount()
    assert linesBig > linesSmall  # bigger font, more wrapped lines
```

Note: the offscreen font database is empty, so Qt's fallback font scales with point size — if `linesBig > linesSmall` proves flaky on this platform, the fallback assertion is `doc.firstBlock().layout().font().pointSize() == 24` after the change (the re-layout happened with the new font). Prefer the line-count assertion; keep the fallback in mind only if the first fails for environmental reasons.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/test_segment_dialog.py -k Preview -v`
Expected: FAIL — `ImportError: cannot import name 'SegmentPreviewWidget'`.

- [ ] **Step 3: Implement `SegmentPreviewWidget` rendering**

Append to `src/pyraya/segment_dialog.py`: the document setup per the Interfaces block; `setRender` stores + re-sets the document text + forces layout; `resizeEvent` refreshes `setTextWidth` + re-lays out; `setFont` override per the block. `paintEvent` may stay minimal in this task (Task 4 adds markers/highlight/scroll) — but the base run must draw (use the repo's block-layout idiom: iterate `lineAt`, `layout.draw(painter, line.position())`).

- [ ] **Step 4: Run the tests to verify they pass**

Run: `uv run pytest tests/test_segment_dialog.py -v`
Expected: 12 PASS.

- [ ] **Step 5: Commit**

```bash
git add src/pyraya/segment_dialog.py tests/test_segment_dialog.py
git commit -m "feat(widget): render the segment preview as one shaped text run"
```

---

### Task 4: The segment preview widget — markers, hit-testing, toggling, overflow

**Files:**
- Modify: `src/pyraya/segment_dialog.py` (append to `SegmentPreviewWidget`)
- Test: `tests/test_segment_dialog.py` (append)

**Interfaces:**
- Consumes: `SegmentPreviewWidget` rendering (Task 3), `_PALETTE.tokenLocked/tokenInserted/tokenRemoved/currentWord` (Task 2).
- Produces (additions to `SegmentPreviewWidget`):
  - `tokenToggled = Signal(int)` — emitted with the gap index on a click that hit-tests a token.
  - `tokenAt(self, pos: QPoint) -> int | None` — hit-test: line by y, then position by x within that line (spec §7: "across wrapped lines via line-by-y, position-by-x"); returns the index of the gap whose span contains/nearest the point, or `None`. First-guess tolerance: a rendered gap hits when the point's x falls within its span's x-range ±4 px; a zero-length (off) gap hits when the point is within ±6 px of its boundary x on the same line. Locked gaps are reported like any other (the *dialog* owns lock inertness — Task 6).
  - `gapPos(self, gapIndex: int) -> QPointF` — the marker's centre in widget coordinates (test surface: synthesising clicks at real positions).
  - `horizontalScrollOffset(self) -> int` — the current scroll offset (test surface).
  - Paint: the current-word highlight rect behind its character range (in `_PALETTE.currentWord`, drawn before the text); a gap marker per gap — rendering gaps get a state-coloured underline under the whitespace span; off (zero-length) gaps get a small state-coloured hollow marker at the boundary x. Marker glyph/hover tuning is build-time (spec §7/§12); the committed pins are structural.
  - Horizontal-scroll fallback: when any line's `naturalTextWidth()` exceeds the text width, `wheelEvent` adjusts a stored scroll offset (clamped to `[0, overflow]`) and `paintEvent` translates by it. Extreme single-line overflow stays reachable; normal text never scrolls horizontally (it wraps — Task 3).

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_segment_dialog.py` (imports add `QEvent`, `QPoint`, `QPointF`, `Qt` from `PySide6.QtCore`; `QMouseEvent`, `QWheelEvent` from `PySide6.QtGui`; `QWidget` from `QtWidgets`):

```python
def _click(widget, pos) -> None:
    """Send a left-button press at ``pos`` (widget coordinates)."""
    event = QMouseEvent(
        QEvent.Type.MouseButtonPress,
        QPointF(pos),
        widget.mapToGlobal(pos),  # the 6-arg ctor; the 5-arg one warns deprecated
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    QApplication.sendEvent(widget, event)


def testPreviewHitTestFindsTheGapAndClickTogglesIt(app: QApplication) -> None:
    """A click at a gap's marker hit-tests that gap and emits tokenToggled."""
    preview = SegmentPreviewWidget()
    preview.resize(400, 100)
    preview.setRender("dogs bark loudly", [(4, 5), (9, 10)], None)
    fired: list[int] = []
    preview.tokenToggled.connect(fired.append)
    for index in (0, 1):
        pos = preview.gapPos(index)
        assert preview.tokenAt(pos.toPoint()) == index
        _click(preview, pos.toPoint())
    assert fired == [0, 1]


def testPreviewHitTestFindsZeroLengthGap(app: QApplication) -> None:
    """An off gap (zero-length span) is still hit-testable at its boundary."""
    preview = SegmentPreviewWidget()
    preview.resize(400, 100)
    # gap 0 is off: zero-length span at the dogs|bark merge boundary;
    # gap 1 is the rendered whitespace of 'dogsbark loudly'
    preview.setRender("dogsbark loudly", [(4, 4), (8, 9)], None)
    pos = preview.gapPos(0)
    assert preview.tokenAt(pos.toPoint()) == 0
    assert preview.tokenAt(QPoint(5, 500)) is None  # far outside: no token


def testPreviewScrollsOnExtremeOverflow(app: QApplication) -> None:
    """A word wider than the widget scrolls horizontally instead of wrapping."""
    preview = SegmentPreviewWidget()
    preview.resize(100, 60)
    preview.setRender("supercalifragilisticexpealidocious", [], None)
    event = QWheelEvent(
        QPointF(50, 30),
        QPointF(50, 30),
        QPoint(0, 0),
        QPoint(0, -120),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    QApplication.sendEvent(preview, event)
    assert preview.horizontalScrollOffset() > 0  # test surface accessor
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/test_segment_dialog.py -k "HitTest or Overflow" -v`
Expected: FAIL — `AttributeError` on `tokenAt` / `gapPos` / `horizontalScrollOffset` (not yet defined).

- [ ] **Step 3: Implement markers, hit-testing, toggling, and the scroll fallback**

Append to `SegmentPreviewWidget`. Hit-testing walks `lineAt(i)` (guard `isValid()` — the repo's AGENTS.md gotcha), maps y to the line by its position/height, and maps x through the line's `xToCursor`/`cursorToX` (remember: `cursorToX` returns an `(x, y)` tuple) to a character position, then matches gap spans per the tolerance rules. `mousePressEvent` calls `tokenAt` and emits `tokenToggled` on a hit. `wheelEvent` scrolls only while overflowing. `gapPos` computes the marker centre from the gap span's character position via the line's `cursorToX`.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `uv run pytest tests/test_segment_dialog.py -v`
Expected: 15 PASS.

- [ ] **Step 5: Build-time Urdu probe (spec §7 — not a committed test)**

Write a scratch script at `C:\Users\driyo\AppData\Local\Temp\opencode\urdu_preview_probe.py` that runs on the **default platform** (not offscreen — the offscreen font database is empty): constructs a `SegmentPreviewWidget`, sets an Urdu sample (e.g. `"کام.am"`-style merged/split pairs such as `"کامام"` vs `"کام ام"`), toggles a space, and prints the layout line count, glyph-run advances, and `tokenAt` results at the marker positions. Run it with `.venv/Scripts/python.exe`; confirm the merged string shapes as one run and the hit-test finds the right token. This probe is manual verification for the builder — the committed suite stays font-agnostic.

- [ ] **Step 6: Commit**

```bash
git add src/pyraya/segment_dialog.py tests/test_segment_dialog.py
git commit -m "feat(widget): add token hit-testing and markers to the segment preview"
```

---

### Task 5: Dialog skeleton and phrase navigation

**Files:**
- Modify: `src/pyraya/segment_dialog.py` (append)
- Test: `tests/test_segment_dialog.py` (append)

**Interfaces:**
- Consumes: `ProofreadHost`, `MockProofreadHost`, `alignTokens`, `previewText`, `SegmentPreviewWidget` (Tasks 1–4).
- Produces:
  - `_PhraseState` — `@dataclass`: `start: int`, `end: int`, `original: str`, `split: str | None`, `words: list[str]`, `gaps: list[SpaceToken]`, `initialWords: list[str]`, `initialGapOn: list[bool]` (the per-gap `on` values at load, for Reset), `reviewed: int = 0`, `wordIndex: int = 0`.
  - `ProofreadSegmentDialog(QDialog)` — `__init__(self, items: Sequence[tuple[int, int, str]], host: ProofreadHost | None = None, parent: QWidget | None = None) -> None`; `host` defaults to `MockProofreadHost()`; window title **"Proofread Text"** (spec §11). Accessors: `itemCount() -> int`, `currentIndex() -> int`, `host` attribute (the seam instance).
  - Layout per spec §7, all box layouts, object names pinned for the tests: nav bar `phraseCounterLabel` + `navPrev`/`navNext` (`QPushButton`, text labels "Prev"/"Next"); stepper labels `stepOneLabel`/`stepTwoLabel` (created here with placeholder text; status logic lands in Task 8); `originalEdit` (read-only `QLineEdit`, the phrase's original verbatim); `segmentPreview` (`SegmentPreviewWidget`); `autoSegCheck` (created here, wired in Task 6); legend swatches `legendLocked`/`legendInserted`/`legendRemoved` (`QLabel`s); the unknown-words `QGroupBox` `unknownGroup` (contents land in Tasks 6–7); footer `resetButton` ("Reset Phrase"), `cancelButton` ("Cancel" → `reject()`), `commitButton` ("Commit All" → `accept()`, disabled until Task 8's gate).
  - Per-phrase state: one `_PhraseState` per item, built at construction (`split = host.splitPhrase(text)`, `alignTokens(text, split)`); **state persists across phrase navigation** (each phrase keeps its own); `navPrev` disabled at phrase 0, `navNext` disabled at the last (end-stop); `phraseCounterLabel` shows `Phrase {i+1} of {n}`.
  - Empty `items`: opens gracefully — `Phrase 0 of 0`, nav buttons disabled, empty preview, Commit disabled, no crash (Review Focus 1).
  - `_refreshPreview()` — derives the rendered text (`previewText`) + gap spans (character spans per gap: rendering gaps get their whitespace span; off gaps get a zero-length span at the boundary — computed by walking the rendered text) + current word span (Task 6 wires the current word; here `None`) and calls `preview.setRender`.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_segment_dialog.py` (imports add `ProofreadSegmentDialog`, `QPushButton`, `QLabel`, `QLineEdit`, `QFont`, `QWidget`). Every `findChild` call goes through the `_child` helper — a PEP 695 generic carrying the house None-assertion — so pyrefly stays clean; reuse this helper in Tasks 6–9:

```python
def _child[T: QWidget](parent: QWidget, type_: type[T], name: str) -> T:
    """`findChild` with the house None-assertion (narrowed for pyrefly)."""
    widget = parent.findChild(type_, name)
    assert widget is not None
    return widget


def _dialog(items, host=None) -> ProofreadSegmentDialog:
    """Build a segment dialog over the mock host (house helper pattern)."""
    return ProofreadSegmentDialog(items, host)


SAMPLE = [(0, 15, "dogsbark loudly"), (15, 21, "e mail"), (21, 28, "run fox")]


def testDialogTitleDefaultsAndCounter(app: QApplication) -> None:
    """Title 'Proofread Text'; the mock host is the default; the counter reads."""
    dialog = _dialog(SAMPLE)
    assert dialog.windowTitle() == "Proofread Text"
    assert isinstance(dialog.host, MockProofreadHost)
    assert dialog.itemCount() == 3
    assert dialog.currentIndex() == 0
    counter = _child(dialog, QLabel, "phraseCounterLabel")
    assert counter.text() == "Phrase 1 of 3"


def testPhraseNavigationEndStop(app: QApplication) -> None:
    """Prev/Next move through the phrases and disable at each end."""
    dialog = _dialog(SAMPLE)
    prev = _child(dialog, QPushButton, "navPrev")
    nxt = _child(dialog, QPushButton, "navNext")
    assert prev.isEnabled() is False  # at phrase 0
    nxt.click()
    assert dialog.currentIndex() == 1
    nxt.click()
    assert dialog.currentIndex() == 2
    assert nxt.isEnabled() is False  # at the last phrase
    prev.click()
    assert dialog.currentIndex() == 1
    assert prev.isEnabled() is True


def testOriginalEditShowsThePhraseVerbatim(app: QApplication) -> None:
    """The read-only Original line edit carries the phrase's original text."""
    dialog = _dialog(SAMPLE)
    original = _child(dialog, QLineEdit, "originalEdit")
    assert original.isReadOnly() is True
    assert original.text() == "dogsbark loudly"
    _child(dialog, QPushButton, "navNext").click()
    assert original.text() == "e mail"


def testEmptyItemsOpensGracefully(app: QApplication) -> None:
    """Review Focus 1: zero phrases open without crashing; nav/Commit disabled."""
    dialog = _dialog([])
    assert dialog.itemCount() == 0
    assert _child(dialog, QPushButton, "navPrev").isEnabled() is False
    assert _child(dialog, QPushButton, "navNext").isEnabled() is False
    assert _child(dialog, QPushButton, "commitButton").isEnabled() is False
    counter = _child(dialog, QLabel, "phraseCounterLabel")
    assert counter.text() == "Phrase 0 of 0"


def testPhraseStatePersistsAcrossNavigation(app: QApplication) -> None:
    """Each phrase keeps its own state while navigating (Reset is per-phrase)."""
    dialog = _dialog(SAMPLE)
    nxt = _child(dialog, QPushButton, "navNext")
    nxt.click()
    nxt.click()
    nxt.click()  # end-stop: stays at the last phrase
    assert dialog.currentIndex() == 2
    _child(dialog, QPushButton, "navPrev").click()
    _child(dialog, QPushButton, "navPrev").click()
    assert dialog.currentIndex() == 0
    state = dialog._phraseStates[2]
    assert state.words == ["run", "fox"]  # untouched by the trip


def testDialogFontPropagatesToThePreview(app: QApplication) -> None:
    """Pin 12 at the dialog level: the dialog's font reaches the preview widget."""
    dialog = _dialog(SAMPLE)
    dialog.setFont(QFont("Arial", 16))
    preview = _child(dialog, SegmentPreviewWidget, "segmentPreview")
    assert preview.font().pointSize() == 16
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/test_segment_dialog.py -k "Dialog or Navigation or Original or Empty or Persists" -v`
Expected: FAIL — `ImportError: cannot import name 'ProofreadSegmentDialog'`.

- [ ] **Step 3: Implement the dialog skeleton**

Append to `src/pyraya/segment_dialog.py`: `_PhraseState`, the constructor (state build per item, layout per spec §7 with the pinned object names), phrase navigation with end-stop, `_refreshPreview` (rendered text + gap-span computation + `setRender`), Cancel/Reset/Commit button wiring (Commit disabled), and the empty-items graceful path. The dialog takes the font at creation (`self.setFont(parent's font)` when a parent is given — Phase 2's propagation hook keeps working, spec §7); nothing hard-codes a font.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `uv run pytest tests/test_segment_dialog.py -v`
Expected: 21 PASS.

- [ ] **Step 5: Commit**

```bash
git add src/pyraya/segment_dialog.py tests/test_segment_dialog.py
git commit -m "feat(widget): add the segment dialog skeleton with phrase navigation"
```

---

### Task 6: Auto-segmentation checkbox and live two-step reflection (Model A)

**Files:**
- Modify: `src/pyraya/segment_dialog.py`
- Test: `tests/test_segment_dialog.py`

**Interfaces:**
- Consumes: `_PhraseState`, dialog skeleton (Task 5), `SpaceTokenKind`, `previewText` (Task 1), `SegmentPreviewWidget.tokenToggled` (Task 4).
- Produces:
  - `renderedWordRuns(text: str) -> list[tuple[int, int, str]]` — module function: the maximal non-space runs of *text* as `(start, end, runText)` in text coordinates (Model A's word-runs).
  - `unknownWordRuns(text: str, host: ProofreadHost) -> list[tuple[int, int, str]]` — module function: `renderedWordRuns(text)` filtered to runs where `host.isKnown(runText)` is False, in order.
  - Dialog additions: `autoSegCheck` (`QCheckBox`, default checked, object name pinned in Task 5); `_onTokenToggled(index: int)` — LOCKED gaps are inert (no state change, no signal effects); otherwise flip the gap's `on`, re-derive everything, and update the derived checkbox state (checked only while every INSERTED/REMOVED gap is `on`; programmatic `setChecked` runs signal-blocked so it cannot re-trigger the snap); `_refreshWordReview()` — recompute `unknownWordRuns`, clamp `wordIndex` to the nearest surviving word (`min(wordIndex, n - 1)`; 0 when the list is empty), refresh the current-word display, the word-nav enablement, and the preview's current-word highlight; `wordPrev`/`wordNext` buttons + `wordCounterLabel` (`Word {i+1} of {n}`) + `currentWordLabel` (the word text, emphasised); accessors `currentWord() -> str | None` and `unknownWordCount() -> int`.
  - Empty-unknown-word state (Review Focus 2): `currentWordLabel` shows `No unknown words`, the counter shows nothing, word Prev/Next disable.
  - `_resetWordReviewInputs()` — a hook clearing the current word's review inputs; Task 7 extends it with the Manual Edit box + pill selection. Every token toggle calls it (a superset of the spec's "token toggle that shifts boundaries" — the listed cases all pass, and no toggle leaves a stale box).

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_segment_dialog.py` (define the test doubles once; later tasks reuse them):

```python
class _MergeHost(MockProofreadHost):
    """'ab cd' splits to 'abcd' (a REMOVED token); every word is unknown."""

    def splitPhrase(self, text: str) -> str | None:
        return "abcd" if text == "ab cd" else None

    def isKnown(self, word: str) -> bool:
        return False


class _UnknownHeavyHost(MockProofreadHost):
    """No splits; every word unknown; one suggestion per word."""

    def splitPhrase(self, text: str) -> str | None:
        return None

    def isKnown(self, word: str) -> bool:
        return False

    def suggestions(self, word: str) -> Sequence[SuggestionOption]:
        return (SuggestionOption(word + "!", 1),)


def _preview(dialog: ProofreadSegmentDialog) -> SegmentPreviewWidget:
    """The dialog's segment preview widget."""
    return _child(dialog, SegmentPreviewWidget, "segmentPreview")


def testAutoSegCheckboxSnapsAllTokens(app: QApplication) -> None:
    """Unchecking snaps every suggestion token off (original text); checking re-applies."""
    dialog = _dialog(SAMPLE)  # phrase 1: INSERTED + LOCKED
    check = _child(dialog, QCheckBox, "autoSegCheck")
    assert check.isChecked() is True
    check.setChecked(False)
    assert _preview(dialog).renderedText() == "dogsbark loudly"  # inserted space gone
    assert check.isChecked() is False
    check.setChecked(True)
    assert _preview(dialog).renderedText() == "dogs bark loudly"


def testTokenToggleMergesAndSplitsTheWordList(app: QApplication) -> None:
    """Model A: a space off merges the words; the unknown list follows the display."""
    dialog = _dialog(SAMPLE)
    preview = _preview(dialog)
    assert dialog.unknownWordCount() == 1
    assert dialog.currentWord() == "bark"
    preview.tokenToggled.emit(0)  # the INSERTED space between dogs/bark, off
    assert preview.renderedText() == "dogsbark loudly"
    assert dialog.unknownWordCount() == 1
    assert dialog.currentWord() == "dogsbark"  # the merged run is the reviewable word
    preview.tokenToggled.emit(0)  # back on
    assert dialog.currentWord() == "bark"


def testLockedGapToggleIsInert(app: QApplication) -> None:
    """A LOCKED space is never clickable: toggling it changes nothing."""
    dialog = _dialog(SAMPLE)
    before = _preview(dialog).renderedText()
    _preview(dialog).tokenToggled.emit(1)  # the LOCKED gap
    assert _preview(dialog).renderedText() == before
    assert _child(dialog, QCheckBox, "autoSegCheck").isChecked() is True


def testAutoSegDerivedStateFollowsManualTweaks(app: QApplication) -> None:
    """One manual tweak unchecks the box; re-checking re-applies everything."""
    dialog = _dialog([(0, 5, "ab cd")], _MergeHost())
    check = _child(dialog, QCheckBox, "autoSegCheck")
    assert check.isChecked() is True  # REMOVED default on = space gone
    assert _preview(dialog).renderedText() == "abcd"
    _preview(dialog).tokenToggled.emit(0)  # REMOVED off -> space restored
    assert check.isChecked() is False  # derived: not all suggestion tokens on
    check.setChecked(True)  # snap all back on
    assert _preview(dialog).renderedText() == "abcd"


def testWordNavigationEndStopAndDropOutClamp(app: QApplication) -> None:
    """Word Prev/Next move with end-stop; a dropped current word moves to nearest."""
    dialog = _dialog([(0, 5, "ab cd")], _MergeHost())
    counter = _child(dialog, QLabel, "wordCounterLabel")
    assert dialog.unknownWordCount() == 1  # rendered 'abcd' is one unknown run
    assert counter.text() == "Word 1 of 1"
    wprev = _child(dialog, QPushButton, "wordPrev")
    wnext = _child(dialog, QPushButton, "wordNext")
    assert wprev.isEnabled() is False
    assert wnext.isEnabled() is False
    # space off -> two unknown words; nav to the second
    _preview(dialog).tokenToggled.emit(0)
    assert dialog.unknownWordCount() == 2
    assert dialog.currentWord() == "ab"
    wnext.click()
    assert dialog.currentWord() == "cd"
    assert wnext.isEnabled() is False  # end-stop at the last word
    # space back on -> the list shrinks to one; the current word clamps to nearest
    _preview(dialog).tokenToggled.emit(0)
    assert dialog.unknownWordCount() == 1
    assert dialog.currentWord() == "abcd"  # index 1 clamped to 0


def testPhraseWithoutUnknownWordsDisablesWordReview(app: QApplication) -> None:
    """Review Focus 2: a phrase with no unknown words disables the review inputs."""
    dialog = _dialog([(0, 7, "run fox")])
    assert dialog.unknownWordCount() == 0
    assert dialog.currentWord() is None
    assert _child(dialog, QLabel, "currentWordLabel").text() == "No unknown words"
    assert _child(dialog, QPushButton, "wordPrev").isEnabled() is False
    assert _child(dialog, QPushButton, "wordNext").isEnabled() is False


def testCurrentWordDisplayAndHighlight(app: QApplication) -> None:
    """Pin 6: the word text shows prominently and the preview highlights its span."""
    dialog = _dialog(SAMPLE)
    assert _child(dialog, QLabel, "currentWordLabel").text() == "bark"
    assert _child(dialog, QLabel, "wordCounterLabel").text() == "Word 1 of 1"
    # 'bark' occupies characters 5..9 of 'dogs bark loudly'
    assert _preview(dialog).currentWordSpan() == (5, 9)
```

Imports to add at the top of the test file: `QCheckBox` (QtWidgets), `Sequence` (collections.abc). `SegmentPreviewWidget`, `Qt`, `QLabel`, `QPushButton`, `SuggestionOption`, `MockProofreadHost`, `ProofreadSegmentDialog` are already imported; every `findChild` goes through the `_child` helper from Task 5.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/test_segment_dialog.py -k "AutoSeg or Token or Locked or Word or Unknown or Highlight" -v`
Expected: FAIL — `AssertionError`/`AttributeError` on the not-yet-built word-review surface (`unknownWordCount`, `currentWord`, missing `autoSegCheck` handling).

- [ ] **Step 3: Implement the reflection layer**

Append to `src/pyraya/segment_dialog.py`: `renderedWordRuns` / `unknownWordRuns` as module functions; wire `autoSegCheck` (snap-all on user `toggled`, signal-blocked derived updates); `_onTokenToggled` with the LOCKED inertness; `_refreshWordReview` with the clamp-to-nearest rule; the word-nav buttons + labels + accessors; the empty-state display; `_resetWordReviewInputs` (empty in this task — Task 7 fills it). `_refreshPreview` gains the current-word highlight span from `_refreshWordReview`.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `uv run pytest tests/test_segment_dialog.py -v`
Expected: 28 PASS.

- [ ] **Step 5: Commit**

```bash
git add src/pyraya/segment_dialog.py tests/test_segment_dialog.py
git commit -m "feat(widget): wire auto-segmentation and live word-list reflection"
```

---

### Task 7: Suggestion pills and the Manual Edit box

**Files:**
- Modify: `src/pyraya/segment_dialog.py`
- Test: `tests/test_segment_dialog.py`

**Interfaces:**
- Consumes: `SuggestionPill`, `_PALETTE` (Task 2); word-review surface (Task 6); `_resetWordReviewInputs` hook (Task 6).
- Produces:
  - Pill row: `QScrollArea` `suggestionScroll` (horizontal scroll on overflow) holding `suggestionRow` (a `QWidget` with a `QHBoxLayout`); `_rebuildSuggestions()` fills it from `host.suggestions(currentWord)` — called on every current-word change (word nav, phrase nav, re-derivation, accept/skip/learn). With no current word or no suggestions the row is empty (no crash).
  - `manualEdit` (`QLineEdit`, free-form), `learnButton`, `skipButton`, `acceptButton` (object names as in spec §7: "Learn Word" / "Skip" / "Accept Change" labels).
  - Pill selection: `_onPillChosen` — exclusive (uncheck every other pill; re-check the sender even if the click just unchecked it) and `manualEdit` set to the pill's text under a `_settingBox` guard so the guard prevents the edit-clears-selection reaction.
  - `manualEdit.textChanged`: with no `_settingBox` guard active (a real user edit), clear every pill's selection; `learnButton` enabled only when the box text is non-blank (`text.strip()`).
  - `_resetWordReviewInputs()` extended: clear `manualEdit` (guarded) + uncheck every pill. Called on word nav, phrase nav, token toggle, and (Task 8) accept/skip/learn.
  - `learnFeedback` (`QLabel`, initially empty) — the inline failure-feedback surface (Task 8 uses it).

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_segment_dialog.py`:

```python
def _pills(dialog: ProofreadSegmentDialog) -> list[SuggestionPill]:
    """The dialog's suggestion pills, in row order."""
    return dialog.findChildren(SuggestionPill, "suggestionPill")


def _box(dialog: ProofreadSegmentDialog) -> QLineEdit:
    """The dialog's Manual Edit box."""
    return _child(dialog, QLineEdit, "manualEdit")


def testPillRowRebuildsPerCurrentWord(app: QApplication) -> None:
    """Pills come from the host for the current word; empty state clears the row."""
    dialog = _dialog(SAMPLE)
    assert [p.option.text for p in _pills(dialog)] == ["bark", "barked", "barge"]
    _child(dialog, QPushButton, "navNext").click()  # 'e mail' -> rendered 'email', known
    assert _pills(dialog) == []  # no unknown words: no pills


def testPillSelectionIsExclusiveAndPopulatesTheBox(app: QApplication) -> None:
    """Clicking a pill selects it exclusively and writes its text to Manual Edit."""
    dialog = _dialog(SAMPLE)
    pills = _pills(dialog)
    pills[1].click()
    assert _box(dialog).text() == "barked"
    assert pills[1].isChecked() is True
    assert pills[0].isChecked() is False
    pills[2].click()
    assert _box(dialog).text() == "barge"
    assert pills[2].isChecked() is True
    assert pills[1].isChecked() is False
    # clicking the already-checked pill keeps it checked (choosing means selecting)
    pills[2].click()
    assert pills[2].isChecked() is True
    assert _box(dialog).text() == "barge"


def testManualEditClearsPillSelection(app: QApplication) -> None:
    """A real user edit clears the selection; a pill-driven write does not."""
    dialog = _dialog(SAMPLE)
    pills = _pills(dialog)
    pills[0].click()
    assert pills[0].isChecked() is True
    _box(dialog).setText("typed")  # user edit
    assert pills[0].isChecked() is False
    pills[1].click()  # pill-driven write keeps the selection
    assert pills[1].isChecked() is True


def testLearnButtonGatesOnNonBlankBox(app: QApplication) -> None:
    """Learn Word is enabled only while the box holds a non-blank word."""
    dialog = _dialog(SAMPLE)
    learn = _child(dialog, QPushButton, "learnButton")
    assert learn.isEnabled() is False
    _box(dialog).setText("   ")
    assert learn.isEnabled() is False
    _box(dialog).setText("bark")
    assert learn.isEnabled() is True
```

`_pills` and `_box` are defined once here and reused by Task 8; every `findChild` goes through the `_child` helper from Task 5.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/test_segment_dialog.py -k "Pill or ManualEdit or LearnButton" -v`
Expected: FAIL — `ImportError`/`AssertionError` on the not-yet-built pill row + box surface.

- [ ] **Step 3: Implement the pill row and the Manual Edit box**

Append to `src/pyraya/segment_dialog.py` per the Interfaces block. `_rebuildSuggestions` deletes the previous pills (`deleteLater`) before refilling. The `_settingBox` guard wraps every programmatic `manualEdit.setText`.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `uv run pytest tests/test_segment_dialog.py -v`
Expected: 32 PASS.

- [ ] **Step 5: Commit**

```bash
git add src/pyraya/segment_dialog.py tests/test_segment_dialog.py
git commit -m "feat(widget): add suggestion pills and the manual edit box to the segment dialog"
```

---

### Task 8: Accept Change, Skip, and Learn Word — the review actions

**Files:**
- Modify: `src/pyraya/segment_dialog.py`
- Test: `tests/test_segment_dialog.py`

**Interfaces:**
- Consumes: word-review surface (Task 6), pill row + Manual Edit (Task 7), `SpaceToken`/`gapRenders`/`previewText` (Task 1).
- Produces:
  - `reviewedCount() -> int` accessor — the current phrase's Accept/Skip press count.
  - `_acceptCurrentWord()` (acceptButton): no current word → no-op (button disabled anyway). Blank box (`text.strip() == ""`) → **no change**, `reviewed += 1`, advance (spec §12 proposal adopted: empty Accept counts as reviewed). Otherwise: map the current run's character span to the covered word tokens (compute each word token's `(start, end)` in the rendered text by accumulating `len(word)` plus each rendering gap's length; covered tokens are contiguous — a run only merges across off gaps), write the box text into the first covered token and empty the rest, `reviewed += 1`, re-derive, advance to `min(oldIndex + 1, len(newList) - 1)` (clamped to 0 when the list empties; end-stop stays at the last word), reset review inputs.
  - `_skipCurrentWord()` (skipButton): `reviewed += 1`, advance (same end-stop rule), reset inputs; no text change, no queue entry.
  - `_learnCurrentWord()` (learnButton, enabled only on a non-blank box — Task 7): `host.learn(boxText)`; success → clear `learnFeedback`, re-derive (the `isKnown` re-evaluation may drop the current word → clamp to nearest; `reviewed` does **not** increment — a word counts as reviewed only on Accept/Skip, spec §6.3), reset inputs. Failure → `learnFeedback` shows `Could not learn word` (inline, Review Focus 5); current word and list unchanged; no residue anywhere else.
  - Enablement: acceptButton/skipButton disable when there is no current word; learnButton additionally gates on the non-blank box (Task 7).

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_segment_dialog.py`:

```python
class _RejectingLearnHost(MockProofreadHost):
    """Records learns but refuses them (Review Focus 5)."""

    def learn(self, text: str) -> bool:
        self.learned.append(text)
        return False


def testAcceptChangeAppliesBoxTextAndAdvances(app: QApplication) -> None:
    """Accept writes the box text into the current run and moves to the next word."""
    dialog = _dialog([(0, 5, "ab cd")], _MergeHost())
    _preview(dialog).tokenToggled.emit(0)  # space off -> two unknown words
    assert dialog.currentWord() == "ab"
    _box(dialog).setText("zz")
    _child(dialog, QPushButton, "acceptButton").click()
    assert _preview(dialog).renderedText() == "zz cd"
    assert dialog.currentWord() == "cd"  # advanced
    assert dialog.reviewedCount() == 1
    assert _box(dialog).text() == ""  # reset


def testAcceptChangeIsPositionalWithDuplicateWords(app: QApplication) -> None:
    """Review Focus 3: the correction lands on the current occurrence, not an identical twin."""
    dialog = _dialog([(0, 8, "ab ab cd")], _UnknownHeavyHost())
    assert dialog.currentWord() == "ab"
    assert _preview(dialog).currentWordSpan() == (0, 2)  # the FIRST 'ab'
    _box(dialog).setText("zz")
    _child(dialog, QPushButton, "acceptButton").click()
    assert _preview(dialog).renderedText() == "zz ab cd"
    assert dialog.currentWord() == "ab"  # advanced to the second 'ab'
    assert _preview(dialog).currentWordSpan() == (3, 5)


def testAcceptChangeWithSpacesInBoxText(app: QApplication) -> None:
    """Review Focus 4: a free-form multi-word box text re-derives cleanly."""
    dialog = _dialog([(0, 5, "ab cd")], _UnknownHeavyHost())
    _box(dialog).setText("x y")
    _child(dialog, QPushButton, "acceptButton").click()
    assert _preview(dialog).renderedText() == "x y cd"  # the run split at the space
    assert dialog.currentWord() == "y"  # advanced within the re-derived list
    assert dialog.reviewedCount() == 1


def testEmptyBoxAcceptCountsAsReviewedWithNoChange(app: QApplication) -> None:
    """Spec §12 proposal: blank-box Accept = reviewed, no change, advance."""
    dialog = _dialog([(0, 5, "ab cd")], _UnknownHeavyHost())
    assert dialog.currentWord() == "ab"
    _child(dialog, QPushButton, "acceptButton").click()  # box untouched (blank)
    assert _preview(dialog).renderedText() == "ab cd"  # unchanged
    assert dialog.currentWord() == "cd"  # advanced
    assert dialog.reviewedCount() == 1


def testSkipAdvancesAndStaysAtTheEnd(app: QApplication) -> None:
    """Skip marks reviewed and advances; at the last word it stays (end-stop)."""
    dialog = _dialog([(0, 5, "ab cd")], _MergeHost())
    _preview(dialog).tokenToggled.emit(0)  # two unknown words
    skip = _child(dialog, QPushButton, "skipButton")
    skip.click()
    assert dialog.currentWord() == "cd"
    assert dialog.reviewedCount() == 1
    skip.click()
    assert dialog.currentWord() == "cd"  # end-stop: stays
    assert dialog.reviewedCount() == 2


def testLearnWordAddsDirectlyAndReEvaluates(app: QApplication) -> None:
    """Learn grabs the box text, bypasses dialogs, and may drop the current word."""
    host = MockProofreadHost()
    dialog = _dialog([(14, 20, "e mail")], host)
    _preview(dialog).tokenToggled.emit(0)  # REMOVED off -> 'e mail': 'e' unknown
    assert dialog.currentWord() == "e"
    _box(dialog).setText("e")
    _child(dialog, QPushButton, "learnButton").click()
    assert host.learned == ["e"]
    assert dialog.unknownWordCount() == 0  # 'e' now known: list empty
    assert dialog.currentWord() is None
    assert dialog.reviewedCount() == 0  # learn is not a review
    assert _box(dialog).text() == ""


def testLearnFailureShowsInlineFeedback(app: QApplication) -> None:
    """Review Focus 5: a refused learn shows inline feedback and changes nothing."""
    host = _RejectingLearnHost()
    dialog = _dialog(SAMPLE, host)
    assert dialog.currentWord() == "bark"
    _box(dialog).setText("bark")
    _child(dialog, QPushButton, "learnButton").click()
    assert host.learned == ["bark"]  # recorded, refused
    assert _child(dialog, QLabel, "learnFeedback").text() != ""
    assert dialog.currentWord() == "bark"  # unchanged
    assert dialog.unknownWordCount() == 1
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/test_segment_dialog.py -k "Accept or Skip or Learn" -v`
Expected: FAIL — `AssertionError` on the not-yet-wired action buttons / missing `reviewedCount`.

- [ ] **Step 3: Implement the three actions**

Append to `src/pyraya/segment_dialog.py` per the Interfaces block, including the word-token span computation (accumulate rendered offsets; a word token is covered when its span intersects the current run's span) and the advance/clamp rule.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `uv run pytest tests/test_segment_dialog.py -v`
Expected: 39 PASS.

- [ ] **Step 5: Commit**

```bash
git add src/pyraya/segment_dialog.py tests/test_segment_dialog.py
git commit -m "feat(widget): add accept, skip, and learn actions to the segment dialog"
```

---

### Task 9: Stepper, Reset Phrase, derived queue, and Commit/Cancel

**Files:**
- Modify: `src/pyraya/segment_dialog.py`
- Test: `tests/test_segment_dialog.py`

**Interfaces:**
- Consumes: everything from Tasks 1–8.
- Produces:
  - Stepper status on `stepOneLabel`/`stepTwoLabel` (pinned strings): ① done = the phrase has no INSERTED/REMOVED gaps **or** `reviewed > 0`; label `① Segment ✓` when done, else `① Segment`. ② done = `reviewed >= unknownWordCount()` (vacuously true at zero unknowns); label `② Correct words ✓` when done, `② Correct words (r/n)` while active (advisory count, spec §6.4), `② Correct words` when pending. The highlight follows the first unfinished step: **only the active step's label carries a non-empty stylesheet** (built from `_PALETTE.stepActive`); done/pending labels stay plain text (`stepDone`/`stepPending` are reserved for the Phase 2 theme migration).
  - `resetButton` ("Reset Phrase"): restores the current phrase's initial state — `words` ← copy of `initialWords`, each gap's `on` ← `initialGapOn`, `reviewed` ← 0, `wordIndex` ← 0 — then resets review inputs, the derived checkbox state, and re-renders. Per-phrase: other phrases keep their state.
  - `queuedChanges() -> list[tuple[int, int, str]]` — pure derivation across all phrases in order: `(start, end, finalText)` for every phrase whose `previewText(words, gaps)` differs from its `original`. A phrase whose default-applied segmentation already changes the text contributes an entry (spec §6.5: entries exist where final text ≠ original).
  - `commitButton` enablement: enabled only while `queuedChanges()` is non-empty (re-evaluated after every state change). Click → `accept()` (result `QDialog.Accepted`). `cancelButton` → `reject()` (result `QDialog.Rejected`), discarding everything — Phase 1 touches no document, so "discards" means no learn records, no applied state.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_segment_dialog.py`:

```python
def testStepperStatusTransitions(app: QApplication) -> None:
    """① completes when review starts or the phrase has no suggestions; ② counts."""
    dialog = _dialog(SAMPLE)
    one = _child(dialog, QLabel, "stepOneLabel")
    two = _child(dialog, QLabel, "stepTwoLabel")
    # phrase 1 has an INSERTED token: ① pending until review starts
    assert one.text() == "① Segment"
    assert two.text() == "② Correct words"
    _child(dialog, QPushButton, "skipButton").click()  # review started
    assert one.text() == "① Segment ✓"
    assert two.text() == "② Correct words (1/1)"  # advisory count while active
    # a phrase with no suggestions completes ① immediately
    dialog2 = _dialog([(0, 7, "run fox")])
    assert _child(dialog2, QLabel, "stepOneLabel").text() == "① Segment ✓"
    assert _child(dialog2, QLabel, "stepTwoLabel").text() == "② Correct words ✓"


def testStepperHighlightsTheFirstUnfinishedStep(app: QApplication) -> None:
    """The first unfinished step carries the emphasis; later steps stay plain."""
    dialog = _dialog(SAMPLE)
    one = _child(dialog, QLabel, "stepOneLabel")
    two = _child(dialog, QLabel, "stepTwoLabel")
    assert one.styleSheet() != ""  # ① unfinished: active
    assert two.styleSheet() == ""  # ② pending: plain
    _child(dialog, QPushButton, "skipButton").click()
    # ① done (review started), ② done (1/1): no unfinished step remains
    assert one.styleSheet() == ""
    assert two.styleSheet() == ""


def testResetPhraseRestoresInitialState(app: QApplication) -> None:
    """Reset restores tokens, corrections, review flags — per phrase."""
    dialog = _dialog(SAMPLE)
    _preview(dialog).tokenToggled.emit(0)  # INSERTED off -> the run merges to 'dogsbark'
    _box(dialog).setText("barked")
    _child(dialog, QPushButton, "acceptButton").click()  # a correction + review
    assert _preview(dialog).renderedText() == "barked loudly"  # the merged run corrected
    assert dialog.reviewedCount() == 1
    _child(dialog, QPushButton, "navNext").click()  # phrase 2
    _child(dialog, QPushButton, "navPrev").click()  # back to phrase 1
    _child(dialog, QPushButton, "resetButton").click()
    assert _preview(dialog).renderedText() == "dogs bark loudly"  # tokens restored
    assert dialog.reviewedCount() == 0
    assert dialog.currentWord() == "bark"  # word index reset
    assert _box(dialog).text() == ""
    assert _child(dialog, QCheckBox, "autoSegCheck").isChecked() is True
    # phrase 2 kept its own state through the trip
    _child(dialog, QPushButton, "navNext").click()
    assert _child(dialog, QLineEdit, "originalEdit").text() == "e mail"


def testQueuedChangesDerivesAcrossPhrases(app: QApplication) -> None:
    """Entries exist exactly where a phrase's final text differs from its original."""
    dialog = _dialog(SAMPLE)
    # phrase 1: applied segmentation changes the text; phrase 2: 'e mail' -> 'email';
    # phrase 3: 'run fox' renders unchanged
    assert dialog.queuedChanges() == [
        (0, 15, "dogs bark loudly"),
        (15, 21, "email"),
    ]
    # a correction joins the queue
    _box(dialog).setText("barked")
    _child(dialog, QPushButton, "acceptButton").click()
    assert dialog.queuedChanges()[0] == (0, 15, "dogs barked loudly")


def testCommitEnabledOnlyWhenTheQueueIsNonEmpty(app: QApplication) -> None:
    """Commit gates on 'at least one edit' — the derived queue's non-emptiness."""
    dialog = _dialog([(0, 7, "run fox")])  # renders unchanged: empty queue
    assert _child(dialog, QPushButton, "commitButton").isEnabled() is False
    assert dialog.queuedChanges() == []
    dialog2 = _dialog(SAMPLE)
    assert _child(dialog2, QPushButton, "commitButton").isEnabled() is True


def testCommitAcceptsAndCancelRejects(app: QApplication) -> None:
    """Commit All closes Accepted; Cancel closes Rejected and discards."""
    host = MockProofreadHost()
    dialog = _dialog(SAMPLE, host)
    _child(dialog, QPushButton, "commitButton").click()
    assert dialog.result() == QDialog.DialogCode.Accepted
    assert host.learned == []  # nothing learned en route

    otherHost = MockProofreadHost()
    other = _dialog(SAMPLE, otherHost)
    _box(other).setText("bark")
    _child(other, QPushButton, "learnButton").click()
    assert otherHost.learned == ["bark"]
    _child(other, QPushButton, "cancelButton").click()
    assert other.result() == QDialog.DialogCode.Rejected
    # discarding means no further state changes: the queue is still derivable,
    # and the dialog never touched a document (Phase 1 has none)
    assert other.queuedChanges() != []
```

Imports to add: `QDialog` (QtWidgets). The `_child` / `_box` / `_preview` helpers and `MockProofreadHost` come from the Task 5 / 7 / 8 blocks. Two sync corrections vs. the original draft: `testResetPhraseRestoresInitialState`'s intermediate assertion is `"barked loudly"` (its `tokenToggled.emit(0)` merges the dogs|bark run to `dogsbark`, so the accepted text rewrites the merged run — the no-toggle sibling keeps `"dogs barked loudly"`), and `testCommitAcceptsAndCancelRejects` builds explicit `MockProofreadHost` instances (pyrefly rejects `.learned` on the `ProofreadHost` protocol).

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/test_segment_dialog.py -k "Stepper or Reset or Queued or Commit" -v`
Expected: FAIL — `AssertionError` on the stepper strings / queue / gates.

- [ ] **Step 3: Implement the stepper, reset, queue, and gates**

Append to `src/pyraya/segment_dialog.py` per the Interfaces block. `queuedChanges` is a pure function of the phrase states (no incremental bookkeeping — spec §6.1). Re-evaluate the commit gate and the stepper after every state change (token toggle, accept/skip/learn, reset, phrase navigation).

- [ ] **Step 4: Run the tests to verify they pass**

Run: `uv run pytest tests/test_segment_dialog.py -v`
Expected: 45 PASS.

- [ ] **Step 5: Commit**

```bash
git add src/pyraya/segment_dialog.py tests/test_segment_dialog.py
git commit -m "feat(widget): add stepper, reset, derived queue, and commit to the segment dialog"
```

---

### Task 10: Whole-branch verification, scratch viewer, and docs

**Files:**
- Modify: `AGENTS.md` (repo-layout + testing + one Gotchas entry)
- Scratch (not committed): `C:\Users\driyo\AppData\Local\Temp\opencode\proofread_dialog_viewer.py`
- Test: `tests/test_segment_dialog.py` (full-suite run only)

**Interfaces:**
- Consumes: the complete feature (Tasks 1–9).
- Produces: a green branch state + accurate docs. No new code in `src/`.

- [ ] **Step 1: Run the whole test suite**

Run: `uv run pytest`
Expected: PASS — the new `tests/test_segment_dialog.py` (45 tests) plus every pre-existing suite. Phase 1 is purely additive: `test_proofread.py` and the rest must be untouched and green.

- [ ] **Step 2: Run the quality gates**

Run: `uv run ruff check`, then `uv run ruff format src tests`, then `uv run pyrefly check`
Expected: all clean. (Known pre-existing nit: `ruff format --check` over all of `docs/` flags the historical `2026-11-15-gutter.md` plan — leave it; the format scope is `src tests`.)

- [ ] **Step 3: Build and run the scratch viewer (spec §9)**

Write `C:\Users\driyo\AppData\Local\Temp\opencode\proofread_dialog_viewer.py`: a `QApplication` + a `ProofreadSegmentDialog(items=SAMPLE_PHRASES, host=MockProofreadHost())` shown with `dialog.show()` + `app.exec()`, where `SAMPLE_PHRASES` is the plan's `SAMPLE` list (plus optionally the `_MergeHost`-style phrases for a richer click-through). Run it with `.venv/Scripts/python.exe` on the **default platform** (a real window — this is the manual click-through tool, not the offscreen suite). Verify by hand: token clicks toggle and the word list follows; pills populate the box; accept/skip/learn behave; the stepper updates; Reset restores; Commit/Cancel close. Do **not** commit the viewer.

- [ ] **Step 4: Update `AGENTS.md`**

Three surgical edits (the repo convention: documented state stays accurate):
1. **Repository layout** — add `segment_dialog.py` to the `src/pyraya/` listing (one line: the Phase 1 proofread segment dialog — host seam, preview widget, suggestion pill, dialog; not yet wired into the widget) and `test_segment_dialog.py` to the `tests/` listing.
2. **Testing** — add a short paragraph for the new suite: Phase 1 pins (token semantics, auto-seg, two-step reflection, pills, dual-feed, current-word display, navigation, review flow, Reset, derived queue, host-plane seam, font-following), offscreen, mock host, no engine.
3. **Gotchas** — one entry recording the grounded Qt facts this feature depends on: `QTextLayout` does not wrap on its own in PySide6 6.12 (`createLine()` with `WrapMode.WordWrap` yields one unbounded line; no width setter); a single-block `QTextDocument` with `setTextWidth` + `WordWrap` wraps at word boundaries and its `block.layout()` is the one shaping run; extreme overflow (a word wider than the width) stays on one overflowing line — the preview's horizontal scroll is the fallback.

`README.md` is deliberately **not** touched: the dialog is not wired into the widget and not user-visible in Phase 1 (spec §3); its README entry belongs to the Phase 2 integration.

- [ ] **Step 5: Commit**

```bash
git add AGENTS.md
git commit -m "docs: record the segment dialog phase 1 state"
```

---

## Out of scope (Phase 2 — do not build here)

Engine adapter over `ProofreadHost` (`segmentPhrase` / `hasWord` / `suggestArabicTiers` + direct-vocabulary learn); document phrase collection; the RTL / Arabic-script render pass (the one-call `setLayoutDirection` flip); palette → `theme.py` token migration; widget integration (`_applyProofreadChanges`-style application, overlay inertness, font propagation wiring, menu gating, `hasErrors` latch); retirement of the old `ProofreadDialog`; re-export / `__all__` additions.






