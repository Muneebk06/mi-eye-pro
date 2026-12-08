"""Temporal smoothing and confirmation for whiteboard interaction events."""

from typing import Optional


class BoardActivityTracker:
    """Confirm sustained board interaction across continuous frames."""

    def __init__(self, confirmation_time: float = 1.0, max_gap_sec: float = 0.5) -> None:
        self.confirmation_time = float(confirmation_time)
        self.max_gap_sec = float(max_gap_sec)
        self.reset()

    def reset(self) -> None:
        """Reset sustained interaction timer."""
        self.start_time: Optional[float] = None
        self.previous_timestamp: Optional[float] = None

    def update(self, status: str, timestamp: float) -> str:
        """Update board interaction state from raw frame status and timestamp."""
        ts = float(timestamp)
        if self.previous_timestamp is not None:
            gap = ts - self.previous_timestamp
            if gap < 0.0 or gap > self.max_gap_sec:
                self.start_time = None

        self.previous_timestamp = ts

        if status == "unknown":
            self.start_time = None
            return "unknown"

        if status == "possible_interaction":
            if self.start_time is None:
                self.start_time = ts
            if ts - self.start_time >= self.confirmation_time:
                return "board_usage_detected"
            return "checking_interaction"

        self.start_time = None
        return "no_interaction_evidence"
