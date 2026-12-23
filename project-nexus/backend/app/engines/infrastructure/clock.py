"""Optional auto-run. Wall-clock time only decides WHEN to step; the results
depend only on how many simulation seconds have been advanced."""
import logging
import threading

logger = logging.getLogger("NEXUS.infrastructure")
MAX_SPEED = 3600  # simulation seconds per real second


class SimulationClock:
    """Starts paused, including after a backend restart."""

    def __init__(self, simulation, interval: float = 1.0) -> None:
        self.simulation = simulation
        self.interval = interval
        self.speed = 60
        self._lock = threading.Lock()
        self._thread = None
        self._stop = None

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def resume(self, speed: int = None) -> None:
        with self._lock:
            if speed is not None:
                if type(speed) is not int or not 1 <= speed <= MAX_SPEED:
                    raise ValueError(f"speed must be from 1 to {MAX_SPEED}")
                self.speed = speed
            if not self.running:
                self._stop = threading.Event()
                self._thread = threading.Thread(
                    target=self._run, args=(self._stop,), daemon=True)
                self._thread.start()

    def pause(self) -> None:
        with self._lock:
            if self._thread:
                self._stop.set()
                self._thread.join()
                self._thread = None

    def _run(self, stop: threading.Event) -> None:
        while not stop.wait(self.interval):
            try:
                self.simulation.advance(self.speed, record=False)
            except Exception:
                logger.exception("Simulation clock stopped after an error.")
                return
