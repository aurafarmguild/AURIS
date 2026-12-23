class VehicleTracker:
    """
    YOLO + ByteTrack wrapper.

    The existing SentinelEngine constructs this class as
    VehicleTracker(self.detector), so this constructor intentionally accepts
    the existing VehicleDetector instance.
    """

    def __init__(
        self,
        detector,
        tracker_config="bytetrack.yaml",
        confidence=0.10,
    ):
        self.detector = detector
        self.model = detector.model
        self.tracker_config = tracker_config
        self.confidence = float(confidence)
        self.device = "cpu"

        print("ByteTrack initialized.")
        print(f"Tracking confidence: {self.confidence:.2f}")

    def track(self, frame):
        results = self.model.track(
            source=frame,
            persist=True,
            tracker=self.tracker_config,
            conf=self.confidence,
            classes=self.detector.VEHICLE_CLASSES,
            imgsz=640,
            device=self.device,
            verbose=False,
        )

        tracked_vehicles = []

        for result in results:
            boxes = result.boxes
            if boxes is None or len(boxes) == 0:
                continue

            ids = boxes.id
            for index, box in enumerate(boxes):
                class_id = int(box.cls.item())
                track_id = None

                if ids is not None:
                    track_id = int(ids[index].item())

                tracked_vehicles.append(
                    {
                        "track_id": track_id,
                        "class_id": class_id,
                        "class_name": self.detector.CLASS_NAMES.get(
                            class_id, "unknown"
                        ),
                        "confidence": float(box.conf.item()),
                        "bbox": [float(v) for v in box.xyxy[0].tolist()],
                    }
                )

        return tracked_vehicles

    def reset(self):
        """Reset ByteTrack state at a video-loop boundary."""
        predictor = getattr(self.model, "predictor", None)
        if predictor is None:
            return

        trackers = getattr(predictor, "trackers", None)
        if trackers:
            for tracker in trackers:
                tracker.reset()

        print("ByteTrack state reset.")
