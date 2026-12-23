
import cv2
import time
from pathlib import Path
from dataclasses import dataclass


@dataclass
class VideoFrame:
    frame: object
    loop_count: int
    frame_index: int
    elapsed_seconds: float
    is_loop_boundary: bool


class LoopingVideoSource:

    def __init__(self, video_path, fallback_fps=25.0):
        self.video_path = Path(video_path)

        if not self.video_path.is_file():
            raise FileNotFoundError(
                f"Traffic video not found: {self.video_path}"
            )

        self.cap = cv2.VideoCapture(str(self.video_path))

        if not self.cap.isOpened():
            raise RuntimeError("Could not open traffic video.")

        self.fps = self.cap.get(cv2.CAP_PROP_FPS)

        if self.fps <= 0:
            self.fps = fallback_fps

        self.width = int(self.cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        self.height = int(self.cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        self.total_frames = int(
            self.cap.get(cv2.CAP_PROP_FRAME_COUNT)
        )

        if self.total_frames <= 0:
            self.close()
            raise RuntimeError("Invalid video frame count.")

        self.loop_count = 0
        self.frame_index = 0
        self.frames_read = 0
        self.start_time = time.monotonic()
        self.next_frame_time = self.start_time
        self.frame_interval = 1.0 / self.fps

        print("SENTINEL video source initialized")
        print(f"Video: {self.video_path.name}")
        print(f"Resolution: {self.width}x{self.height}")
        print(f"FPS: {self.fps:.2f}")
        print(f"Total frames: {self.total_frames}")

    def _restart_video(self):
        success = self.cap.set(cv2.CAP_PROP_POS_FRAMES, 0)

        if not success:
            self.cap.release()
            self.cap = cv2.VideoCapture(str(self.video_path))

            if not self.cap.isOpened():
                raise RuntimeError(
                    "Could not reopen traffic video."
                )

        self.loop_count += 1
        self.frame_index = 0

    def read(self):
        # Maintain approximately real-time playback.
        now = time.monotonic()

        if now < self.next_frame_time:
            time.sleep(self.next_frame_time - now)

        is_loop_boundary = False

        success, frame = self.cap.read()

        # End of video: restart from the beginning.
        if not success:
            self._restart_video()
            is_loop_boundary = True

            success, frame = self.cap.read()

            if not success:
                raise RuntimeError(
                    "Unable to read video after restarting."
                )

        current_index = self.frame_index

        self.frame_index += 1
        self.frames_read += 1

        elapsed_seconds = self.frames_read / self.fps

        self.next_frame_time += self.frame_interval

        return VideoFrame(
            frame=frame,
            loop_count=self.loop_count,
            frame_index=current_index,
            elapsed_seconds=elapsed_seconds,
            is_loop_boundary=is_loop_boundary
        )

    def close(self):
        if hasattr(self, "cap") and self.cap is not None:
            self.cap.release()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.close()
