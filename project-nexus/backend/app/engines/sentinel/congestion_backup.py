
from collections import deque
import cv2
import numpy as np
import statistics
import math


class CongestionAnalyzer:

    def __init__(
        self,
        camera_capacity=18,
        slow_speed_threshold=0.18,
        queue_duration=2.0,
        smoothing_frames=15,
        roi=None,
        occupancy_full_ratio=0.28,
        free_flow_speed=1.20,
        motion_window_sec=1.0,
        min_track_frames=3,
        forget_sec=2.0,
        hold_sec=1.0
    ):

        self.camera_capacity = max(1, camera_capacity)
        self.slow_speed_threshold = slow_speed_threshold
        self.queue_duration = queue_duration
        self.occupancy_full_ratio = max(occupancy_full_ratio, 1e-6)
        self.free_flow_speed = max(free_flow_speed, 1e-6)

        self.motion_window_sec = motion_window_sec
        self.min_track_frames = min_track_frames
        self.forget_sec = forget_sec
        self.hold_sec = hold_sec

        # Road-focused normalized ROI.
        self.roi = roi or [
            (0.02, 0.10),
            (0.98, 0.10),
            (0.98, 0.98),
            (0.02, 0.98)
        ]

        self.tracks = {}

        self.score_history = deque(
            maxlen=smoothing_frames
        )

        self.roi_polygon = None
        self.roi_area = 1.0
        self.frame_dimensions = None

        self.level = "LOW"
        self.pending_level = "LOW"
        self.pending_since = None

    def _prepare_roi(self, height, width):

        dimensions = (height, width)

        if self.frame_dimensions == dimensions:
            return

        self.roi_polygon = np.array([
            [
                int(x * width),
                int(y * height)
            ]
            for x, y in self.roi
        ], dtype=np.int32)

        self.roi_area = max(
            float(cv2.contourArea(self.roi_polygon)),
            1.0
        )

        self.frame_dimensions = dimensions

    def _inside_roi(self, x, y):

        return cv2.pointPolygonTest(
            self.roi_polygon,
            (float(x), float(y)),
            False
        ) >= 0

    def _update_track(self, vehicle, timestamp):

        x1, y1, x2, y2 = [
            float(value) for value in vehicle["bbox"]
        ]

        center_x = (x1 + x2) / 2.0
        center_y = (y1 + y2) / 2.0

        if not self._inside_roi(center_x, center_y):
            return None

        track_id = vehicle.get("track_id")

        if track_id is None:
            return None

        track_id = int(track_id)

        box_width = max(x2 - x1, 1.0)
        box_height = max(y2 - y1, 1.0)

        box_area = box_width * box_height

        track = self.tracks.get(track_id)

        if track is None:

            track = {
                "first_timestamp": timestamp,
                "last_timestamp": timestamp,
                "frames": 0,
                "history": deque(),
                "area": box_area,
                "speed": 0.0,
                "slow": False,
                "slow_since": None
            }

            self.tracks[track_id] = track

        track["frames"] += 1
        track["last_timestamp"] = timestamp
        track["area"] = box_area

        track["history"].append((
            timestamp,
            center_x,
            center_y,
            box_height
        ))

        # Keep only recent motion observations.
        cutoff = timestamp - self.motion_window_sec

        while (
            len(track["history"]) > 2
            and track["history"][0][0] < cutoff
        ):
            track["history"].popleft()

        history = track["history"]

        if len(history) >= 2:

            first = history[0]

            dt = max(
                timestamp - first[0],
                1e-6
            )

            displacement = math.hypot(
                center_x - first[1],
                center_y - first[2]
            )

            average_height = max(
                (box_height + first[3]) / 2.0,
                1.0
            )

            track["speed"] = (
                displacement / average_height
            ) / dt

        else:
            track["speed"] = 0.0

        # Require sufficient observation time before
        # classifying a vehicle as slow.
        enough_history = (
            timestamp - track["first_timestamp"]
        ) >= min(0.5, self.motion_window_sec)

        track["slow"] = bool(
            enough_history
            and track["speed"] <= self.slow_speed_threshold
        )

        if track["slow"]:

            if track["slow_since"] is None:
                track["slow_since"] = timestamp

        else:
            track["slow_since"] = None

        return track_id

    def _classify_level(self, score):

        if score <= 30:
            return "LOW"

        if score <= 65:
            return "MEDIUM"

        return "HIGH"

    def _update_level(self, smoothed_score, timestamp):

        new_level = self._classify_level(
            smoothed_score
        )

        if new_level == self.level:

            self.pending_level = self.level
            self.pending_since = None

        elif new_level != self.pending_level:

            self.pending_level = new_level
            self.pending_since = timestamp

        elif (
            self.pending_since is not None
            and timestamp - self.pending_since >= self.hold_sec
        ):

            self.level = new_level
            self.pending_level = new_level
            self.pending_since = None

        return self.level

    def update(self, vehicles, timestamp, frame_shape):

        height, width = frame_shape[:2]

        self._prepare_roi(height, width)

        seen_ids = set()

        # Process current detections.
        for vehicle in vehicles:

            track_id = self._update_track(
                vehicle,
                timestamp
            )

            if track_id is not None:
                seen_ids.add(track_id)

        # Remove tracks that have disappeared.
        stale_ids = [
            track_id
            for track_id, track in self.tracks.items()
            if timestamp - track["last_timestamp"] > self.forget_sec
        ]

        for track_id in stale_ids:
            self.tracks.pop(track_id, None)

        # Only confirmed tracks contribute to metrics.
        active_tracks = [
            self.tracks[track_id]
            for track_id in seen_ids
            if track_id in self.tracks
            and self.tracks[track_id]["frames"] >= self.min_track_frames
        ]

        vehicle_count = len(active_tracks)

        # Empty road: congestion must be zero.
        if vehicle_count == 0:

            self.score_history.clear()

            self.level = "LOW"
            self.pending_level = "LOW"
            self.pending_since = None

            return {
                "timestamp": timestamp,
                "vehicles_in_roi": 0,
                "slow_vehicles": 0,
                "queue_vehicles": 0,
                "avg_motion_vehicle_lengths_per_sec": 0.0,
                "occupancy_score": 0.0,
                "slow_ratio": 0.0,
                "speed_score": 0.0,
                "density_score": 0.0,
                "queue_score": 0.0,
                "congestion_score": 0.0,
                "level": "LOW"
            }

        # 1. Vehicle occupancy.
        # Match notebook calibration: bounding-box coverage
        # relative to ROI area and occupancy_full_ratio.
        occupied_area = sum(
            track["area"]
            for track in active_tracks
        )

        occupancy_score = min(
            100.0,
            100.0 * occupied_area
            / (
                self.roi_area
                * self.occupancy_full_ratio
            )
        )

        # 2. Slow vehicle ratio.
        slow_count = sum(
            1
            for track in active_tracks
            if track["slow"]
        )

        slow_ratio = (
            slow_count / vehicle_count
        )

        slow_ratio_score = slow_ratio * 100.0

        # 3. Average vehicle speed.
        speeds = [
            track["speed"]
            for track in active_tracks
        ]

        average_motion = (
            sum(speeds) / len(speeds)
            if speeds else 0.0
        )

        speed_score = max(
            0.0,
            min(
                100.0,
                100.0 * (
                    1.0
                    - average_motion / self.free_flow_speed
                )
            )
        )

        # Combine slow ratio and average-speed deterioration.
        slow_score = max(
            slow_ratio_score,
            speed_score
        )

        # 4. Vehicle density.
        density_score = min(
            100.0,
            100.0 * vehicle_count
            / self.camera_capacity
        )

        # 5. Sustained queue vehicles.
        queue_count = sum(
            1
            for track in active_tracks
            if (
                track["slow"]
                and track["slow_since"] is not None
                and timestamp - track["slow_since"]
                >= self.queue_duration
            )
        )

        queue_score = min(
            100.0,
            100.0 * queue_count
            / max(self.camera_capacity * 0.5, 1.0)
        )

        # Original notebook weights.
        raw_score = (
            occupancy_score * 0.25
            + slow_score * 0.25
            + density_score * 0.20
            + queue_score * 0.30
        )

        # Temporal smoothing.
        self.score_history.append(raw_score)

        smoothed_score = statistics.median(
            self.score_history
        )

        # Prevent rapid LOW/MEDIUM/HIGH fluctuations.
        level = self._update_level(
            smoothed_score,
            timestamp
        )

        return {
            "timestamp": timestamp,
            "vehicles_in_roi": vehicle_count,
            "slow_vehicles": slow_count,
            "queue_vehicles": queue_count,
            "avg_motion_vehicle_lengths_per_sec": round(
                average_motion, 4
            ),
            "occupancy_score": round(
                occupancy_score, 2
            ),
            "slow_ratio": round(
                slow_ratio, 4
            ),
            "speed_score": round(
                speed_score, 2
            ),
            "density_score": round(
                density_score, 2
            ),
            "queue_score": round(
                queue_score, 2
            ),
            "congestion_score": round(
                smoothed_score, 2
            ),
            "level": level
        }

    def reset(self):
        """Reset temporal state at a video loop boundary."""

        self.tracks.clear()
        self.score_history.clear()

        self.level = "LOW"
        self.pending_level = "LOW"
        self.pending_since = None
