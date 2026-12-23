# Apply these edits to the existing backend/app/engines/sentinel/engine.py.
# Keep the rest of your engine unchanged.

# 1) Replace the existing _publish_frame method with:

def _publish_frame(self, frame):
    # Resize only the outgoing preview. Never resize the frame used by YOLO.
    preview = frame
    height, width = frame.shape[:2]
    max_width = 960

    if width > max_width:
        scale = max_width / float(width)
        preview = cv2.resize(
            frame,
            (max_width, int(height * scale)),
            interpolation=cv2.INTER_AREA,
        )

    success, encoded = cv2.imencode(
        ".jpg",
        preview,
        [cv2.IMWRITE_JPEG_QUALITY, 75],
    )

    if not success:
        return

    with self.frame_condition:
        self.latest_frame_jpeg = encoded.tobytes()
        self.frame_sequence += 1
        self.frame_condition.notify_all()


# 2) Optional: replace the periodic log block inside _process_video with:
#
# if self.total_frames_processed % 30 == 0:
#     print(
#         f"[SENTINEL] "
#         f"Detections: {metrics['vehicles_in_roi']} | "
#         f"Tracked: {metrics.get('tracked_vehicles_in_roi', 0)} | "
#         f"Untracked: {metrics.get('untracked_detections', 0)} | "
#         f"Slow: {metrics['slow_vehicles']} | "
#         f"Queue: {metrics['queue_vehicles']} | "
#         f"Score: {metrics['congestion_score']} | "
#         f"Level: {metrics['level']} | "
#         f"Loop: {video_frame.loop_count}"
#     )
