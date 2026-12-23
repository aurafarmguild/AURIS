"""Walk through a pump failure using a throwaway database."""
import tempfile
from pathlib import Path

from .models import FailureType
from .simulation import Simulation
from .store import SimulationStore


def show(title, state):
    w = state["water"]
    tank = w["tanks"][0]
    print(f"\n== {title} (t={state['sim_time'] / 3600:g} h) ==")
    print(f"  Tank {tank['volume_m3']:.0f} m3 ({tank['level']:.0%})")
    for z in w["zones"]:
        print(f"  {z['name']:<22} {z['supply']:<8} "
              f"{z['delivered_m3h']:>4.0f} / {z['demand_m3h']:.0f} m3/h")


def main():
    with tempfile.TemporaryDirectory() as folder:
        sim = Simulation(SimulationStore(Path(folder) / "demo.db"))
        show("Normal operation", sim.state())
        show("Pumping station fails",
             sim.fail("w_pump", FailureType.PUMP_FAILURE))
        show("One hour later", sim.advance(3600))
        show("Two more hours", sim.advance(7200))
        show("Pump repaired", sim.repair("w_pump"))
        show("Six hours of recovery", sim.advance(21600))
        print("\n== Event history ==")
        for event in sim.store.events():
            print(f"  t={event['sim_time']:<6} {event['event_type']:<20} "
                  f"{event['component_id'] or ''}")


if __name__ == "__main__":
    main()
