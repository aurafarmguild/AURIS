
from ultralytics import YOLO


class VehicleDetector:

    # COCO class IDs
    VEHICLE_CLASSES = [2, 3, 5, 7]

    CLASS_NAMES = {
        2: "car",
        3: "motorcycle",
        5: "bus",
        7: "truck"
    }

    def __init__(self, model_path="yolo26s.pt"):
        print("Loading YOLO26s model...")

        self.model = YOLO(model_path)
        self.device = "cpu"

        print("YOLO26s loaded successfully.")
        print(f"Inference device: {self.device}")

    def detect(self, frame, confidence=0.25):
        results = self.model.predict(
            source=frame,
            device=self.device,
            imgsz=640,
            conf=confidence,
            classes=self.VEHICLE_CLASSES,
            verbose=False
        )

        detections = []

        for result in results:
            if result.boxes is None:
                continue

            for box in result.boxes:
                class_id = int(box.cls.item())

                detections.append({
                    "class_id": class_id,
                    "class_name": self.CLASS_NAMES.get(
                        class_id, "unknown"
                    ),
                    "confidence": float(box.conf.item()),
                    "bbox": box.xyxy[0].tolist()
                })

        return detections
