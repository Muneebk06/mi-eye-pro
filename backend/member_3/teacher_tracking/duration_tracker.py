"""Accumulate time and percentage spent across classroom zones."""

from typing import Dict, Iterable, Optional, Tuple

CANONICAL_ZONES: Tuple[str, ...] = (
    "whiteboard_area",
    "podium_area",
    "student_area",
    "other",
    "unknown",
    "overlapping_zones",
)


class DurationTracker:
    """Track per-zone dwell time and clean percentage breakdowns."""

    def __init__(self, zone_names: Optional[Iterable[str]] = None) -> None:
        self.zone_names = tuple(zone_names) if zone_names is not None else CANONICAL_ZONES
        self.reset()

    def reset(self) -> None:
        """Clear accumulated session durations."""
        self.durations: Dict[str, float] = {name: 0.0 for name in CANONICAL_ZONES}
        for name in self.zone_names:
            self.durations.setdefault(name, 0.0)
        self.previous_timestamp: Optional[float] = None
        self.previous_zone: Optional[str] = None

    def update(self, current_zone: str, timestamp: float) -> None:
        """Add elapsed delta since previous timestamp to the active/previous zone."""
        if current_zone not in self.durations:
            self.durations[current_zone] = 0.0

        ts = float(timestamp)
        if self.previous_timestamp is not None and self.previous_zone is not None:
            elapsed_time = ts - self.previous_timestamp
            if elapsed_time > 0.0:
                self.durations[self.previous_zone] += elapsed_time

        self.previous_timestamp = ts
        self.previous_zone = current_zone

    def get_durations(self, round_digits: Optional[int] = None) -> Dict[str, float]:
        """Return a copy of accumulated zone durations in seconds."""
        if round_digits is None:
            return self.durations.copy()
        return {k: round(v, round_digits) for k, v in self.durations.items()}

    def get_total_duration(self) -> float:
        """Return total elapsed tracked session time in seconds."""
        return float(sum(self.durations.values()))

    def get_percentages(self) -> Dict[str, float]:
        """Return rounded percentage breakdown summing safely across zones."""
        total = self.get_total_duration()
        return {
            zone: round((duration / total) * 100.0, 2) if total > 0.0 else 0.0
            for zone, duration in self.durations.items()
        }
