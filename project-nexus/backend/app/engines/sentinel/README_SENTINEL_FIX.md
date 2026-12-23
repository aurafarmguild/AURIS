# NEXUS / SENTINEL – Detection, Congestion and Stream Update

## What this update changes

1. Keeps YOLO26s, 640-pixel inference, CPU execution and ByteTrack.
2. Sets the tracking prediction confidence to 0.10 so ByteTrack can receive
   lower-confidence candidates for its low-confidence association stage.
3. Counts all valid vehicle detections inside the road ROI for density and
   occupancy, including detections without a tracking ID.
4. Uses confirmed track IDs for speed and sustained-queue calculations.
5. Computes occupancy from the union of bounding boxes, so overlapping boxes
   are not double-counted.
6. Clips boxes to frame boundaries before calculating area.
7. Uses slow-speed hysteresis to reduce queue timer flicker.
8. Classifies LOW/MEDIUM/HIGH directly from the smoothed score. HIGH is above
   65, so the HUD level cannot remain MEDIUM when the returned score is 72.
9. Resizes only the outgoing preview to at most 960 pixels wide and uses JPEG
   quality 75. Model inference still runs on the original 640-configured
   YOLO input pipeline; this output resize only reduces preview encoding and
   network cost.

## Files

Copy the supplied `tracker.py` and `congestion.py` into:

`backend/app/engines/sentinel/`

The `engine_stream_patch.py` file contains the two small preview changes to
apply to the existing engine. It is deliberately a patch, not a replacement
for your full engine, so your video loop, database storage, status API and
threading remain intact.

## Apply the update (PowerShell)

Run from the backend directory:

```powershell
Copy-Item app\engines\sentinel\tracker.py app\engines\sentinel\tracker_backup.py
Copy-Item app\engines\sentinel\congestion.py app\engines\sentinel\congestion_backup.py
```

Replace those two files with the supplied versions.

Then apply the preview patch described in `engine_stream_patch.py` to the
existing `engine.py`:

- Replace the JPEG quality 80 with 75.
- Before JPEG encoding, resize the annotated preview to a maximum width of
  960 pixels, preserving aspect ratio.
- Do not resize the frame passed to `tracker.track()` or `analyzer.update()`.

Restart the backend:

```powershell
python -m uvicorn app.main:app --reload
```

## Important ROI calibration

The default ROI is a road-focused trapezoid designed as a starting point for
the supplied fixed-camera traffic clip:

```python
[
    (0.02, 0.38),
    (0.98, 0.38),
    (0.995, 0.99),
    (0.005, 0.99),
]
```

Coordinates are normalized from 0.0 to 1.0. If the road in the camera is
higher/lower or narrower/wider, adjust these four points. Do not use a
different ROI for each frame. The camera must remain fixed.

## Metric meanings

- `vehicles_in_roi`: all valid YOLO/ByteTrack output detections whose box
  centers fall inside the ROI, whether or not they have a track ID.
- `tracked_vehicles_in_roi`: confirmed tracked vehicles used for motion
  calculations in the current frame.
- `untracked_detections`: in-ROI detections without a currently confirmed
  track ID (or not yet confirmed).
- `occupancy_score`: union of vehicle bounding-box pixels divided by ROI
  pixels and the configured full-occupancy ratio, capped at 100.
- `slow_vehicles`: confirmed tracks currently classified as slow.
- `queue_vehicles`: slow confirmed tracks that have remained slow for at
  least `queue_duration` seconds.
- `queue_score`: queue count normalized against half the configured camera
  capacity, capped at 100.
- `density_score`: detection count divided by camera capacity, capped at 100.
- `speed_score`: relative reduction in average vehicle-lengths-per-second
  against `free_flow_speed`.
- `congestion_score`: median-smoothed weighted score.
- `level`: LOW <= 30, MEDIUM > 30 and <= 65, HIGH > 65.

The score weights remain:
`0.25 * occupancy + 0.25 * slow + 0.20 * density + 0.30 * queue`.

## Performance expectations

YOLO26s on CPU is the main processing cost. This update reduces avoidable
preview encoding and network work, but it cannot guarantee real-time 30 FPS.
The MJPEG endpoint should display the latest available processed frame rather
than building an ever-growing queue. If the stream still feels delayed, inspect
the API generator to confirm it waits for a new frame sequence and does not
queue every historical JPEG.

Do not lower inference resolution or switch model as part of this update.

## Validation checklist

1. Confirm the backend starts without exceptions.
2. Open `/api/v1/sentinel/stream` and verify bounding boxes still appear.
3. During a busy section, compare visible vehicles with `vehicles_in_roi`.
4. Check `untracked_detections`. A high number indicates tracking association
   is struggling even if detections are being counted.
5. Check `tracked_vehicles_in_roi`, `slow_vehicles` and `queue_vehicles`.
6. Confirm that any `congestion_score` above 65 returns `level: HIGH`.
7. Check an empty-road segment: score should return to zero and level LOW.
8. Compare several sections of the clip, not just one frame. Tune the ROI and
   `camera_capacity` using the actual camera view.

## Known limitations

- A detector cannot count a vehicle it fails to detect. Lowering confidence
  can recover some faint detections but can also add false positives.
- Vehicles heavily occluded by other vehicles may remain undetected.
- A fixed camera ROI is required for the supplied ROI calibration.
- Image-space speed is approximate and is not a calibrated km/h measurement.
- Congestion scores are camera-specific until calibrated against manually
  labelled frames or ground-truth traffic counts.
