import sys
from pathlib import Path

sys.path.insert(
    0,
    str(Path(__file__).resolve().parents[1])
)

from teacher_tracking.duration_tracker import DurationTracker


tracker = DurationTracker()

tracker.update("podium_area", 0)
tracker.update("podium_area", 5)
tracker.update("whiteboard_area", 10)
tracker.update("whiteboard_area", 20)
tracker.update("student_area", 30)
tracker.update("student_area", 40)
tracker.update("unknown", 50)
tracker.update("unknown", 55)

print("Durations:")

for zone, duration in tracker.get_durations().items():

    print(zone, ":", duration, "seconds")

print("\nTotal Duration:", tracker.get_total_duration())

print("\nPercentages:", tracker.get_percentages())