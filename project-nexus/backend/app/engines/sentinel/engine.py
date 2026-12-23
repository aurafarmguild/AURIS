
import threading
import time

import cv2

from app.engines.sentinel.video_source import LoopingVideoSource
from app.engines.sentinel.detector import VehicleDetector
from app.engines.sentinel.tracker import VehicleTracker
from app.engines.sentinel.congestion import CongestionAnalyzer
from app.engines.sentinel.store import SentinelStore


class SentinelEngine:

    def __init__(
        self,
        video_path="data/videos/traffic.mp4",
        model_path="yolo26s.pt",
        camera_capacity=20,
        roi=None
    ):

        self.video_path = video_path
        self.model_path = model_path

        self.detector = VehicleDetector(model_path)
        self.tracker = VehicleTracker(self.detector)

        self.analyzer = CongestionAnalyzer(
            camera_capacity=camera_capacity,
            roi=roi
        )

        self.store = SentinelStore()

        self.stop_event = threading.Event()
        self.worker = None

        self.status = "STOPPED"
        self.error = None
        self.storage_error = None
        self.latest_metrics = None

        self.total_frames_processed = 0
        self.loop_count = 0
        self.total_measurements_saved = 0

        # Shared video frame buffer.
        self.latest_frame_jpeg = None
        self.frame_sequence = 0

        self.lock = threading.Lock()
        self.frame_condition = threading.Condition(self.lock)

    def start(self):

        with self.lock:

            if self.status == "RUNNING":
                return False

            self.stop_event.clear()
            self.error = None
            self.storage_error = None
            self.status = "RUNNING"

            self.worker = threading.Thread(
                target=self._process_video,
                daemon=True,
                name="SENTINEL-Worker"
            )

            self.worker.start()

        return True

    def stop(self):

        self.stop_event.set()

        worker = self.worker

        if worker and worker.is_alive():
            worker.join(timeout=5)

        with self.frame_condition:

            if not worker or not worker.is_alive():
                self.status = "STOPPED"

            self.frame_condition.notify_all()

        return self.status

    def _annotate_frame(self, frame, vehicles, metrics):

        annotated = frame.copy()

        # Vehicle bounding boxes and tracking labels.
        class_colors = {
            "car": (0, 220, 120),
            "motorcycle": (255, 190, 0),
            "bus": (0, 165, 255),
            "truck": (255, 100, 100),
        }

        for vehicle in vehicles:

            x1, y1, x2, y2 = [
                int(value) for value in vehicle["bbox"]
            ]

            class_name = vehicle["class_name"]
            track_id = vehicle["track_id"]
            confidence = vehicle["confidence"]

            color = class_colors.get(
                class_name,
                (0, 255, 255)
            )

            cv2.rectangle(
                annotated,
                (x1, y1),
                (x2, y2),
                color,
                2
            )

            if track_id is not None:
                label = f"{class_name.upper()} | ID {track_id}"
            else:
                label = class_name.upper()

            label += f" | {confidence:.2f}"

            (text_width, text_height), baseline = (
                cv2.getTextSize(
                    label,
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.55,
                    2
                )
            )

            label_y = max(y1, text_height + 10)

            cv2.rectangle(
                annotated,
                (x1, label_y - text_height - 10),
                (x1 + text_width + 8, label_y + baseline - 5),
                color,
                -1
            )

            cv2.putText(
                annotated,
                label,
                (x1 + 4, label_y - 7),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.55,
                (10, 15, 20),
                2
            )

        # Congestion HUD.
        level = metrics["level"]
        score = metrics["congestion_score"]

        level_colors = {
            "LOW": (60, 210, 100),
            "MEDIUM": (0, 190, 255),
            "HIGH": (60, 60, 255),
        }

        hud_color = level_colors.get(
            level,
            (255, 255, 255)
        )

        overlay = annotated.copy()

        cv2.rectangle(
            overlay,
            (15, 15),
            (490, 125),
            (12, 20, 32),
            -1
        )

        annotated = cv2.addWeighted(
            overlay,
            0.78,
            annotated,
            0.22,
            0
        )

        cv2.putText(
            annotated,
            "NEXUS / SENTINEL",
            (30, 43),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.75,
            (255, 255, 255),
            2
        )

        cv2.putText(
            annotated,
            f"CONGESTION: {level}  |  SCORE: {score:.2f}",
            (30, 76),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.62,
            hud_color,
            2
        )

        cv2.putText(
            annotated,
            f"VEHICLES: {metrics['vehicles_in_roi']}  |  "
            f"LOOP: {metrics['loop_count']}",
            (30, 105),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            (220, 230, 240),
            1
        )

        return annotated

    def _publish_frame(self, frame):

        success, encoded = cv2.imencode(
            ".jpg",
            frame,
            [cv2.IMWRITE_JPEG_QUALITY, 80]
        )

        if not success:
            return

        with self.frame_condition:

            self.latest_frame_jpeg = encoded.tobytes()
            self.frame_sequence += 1

            self.frame_condition.notify_all()

    def _process_video(self):

        last_saved_timestamp = None

        try:

            with LoopingVideoSource(self.video_path) as video:

                while not self.stop_event.is_set():

                    video_frame = video.read()

                    if video_frame.is_loop_boundary:

                        self.tracker.reset()
                        self.analyzer.reset()

                        self.loop_count = video_frame.loop_count

                        print(
                            f"SENTINEL video loop: {self.loop_count}"
                        )

                    frame = video_frame.frame

                    # Existing YOLO + ByteTrack processing.
                    vehicles = self.tracker.track(frame)

                    # Existing congestion analysis.
                    metrics = self.analyzer.update(
                        vehicles=vehicles,
                        timestamp=video_frame.elapsed_seconds,
                        frame_shape=frame.shape
                    )

                    metrics["loop_count"] = video_frame.loop_count
                    metrics["frame_index"] = video_frame.frame_index

                    with self.lock:

                        self.latest_metrics = metrics
                        self.total_frames_processed += 1

                    # Annotate and publish the processed frame.
                    annotated_frame = self._annotate_frame(
                        frame,
                        vehicles,
                        metrics
                    )

                    self._publish_frame(annotated_frame)

                    # Existing database storage logic.
                    should_save = (
                        last_saved_timestamp is None
                        or (
                            video_frame.elapsed_seconds
                            - last_saved_timestamp
                        ) >= 1.0
                    )

                    if should_save:

                        try:

                            self.store.save_measurement(metrics)

                            last_saved_timestamp = (
                                video_frame.elapsed_seconds
                            )

                            self.total_measurements_saved += 1

                        except Exception as storage_exc:

                            self.storage_error = str(storage_exc)

                            print(
                                "SENTINEL STORAGE ERROR:",
                                storage_exc
                            )

                    if self.total_frames_processed % 30 == 0:

                        print(
                            f"[SENTINEL] "
                            f"Vehicles: {metrics['vehicles_in_roi']} | "
                            f"Congestion: {metrics['congestion_score']} | "
                            f"Level: {metrics['level']} | "
                            f"Loop: {video_frame.loop_count}"
                        )

        except Exception as exc:

            self.error = str(exc)

            print(f"SENTINEL ERROR: {exc}")

        finally:

            with self.frame_condition:

                self.status = "STOPPED"
                self.frame_condition.notify_all()

            print("SENTINEL processing stopped.")

    def get_status(self):

        with self.lock:

            return {
                "status": self.status,
                "error": self.error,
                "storage_error": self.storage_error,
                "loop_count": self.loop_count,
                "total_frames_processed": (
                    self.total_frames_processed
                ),
                "total_measurements_saved": (
                    self.total_measurements_saved
                ),
                "latest_metrics": self.latest_metrics
            }


# Shared SENTINEL engine instance.

_sentinel_engine = None
_sentinel_engine_lock = threading.Lock()


def get_sentinel_engine():

    global _sentinel_engine

    with _sentinel_engine_lock:

        if _sentinel_engine is None:
            _sentinel_engine = SentinelEngine()

        return _sentinel_engine
