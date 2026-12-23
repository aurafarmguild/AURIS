"""Walk through a transformer outage using a throwaway database."""
import tempfile
from pathlib import Path

from .models import FailureType
from .simulation import Simulation
from .store import SimulationStore


def show(title, state):
    e = state["electricity"]
    print(f"\n== {title} (t={state['sim_time']}s) ==")
    for z in e["zones"]:
        print(f"  {z['name']:<22} {z['supply']:<8} "
              f"{z['delivered_kw']:>6.0f} / {z['demand_kw']:.0f} kW")
    limits = [c["name"] for c in e["components"] if c["constrained"]]
    if limits:
        print("  At capacity:", ", ".join(limits))


def main():
    with tempfile.TemporaryDirectory() as folder:
        sim = Simulation(SimulationStore(Path(folder) / "demo.db"))
        show("Normal operation", sim.state())
        show("Transformer A fails",
             sim.fail("e_tx_a", FailureType.TRANSFORMER_FAILURE))
        sim.advance(600)
        show("Operator closes the tie breaker", sim.reconnect("e_cb_tie"))
        sim.advance(1200)
        show("Transformer A repaired", sim.repair("e_tx_a"))
        print("\n== Event history ==")
        for event in sim.store.events():
            print(f"  t={event['sim_time']:<5} {event['event_type']:<26} "
                  f"{event['component_id'] or ''}")


if __name__ == "__main__":
    main()
