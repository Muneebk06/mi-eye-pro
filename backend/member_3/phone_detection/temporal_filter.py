"""Per-student temporal smoothing and miss-grace filtering for phone usage."""

from collections import deque
from dataclasses import dataclass, field
from typing import Deque, Dict, Optional, Tuple

from .config import PhoneDetectionConfig


@dataclass
class _StudentTemporalState:
    positive_timestamps: Deque[Tuple[float, float]] = field(default_factory=deque)
    last_positive_ts: Optional[float] = None
    confirmed: bool = False
    confirm_start_ts: Optional[float] = None
    last_seen_ts: Optional[float] = None
    last_conf: float = 0.0


class TemporalPhoneFilter:
    """Confirm sustained student phone usage while surviving brief intermittent misses."""

    def __init__(self, config: Optional[PhoneDetectionConfig] = None) -> None:
        self.cfg = config or PhoneDetectionConfig()
        self._states: Dict[int, _StudentTemporalState] = {}

    def reset(self, person_id: Optional[int] = None) -> None:
        """Reset one tracked student or clear all student temporal states."""
        if person_id is None:
            self._states.clear()
        else:
            self._states.pop(person_id, None)

    def update(
        self,
        person_id: int,
        has_positive_evidence: bool,
        confidence: float,
        timestamp: float,
        has_uncertain_candidate: bool = False,
    ) -> Dict[str, object]:
        """Update sliding temporal state for `person_id` at `timestamp`."""
        ts = float(timestamp)
        state = self._states.setdefault(person_id, _StudentTemporalState())

        # Clear stale state if student disappeared beyond inactive_reset_sec or time stepped back.
        if state.last_seen_ts is not None and (
            ts < state.last_seen_ts or (ts - state.last_seen_ts) > self.cfg.inactive_reset_sec
        ):
            state = _StudentTemporalState()
            self._states[person_id] = state

        state.last_seen_ts = ts

        while state.positive_timestamps and (ts - state.positive_timestamps[0][0]) > self.cfg.window_sec:
            state.positive_timestamps.popleft()

        if has_positive_evidence:
            state.positive_timestamps.append((ts, float(confidence)))
            state.last_positive_ts = ts
            state.last_conf = float(confidence)
            if state.confirm_start_ts is None:
                state.confirm_start_ts = ts

        hits_in_window = len(state.positive_timestamps)
        span_sec = (
            (state.positive_timestamps[-1][0] - state.positive_timestamps[0][0])
            if hits_in_window >= 2
            else 0.0
        )

        # Require both minimum count AND minimal temporal span (unless min_confirm_frames <= 1).
        reached_confirm = (
            hits_in_window >= self.cfg.min_confirm_frames
            and (self.cfg.min_confirm_frames <= 1 or span_sec >= self.cfg.min_confirm_duration_sec)
        )

        if has_positive_evidence and reached_confirm:
            state.confirmed = True
        elif state.confirmed and not has_positive_evidence:
            if state.last_positive_ts is None or (ts - state.last_positive_ts) > self.cfg.miss_grace_sec:
                state.confirmed = False
                state.confirm_start_ts = None

        in_grace = bool(
            state.confirmed
            and not has_positive_evidence
            and state.last_positive_ts is not None
            and (ts - state.last_positive_ts) <= self.cfg.miss_grace_sec
        )

        avg_conf = (
            sum(c for _, c in state.positive_timestamps) / hits_in_window
            if hits_in_window > 0
            else (state.last_conf if in_grace else 0.0)
        )

        if state.confirmed:
            status = "confirmed"
        elif has_positive_evidence or hits_in_window > 0:
            status = "candidate"
        elif has_uncertain_candidate:
            status = "uncertain"
        else:
            status = "idle"

        return {
            "phone_usage": bool(state.confirmed),
            "status": status,
            "temporal_confirmation": bool(state.confirmed),
            "in_grace_period": in_grace,
            "hits_in_window": hits_in_window,
            "smoothed_confidence": round(float(avg_conf), 4),
        }
