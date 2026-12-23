from collections import deque
import math
import statistics

import cv2
import numpy as np


class CongestionAnalyzer:
    """
    Traffic congestion estimator for SENTINEL.

    Detection count, occupancy and density use all valid detections inside
    the ROI, including detections without a ByteTrack ID.

    Motion and queue calculations use confirmed tracked vehicles only.
    """

    def __init__(
        self,
        camera_capacity=20,
        slow_speed_threshold=0.18,
        queue_duration=2.0,
        smoothing_frames=9,
        roi=None,
        occupancy_full_ratio=0.28,
        free_flow_speed=1.20,
        motion_window_sec=1.0,
        min_track_frames=3,
        forget_sec=2.0,
        hold_sec=0.5,
    ):
        self.camera_capacity = max(1, int(camera_capacity))
        self.slow_speed_threshold = float(slow_speed_threshold)
        self.queue_duration = float(queue_duration)
        self.occupancy_full_ratio = max(float(occupancy_full_ratio), 1e-6)
        self.free_flow_speed = max(float(free_flow_speed), 1e-6)

        self.motion_window_sec = float(motion_window_sec)
        self.min_track_frames = max(1, int(min_track_frames))
        self.forget_sec = float(forget_sec)
        self.hold_sec = float(hold_sec)

        # Normalized road ROI. Adjust these points to the actual camera view.
        # Coordinates are fractions of frame width and height.
        self.roi = roi or [
            (0.02, 0.38),
            (0.98, 0.38),
            (0.995, 0.99),
            (0.005, 0.99),
        ]

        self.tracks = {}
        self.score_history = deque(maxlen=max(1, int(smoothing_frames)))

        self.roi_polygon = None
        self.roi_mask = None
        self.roi_area = 1.0
        self.frame_dimensions = None

        self.level = "LOW"
        self.pending_level = "LOW"
        self.pending_since = None

    def _prepare_roi(self, height, width):
        dimensions = (height, width)

        if self.frame_dimensions == dimensions:
            return

        self.roi_polygon = np.array(
            [
                [int(x * width), int(y * height)]
                for x, y in self.roi
            ],
            dtype=np.int32,
        )

        self.roi_mask = np.zeros((height, width), dtype=np.uint8)
        cv2.fillPoly(self.roi_mask, [self.roi_polygon], 255)

        self.roi_area = max(
            float(cv2.countNonZero(self.roi_mask)),
            1.0,
        )
        self.frame_dimensions = dimensions

    def _inside_roi(self, x, y):
        return (
            cv2.pointPolygonTest(
                self.roi_polygon,
                (float(x), float(y)),
                False,
            )
            >= 0
        )

    def _valid_bbox(self, vehicle):
        bbox = vehicle.get("bbox")

        if bbox is None or len(bbox) != 4:
            return None

        try:
            x1, y1, x2, y2 = [float(value) for value in bbox]
        except (TypeError, ValueError):
            return None

        if not all(math.isfinite(v) for v in (x1, y1, x2, y2)):
            return None

        if x2 <= x1 or y2 <= y1:
            return None

        return x1, y1, x2, y2

    def _update_track(self, vehicle, timestamp, bbox):
        track_id = vehicle.get("track_id")

        if track_id is None:
            return None

        try:
            track_id = int(track_id)
        except (TypeError, ValueError):
            return None

        x1, y1, x2, y2 = bbox
        center_x = (x1 + x2) / 2.0
        center_y = (y1 + y2) / 2.0

        box_height = max(y2 - y1, 1.0)
        box_area = max(x2 - x1, 1.0) * box_height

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
                "slow_since": None,
            }
            self.tracks[track_id] = track

        track["frames"] += 1
        track["last_timestamp"] = timestamp
        track["area"] = box_area

        track["history"].append(
            (timestamp, center_x, center_y, box_height)
        )

        cutoff = timestamp - self.motion_window_sec

        while (
            len(track["history"]) > 2
            and track["history"][0][0] < cutoff
        ):
            track["history"].popleft()

        history = track["history"]

        if len(history) >= 2:
            first = history[0]
            dt = max(timestamp - first[0], 1e-6)

            displacement = math.hypot(
                center_x - first[1],
                center_y - first[2],
            )

            average_height = max(
                (box_height + first[3]) / 2.0,
                1.0,
            )

            track["speed"] = (displacement / average_height) / dt
        else:
            track["speed"] = 0.0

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

    def _classify_level(self, score, high_evidence=False):
        # More sensitive HIGH threshold, supported by traffic evidence.
        if score >= 55.0 or high_evidence:
            return "HIGH"

        if score <= 25.0:
            return "LOW"

        return "MEDIUM"

    def _update_level(self, smoothed_score, timestamp, high_evidence=False):
        new_level = self._classify_level(
            smoothed_score,
            high_evidence,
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

    def _empty_metrics(self, timestamp):
        self.score_history.clear()
        self.level = "LOW"
        self.pending_level = "LOW"
        self.pending_since = None

        return {
            "timestamp": timestamp,
            "vehicles_in_roi": 0,
            "tracked_vehicles_in_roi": 0,
            "untracked_detections": 0,
            "slow_vehicles": 0,
            "queue_vehicles": 0,
            "avg_motion_vehicle_lengths_per_sec": 0.0,
            "occupancy_score": 0.0,
            "slow_ratio": 0.0,
            "speed_score": 0.0,
            "density_score": 0.0,
            "queue_score": 0.0,
            "congestion_score": 0.0,
            "high_evidence": False,
            "level": "LOW",
        }

    def update(self, vehicles, timestamp, frame_shape):
        height, width = frame_shape[:2]
        self._prepare_roi(height, width)

        timestamp = float(timestamp)
        seen_ids = set()
        valid_detections = []

        # Keep every valid detection whose centre is inside the ROI.
        for vehicle in vehicles:
            bbox = self._valid_bbox(vehicle)

            if bbox is None:
                continue

            x1, y1, x2, y2 = bbox
            center_x = (x1 + x2) / 2.0
            center_y = (y1 + y2) / 2.0

            if not self._inside_roi(center_x, center_y):
                continue

            valid_detections.append((vehicle, bbox))

            track_id = self._update_track(
                vehicle,
                timestamp,
                bbox,
            )

            if track_id is not None:
                seen_ids.add(track_id)

        # Remove tracks that have not appeared recently.
        stale_ids = [
            track_id
            for track_id, track in self.tracks.items()
            if timestamp - track["last_timestamp"] > self.forget_sec
        ]

        for track_id in stale_ids:
            self.tracks.pop(track_id, None)

        vehicle_count = len(valid_detections)
        tracked_count = len(seen_ids)
        untracked_count = max(0, vehicle_count - tracked_count)

        if vehicle_count == 0:
            return self._empty_metrics(timestamp)

        # Occupancy: union of detection boxes, clipped to the ROI.
        # This avoids double-counting overlapping bounding boxes.
        occupied_mask = np.zeros((height, width), dtype=np.uint8)

        for _, bbox in valid_detections:
            x1, y1, x2, y2 = bbox

            left = max(0, min(width - 1, int(math.floor(x1))))
            top = max(0, min(height - 1, int(math.floor(y1))))
            right = max(0, min(width - 1, int(math.ceil(x2))))
            bottom = max(0, min(height - 1, int(math.ceil(y2))))

            if right > left and bottom > top:
                cv2.rectangle(
                    occupied_mask,
                    (left, top),
                    (right, bottom),
                    255,
                    -1,
                )

        occupied_mask = cv2.bitwise_and(
            occupied_mask,
            self.roi_mask,
        )

        occupied_area = float(cv2.countNonZero(occupied_mask))

        occupancy_score = min(
            100.0,
            100.0 * occupied_area
            / (self.roi_area * self.occupancy_full_ratio),
        )

        # Motion and queue use confirmed tracked vehicles only.
        active_tracks = [
            self.tracks[track_id]
            for track_id in seen_ids
            if track_id in self.tracks
            and self.tracks[track_id]["frames"] >= self.min_track_frames
        ]

        slow_count = sum(
            1 for track in active_tracks if track["slow"]
        )

        slow_ratio = (
            slow_count / len(active_tracks)
            if active_tracks
            else 0.0
        )

        speeds = [track["speed"] for track in active_tracks]

        average_motion = (
            sum(speeds) / len(speeds)
            if speeds
            else 0.0
        )

        speed_score = max(
            0.0,
            min(
                100.0,
                100.0 * (1.0 - average_motion / self.free_flow_speed),
            ),
        )

        slow_ratio_score = slow_ratio * 100.0
        slow_score = max(slow_ratio_score, speed_score)

        # Density uses all detections, not only confirmed tracks.
        density_score = min(
            100.0,
            100.0 * vehicle_count / self.camera_capacity,
        )

        queue_count = sum(
            1
            for track in active_tracks
            if (
                track["slow"]
                and track["slow_since"] is not None
                and timestamp - track["slow_since"] >= self.queue_duration
            )
        )

        queue_score = min(
            100.0,
            100.0 * queue_count
            / max(self.camera_capacity * 0.5, 1.0),
        )

        # Keep the established component weights.
        raw_score = (
            occupancy_score * 0.25
            + slow_score * 0.25
            + density_score * 0.20
            + queue_score * 0.30
        )

        self.score_history.append(raw_score)
        smoothed_score = statistics.median(self.score_history)

        # Multi-indicator HIGH traffic evidence.
        rule_1 = (
            occupancy_score >= 75.0
            and slow_ratio >= 0.35
            and queue_score >= 20.0
        )

        rule_2 = (
            density_score >= 65.0
            and slow_ratio >= 0.40
        )

        rule_3 = (
            slow_count >= 3
            and slow_ratio >= 0.60
            and queue_count >= 2
        )

        high_evidence = bool(rule_1 or rule_2 or rule_3)

        level = self._update_level(
            smoothed_score,
            timestamp,
            high_evidence,
        )

        return {
            "timestamp": timestamp,
            "vehicles_in_roi": vehicle_count,
            "tracked_vehicles_in_roi": tracked_count,
            "untracked_detections": untracked_count,
            "slow_vehicles": slow_count,
            "queue_vehicles": queue_count,
            "avg_motion_vehicle_lengths_per_sec": round(
                average_motion, 4
            ),
            "occupancy_score": round(occupancy_score, 2),
            "slow_ratio": round(slow_ratio, 4),
            "speed_score": round(speed_score, 2),
            "density_score": round(density_score, 2),
            "queue_score": round(queue_score, 2),
            "congestion_score": round(smoothed_score, 2),
            "high_evidence": high_evidence,
            "level": level,
        }

    def reset(self):
        """Reset temporal state at a video loop boundary."""
        self.tracks.clear()
        self.score_history.clear()

        self.level = "LOW"
        self.pending_level = "LOW"
        self.pending_since = None
