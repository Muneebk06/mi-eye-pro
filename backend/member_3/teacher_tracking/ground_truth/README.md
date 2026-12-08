# Teacher Tracking Ground Truth

Author timestamped ground-truth CSV files under `dataset/member_3/teacher_tracking/ground_truth/` before reporting held-out test metrics:
- Frame/segment CSV columns: `timestamp_sec,zone_label,board_usage` (`board_usage` in `true|false`)
- Duration CSV/JSON: expected seconds in `whiteboard_area`, `podium_area`, `student_area`, `other`, `unknown`.
