
import sqlite3
from pathlib import Path
from threading import Lock


class SentinelStore:

    def __init__(self, db_path=None):

        if db_path is None:
            backend_dir = Path(__file__).resolve().parents[3]
            db_path = backend_dir / "data" / "sentinel" / "sentinel.db"

        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

        self.lock = Lock()

        self._initialize_database()

    def _initialize_database(self):

        with self.lock:
            with sqlite3.connect(self.db_path) as connection:

                connection.execute("""
                    CREATE TABLE IF NOT EXISTS congestion_measurements (

                        id INTEGER PRIMARY KEY AUTOINCREMENT,

                        recorded_at TEXT NOT NULL DEFAULT
                            (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),

                        simulation_timestamp REAL NOT NULL,

                        vehicles_in_roi INTEGER NOT NULL,
                        slow_vehicles INTEGER NOT NULL,
                        queue_vehicles INTEGER NOT NULL,

                        avg_motion REAL NOT NULL,

                        occupancy_score REAL NOT NULL,
                        slow_ratio REAL NOT NULL,
                        density_score REAL NOT NULL,
                        queue_score REAL NOT NULL,

                        congestion_score REAL NOT NULL,
                        congestion_level TEXT NOT NULL,

                        loop_count INTEGER NOT NULL,
                        frame_index INTEGER NOT NULL
                    )
                """)

                connection.execute("""
                    CREATE INDEX IF NOT EXISTS
                    idx_sentinel_recorded_at
                    ON congestion_measurements(recorded_at)
                """)

                connection.commit()

        print(f"SENTINEL database ready: {self.db_path}")

    def save_measurement(self, metrics):

        values = (
            metrics["timestamp"],
            metrics["vehicles_in_roi"],
            metrics["slow_vehicles"],
            metrics["queue_vehicles"],
            metrics["avg_motion_vehicle_lengths_per_sec"],
            metrics["occupancy_score"],
            metrics["slow_ratio"],
            metrics["density_score"],
            metrics["queue_score"],
            metrics["congestion_score"],
            metrics["level"],
            metrics["loop_count"],
            metrics["frame_index"]
        )

        with self.lock:
            with sqlite3.connect(self.db_path) as connection:

                connection.execute("""
                    INSERT INTO congestion_measurements (
                        simulation_timestamp,
                        vehicles_in_roi,
                        slow_vehicles,
                        queue_vehicles,
                        avg_motion,
                        occupancy_score,
                        slow_ratio,
                        density_score,
                        queue_score,
                        congestion_score,
                        congestion_level,
                        loop_count,
                        frame_index
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, values)

                connection.commit()

    def get_recent_measurements(self, limit=50):

        limit = max(1, min(int(limit), 1000))

        with self.lock:
            with sqlite3.connect(self.db_path) as connection:

                connection.row_factory = sqlite3.Row

                rows = connection.execute("""
                    SELECT *
                    FROM congestion_measurements
                    ORDER BY id DESC
                    LIMIT ?
                """, (limit,)).fetchall()

                return [dict(row) for row in rows]

    def get_measurement_count(self):

        with self.lock:
            with sqlite3.connect(self.db_path) as connection:

                result = connection.execute("""
                    SELECT COUNT(*)
                    FROM congestion_measurements
                """).fetchone()

                return result[0]
