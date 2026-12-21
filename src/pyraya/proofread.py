# ******************************************************************************
# Copyright (c) 2026, RoXimn. All rights reserved.
# ******************************************************************************
"""The PyRaya-owned proofreading dialog.

A modal dialog over one or more unknown Arabic-script words (the candidates
collected from the document's RomanUrdu-resolved word runs). Each item shows
the original word unchanged above its segmentation outcome; every segment is
marked known or flagged by the live dictionary, and flagged segments offer
suggestions (looked up in the native arabic dictionary) and a Learn action. The
dialog is pure UI with respect to the document: it queues accepted text and
the host applies the queued changes once, in one edit block.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .roman_input import RomanInputEngine

__all__ = ["ProofreadDialog"]


# ******************************************************************************
@dataclass
class _ProofItem:
    """One proofreading item: a document span and the user's working state.

    Args:
        start: Document start offset of the original word.
        end: Document end offset (exclusive) of the original word.
        word: The original word text, never modified.
        segments: The current segmentation outcome (segment texts with any
            chosen suggestions applied), or ``None`` until first rendered.
        queuedResult: The accepted result text, or ``None`` when nothing is
            queued (skip, unchanged, or not yet accepted).
        decided: ``"accepted"``, ``"skipped"``, or ``None``.
    """

    start: int
    end: int
    word: str
    segments: list[str] | None = None
    queuedResult: str | None = None
    decided: str | None = None


# ******************************************************************************
class ProofreadDialog(QDialog):
    """PyRaya's proofreading dialog for a list of unknown word spans.

    The dialog owns no document: it receives the live
    :class:`~pyraya.roman_input.RomanInputEngine`, the item spans with their
    original texts, and a learn callback routed through the host widget's
    learn funnel. Accept queues the displayed result and Skip queues
    nothing, each then advancing to the next item (staying on the last),
    Learn runs the callback and re-evaluates the flags live, and Commit is
    enabled only when at least one queued change differs from the original.

    Args:
        engine: The shared roman-input engine (segmentation, membership,
            arabic-script suggestions).
        items: ``(start, end, word)`` triples, one per candidate word.
        learn: Callback receiving a flagged segment; it runs the widget's
            learn funnel and returns the accepted word or ``None``.
        parent: The parent widget.
    """

    def __init__(
        self,
        engine: RomanInputEngine,
        items: Sequence[tuple[int, int, str]],
        learn: Callable[[str], str | None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._engine = engine
        self._learn = learn
        self._items: list[_ProofItem] = [
            _ProofItem(start=start, end=end, word=word) for start, end, word in items
        ]
        self._currentIndex = 0
        self._segmentation = True

        self.setWindowTitle("Proofread")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)

        self._originalLabel = QLabel(self)
        self._originalLabel.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute
        )
        self._segmentationCheckBox = QCheckBox("Segmentation", self)
        self._segmentationCheckBox.setChecked(True)
        self._segmentationCheckBox.toggled.connect(self._onSegmentationToggled)

        self._outcomeHost = QWidget(self)
        self._outcomeLayout = QVBoxLayout(self._outcomeHost)
        self._outcomeLayout.setContentsMargins(0, 0, 0, 0)

        self._previousButton = QPushButton("Previous", self)
        self._previousButton.clicked.connect(lambda: self._step(-1))
        self._nextButton = QPushButton("Next", self)
        self._nextButton.clicked.connect(lambda: self._step(1))

        self._acceptButton = QPushButton("Accept", self)
        self._acceptButton.clicked.connect(self._onAccept)
        self._skipButton = QPushButton("Skip", self)
        self._skipButton.clicked.connect(self._onSkip)

        self._commitButton = QPushButton("Commit", self)
        self._commitButton.clicked.connect(self.accept)
        self._cancelButton = QPushButton("Cancel", self)
        self._cancelButton.clicked.connect(self.reject)

        navigation = QHBoxLayout()
        navigation.addWidget(self._previousButton)
        navigation.addWidget(self._nextButton)

        decision = QHBoxLayout()
        decision.addWidget(self._acceptButton)
        decision.addWidget(self._skipButton)

        actions = QHBoxLayout()
        actions.addWidget(self._commitButton)
        actions.addWidget(self._cancelButton)

        layout = QVBoxLayout(self)
        layout.addWidget(self._originalLabel)
        layout.addWidget(self._segmentationCheckBox)
        layout.addWidget(self._outcomeHost)
        layout.addLayout(navigation)
        layout.addLayout(decision)
        layout.addLayout(actions)

        self._renderCurrent()

    # ==========================================================================
    def itemCount(self) -> int:
        """The number of candidate items in the dialog."""
        return len(self._items)

    # ==========================================================================
    def currentIndex(self) -> int:
        """The zero-based index of the item currently shown."""
        return self._currentIndex

    # ==========================================================================
    def currentWord(self) -> str:
        """The original word of the current item, unchanged."""
        return self._items[self._currentIndex].word

    # ==========================================================================
    def currentSegments(self) -> list[tuple[str, bool]]:
        """The current item's segments with their live known flags."""
        item = self._items[self._currentIndex]
        self._ensureSegments(item)
        assert item.segments is not None
        return [(segment, self._engine.hasWord(segment)) for segment in item.segments]

    # ==========================================================================
    def currentResult(self) -> str:
        """The displayed result text for the current item."""
        item = self._items[self._currentIndex]
        self._ensureSegments(item)
        assert item.segments is not None
        return " ".join(item.segments)

    # ==========================================================================
    def queuedChanges(self) -> list[tuple[int, int, str]]:
        """The queued ``(start, end, replacement)`` changes, in item order."""
        return [
            (item.start, item.end, item.queuedResult)
            for item in self._items
            if item.queuedResult is not None
        ]

    # ==========================================================================
    def _computeSegments(self, word: str, segmented: bool) -> list[str]:
        """The outcome segments for a word under the segmentation setting."""
        if not segmented:
            return [word]
        split = self._engine.wordSegmentation(word)
        if not split:
            return [word]
        return [part for part in split.split(" ") if part]

    # ==========================================================================
    def _ensureSegments(self, item: _ProofItem) -> None:
        """Initialize an item's segments from the current setting if needed."""
        if item.segments is not None:
            return
        # A decided item's stored result is its own; only fresh or reset
        # items derive segments from the current global checkbox state.
        item.segments = self._computeSegments(item.word, self._segmentation)

    # ==========================================================================
    def _step(self, delta: int) -> None:
        """Move the current item index within bounds and re-render."""
        newIndex = self._currentIndex + delta
        if not 0 <= newIndex < len(self._items):
            return
        self._currentIndex = newIndex
        self._renderCurrent()

    # ==========================================================================
    def _onSegmentationToggled(self, checked: bool) -> None:
        """Re-render the current item and apply to remaining undecided items."""
        self._segmentation = checked
        item = self._items[self._currentIndex]
        item.segments = self._computeSegments(item.word, checked)
        item.queuedResult = None
        item.decided = None
        for later in self._items[self._currentIndex + 1 :]:
            if later.decided is None:
                later.segments = None
        self._renderCurrent()

    # ==========================================================================
    def _invalidateDecision(self, item: _ProofItem) -> None:
        """A content edit makes the item undecided and drops its queue."""
        item.decided = None
        item.queuedResult = None

    # ==========================================================================
    def _onAccept(self) -> None:
        """Queue the displayed result, then advance to the next item.

        The advance is the end-stop :meth:`_step`: on the last item the
        decision stays on screen.
        """
        item = self._items[self._currentIndex]
        self._ensureSegments(item)
        assert item.segments is not None
        result = " ".join(item.segments)
        item.decided = "accepted"
        item.queuedResult = result if result != item.word else None
        self._updateCommitEnabled()
        self._step(1)

    # ==========================================================================
    def _onSkip(self) -> None:
        """Queue nothing for the current item, then advance to the next.

        The advance is the end-stop :meth:`_step`: on the last item the
        decision stays on screen.
        """
        item = self._items[self._currentIndex]
        item.decided = "skipped"
        item.queuedResult = None
        self._updateCommitEnabled()
        self._step(1)

    # ==========================================================================
    def _onSuggestionChosen(self, segmentIndex: int, index: int, text: str) -> None:
        """Replace the chosen segment with the picked suggestion."""
        if index <= 0:
            return
        item = self._items[self._currentIndex]
        self._ensureSegments(item)
        assert item.segments is not None
        if segmentIndex >= len(item.segments):
            return
        item.segments[segmentIndex] = text
        self._invalidateDecision(item)
        self._renderCurrent()

    # ==========================================================================
    def _onLearn(self, segmentIndex: int) -> None:
        """Run the learn funnel for a flagged segment and re-evaluate flags."""
        item = self._items[self._currentIndex]
        self._ensureSegments(item)
        assert item.segments is not None
        if segmentIndex >= len(item.segments):
            return
        self._learn(item.segments[segmentIndex])
        self._renderCurrent()

    # ==========================================================================
    def _updateCommitEnabled(self) -> None:
        """Commit is enabled only while the queue holds a real change."""
        self._commitButton.setEnabled(bool(self.queuedChanges()))

    # ==========================================================================
    def _clearOutcome(self) -> None:
        """Remove the current outcome widgets from the layout."""
        while self._outcomeLayout.count():
            layoutItem = self._outcomeLayout.takeAt(0)
            widget = layoutItem.widget() if layoutItem is not None else None
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()

    # ==========================================================================
    def _renderCurrent(self) -> None:
        """Render the current item: original word, outcome, and controls."""
        item = self._items[self._currentIndex]
        self._ensureSegments(item)
        assert item.segments is not None
        self._originalLabel.setText(item.word)
        self._clearOutcome()

        segments = item.segments
        for segmentIndex, segment in enumerate(segments):
            known = self._engine.hasWord(segment)
            row = QWidget(self._outcomeHost)
            rowLayout = QHBoxLayout(row)
            rowLayout.setContentsMargins(0, 0, 0, 0)

            segmentLabel = QLabel(segment, row)
            segmentLabel.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute)
            statusLabel = QLabel("known" if known else "flagged", row)
            rowLayout.addWidget(segmentLabel)
            rowLayout.addWidget(statusLabel)

            if not known:
                combo = QComboBox(row)
                combo.addItem("Suggestions")
                suggestions = self._engine.suggestArabicTiers(segment)
                seen: set[str] = set()
                for suggestion, _tier in suggestions:
                    if suggestion.arabic in seen:
                        continue
                    seen.add(suggestion.arabic)
                    combo.addItem(suggestion.arabic)
                if combo.count() <= 1:
                    combo.setItemText(0, "No suggestions")
                    combo.setEnabled(False)
                combo.currentIndexChanged.connect(
                    lambda index, i=segmentIndex, c=combo: self._onSuggestionChosen(
                        i, index, c.currentText()
                    )
                )
                rowLayout.addWidget(combo)

                learnButton = QPushButton("Learn", row)
                learnButton.setObjectName("learnButton")
                learnButton.clicked.connect(lambda _checked=False, i=segmentIndex: self._onLearn(i))
                rowLayout.addWidget(learnButton)

            self._outcomeLayout.addWidget(row)

        self._previousButton.setEnabled(self._currentIndex > 0)
        self._nextButton.setEnabled(self._currentIndex < len(self._items) - 1)
        self._updateCommitEnabled()
