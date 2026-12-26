# PyRaya Proofread Segmentation Editing — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the proofread dialog's segmentation manually editable — arm-and-step boundary shift, select-to-edit known words — with a visual current-target tint marking the word under review.

**Architecture:** Three layers ride the existing dialog contracts. The preview widget (`PhrasePreviewWidget`) gains the interaction surface — tint painting, Ctrl+click arming with an inverted-triangle badge, step keys, double-click word selection — and emits high-level signals; the dialog (`ProofreadDialog`) owns all state (armed gap, known-word target, baseline mutation) and runs the established segmentation-change pipeline; a new `ProofreadTokens.currentWordTint` theme token carries the tint colour. The dialog stays str→str and seam-only; the widget wiring is untouched.

**Tech Stack:** Python ≥ 3.13, PySide6 (Qt 6.12), pytest (offscreen), uv, ruff, pyrefly.

**Spec:** `docs/superpowers/specs/2026-12-26-proofread-segmentation-editing-design.md`

## Global Constraints

- Run everything through `uv` (`uv run pytest`, `uv run ruff …`, `uv run pyrefly check`); tests run headless via the `app` fixture's offscreen platform and the single shared `QApplication` — never `QApplication.exec()` in a test.
- Done-gate per task: `uv run pytest tests/test_proofread_dialog.py tests/test_theme.py -q` green, plus `uv run ruff check`, `uv run ruff format --check src tests`, and `uv run pyrefly check` clean (pyrefly's "5 warnings not shown" line is the baseline, not a failure). Full `uv run pytest -n auto` before declaring the feature done.
- `proofread_dialog.py`'s source-scan pins stand: no `romanalfaz` / `roman_input` / `RomanInputEngine` / `pyraya.proofread` imports, and **no `QColor(` literal call** — the computed alpha-copy idiom (`QColor(c.red(), c.green(), c.blue(), a)`) is fine, but every colour comes from a theme token or a role.
- Naming: camelCase methods/functions, PascalCase classes/constants/dataclasses; type hints + Google-style docstrings (reST `:class:` cross-refs) on public API; lines ≤ 100 chars (ruff).
- No new third-party dependencies. No new exported names in `pyraya/__init__.py` (the feature is internal to the dialog + theme; `ProofreadTokens` keeps its export path).
- Commit style: Conventional Commits `<type>(<scope>): <summary>`. Scope `widget` for the dialog/theme feature tasks (the proofread-dialog precedent), `docs` for the documentation task. No `!`/BREAKING footer — no public contract or stored-tag change.
- Never stage IDE/editor files. Windows console is cp1252 — set `PYTHONIOENCODING=utf-8` only if a script prints non-ASCII; tests never print it.
- Qt facts probed on this machine (PySide6 6.12) that the plan relies on: `QTextLine.textStart` exists but `textEnd` does **not** (a line's end is the next line's `textStart`; the last line ends at the text length); `QTextLayout.logicalPosition`/`visualPosition` do **not** exist (geometry uses `cursorToX`); a double-click delivers `press(MouseButtonPress)`, `release`, then `MouseButtonDblClick`, whose default `mouseDoubleClickEvent` forwards into `mousePressEvent` — so `mouseDoubleClickEvent` must be overridden explicitly and must **not** call `super()` (that would re-toggle the marker).

## Review Focus

The five input classes / failure modes the spec implies that no single task's happy-path test would catch:

1. **RTL boundary-step direction** — in the RTL (Urdu) preview, Left/Right must migrate the boundary in the *visual* direction; a naive string-index increment moves it the opposite way (the exact bug class the `tokenAt` min..max lesson came from). Pinned: Task 3 `testStepEdgeCharIsDirectionAgnosticAcrossScripts` (geometry) and Task 5 `testStepMovesTheBoundaryInVisualDirection` (end-to-end mutation).
2. **Collapse hard stop** — stepping a word of length 1 toward zero must be refused silently (no empty token, no crash, arm kept). Pinned: Task 5 `testStepAtTheCollapseLimitIsRefused`.
3. **Stale coordinates after a spell correction** — the tint and the covered-token mapping must read *rendered* coordinates once a correction has shifted word lengths; segmented-coordinate spans misplace the marker. Pinned: Task 7 `testTintRidesTheSlotThroughACorrection` and Task 6 `testKnownTargetCoveredTokensReadRenderedCoordinates`.
4. **Accepted staleness on a step** — a boundary step on an accepted phrase must clear `accepted` (re-acceptance required), mirroring the ON-toggle rule. Pinned: Task 5 `testStepClearsTheAcceptedFlag`.
5. **Double-click vs marker territory** — a double-click landing in a gap marker's hit zone must not also select a word (the marker gesture wins), and the forwarded `MouseButtonDblClick` must not re-toggle. Pinned: Task 4 `testDoubleClickInMarkerTerritorySelectsNothing`.

## File Structure

- **Modify** `src/pyraya/theme.py` — `ProofreadTokens.currentWordTint` (Task 1).
- **Modify** `src/pyraya/proofread_dialog.py` — the preview widget's interaction surface (Tasks 2, 3, 4) and the dialog's state machines (Tasks 5, 6, 7). One module, three responsibilities added in sequence; no new module (the feature is internal to the dialog).
- **Modify** `tests/test_theme.py` (Task 1), `tests/test_proofread_dialog.py` (Tasks 2–7).
- **Modify** `AGENTS.md`, `README.md`, `CHANGELOG.md` (Task 8).
- **No change** to `src/pyraya/pyraya_widget.py`, `src/pyraya/proofread_host.py`, `src/pyraya/__init__.py`.

Task order: 1 → 2 → 3 → 4 → 5 → 6 → 7 → 8. Task 1 is independent; 2 needs 1; 3 needs 2 (shared `paintEvent`); 4 is independent of 3 but follows it (shared mouse handling); 5 needs 3; 6 needs 4 and 2; 7 needs 2, 5, 6; 8 needs all.

---

### Task 1: Theme token — `ProofreadTokens.currentWordTint`

**Files:**
- Modify: `src/pyraya/theme.py` — `ProofreadTokens` dataclass (:29-56), `LightStop.proofread` (:168-175), `DarkStop.proofread` (:209-216)
- Test: `tests/test_theme.py` — `testLightStopProofreadTokensHoldTheRetunedPalette` (:139), `testDarkStopProofreadTokensHoldTheFirstGuesses` (:155)

**Interfaces:**
- Consumes: nothing (first task).
- Produces: `ProofreadTokens.currentWordTint: QColor` — a pre-alpha'd wash colour, one value per stop, read by the preview's tint painting (Task 2) at `theme.proofread.currentWordTint`.

- [ ] **Step 1: Write the failing test**

Extend both stop pins in `tests/test_theme.py` (add one assertion to each existing test):

```python
# in testLightStopProofreadTokensHoldTheRetunedPalette:
assert proofread.currentWordTint == QColor(0x3B, 0x82, 0xF6, 48)

# in testDarkStopProofreadTokensHoldTheFirstGuesses:
assert proofread.currentWordTint == QColor(0x60, 0xA5, 0xFA, 64)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_theme.py -q`
Expected: FAIL with `AttributeError: currentWordTint` (the field does not exist yet).

- [ ] **Step 3: Add the field to `ProofreadTokens` and both stops**

In `src/pyraya/theme.py`: add `currentWordTint: QColor` as the last field of the `ProofreadTokens` dataclass (after `toggleKnob`), with a docstring line: *"The current-target wash — the translucent tint painted beneath the word under review in the preview."* Then add the value to each stop's `proofread=ProofreadTokens(...)` bundle:

- Light: `currentWordTint=QColor(0x3B, 0x82, 0xF6, 48),` (primary blue `#3B82F6` at alpha 48)
- Dark: `currentWordTint=QColor(0x60, 0xA5, 0xFA, 64),` (the dark stop's brighter primary `#60A5FA` at alpha 64)

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_theme.py -q`
Expected: PASS.

- [ ] **Step 5: Lint + type-check, then commit**

Run: `uv run ruff check && uv run ruff format --check src tests && uv run pyrefly check`
Expected: clean.

```bash
git add src/pyraya/theme.py tests/test_theme.py
git commit -m "feat(widget): add the current-target tint token to the proofread bundle"
```

---

### Task 2: Preview — current-target tint painting

**Files:**
- Modify: `src/pyraya/proofread_dialog.py` — `PhrasePreviewWidget.__init__` (:1004-1023), `paintEvent` (:1303-1355); new method `setCurrentWordSpan` and helper `_paintCurrentTint`
- Test: `tests/test_proofread_dialog.py` — new tests near the preview paint pins (:762-844)

**Interfaces:**
- Consumes: `ProofreadTokens.currentWordTint` (Task 1), `resolveTheme`, the existing per-line geometry idiom (`layout.lineAt`, `line.textStart`, `line.cursorToX`, `line.y()`, `line.height()`).
- Produces: `PhrasePreviewWidget.setCurrentWordSpan(span: tuple[int, int] | None) -> None` — stores the current review target's character span in the rendered text and repaints (paint-only; no document mutation). `None` clears it. Task 7 calls it from `_refreshTint`; the per-paint reader is `_paintCurrentTint`.

- [ ] **Step 1: Write the failing tests**

Add three tests (house idiom: `preview.grab().toImage()` + `_imageHasColor`; the tint is a translucent wash over the `Base` surface, so assert the *composite* reads close to the token, not the raw token):

```python
def testCurrentTargetTintPaintsBeneathTheGlyphs(app: QApplication) -> None:
    """setCurrentWordSpan paints the wash over the word's run rect."""
    preview = PhrasePreviewWidget()
    preview.resize(400, 100)
    preview.setRender("dogs bark loudly", [GapSpan(4, 5, SpaceTokenKind.INSERTED)], [])
    # No span: no wash.
    image = preview.grab().toImage()
    assert not _imageHasColor(image, LightStop.proofread.currentWordTint, tolerance=8)
    # Span over 'bark' (5..9): the wash appears.
    preview.setCurrentWordSpan((5, 9))
    image = preview.grab().toImage()
    assert _imageHasColor(image, LightStop.proofread.currentWordTint, tolerance=40)


def testCurrentTargetTintFollowsTheDarkPalette(app: QApplication) -> None:
    """The wash re-resolves from the dark stop on a palette swap (per paint)."""
    preview = PhrasePreviewWidget()
    preview.resize(400, 100)
    preview.setRender("dogs bark loudly", [], [])
    preview.setCurrentWordSpan((0, 4))
    palette = preview.palette()
    palette.setColor(QPalette.ColorRole.Base, QColor(0x1E, 0x1E, 0x1E))
    preview.setPalette(palette)
    image = preview.grab().toImage()
    assert _imageHasColor(image, DarkStop.proofread.currentWordTint, tolerance=48)


def testCurrentTargetTintNoneClearsIt(app: QApplication) -> None:
    """setCurrentWordSpan(None) removes the wash."""
    preview = PhrasePreviewWidget()
    preview.resize(400, 100)
    preview.setRender("dogs bark loudly", [], [])
    preview.setCurrentWordSpan((5, 9))
    assert _imageHasColor(preview.grab().toImage(), LightStop.proofread.currentWordTint, tolerance=40)
    preview.setCurrentWordSpan(None)
    assert not _imageHasColor(preview.grab().toImage(), LightStop.proofread.currentWordTint, tolerance=8)
```

Note: the dark-palette test needs `QPalette` imported in the test module (already imported at :22) and `DarkStop` (already imported at :62).

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_proofread_dialog.py -k CurrentTargetTint -q`
Expected: FAIL with `AttributeError: 'PhrasePreviewWidget' object has no attribute 'setCurrentWordSpan'`.

- [ ] **Step 3: Implement the state, setter, and painting**

In `PhrasePreviewWidget.__init__`, add `self._currentSpan: tuple[int, int] | None = None` alongside the other state fields. Add the public setter (docstring per house style):

```python
def setCurrentWordSpan(self, span: tuple[int, int] | None) -> None:
    """Mark the current review target's word run with the focus tint.

    Args:
        span: the target's ``(start, end)`` character span in the rendered
            text, or ``None`` for no target. Paint-only — the wash resolves
            from the theme per paint, so a palette swap re-colours it with no
            re-shape.
    """
    self._currentSpan = span
    self.update()
```

Add the painting helper (called from `paintEvent` inside the per-block loop, **before** `layout.draw` so the glyphs sit on top, and after the surface/border fill):

```python
def _paintCurrentTint(
    self, painter: QPainter, layout: QTextLayout, y: float, offset: QPointF
) -> None:
    """Paint the current target's wash: one rect per line the span touches.

    The span's character range is intersected with each line's range
    (``QTextLine.textStart``; the next line's ``textStart`` is the boundary,
    the last line ends at the text length — ``textEnd`` is not in the stubs).
    The x extent is ``min..max`` of the line's ``cursorToX`` at the clipped
    ends (RTL-safe, the ``tokenAt`` idiom); the y band is the line's full
    height. The colour is the stop's ``currentWordTint``, resolved per paint.
    """
    if self._currentSpan is None:
        return
    start, end = self._currentSpan
    text = self._text
    theme = resolveTheme(self.palette())
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(theme.proofread.currentWordTint)
    lineCount = layout.lineCount()
    for i in range(lineCount):
        line = layout.lineAt(i)
        lineStart = line.textStart()
        lineEnd = layout.lineAt(i + 1).textStart() if i + 1 < lineCount else len(text)
        lo = max(start, lineStart)
        hi = min(end, lineEnd)
        if lo >= hi:
            continue
        x1, _ = cast("tuple[float, float]", line.cursorToX(lo))
        x2, _ = cast("tuple[float, float]", line.cursorToX(hi))
        rectX = min(x1, x2) + offset.x()
        rectW = abs(x2 - x1)
        painter.drawRect(QRectF(rectX, y + line.y(), rectW, line.height()))
```

(`QRectF` is already imported at :23; `cast` at :17.) In `paintEvent`, inside the `while block.isValid()` loop, call `self._paintCurrentTint(painter, layout, y, offset)` immediately before `self._paintGapMarkers(painter, layout, y, offset)`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_proofread_dialog.py -k CurrentTargetTint -q`
Expected: PASS (3 tests). If the wash is too faint for the tolerance, lower the assertion tolerance rather than changing the token — the wash is deliberately subtle.

- [ ] **Step 5: Lint + type-check, then commit**

Run: `uv run ruff check && uv run ruff format --check src tests && uv run pyrefly check`
Expected: clean.

```bash
git add src/pyraya/proofread_dialog.py tests/test_proofread_dialog.py
git commit -m "feat(widget): paint the current-target tint in the phrase preview"
```

---

### Task 3: Preview — boundary-shift interaction surface (arm, badge, step keys, geometry)

**Files:**
- Modify: `src/pyraya/proofread_dialog.py` — `PhrasePreviewWidget`: signals + `__init__` (:1002-1023), `mousePressEvent` (:1212-1220), new `focusOutEvent` override (Qt routes `FocusOut` here, **never** to `changeEvent` — probed), `_paintGapMarkers` (:1357-1407); new `setArmedGap`, `keyPressEvent`, `stepEdgeChar`; new module constants near :911-918; new imports `QKeyEvent`, `QPolygonF`, `QFocusEvent` (QtGui)
- Test: `tests/test_proofread_dialog.py` — new tests near the hit-test pins (:377-510)

**Interfaces:**
- Consumes: Task 2's `_paintCurrentTint` call site (shared `paintEvent`); the existing `tokenAt`, `_gapSpans`, `_text`.
- Produces (the dialog connects these in Task 5):
  - `tokenArmRequested = Signal(object)` — carries the hit gap index (`int`) or `None` (Ctrl+click landed on no marker).
  - `tokenDisarmRequested = Signal()` — Esc, a plain click while armed, or FocusOut while armed.
  - `boundaryStep = Signal(int)` — `-1` (visual left) / `+1` (visual right), emitted on Left/Right while armed.
  - `setArmedGap(index: int | None) -> None` — paint-only badge + focus-policy management; a no-change call is silent.
  - `stepEdgeChar(gapIndex: int, direction: int) -> int | None` — the logical position (in the rendered text) of the character the armed boundary swaps with; `None` when the layout cannot answer.

- [ ] **Step 1: Write the failing tests**

Add two test helpers near `_click` (:363) and the tests near the hit-test pins. The helpers:

```python
def _clickWithMods(widget: QWidget, pos: QPoint, modifiers: Qt.KeyboardModifier) -> None:
    """Send a left-button press with *modifiers* at ``pos`` (widget coordinates)."""
    event = QMouseEvent(
        QEvent.Type.MouseButtonPress,
        QPointF(pos),
        widget.mapToGlobal(pos),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        modifiers,
    )
    QApplication.sendEvent(widget, event)


def _key(widget: QWidget, key: int, modifiers: Qt.KeyboardModifier = Qt.KeyboardModifier.NoModifier) -> None:
    """Send a key press to ``widget``."""
    event = QKeyEvent(QEvent.Type.KeyPress, key, modifiers)
    QApplication.sendEvent(widget, event)
```

(`QKeyEvent` must be added to the test module's `PySide6.QtGui` import.) The tests:

```python
def testCtrlClickRequestsArmAndPlainClickToggles(app: QApplication) -> None:
    """Ctrl+left-click emits tokenArmRequested with the hit index; a plain click
    over a marker still toggles (the historic gesture is untouched)."""
    preview = PhrasePreviewWidget()
    preview.resize(400, 100)
    preview.setRender(
        "dogs bark loudly", [GapSpan(4, 5, SpaceTokenKind.INSERTED), GapSpan(9, 10, SpaceTokenKind.LOCKED)], []
    )
    armed: list[object] = []
    toggled: list[int] = []
    preview.tokenArmRequested.connect(armed.append)
    preview.tokenToggled.connect(toggled.append)
    ctrl = Qt.KeyboardModifier.ControlModifier
    _clickWithMods(preview, preview.gapPos(0).toPoint(), ctrl)
    _clickWithMods(preview, preview.gapPos(5).toPoint(), ctrl)  # no marker here
    assert armed == [0, None]
    _click(preview, preview.gapPos(0).toPoint())  # plain click still toggles
    assert toggled == [0]


def testPlainClickWhileArmedDisarmsOnly(app: QApplication) -> None:
    """A plain left-click while armed emits tokenDisarmRequested and swallows
    the toggle."""
    preview = PhrasePreviewWidget()
    preview.resize(400, 100)
    preview.setRender("dogs bark loudly", [GapSpan(4, 5, SpaceTokenKind.INSERTED)], [])
    preview.setArmedGap(0)
    disarmed: list[int] = []
    toggled: list[int] = []
    preview.tokenDisarmRequested.connect(lambda: disarmed.append(1))
    preview.tokenToggled.connect(toggled.append)
    _click(preview, preview.gapPos(0).toPoint())
    assert disarmed == [1]
    assert toggled == []  # the toggle was swallowed


def testStepKeysAndEscWhileArmed(app: QApplication) -> None:
    """Left/Right emit boundaryStep(∓1); Esc emits tokenDisarmRequested —
    only while a gap is armed."""
    preview = PhrasePreviewWidget()
    preview.resize(400, 100)
    preview.setRender("dogs bark loudly", [GapSpan(4, 5, SpaceTokenKind.INSERTED)], [])
    steps: list[int] = []
    disarmed: list[int] = []
    preview.boundaryStep.connect(steps.append)
    preview.tokenDisarmRequested.connect(lambda: disarmed.append(1))
    # Not armed: keys are inert.
    _key(preview, Qt.Key.Key_Left)
    _key(preview, Qt.Key.Key_Escape)
    assert steps == [] and disarmed == []
    preview.setArmedGap(0)
    _key(preview, Qt.Key.Key_Left)
    _key(preview, Qt.Key.Key_Right)
    _key(preview, Qt.Key.Key_Escape)
    assert steps == [-1, 1]
    assert disarmed == [1]


def testSetArmedGapManagesFocusPolicy(app: QApplication) -> None:
    """Arming sets StrongFocus (and focus); disarming restores NoFocus; a
    no-change call is silent."""
    preview = PhrasePreviewWidget()
    preview.resize(400, 100)
    preview.setRender("dogs bark loudly", [GapSpan(4, 5, SpaceTokenKind.INSERTED)], [])
    assert preview.focusPolicy() == Qt.FocusPolicy.NoFocus
    preview.setArmedGap(0)
    assert preview.focusPolicy() == Qt.FocusPolicy.StrongFocus
    preview.setArmedGap(None)
    assert preview.focusPolicy() == Qt.FocusPolicy.NoFocus


def testStepEdgeCharIsDirectionAgnosticAcrossScripts(app: QApplication) -> None:
    """stepEdgeChar returns the crossing character's logical position, read
    off the rendered geometry — LTR and RTL map the visual direction
    oppositely (probed: LTR x(3)<x(4), RTL x(3)>x(4))."""
    preview = PhrasePreviewWidget()
    preview.resize(400, 100)
    preview.setRender("abc def", [GapSpan(3, 4, SpaceTokenKind.INSERTED)], [])
    assert preview.stepEdgeChar(0, -1) == 2  # left crosses the left word's last char
    assert preview.stepEdgeChar(0, +1) == 4  # right crosses the right word's first char
    preview.setRender("کام کر", [GapSpan(3, 4, SpaceTokenKind.INSERTED)], [])
    assert preview.stepEdgeChar(0, -1) == 4  # RTL left crosses the logical-right word's first char
    assert preview.stepEdgeChar(0, +1) == 2  # RTL right crosses the logical-left word's last char
    # Off gap and out-of-range: None.
    preview.setRender("dogsbark", [GapSpan(4, 4, SpaceTokenKind.INSERTED)], [])
    assert preview.stepEdgeChar(0, -1) is None
    assert preview.stepEdgeChar(7, -1) is None
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_proofread_dialog.py -k "CtrlClick or ArmedDisarms or StepKeys or SetArmedGap or StepEdgeChar" -q`
Expected: FAIL — `PhrasePreviewWidget` has no `tokenArmRequested` / `setArmedGap` / `stepEdgeChar` yet.

- [ ] **Step 3: Implement the signals, state, and interaction**

Add the module constants near the glyph constants (:911-918):

```python
_BADGE_WIDTH = 8.0  # px: the armed marker's inverted-triangle badge width
_BADGE_HEIGHT = 6.0  # px: the badge's height (apex down)
_BADGE_GAP = 2.0  # px: the badge's gap above the marker glyph
```

Add `QKeyEvent` and `QPolygonF` to the `PySide6.QtGui` import block. On `PhrasePreviewWidget`, add the signals after `tokenToggled = Signal(int)`:

```python
tokenArmRequested = Signal(object)  # int | None: the hit gap index, or None
tokenDisarmRequested = Signal()
boundaryStep = Signal(int)  # -1 visual left, +1 visual right
```

In `__init__`, add `self._armedGap: int | None = None` with the other state. Add `setArmedGap`:

```python
def setArmedGap(self, index: int | None) -> None:
    """Arm (or disarm) the gap whose marker carries the badge.

    Arming gives the preview keyboard focus (StrongFocus) so the step keys
    reach it; disarming restores NoFocus. The badge is paint-only; a
    no-change call is silent (it must not re-trigger FocusOut on disarm).
    """
    if self._armedGap == index:
        return
    self._armedGap = index
    if index is not None:
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setFocus()
    else:
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    self.update()
```

Rewrite `mousePressEvent` (Ctrl+click arms; a plain click while armed disarms only; otherwise the historic toggle):

```python
def mousePressEvent(self, event: QMouseEvent) -> None:
    """Left press: Ctrl arms the hit marker, a plain click while armed
    disarms (swallowing the toggle), otherwise it toggles the hit marker."""
    if event.button() == Qt.MouseButton.LeftButton:
        ctrl = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        index = self.tokenAt(event.position().toPoint())
        if ctrl:
            self.tokenArmRequested.emit(index)
            event.accept()
            return
        if self._armedGap is not None:
            self.tokenDisarmRequested.emit()
            event.accept()
            return
        if index is not None:
            self.tokenToggled.emit(index)
            event.accept()
            return
    super().mousePressEvent(event)
```

Add `keyPressEvent` (step keys + Esc, only while armed and unmodified):

```python
def keyPressEvent(self, event: QKeyEvent) -> None:
    """While armed: Left/Right step the boundary in the visual direction,
    Esc disarms. Unmodified keys only; everything else passes through."""
    if self._armedGap is not None and event.modifiers() == Qt.KeyboardModifier.NoModifier:
        key = event.key()
        if key == Qt.Key.Key_Left:
            self.boundaryStep.emit(-1)
            event.accept()
            return
        if key == Qt.Key.Key_Right:
            self.boundaryStep.emit(1)
            event.accept()
            return
        if key == Qt.Key.Key_Escape:
            self.tokenDisarmRequested.emit()
            event.accept()
            return
    super().keyPressEvent(event)
```

Disarm on focus loss: override `focusOutEvent` (Qt delivers `FocusOut` here, **never** to `changeEvent` — probed on PySide6 6.12; the original plan's `changeEvent` branch was dead code). Leaving the armed preview ends the mode:

```python
def focusOutEvent(self, event: QFocusEvent) -> None:
    super().focusOutEvent(event)
    if self._armedGap is not None:
        self.tokenDisarmRequested.emit()
```

Defense in depth: the navigation / segmentation drop points (`_showPhrase`, `_resetPhrase`, `_onAutoSegToggled`) also call a shared `_dropArm()` funnel, so a programmatic gesture can never leave a stale arm that steps a boundary in a phrase the user never armed.

Add `stepEdgeChar`:

```python
def stepEdgeChar(self, gapIndex: int, direction: int) -> int | None:
    """The logical position in the rendered text of the character the armed
    boundary swaps with when stepping *direction* (-1 left, +1 right).

    The boundary's visual extent is the gap span's ``min..max`` of the two
    ends' ``cursorToX`` (RTL-safe). The two flanking characters — the one
    ending at the gap's start (logical ``start - 1``, touching the boundary
    at ``x1``) and the one starting at the gap's end (logical ``end``,
    touching at ``x2``) — are read off the layout; the one whose span touches
    the edge the boundary moves toward crosses over. ``None`` when the layout
    cannot answer (no layout, an off gap, an out-of-range index, or the
    flanking character does not exist).
    """
    if not 0 <= gapIndex < len(self._gapSpans):
        return None
    span = self._gapSpans[gapIndex]
    if span.start == span.end:
        return None  # off gap: no whitespace to step
    layout = self._doc.firstBlock().layout()
    if layout is None:
        return None
    line = layout.lineForTextPosition(span.start)
    if line is None or not line.isValid():
        return None
    x1, _ = cast("tuple[float, float]", line.cursorToX(span.start))
    x2, _ = cast("tuple[float, float]", line.cursorToX(span.end))
    # pA touches the boundary at x1, pB at x2; the boundary moves toward lo
    # (left) or hi (right), and the character touching that edge crosses.
    if direction < 0:
        pos = span.start - 1 if x1 <= x2 else span.end
    else:
        pos = span.start - 1 if x1 >= x2 else span.end
    if not 0 <= pos < len(self._text):
        return None
    return pos
```

In `_paintGapMarkers`, change `for span in self._gapSpans:` to `for gapIndex, span in enumerate(self._gapSpans):`, and after the `_drawSpaceGlyph(...)` call add the badge for the armed gap:

```python
if gapIndex == self._armedGap:
    badgeTop = centerY - glyphHeight / 2 - _BADGE_GAP - _BADGE_HEIGHT
    if badgeTop < 1.0:
        badgeTop = 1.0  # clamp inside the widget (a first-line marker)
    cx = centerX + offset.x()
    badge = QPolygonF(
        [
            QPointF(cx - _BADGE_WIDTH / 2, badgeTop),
            QPointF(cx + _BADGE_WIDTH / 2, badgeTop),
            QPointF(cx, badgeTop + _BADGE_HEIGHT),
        ]
    )
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(theme.semantic.primary.foreground)
    painter.drawPolygon(badge)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_proofread_dialog.py -k "CtrlClick or ArmedDisarms or StepKeys or SetArmedGap or StepEdgeChar" -q`
Expected: PASS (5 tests). Also run the full preview suite to confirm the `mousePressEvent`/`focusOutEvent` rewrites did not regress the toggle/hit-test pins: `uv run pytest tests/test_proofread_dialog.py -q`.

- [ ] **Step 5: Lint + type-check, then commit**

Run: `uv run ruff check && uv run ruff format --check src tests && uv run pyrefly check`
Expected: clean.

```bash
git add src/pyraya/proofread_dialog.py tests/test_proofread_dialog.py
git commit -m "feat(widget): arm-and-step boundary interaction in the phrase preview"
```

---

### Task 4: Preview — double-click word selection

**Files:**
- Modify: `src/pyraya/proofread_dialog.py` — `PhrasePreviewWidget`: new signal, `wordAt`, `mouseDoubleClickEvent` (near `mousePressEvent` / `tokenAt`)
- Test: `tests/test_proofread_dialog.py` — new tests near the hit-test pins (:377-510)

**Interfaces:**
- Consumes: the existing `tokenAt` (marker-territory gate), `renderedWordRuns` (:311), the `_TOKEN_HIT_X_TOLERANCE` / `_TOKEN_Y_TOLERANCE` geometry idiom.
- Produces (the dialog connects this in Task 6): `wordDoubleClicked = Signal(int, int, str)` — the hit word run's `(start, end, text)` in the rendered text; and `wordAt(pos: QPoint) -> tuple[int, int, str] | None` — the word run whose visual extent covers *pos* (the `tokenAt` idiom over word runs instead of gaps).

- [ ] **Step 1: Write the failing tests**

Add a test helper and three tests:

```python
def _wordCentre(preview: PhrasePreviewWidget, start: int, end: int) -> QPoint:
    """The widget-space centre point of the word run [*start*, *end*)."""
    layout = preview.document().firstBlock().layout()
    line = layout.lineForTextPosition(start)
    x1 = line.cursorToX(start)[0]
    x2 = line.cursorToX(end)[0]
    return QPoint(int((x1 + x2) / 2), int(line.position().y() + line.height() / 2))


def _dblClick(widget: QWidget, pos: QPoint) -> None:
    """Send a MouseButtonDblClick event at ``pos`` (widget coordinates)."""
    event = QMouseEvent(
        QEvent.Type.MouseButtonDblClick,
        QPointF(pos),
        widget.mapToGlobal(pos),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    QApplication.sendEvent(widget, event)


def testWordAtHitsTheWordRun(app: QApplication) -> None:
    """wordAt reports the word run covering the point, or None."""
    preview = PhrasePreviewWidget()
    preview.resize(400, 100)
    preview.setRender("dogs bark loudly", [GapSpan(4, 5, SpaceTokenKind.INSERTED)], [])
    assert preview.wordAt(_wordCentre(preview, 0, 4)) == (0, 4, "dogs")
    assert preview.wordAt(_wordCentre(preview, 5, 9)) == (5, 9, "bark")
    assert preview.wordAt(QPoint(5, 500)) is None  # far outside: no run


def testDoubleClickSelectsTheWordRun(app: QApplication) -> None:
    """A double-click over a word emits wordDoubleClicked with its run."""
    preview = PhrasePreviewWidget()
    preview.resize(400, 100)
    preview.setRender("dogs bark loudly", [GapSpan(4, 5, SpaceTokenKind.INSERTED)], [])
    selected: list[tuple] = []
    preview.wordDoubleClicked.connect(lambda s, e, t: selected.append((s, e, t)))
    _dblClick(preview, _wordCentre(preview, 5, 9))  # 'bark', away from the marker
    assert selected == [(5, 9, "bark")]


def testDoubleClickInMarkerTerritorySelectsNothing(app: QApplication) -> None:
    """A double-click landing in a gap marker's hit zone selects no word —
    marker territory stays a marker gesture (Review Focus 5)."""
    preview = PhrasePreviewWidget()
    preview.resize(400, 100)
    preview.setRender("dogs bark loudly", [GapSpan(4, 5, SpaceTokenKind.INSERTED)], [])
    selected: list[tuple] = []
    preview.wordDoubleClicked.connect(lambda s, e, t: selected.append((s, e, t)))
    _dblClick(preview, preview.gapPos(0).toPoint())  # on the marker
    assert selected == []
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_proofread_dialog.py -k "WordAt or DoubleClick" -q`
Expected: FAIL — `PhrasePreviewWidget` has no `wordAt` / `wordDoubleClicked`.

- [ ] **Step 3: Implement the signal, hit-test, and double-click handler**

Add the signal after `boundaryStep`:

```python
wordDoubleClicked = Signal(int, int, str)  # the hit word run's (start, end, text)
```

Add `wordAt` (mirrors `tokenAt`'s zone logic over word runs — min..max x, line y band, nearest-centre wins):

```python
def wordAt(self, pos: QPoint) -> tuple[int, int, str] | None:
    """The word run whose visual extent covers widget point *pos*.

    Args:
        pos: the point in widget coordinates.

    Returns:
        the run's ``(start, end, text)`` in the rendered text, or ``None``
        when no run covers *pos*. The zone is direction-independent (the
        ``tokenAt`` idiom): ``min..max`` of the run's two ends' x ± the x
        tolerance, the line ± the y tolerance; when several zones cover the
        point, the nearest run centre wins.
    """
    layout = self._doc.firstBlock().layout()
    if layout is None:
        return None
    clickX = float(pos.x()) + self._scrollOffset
    clickY = float(pos.y())
    best: tuple[int, int, str] | None = None
    bestCentreDist = float("inf")
    for start, end, runText in renderedWordRuns(self._text):
        line = layout.lineForTextPosition(start)
        if line is None or not line.isValid():
            continue
        lineY = line.position().y()
        if not (lineY - _TOKEN_Y_TOLERANCE <= clickY <= lineY + line.height() + _TOKEN_Y_TOLERANCE):
            continue
        x1, _ = cast("tuple[float, float]", line.cursorToX(start))
        x2, _ = cast("tuple[float, float]", line.cursorToX(end))
        lo, hi = min(x1, x2), max(x1, x2)
        if not lo - _TOKEN_HIT_X_TOLERANCE <= clickX <= hi + _TOKEN_HIT_X_TOLERANCE:
            continue
        centreDist = abs(clickX - (lo + hi) / 2.0)
        if centreDist < bestCentreDist:
            bestCentreDist = centreDist
            best = (start, end, runText)
    return best
```

Add `mouseDoubleClickEvent` (near `mousePressEvent`):

```python
def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
    """Double-click: select the word run under the point for known-word
    editing — unless it lands in a gap marker's hit zone (marker territory
    stays a marker gesture). Does not call ``super()``: the default forwards
    the ``MouseButtonDblClick`` event into ``mousePressEvent``, which would
    re-toggle the marker (probed on PySide6 6.12).
    """
    if event.button() == Qt.MouseButton.LeftButton:
        pos = event.position().toPoint()
        if self.tokenAt(pos) is None:  # not marker territory
            run = self.wordAt(pos)
            if run is not None:
                self.wordDoubleClicked.emit(*run)
        event.accept()
        return
    super().mouseDoubleClickEvent(event)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_proofread_dialog.py -k "WordAt or DoubleClick" -q`
Expected: PASS (3 tests). Then the full dialog suite: `uv run pytest tests/test_proofread_dialog.py -q` (no regression to the toggle pins — the double-click handler is additive).

- [ ] **Step 5: Lint + type-check, then commit**

Run: `uv run ruff check && uv run ruff format --check src tests && uv run pyrefly check`
Expected: clean.

```bash
git add src/pyraya/proofread_dialog.py tests/test_proofread_dialog.py
git commit -m "feat(widget): double-click word selection in the phrase preview"
```

---

### Task 5: Dialog — boundary-shift state machine (arm, step, pipeline)

**Files:**
- Modify: `src/pyraya/proofread_dialog.py` — `ProofreadDialog.__init__` (:1586-1591, new `_armedGap` state), `_buildWordReview` (:2137-2139, signal wiring), new handlers `_onTokenArmRequested` / `_onTokenDisarmRequested` / `_onBoundaryStep` / `_shiftBoundary` / `_isArmable` (place them right after `_onTokenToggled` / `_onAutoSegToggled`, :2170-2228)
- Test: `tests/test_proofread_dialog.py` — new tests after the switch/toggle pins (near :1207); helpers `_clickWithMods` / `_key` land with Task 3

**Interfaces:**
- Consumes: Task 3's preview signals (`tokenArmRequested`, `tokenDisarmRequested`, `boundaryStep`) and `stepEdgeChar` / `gapSpans()` / `renderedText()`; the existing `_currentState`, `_resetSpellLayer`, `_deriveWordList`, `_rederive`, `_gapSpans` pipeline.
- Produces: the dialog owns the armed gap (`self._armedGap: int | None`), the armability gate (`_isArmable`), and the step pipeline (`_shiftBoundary`): geometry → baseline mutation → accepted staleness → spell-layer reset → re-derive → refresh → arm-visibility recheck. Task 6 inserts `_clearKnownTarget()` into this pipeline (spec §2.3 step 5) — Task 5 omits it (nothing to drop yet) and stays green.

**The mutation rule (derived, pinned by the tests):** the boundary moves in visual direction *d*; the character adjacent to the boundary on side *d* migrates across the gap in direction −d. `stepEdgeChar` returns the crossing character's logical position: `span.start - 1` (the left token's last char → it migrates right: `words[g] = words[g][:-1]`, `words[g+1] = ch + words[g+1]`) or `span.end` (the right token's first char → it migrates left: `words[g] += ch`, `words[g+1] = words[g+1][1:]`). The mutation folds into `initialWords` (the baseline) — a manual shift is a structural edit.

- [ ] **Step 1: Write the failing tests**

Add the tests after the switch-toggle pins. They use `_pills` (:1618), `_primaryButton` (:872), `_child`, `_preview`, and Task 3's `_clickWithMods` / `_key`:

```python
def testStepMovesTheBoundaryInVisualDirection(app: QApplication) -> None:
    """A step migrates one character across the gap in the visual
    direction: Left hands the left word's last char to the right word,
    Right the mirror (the round trip restores the baseline)."""
    dialog = _dialog(SAMPLE)
    state = dialog._phraseStates[0]
    preview = _preview(dialog)
    ctrl = Qt.KeyboardModifier.ControlModifier
    _clickWithMods(preview, preview.gapPos(0).toPoint(), ctrl)
    assert dialog._armedGap == 0
    _key(preview, Qt.Key.Key_Left)
    assert state.initialWords == ["dog", "sbark", "loudly"]
    assert preview.renderedText() == "dog sbark loudly"
    _key(preview, Qt.Key.Key_Right)
    assert state.initialWords == ["dogs", "bark", "loudly"]
    assert preview.renderedText() == "dogs bark loudly"


def testStepClearsTheAcceptedFlag(app: QApplication) -> None:
    """A boundary step on an accepted phrase clears the acceptance —
    the boundaries changed, so re-acceptance is required (Review Focus 4,
    mirroring the ON-toggle staleness rule)."""
    dialog = _dialog(SAMPLE)
    state = dialog._phraseStates[0]
    _primaryButton(dialog, "acceptButton").click()  # accept phrase 0, advance
    _child(dialog, QPushButton, "navPrev").click()  # back to it (accepted: kept)
    assert state.accepted is True
    preview = _preview(dialog)
    ctrl = Qt.KeyboardModifier.ControlModifier
    _clickWithMods(preview, preview.gapPos(0).toPoint(), ctrl)
    assert dialog._armedGap == 0
    _key(preview, Qt.Key.Key_Left)
    assert state.accepted is False


def testStepAtTheCollapseLimitIsRefused(app: QApplication) -> None:
    """A step that would collapse a word to zero characters is refused
    silently — the arm survives, the baseline is untouched (Review Focus 2)."""
    dialog = _dialog(SAMPLE)
    state = dialog._phraseStates[0]
    preview = _preview(dialog)
    ctrl = Qt.KeyboardModifier.ControlModifier
    _clickWithMods(preview, preview.gapPos(0).toPoint(), ctrl)
    for _ in range(3):  # 'dogs' shrinks to 'd', one char per step
        _key(preview, Qt.Key.Key_Left)
    assert state.initialWords[0] == "d"
    _key(preview, Qt.Key.Key_Left)  # would collapse 'd' — refused
    assert state.initialWords[0] == "d"
    assert dialog._armedGap == 0  # the arm survives a refusal
    assert preview.renderedText() == "d ogsbark loudly"


def testStepRevertsTheSpellLayerAndReDerives(app: QApplication) -> None:
    """Every step reverts the spell layer (prior corrections were relative
    to the old structure), resets the word index, and re-derives the
    unknown list over the mutated baseline."""
    dialog = _dialog(SAMPLE)
    state = dialog._phraseStates[0]
    _pills(dialog)[1].click()  # apply 'barked' to 'bark'
    assert state.words == ["dogs", "barked", "loudly"]
    preview = _preview(dialog)
    ctrl = Qt.KeyboardModifier.ControlModifier
    _clickWithMods(preview, preview.gapPos(0).toPoint(), ctrl)
    _key(preview, Qt.Key.Key_Left)
    assert state.words == state.initialWords == ["dog", "sbark", "loudly"]
    assert state.wordIndex == 0


def testArmRefusesLockedAndOffMarkers(app: QApplication) -> None:
    """Ctrl+click arms only a visible, rendering INSERTED marker: a LOCKED
    gap is never armable, and a Ctrl+click that lands on no armable marker
    (or on empty space) disarms."""
    dialog = _dialog(SAMPLE)
    preview = _preview(dialog)
    ctrl = Qt.KeyboardModifier.ControlModifier
    _clickWithMods(preview, preview.gapPos(1).toPoint(), ctrl)  # LOCKED
    assert dialog._armedGap is None
    _clickWithMods(preview, preview.gapPos(0).toPoint(), ctrl)  # INSERTED on
    assert dialog._armedGap == 0
    _clickWithMods(preview, preview.gapPos(1).toPoint(), ctrl)  # LOCKED again
    assert dialog._armedGap is None  # the armed gap dropped
    _clickWithMods(preview, preview.gapPos(0).toPoint(), ctrl)
    assert dialog._armedGap == 0
    _clickWithMods(preview, QPoint(5, 5), ctrl)  # empty space
    assert dialog._armedGap is None


def testStepDropsTheArmWhenTheMarkerWouldHide(app: QApplication) -> None:
    """The arm survives a step — unless the step's accepted-clear hides
    the marker (switch OFF): then the arm drops (spec §2.2)."""
    dialog = _dialog(SAMPLE)
    state = dialog._phraseStates[0]
    preview = _preview(dialog)
    # Accept phrase 0, return to it, switch OFF, re-enable the inserted gap
    # individually: the only state where a step can hide its own marker.
    _primaryButton(dialog, "acceptButton").click()
    _child(dialog, QPushButton, "navPrev").click()
    check = _child(dialog, ToggleSwitch, "autoSegCheck")
    check.setChecked(False)  # snaps gap 0 off
    _click(preview, preview.gapPos(0).toPoint())  # re-enable it (accepted gate)
    assert state.gaps[0].on is True
    ctrl = Qt.KeyboardModifier.ControlModifier
    _clickWithMods(preview, preview.gapPos(0).toPoint(), ctrl)
    assert dialog._armedGap == 0
    _key(preview, Qt.Key.Key_Left)
    assert state.accepted is False  # the step cleared it ...
    assert dialog._armedGap is None  # ... showSuggested is now False: arm drops
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_proofread_dialog.py -k "Step or ArmRefuses or ArmWhen" -q`
Expected: FAIL — `ProofreadDialog` has no `_armedGap` / `stepEdgeChar` wiring yet (the Ctrl+click emits into nothing).

- [ ] **Step 3: Implement the dialog's state machine**

In `__init__`, after `self._wordPillSelected = False`:

```python
self._armedGap: int | None = None
```

In `_buildWordReview`, next to the existing preview wiring (:2138):

```python
self._preview.tokenArmRequested.connect(self._onTokenArmRequested)
self._preview.tokenDisarmRequested.connect(self._onTokenDisarmRequested)
self._preview.boundaryStep.connect(self._onBoundaryStep)
```

Add the handlers after `_onAutoSegToggled` (:2228):

```python
def _isArmable(self, state: ProofreadPhrase, index: int) -> bool:
    """Whether gap *index* is armable for a boundary shift.

    Only a visible, rendering INSERTED marker: the auto-seg switch ON or
    the phrase accepted (the marker's ``showSuggested`` gate — a boundary
    the user cannot see is not armable), the gap on (an off gap has no
    whitespace to move — its re-enable path is the plain-click toggle),
    and not LOCKED (an original space is fixed).
    """
    if not 0 <= index < len(state.gaps):
        return False
    gap = state.gaps[index]
    return (
        gap.kind is SpaceTokenKind.INSERTED
        and gap.on
        and (state.accepted or self._autoSegCheck.isChecked())
    )


def _onTokenArmRequested(self, index: int | None) -> None:
    """A Ctrl+left-click on the preview: arm the hit marker, or disarm.

    A Ctrl+click that lands on no armable marker (a LOCKED gap, an off
    gap, a hidden INSERTED boundary, or empty space — the preview reports
    every hit gap, inertness is the dialog's gate) disarms instead of
    arming. One gap is armed at a time.
    """
    state = self._currentState()
    if index is not None and state is not None and self._isArmable(state, index):
        self._armedGap = index
    else:
        self._armedGap = None
    self._preview.setArmedGap(self._armedGap)


def _onTokenDisarmRequested(self) -> None:
    """Esc, a plain click while armed, or a focus loss: the mode ends."""
    self._dropArm()


def _dropArm(self) -> None:
    """Clear the armed gap and the preview's badge — the disarm funnel.

    Shared by the disarm signal handler and the navigation / segmentation
    drop points (defense in depth against a stale arm).
    """
    self._armedGap = None
    self._preview.setArmedGap(None)


def _onBoundaryStep(self, direction: int) -> None:
    """A Left/Right key while armed: shift the boundary one character."""
    if self._armedGap is None:
        return
    self._shiftBoundary(self._armedGap, direction)


def _shiftBoundary(self, gapIndex: int, direction: int) -> None:
    """Shift the armed boundary one character in the visual direction.

    The crossing character's position is read off the rendered geometry
    (:meth:`PhrasePreviewWidget.stepEdgeChar`) — never a naive index
    increment. The geometry reads the segmented baseline's rendering: a
    correction that shifted word lengths would misplace the crossing
    position (Review Focus 3), so the spell layer reverts first when one
    was applied — the step reverts it anyway (spec §2.3).

    Refusals are silent (the marker simply does not move, the arm is
    kept): the layout cannot answer, either flanking token is empty (the
    geometry is unreliable across an empty token), or the step would
    collapse a word to zero characters.

    Args:
        gapIndex: the armed gap's index.
        direction: -1 (visual left) or +1 (visual right).
    """
    state = self._currentState()
    if state is None or self._armedGap is None:
        return
    if state.words != state.initialWords:
        self._resetSpellLayer(state)
        self._refreshPreview()
    pos = self._preview.stepEdgeChar(gapIndex, direction)
    if pos is None:
        return
    span = self._preview.gapSpans()[gapIndex]
    if not state.initialWords[gapIndex] or not state.initialWords[gapIndex + 1]:
        return  # an empty flanking token: refused, not guessed
    text = self._preview.renderedText()
    if pos == span.start - 1:
        donor = gapIndex  # the left token's last char migrates right
    elif pos == span.end:
        donor = gapIndex + 1  # the right token's first char migrates left
    else:
        return
    if len(state.initialWords[donor]) <= 1:
        return  # the collapse hard stop: a word never reaches zero characters
    ch = text[pos]
    if donor == gapIndex:
        state.initialWords[gapIndex] = state.initialWords[gapIndex][:-1]
        state.initialWords[gapIndex + 1] = ch + state.initialWords[gapIndex + 1]
    else:
        state.initialWords[gapIndex] += ch
        state.initialWords[gapIndex + 1] = state.initialWords[gapIndex + 1][1:]
    # The boundaries changed: the acceptance is stale (spec §2.3) — the
    # user must explicitly re-accept the new split.
    state.accepted = False
    self._resetSpellLayer(state)
    self._deriveWordList(state)
    self._rederive()
    # The arm survives the step (the gap index is stable) — unless the
    # accepted-clear would hide the marker (switch OFF): then it drops.
    if not self._isArmable(state, gapIndex):
        self._armedGap = None
        self._preview.setArmedGap(None)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_proofread_dialog.py -k "Step or ArmRefuses or ArmWhen" -q`
Expected: PASS (6 tests). Then the full dialog suite for regressions (the wiring is additive; `_onTokenToggled` is untouched): `uv run pytest tests/test_proofread_dialog.py -q`.

- [ ] **Step 5: Lint + type-check, then commit**

Run: `uv run ruff check && uv run ruff format --check src tests && uv run pyrefly check`
Expected: clean.

```bash
git add src/pyraya/proofread_dialog.py tests/test_proofread_dialog.py
git commit -m "feat(widget): boundary-shift state machine in the proofread dialog"
```

---

### Task 6: Dialog — known-word select-to-edit

**Files:**
- Modify: `src/pyraya/proofread_dialog.py` — new `_KnownTarget` frozen dataclass (before `ProofreadDialog`, after `_LEGEND_FONT_SCALE` :1491); `ProofreadDialog.__init__` (`_knownTarget` state), `_buildWordReview` (wire `wordDoubleClicked`), `_showPhrase` / `_prevWord` / `_nextWord` / `_onTokenToggled` / `_onAutoSegToggled` / `_shiftBoundary` / `_resetPhrase` (call `_clearKnownTarget`), `_refreshWordDisplay` (known branch), `_rebuildSuggestions` (word parameter), `_onPillChosen` / `_onWordRevert` / `_onManualTextChanged` / `_learnCurrentWord` (known branches), new `_onWordDoubleClicked` / `_clearKnownTarget` / `_coveredTokensIn` / `_applyBoxTextToTokens`; `_coveredTokens` / `_applyBoxTextToRun` delegate to the new generics
- Test: `tests/test_proofread_dialog.py` — new hosts `_KnownEditHost` / `_KnownNavHost` (near :1149) and the tests below

**Interfaces:**
- Consumes: Task 4's `wordDoubleClicked` signal; the existing seam (`host.isKnown`, `host.suggestions`, `host.learn`), `_coveredTokens` / `_applyBoxTextToRun` / `_rebuildSuggestions` / `_refreshWordDisplay` / `_rederive` pipeline.
- Produces: the dialog owns the known-word target (`self._knownTarget: _KnownTarget | None`) — a select-to-edit gesture over a known word that seeds the revert pill / suggestion pills / Manual Edit box and commits through the existing trio (no new button). The target is identified by **covered token indices** (stable through spell edits — a spell edit never changes the token structure), so its commit reads **rendered coordinates** (Review Focus 3): the covered tokens are walked over the working `words` (which build the rendered text), never the segmented `initialWords`. Navigation / segmentation changes drop the target.

**The `_KnownTarget` record:** `covered` (the covered token indices, in token order), `word` (the run's text at selection — the word's canonical form for this edit session), `values` (the covered tokens' values at selection — Word-revert restores them per token, the faithful generalization of the existing revert). A suggestion click / Learn applies the `_applyBoxTextToRun` shape (first covered token takes the text, the rest empty) over `covered`; the target persists.

- [ ] **Step 1: Write the failing tests**

Add the two hosts near `_KnownCoverSplitHost` (:1149):

```python
class _KnownEditHost(MockProofreadHost):
    """SAMPLE's split; 'loudly' (known) carries suggestions so the known-word
    pill row is non-empty — the seed-to-commit path is observable."""

    def suggestions(self, word: str) -> Sequence[SuggestionOption]:
        if word == "loudly":
            return (SuggestionOption("loudly", 0), SuggestionOption("loud", 1))
        return super().suggestions(word)


class _KnownNavHost(MockProofreadHost):
    """'x y z' unsplit; 'y' is known, 'x' and 'z' are unknown (two
    unknowns so word navigation has somewhere to go)."""

    def splitPhrase(self, text: str) -> str | None:
        return None

    def isKnown(self, word: str) -> bool:
        return word == "y"
```

Add the tests (the dialog-level double-click emits `wordDoubleClicked` directly — the preview's hit-test and marker-territory gate are pinned separately in Task 4):

```python
def testDoubleClickOnKnownWordSeedsTheReviewSurface(app: QApplication) -> None:
    """A known word's double-click makes it the review target: the revert
    pill, the suggestion pills, and the box all seed from it."""
    dialog = _dialog(SAMPLE, _KnownEditHost())
    _preview(dialog).wordDoubleClicked.emit(10, 16, "loudly")  # 'loudly' in 'dogs bark loudly'
    target = dialog._knownTarget
    assert target is not None
    assert target.word == "loudly"
    assert target.covered == (2,)
    assert _box(dialog).text() == "loudly"
    assert _child(dialog, QPushButton, "wordRevertButton").text() == "loudly"
    assert [p.option.text for p in _pills(dialog)] == ["loudly", "loud"]


def testDoubleClickOnUnknownWordIsInert(app: QApplication) -> None:
    """An unknown word's double-click is inert — unknown words are reached
    by the Word row / Prev/Next navigation, which stays untouched."""
    dialog = _dialog(SAMPLE)
    _preview(dialog).wordDoubleClicked.emit(5, 9, "bark")  # 'bark' is unknown
    assert dialog._knownTarget is None
    assert _box(dialog).text() == "bark"  # unchanged: still the current unknown word


def testKnownSuggestionClickAppliesToTheTarget(app: QApplication) -> None:
    """A suggestion click applies its text to the target's covered tokens;
    the target persists and the box seeds with the applied text."""
    dialog = _dialog(SAMPLE, _KnownEditHost())
    _preview(dialog).wordDoubleClicked.emit(10, 16, "loudly")
    _pills(dialog)[1].click()  # 'loud' (tier 1)
    state = dialog._phraseStates[0]
    assert state.words[2] == "loud"
    assert _box(dialog).text() == "loud"
    assert dialog._knownTarget is not None  # the target persists
    assert dialog._knownTarget.word == "loudly"  # the pill still shows the selection word


def testKnownWordRevertRestoresTheTarget(app: QApplication) -> None:
    """Word-revert restores the covered tokens to their selection-time
    values, reseeds the box, and takes the selection; the target persists."""
    dialog = _dialog(SAMPLE, _KnownEditHost())
    _preview(dialog).wordDoubleClicked.emit(10, 16, "loudly")
    _pills(dialog)[1].click()  # 'loud' applied
    _child(dialog, QPushButton, "wordRevertButton").click()
    state = dialog._phraseStates[0]
    assert state.words[2] == "loudly"  # restored from the selection-time values
    assert _box(dialog).text() == "loudly"
    assert dialog._knownTarget is not None
    assert dialog._wordPillSelected is True


def testKnownLearnWritesAndPersists(app: QApplication) -> None:
    """Learn is the only commit path for a word no suggestion fits: it
    teaches the host, writes the box text to the covered tokens, and the
    target persists (end-stop — no advance)."""
    dialog = _dialog(SAMPLE)
    _preview(dialog).wordDoubleClicked.emit(10, 16, "loudly")
    _box(dialog).setText("loudword")
    _child(dialog, QPushButton, "learnButton").click()
    assert dialog.host.learned == ["loudword"]
    assert dialog._phraseStates[0].words[2] == "loudword"
    assert _box(dialog).text() == "loudword"  # the box keeps the text
    assert dialog._knownTarget is not None  # the target persists


def testKnownTargetDroppedByWordNavigation(app: QApplication) -> None:
    """Word Prev/Next replace a known target and resume unknown navigation."""
    dialog = _dialog(["x y z"], _KnownNavHost())
    _preview(dialog).wordDoubleClicked.emit(2, 3, "y")
    assert dialog._knownTarget is not None
    _child(dialog, QPushButton, "wordNext").click()
    assert dialog._knownTarget is None  # navigation wins
    assert dialog.currentWord() == "z"


def testKnownTargetDroppedByPhraseNavigation(app: QApplication) -> None:
    """Phrase navigation drops a pending known target."""
    dialog = _dialog(SAMPLE, _KnownEditHost())
    _preview(dialog).wordDoubleClicked.emit(10, 16, "loudly")
    assert dialog._knownTarget is not None
    _child(dialog, QPushButton, "navNext").click()
    assert dialog._knownTarget is None


def testKnownTargetCoveredTokensReadRenderedCoordinates(app: QApplication) -> None:
    """Review Focus 3: after a correction shifts word lengths, the known
    target's covered tokens map by RENDERED coordinates — a segmented-coordinate
    span would wrongly cover the shortened neighbour too."""
    dialog = _dialog(SAMPLE, _KnownEditHost())
    _box(dialog).setText("b")
    _child(dialog, QPushButton, "learnButton").click()  # 'bark' -> 'b'
    assert _preview(dialog).renderedText() == "dogs b loudly"
    # 'loudly' now renders at (7, 13) — not its segmented span (10, 16).
    _preview(dialog).wordDoubleClicked.emit(7, 13, "loudly")
    target = dialog._knownTarget
    assert target is not None
    assert target.covered == (2,)  # only 'loudly' — not ('bark', 'loudly')
    assert target.word == "loudly"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_proofread_dialog.py -k "DoubleClickOn or KnownSuggestion or KnownWordRevert or KnownLearn or KnownTarget" -q`
Expected: FAIL — `ProofreadDialog` has no `_knownTarget` / `wordDoubleClicked` wiring yet.

- [ ] **Step 3: Implement the `_KnownTarget` record and the generics**

Add the record before `ProofreadDialog` (after `_LEGEND_FONT_SCALE` :1491):

```python
@dataclass(frozen=True)
class _KnownTarget:
    """A selected known word's review target (spec §3).

    The target is identified by its covered word-token indices — stable
    through spell edits (a spell edit never changes the token structure) —
    so its commit reads rendered coordinates regardless of corrections
    already applied (Review Focus 3).

    Attributes:
        covered: the covered word-token indices, in token order.
        word: the run's text at selection — the word's canonical form for
            this edit session (the revert pill and the suggestion keys).
        values: the covered tokens' values at selection — Word-revert
            restores them per token.
    """

    covered: tuple[int, ...]
    word: str
    values: tuple[str, ...]
```

In `ProofreadDialog.__init__`, after `self._wordPillSelected = False` (and Task 5's `_armedGap`):

```python
self._knownTarget: _KnownTarget | None = None
```

In `_buildWordReview`, next to the Task 5 wiring:

```python
self._preview.wordDoubleClicked.connect(self._onWordDoubleClicked)
```

Generalize the two apply/walk helpers. Replace `_coveredTokens`'s body with a delegation and add the generic walk (keep `_coveredTokens`'s docstring rationale — it walks the SEGMENTED structure for the unknown flow):

```python
def _coveredTokensIn(
    self, state: ProofreadPhrase, run: tuple[int, int, str], tokens: Sequence[str]
) -> list[int]:
    """The token indices the run's span intersects, walking *tokens*.

    The run's span is in *tokens*' rendered coordinates (the same token
    list, plus each rendering gap's text, builds the rendered text), so the
    accumulation walks *tokens*. The known-target selection walks the
    working ``words`` (rendered coordinates — Review Focus 3); the
    unknown-word flow walks the segmented ``initialWords``.
    """
    runStart, runEnd, _ = run
    pos = 0
    covered: list[int] = []
    for i, word in enumerate(tokens):
        wordStart = pos
        pos += len(word)
        wordEnd = pos
        if wordStart < runEnd and runStart < wordEnd:
            covered.append(i)
        if i < len(state.gaps) and gapRenders(state.gaps[i]):
            pos += len(state.gaps[i].text)
    return covered


def _coveredTokens(self, state: ProofreadPhrase, run: tuple[int, int, str]) -> list[int]:
    """The word-token indices the unknown run's span intersects (segmented
    coordinates — walks ``initialWords``). Shared by the apply and revert
    paths. See :meth:`_coveredTokensIn` for the walk itself."""
    return self._coveredTokensIn(state, run, state.initialWords)
```

Replace `_applyBoxTextToRun`'s body with a delegation and add the token-shape apply:

```python
def _applyBoxTextToTokens(
    self, state: ProofreadPhrase, covered: Sequence[int], boxText: str
) -> None:
    """Write *boxText* into the word tokens *covered* (the first takes the
    text, the rest are emptied — the tokens a correction collapses)."""
    if not covered:
        return
    state.words[covered[0]] = boxText
    for i in covered[1:]:
        state.words[i] = ""


def _applyBoxTextToRun(
    self, state: ProofreadPhrase, run: tuple[int, int, str], boxText: str
) -> None:
    """Write *boxText* into the word tokens the current run covers."""
    self._applyBoxTextToTokens(state, self._coveredTokens(state, run), boxText)
```

Change `_rebuildSuggestions` to take the word explicitly (the only caller, `_refreshWordReview`, passes `currentWord()`):

```python
def _rebuildSuggestions(self, word: str | None) -> None:
    """Refill the pill row from the host for *word*.

    Drops the previous pills first — reparenting them out so ``findChildren``
    stops seeing them at once, then scheduling their deletion — and fills the
    row from :meth:`ProofreadHost.suggestions` for *word*. With ``None`` or no
    suggestions the row is left empty. The known-target flow keys the row on
    the target's word (and, on a live box edit, the box text) instead of the
    unknown word.
    """
    for pill in self._pills():
        self._pillRowLayout.removeWidget(pill)
        pill.setParent(None)
        pill.deleteLater()
    if word is None:
        return
    for option in self.host.suggestions(word):
        pill = SuggestionPill(option, self._pillRow)
        pill.setFont(self._editorFont)
        self._pillRowLayout.insertWidget(self._pillRowLayout.count() - 1, pill)
        pill.chosen.connect(self._onPillChosen)
```

Update `_refreshWordReview`'s call: `self._rebuildSuggestions(self.currentWord())`.

- [ ] **Step 4: Implement the target lifecycle and the known branches**

Add `_clearKnownTarget` and `_onWordDoubleClicked` (place them after `_onWordRevert`'s region, near the word-review helpers):

```python
def _clearKnownTarget(self) -> None:
    """Drop any pending known-word target (navigation / segmentation wins).

    The callers refresh the surface afterwards: the Word row reverts to the
    unknown pill, the suggestions re-key on the unknown word, and the tint
    clears (Task 7).
    """
    self._knownTarget = None


def _onWordDoubleClicked(self, start: int, end: int, text: str) -> None:
    """A double-click on a known word: make it the review target.

    Known-only (spec §3.1): an unknown word's double-click is inert —
    unknown words are reached by the Word row / Prev/Next navigation. The
    covered tokens are walked over the working ``words`` (rendered
    coordinates — Review Focus 3); the target stores their indices (stable
    through spell edits) and their selection-time values (for revert).
    Seeding: the revert pill and the box take the word, the suggestion row
    keys on it, and the selection clears.
    """
    state = self._currentState()
    if state is None or not self.host.isKnown(text):
        return
    covered = self._coveredTokensIn(state, (start, end, text), state.words)
    if not covered:
        return
    self._knownTarget = _KnownTarget(
        tuple(covered), text, tuple(state.words[i] for i in covered)
    )
    self._refreshWordDisplay()  # the Word pill shows the target's word
    self._rebuildSuggestions(text)
    self._settingBox = True
    try:
        self._manualEdit.setText(text)
    finally:
        self._settingBox = False
    for pill in self._pills():
        pill.setChecked(False)
    self._wordPillSelected = False
    self._refreshWordRevertStyle()
```

Prepend the known branch to `_refreshWordDisplay` (the existing unknown flow is unchanged below it):

```python
def _refreshWordDisplay(self) -> None:
    state = self._currentState()
    if self._knownTarget is not None:
        # Known target active: the Word pill shows the target's word; the
        # counter and nav stay bound to the unknown list (spec §3.3 — the
        # tint is the primary "what am I editing" signal).
        self._wordRevertButton.setText(self._knownTarget.word)
        self._wordRevertButton.setEnabled(True)
        count = len(self._unknownRuns)
        if state is not None and count:
            self._wordCounterLabel.setText(f"Word {state.wordIndex + 1} of {count}")
        else:
            self._wordCounterLabel.setText("")
        self._wordPrev.setEnabled(state is not None and state.wordIndex > 0)
        self._wordNext.setEnabled(state is not None and state.wordIndex < count - 1)
        self._refreshActionEnablement()
        return
    # ... existing unknown-flow body (state None / count branches) unchanged ...
```

Prepend the known branch to `_onPillChosen` (the unknown flow is unchanged below):

```python
def _onPillChosen(self, text: str) -> None:
    state = self._currentState()
    if state is None:
        return
    if self._knownTarget is not None:
        # Known target: apply to the target's covered tokens; the target
        # persists and the row is NOT rebuilt (the clicked pill keeps its
        # exclusive tick — spec §3.2).
        self._applyBoxTextToTokens(state, self._knownTarget.covered, text)
        self._refreshWordDisplay()
        self._refreshPreview()
        self._refreshCommitGate()
        sender = self.sender()
        for pill in self._pills():
            pill.setChecked(pill is sender)
        self._wordPillSelected = False
        self._refreshWordRevertStyle()
        self._settingBox = True
        try:
            self._manualEdit.setText(text)
        finally:
            self._settingBox = False
        return
    # ... existing unknown-flow body (run = self._currentRun() ...) unchanged ...
```

Prepend the known branch to `_onWordRevert`:

```python
def _onWordRevert(self) -> None:
    state = self._currentState()
    if state is None:
        return
    if self._knownTarget is not None:
        # Known target: restore the covered tokens to their selection-time
        # values, reseed the box and the suggestion row, and take the
        # selection; the target persists (spec §3.2).
        target = self._knownTarget
        for k, i in enumerate(target.covered):
            state.words[i] = target.values[k]
        self._refreshWordDisplay()
        self._refreshPreview()
        self._refreshCommitGate()
        self._rebuildSuggestions(target.word)
        self._settingBox = True
        try:
            self._manualEdit.setText(target.word)
        finally:
            self._settingBox = False
        for pill in self._pills():
            pill.setChecked(False)
        self._wordPillSelected = True
        self._refreshWordRevertStyle()
        return
    # ... existing unknown-flow body unchanged ...
```

Add the live re-run to `_onManualTextChanged` (inside the `not self._settingBox` block, after the strip logic):

```python
        if self._knownTarget is not None:
            # Live re-run (known target only — the unknown flow keeps its
            # stable-list contract): the row follows the box text.
            self._rebuildSuggestions(self._manualEdit.text())
```

Branch `_learnCurrentWord` on the target (the unknown flow is unchanged):

```python
    if self.host.learn(boxText):
        self._learnFeedback.setText("")
        state = self._currentState()
        if state is not None and self._knownTarget is not None:
            # Known target: write to the covered tokens; the target persists
            # (end-stop — no advance) and the box keeps the text (spec §3.2).
            self._applyBoxTextToTokens(state, self._knownTarget.covered, boxText)
            self._refreshWordDisplay()
            self._refreshPreview()
            self._refreshCommitGate()
            return
        if state is not None:
            # ... existing unknown-flow body (run / advance / _rederive / reseed) unchanged ...
```

Add `self._clearKnownTarget()` at the drop points (spec §3.1 — navigation and segmentation changes always win):
- `_showPhrase`: first line of the method.
- `_prevWord` / `_nextWord`: after the end-stop guard, before `self._refreshWordSurface()`.
- `_onTokenToggled`: after `gap.on = not gap.on`, before `self._resetSpellLayer(state)`.
- `_onAutoSegToggled`: before `self._applySwitchToGaps(state, checked)`.
- `_shiftBoundary` (Task 5): after `self._deriveWordList(state)`, before `self._rederive()`.
- `_resetPhrase`: after the `state` fetch, before `self._rebuildSegmentation(state)`.

- [ ] **Step 5: Run tests to verify they pass**

Run: `uv run pytest tests/test_proofread_dialog.py -k "DoubleClickOn or KnownSuggestion or KnownWordRevert or KnownLearn or KnownTarget" -q`
Expected: PASS (8 tests). Then the full dialog suite for regressions (the `_rebuildSuggestions` / `_coveredTokens` / `_applyBoxTextToRun` refactors must not move any unknown-flow pin): `uv run pytest tests/test_proofread_dialog.py -q`.

- [ ] **Step 6: Lint + type-check, then commit**

Run: `uv run ruff check && uv run ruff format --check src tests && uv run pyrefly check`
Expected: clean.

```bash
git add src/pyraya/proofread_dialog.py tests/test_proofread_dialog.py
git commit -m "feat(widget): known-word select-to-edit in the proofread dialog"
```

---

### Task 7: Dialog — current-target tint wiring

**Files:**
- Modify: `src/pyraya/proofread_dialog.py` — `PhrasePreviewWidget`: new `currentWordSpan()` test accessor (next to `unknownSpans` :1087); `ProofreadDialog`: new `_refreshTint` / `_renderedSpanOfTokens`, `_refreshPreview` (call `_refreshTint`), `_refreshWordSurface` (call `_refreshTint`), `_onWordDoubleClicked` (call `_refreshTint`)
- Test: `tests/test_proofread_dialog.py` — new tests near the preview paint pins

**Interfaces:**
- Consumes: Task 2's `setCurrentWordSpan` / `_paintCurrentTint`; Task 6's `_knownTarget` / `_coveredTokensIn`; the existing `_currentRun` / `_coveredTokens` / `_currentState`.
- Produces: `_refreshTint()` — the single source of the tint span, called at the end of every surface refresh. One target at a time: a known target marks its covered tokens' **current rendered span**; otherwise the current unknown word's covered tokens mark theirs; no target → no tint. `_renderedSpanOfTokens(state, covered)` walks the working `words` + rendering gaps, so the tint **rides the slot** through corrections that shift word lengths (Review Focus 3).

**Why `_refreshWordSurface` and `_onWordDoubleClicked` also call it:** word navigation moves the unknown target but `_refreshWordSurface` deliberately skips `_refreshPreview` (its unknown-span derivation is a host pass that word navigation doesn't need) — the tint is host-free string arithmetic, so it rides along. A double-click sets the target without re-rendering the text, so it refreshes the tint directly.

- [ ] **Step 1: Write the failing tests**

```python
def testCurrentWordSpanAccessorTracksTheTint(app: QApplication) -> None:
    """The preview exposes the tint span it was last given (test surface)."""
    preview = PhrasePreviewWidget()
    assert preview.currentWordSpan() is None
    preview.setCurrentWordSpan((2, 5))
    assert preview.currentWordSpan() == (2, 5)
    preview.setCurrentWordSpan(None)
    assert preview.currentWordSpan() is None


def testTintMarksTheCurrentUnknownWordOnEntry(app: QApplication) -> None:
    """Phrase entry re-derives and marks the first unknown word."""
    dialog = _dialog(SAMPLE)
    assert _preview(dialog).currentWordSpan() == (5, 9)  # 'bark'


def testTintMovesWithWordNavigation(app: QApplication) -> None:
    """Word Prev/Next move the tint to the next unknown word."""
    dialog = _dialog(["x y z"], _KnownNavHost())  # unknowns: 'x' (0,1), 'z' (4,5)
    assert _preview(dialog).currentWordSpan() == (0, 1)
    _child(dialog, QPushButton, "wordNext").click()
    assert _preview(dialog).currentWordSpan() == (4, 5)


def testTintMovesToTheKnownWordOnDoubleClick(app: QApplication) -> None:
    """A known word's double-click moves the tint onto its run."""
    dialog = _dialog(SAMPLE, _KnownEditHost())
    _preview(dialog).wordDoubleClicked.emit(10, 16, "loudly")
    assert _preview(dialog).currentWordSpan() == (10, 16)


def testTintRidesTheSlotThroughACorrection(app: QApplication) -> None:
    """Review Focus 3: a correction that shifts word lengths moves the tint
    with the slot — the span is read off the rendered text, never the stale
    segmented one."""
    dialog = _dialog(SAMPLE)
    assert _preview(dialog).currentWordSpan() == (5, 9)  # 'bark'
    _pills(dialog)[1].click()  # 'barked' (tier 1) applied over the slot
    assert _preview(dialog).currentWordSpan() == (5, 11)  # the slot, now 'barked'


def testTintClearsWhenNoTarget(app: QApplication) -> None:
    """A phrase with no unknown words and no known target carries no tint."""
    dialog = _dialog(["run fox"])  # both known
    assert _preview(dialog).currentWordSpan() is None


def testTintDropsWithTheKnownTargetOnNavigation(app: QApplication) -> None:
    """Phrase navigation drops the known target; the tint resumes marking
    the new phrase's unknown word."""
    dialog = _dialog(SAMPLE, _KnownEditHost())
    _preview(dialog).wordDoubleClicked.emit(10, 16, "loudly")
    assert _preview(dialog).currentWordSpan() == (10, 16)
    _child(dialog, QPushButton, "navNext").click()  # phrase 1: 'e mail'
    assert _preview(dialog).currentWordSpan() == (0, 1)  # 'e' — phrase 1's unknown
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_proofread_dialog.py -k "CurrentWordSpan or Tint" -q`
Expected: FAIL — `PhrasePreviewWidget` has no `currentWordSpan`, and the dialog never sets the span.

- [ ] **Step 3: Implement the accessor and the tint wiring**

Add the test accessor to `PhrasePreviewWidget` (next to `unknownSpans`):

```python
def currentWordSpan(self) -> tuple[int, int] | None:
    """The current review target's span last passed to :meth:`setCurrentWordSpan`
    (test surface)."""
    return self._currentSpan
```

Add the two dialog helpers (place them near `_refreshPreview`):

```python
def _renderedSpanOfTokens(
    self, state: ProofreadPhrase, covered: Sequence[int]
) -> tuple[int, int] | None:
    """The rendered-text span the word tokens *covered* occupy.

    The span accumulates over the working ``words`` plus each rendering
    gap's text — the rendered text's own coordinates — so the tint rides
    the slot through corrections that shift word lengths (Review Focus 3).
    Covered tokens are contiguous in the rendered text (a word run never
    spans a rendering gap), so the span runs from the first covered token's
    start to the last covered token's end. ``None`` when *covered* is empty.
    """
    if not covered:
        return None
    coveredSet = set(covered)
    pos = 0
    start: int | None = None
    end: int | None = None
    for i, word in enumerate(state.words):
        if i in coveredSet:
            if start is None:
                start = pos
            end = pos + len(word)
        pos += len(word)
        if i < len(state.gaps) and gapRenders(state.gaps[i]):
            pos += len(state.gaps[i].text)
    if start is None or end is None:
        return None
    return start, end


def _refreshTint(self) -> None:
    """Mark the current review target with the focus tint (spec §4).

    One target at a time: a known target marks its covered tokens' current
    rendered span; otherwise the current unknown word's covered tokens mark
    theirs; no target means no tint. The span is read off the working
    ``words`` (rendered coordinates), so the tint rides the slot through
    corrections that shift word lengths (Review Focus 3). Paint-only — it
    runs at the end of every surface refresh.
    """
    state = self._currentState()
    if state is None:
        self._preview.setCurrentWordSpan(None)
        return
    if self._knownTarget is not None:
        self._preview.setCurrentWordSpan(
            self._renderedSpanOfTokens(state, self._knownTarget.covered)
        )
        return
    run = self._currentRun()
    if run is None:
        self._preview.setCurrentWordSpan(None)
        return
    self._preview.setCurrentWordSpan(
        self._renderedSpanOfTokens(state, self._coveredTokens(state, run))
    )
```

Wire the call sites:
- `_refreshPreview`: add `self._refreshTint()` after `self._preview.setAcceptedMarker(state.accepted)` (the last line), **and** before the `return` in the empty-phrases early branch (it resolves to `None` there).
- `_refreshWordSurface`: add `self._refreshTint()` after `self._refreshWordReview()`.
- `_onWordDoubleClicked` (Task 6): add `self._refreshTint()` after the target is set (before or after the seeding — it reads `_knownTarget`, which is already set).

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_proofread_dialog.py -k "CurrentWordSpan or Tint" -q`
Expected: PASS (7 tests). Then the full dialog suite: `uv run pytest tests/test_proofread_dialog.py -q` (the tint is paint-only — no existing pin moves).

- [ ] **Step 5: Lint + type-check, then commit**

Run: `uv run ruff check && uv run ruff format --check src tests && uv run pyrefly check`
Expected: clean.

```bash
git add src/pyraya/proofread_dialog.py tests/test_proofread_dialog.py
git commit -m "feat(widget): current-target tint in the proofread dialog"
```

---

### Task 8: Documentation — AGENTS.md, README.md, CHANGELOG.md

**Files:**
- Modify: `CHANGELOG.md` — a new bullet under `## [Unreleased]` → `### Added` (after the existing two, :14-24)
- Modify: `README.md` — the **Proofread** section's step 1 (Segmentation, :257-267) and step 2 (Spell check, :268-276)
- Modify: `AGENTS.md` — the **Proofreading** bullet (the repository-layout feature list) and the **Gotchas** (the probed Qt facts)

**Interfaces:** none (documentation only). This is the `docs` scope; no `!`/BREAKING footer (no public API or stored-tag change — `ProofreadTokens.currentWordTint` is an additive bundle field, and the feature is internal to the dialog).

- [ ] **Step 1: CHANGELOG.md — the Unreleased entry**

Add under `### Added` (Keep a Changelog voice, one bullet per feature):

```markdown
- The proofread dialog's segmentation is now manually adjustable:
  Ctrl+left-click a visible suggested-space marker to arm it (a badge
  appears above it), then Left/Right shift the word boundary one
  character per press in the direction you see it move — Esc or a click
  elsewhere disarms. Words never collapse to zero characters, and every
  shift reverts the spell layer, re-derives the unknown-word list, and
  drops the phrase's acceptance (the split changed).
- Known words are now editable: double-click a known word in the preview
  to make it the review target — the Word pill, the suggestion pills, and
  the Manual Edit box all seed from it — and the existing
  suggestion/revert/Learn trio commits the edit (Learn is the only path
  when no suggestion fits). Navigation and segmentation changes drop the
  target.
- The word under review — unknown via navigation or known via
  double-click — is marked with a translucent background tint in the
  preview, the visual answer to "which word am I editing?". It rides a
  new `ProofreadTokens.currentWordTint` theme token (one value per stop,
  resolved per paint) and tracks the word's slot through corrections.
```

- [ ] **Step 2: README.md — the Proofread section**

Extend step 1 (**Segmentation**) after the dropped-acceptance sentence (:267):

```markdown
   Beyond toggling a marker, a suggested boundary can be shifted:
   Ctrl+left-click a visible suggested-space marker to arm it (an
   inverted-triangle badge appears above it), then press Left/Right to
   move the boundary one character at a time in the direction you see it
   move; Esc or a click anywhere else disarms. A word never shrinks to
   nothing, and every shift reverts the spell layer and re-derives the
   unknown words — and drops the phrase's acceptance if it had one, since
   the split changed.
```

Extend step 2 (**Spell check**) after the Learn-word sentence (:276):

```markdown
   Known words are editable too: double-click one in the preview to make
   it the review target — the Word pill, the suggestion pills, and the
   Manual Edit box all seed from it — and the same suggestion/revert/
   Learn trio commits the edit (Learn is the only path when no suggestion
   fits). The word under review, unknown via navigation or known via
   double-click, carries a translucent tint in the preview, so you always
   see which word you are editing.
```

- [ ] **Step 3: AGENTS.md — the feature bullet and the Gotchas**

In the **Proofreading** bullet of the feature list, add a sentence covering the three interaction layers (boundary shift: Ctrl+left-click arms a visible INSERTED marker, Left/Right step it one character in the visual direction with the geometry read off the shaped layout, the mutation folds into the segmentation baseline and clears `accepted`; known-word select-to-edit: a double-click seeds the revert/suggestion/box trio over the covered tokens read in rendered coordinates; the current-target tint: one `ProofreadTokens.currentWordTint` wash over the review target's run, resolved per paint). Keep it proportionate to the bullet's existing density.

Add two **Gotchas** bullets recording the probed Qt facts (PySide6 6.12) the feature rests on:

```markdown
- **A double-click must be handled with an explicit `mouseDoubleClickEvent`
  override that does not call `super()`** (probed on PySide6 6.12): a
  double-click delivers `MouseButtonPress`, `release`, then
  `MouseButtonDblClick`, whose default `mouseDoubleClickEvent` forwards the
  type-4 event back into `mousePressEvent` — so a `mousePressEvent` that
  toggles on `LeftButton` regardless of event type would re-toggle the
  marker under a double-click. The preview's word-selection handler accepts
  the event and never forwards it.
- **`QTextLine.textEnd` and `QTextLayout.logicalPosition` /
  `visualPosition` are absent from the PySide6 6.12 stubs** (probed): a
  layout line's end is the next line's `textStart` (the last line ends at
  the text length), and per-position x comes from `QTextLine.cursorToX` —
  which in RTL hands back a *smaller* x for a larger logical position
  (probed: LTR `x(start) < x(end)`, RTL `x(start) > x(end)`), so any
  geometry that picks a side by comparing x (the boundary-shift's crossing
  character, the tint's line decomposition) must read it off `cursorToX`
  and take `min..max`, never assume an index order (the `tokenAt`
  min..max lesson, generalised).
```

- [ ] **Step 4: Verify the docs render and the suite is green**

Run: `uv run pytest tests/test_proofread_dialog.py tests/test_theme.py -q` (the docs touch no code, but the done-gate re-runs the affected suites).
Expected: PASS.

- [ ] **Step 5: Lint + type-check, then commit**

Run: `uv run ruff check && uv run ruff format --check src tests && uv run pyrefly check`
Expected: clean (the docs are markdown — lint covers `src`/`tests` only).

```bash
git add AGENTS.md README.md CHANGELOG.md
git commit -m "docs(widget): document the proofread segmentation-editing features"
```

---

## Final verification (the whole feature)

- [ ] **Full suite, parallel:** `uv run pytest -n auto` — every suite green (the dialog/theme/widget pins plus the new ones).
- [ ] **Lint + format + types:** `uv run ruff check && uv run ruff format --check src tests && uv run pyrefly check` — clean (pyrefly's "5 warnings not shown" line is the baseline).
- [ ] **Source-scan pins hold:** `proofread_dialog.py` still carries no engine import and no `QColor(` literal (the tint and the badge read theme tokens / semantic roles only) — pinned by `testDialogModuleImportsNothingFromTheEngine` and `testDialogModuleCarriesNoHardcodedColours`.
- [ ] **No stray files:** `git status` clean except the committed changes; the probe scripts lived in the temp dir, never the repo.