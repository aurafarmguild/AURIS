"""NEXUS Infrastructure REST API. Validation and HTTP mapping only; all
simulation logic lives in app.engines.infrastructure."""
import threading
from contextlib import contextmanager
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from app.engines.infrastructure.clock import MAX_SPEED, SimulationClock
from app.engines.infrastructure.models import (
    FAILURE_TARGETS, TOTAL_FAILURES, FailureType, NetworkType,
)
from app.engines.infrastructure.network import (
    InfrastructureError, InvalidStateTransition, NotFoundError,
)
from app.engines.infrastructure.simulation import (
    MAX_ADVANCE_SECONDS, Simulation,
)
from app.engines.infrastructure.store import SimulationStore

router = APIRouter(prefix="/api/v1/infrastructure", tags=["Infrastructure"])


class Service:
    def __init__(self, store: SimulationStore, interval: float = 1.0) -> None:
        self.sim = Simulation(store)
        self.clock = SimulationClock(self.sim, interval)


_service: Optional[Service] = None
_service_lock = threading.Lock()


def get_service() -> Service:
    """Created on first request, so a database problem cannot stop NEXUS
    from starting."""
    global _service
    with _service_lock:
        if _service is None:
            _service = Service(SimulationStore())
        return _service


def shutdown_infrastructure() -> None:
    if _service is not None:
        _service.clock.pause()


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class FailRequest(Body):
    failure_type: FailureType
    severity: float = Field(default=1.0, gt=0, le=1)
    description: str = Field(default="", max_length=500)


class DemandRequest(Body):
    demand: float = Field(ge=0, le=1_000_000, description="kW or m3/h")


class ReservoirRequest(Body):
    volume_m3: Optional[float] = Field(default=None, ge=0)
    inflow_m3h: Optional[float] = Field(default=None, ge=0, le=1_000_000)


class AdvanceRequest(Body):
    seconds: int = Field(ge=1, le=MAX_ADVANCE_SECONDS)


class ResumeRequest(Body):
    speed: Optional[int] = Field(default=None, ge=1, le=MAX_SPEED)


class ResetRequest(Body):
    delete_history: bool = False


@contextmanager
def errors():
    try:
        yield
    except NotFoundError as error:
        raise HTTPException(404, str(error)) from None
    except InvalidStateTransition as error:
        raise HTTPException(409, str(error)) from None
    except InfrastructureError as error:
        raise HTTPException(400, str(error)) from None
    except ValueError as error:
        raise HTTPException(422, str(error)) from None


def _allowed_failures(component_type):
    return [{"failure_type": f.value, "total_only": f in TOTAL_FAILURES}
            for f, targets in FAILURE_TARGETS.items() if component_type in targets]


def _component_views(service, state):
    records, links = service.sim.components()
    views = {}
    for record in records:
        metrics = next(c for c in state[record.network.value]["components"]
                       if c["id"] == record.id)
        views[record.id] = {
            **record.model_dump(mode="json"), **metrics,
            "type": record.component_type.value,
            "inputs": [x.source_id for x in links if x.target_id == record.id],
            "outputs": [x.target_id for x in links if x.source_id == record.id],
            "allowed_failures": _allowed_failures(record.component_type),
        }
    return views


def _snapshot(service):
    """State and component views that belong to the same moment."""
    with service.sim.lock:
        state = service.sim.state()
        return state, _component_views(service, state)


def _network_status(result):
    if result["summary"]["affected_zones"]:
        return "DISRUPTED"
    if any(c["status"] in ("FAILED", "DEGRADED", "MAINTENANCE")
           for c in result["components"]):
        return "AT_RISK"
    return "NORMAL"


def _clock_status(service, sim_time):
    return {"sim_time": sim_time, "running": service.clock.running,
            "speed": service.clock.speed}


def _check(views, component_id, network: NetworkType):
    view = views.get(component_id)
    if view is None or view["network"] != network.value:
        raise HTTPException(404, f"Unknown {network.value} component: {component_id}")


def _operate(service, network, component_id, action):
    """Run an operation on a component and return the resulting state."""
    _check(_snapshot(service)[1], component_id, network)
    with errors():
        return action()


# ---- general ------------------------------------------------------------
@router.get("/status")
def status(service: Service = Depends(get_service)):
    state = service.sim.state()
    return {"module": "infrastructure", "simulated": True,
            **_clock_status(service, state["sim_time"])}


@router.get("/overview")
def overview(service: Service = Depends(get_service)):
    state, views = _snapshot(service)
    count = lambda s: sum(v["status"] == s for v in views.values())
    return {
        **_clock_status(service, state["sim_time"]),
        "electricity_status": _network_status(state["electricity"]),
        "water_status": _network_status(state["water"]),
        "total_components": len(views),
        "operational_components": count("OPERATIONAL"),
        "degraded_components": count("DEGRADED"),
        "failed_components": count("FAILED"),
        "isolated_components": count("ISOLATED"),
        "maintenance_components": count("MAINTENANCE"),
        "affected_zones": (state["electricity"]["summary"]["affected_zones"]
                           + state["water"]["summary"]["affected_zones"]),
    }


@router.get("/components")
def components(service: Service = Depends(get_service)):
    return {"components": list(_snapshot(service)[1].values())}


@router.get("/components/{component_id}")
def component(component_id: str, service: Service = Depends(get_service)):
    views = _snapshot(service)[1]
    if component_id not in views:
        raise HTTPException(404, f"Unknown component: {component_id}")
    return views[component_id]


def _network_view(service, network: NetworkType):
    state, views = _snapshot(service)
    result = state[network.value]
    return {**result, "sim_time": state["sim_time"],
            "status": _network_status(result),
            "components": [v for v in views.values()
                           if v["network"] == network.value]}


@router.get("/network/{network_type}")
def network_by_type(network_type: NetworkType,
                    service: Service = Depends(get_service)):
    return _network_view(service, network_type)


# ---- simulation ---------------------------------------------------------
@router.get("/simulation/status")
def simulation_status(service: Service = Depends(get_service)):
    return _clock_status(service, service.sim.state()["sim_time"])


@router.post("/simulation/pause")
def pause(service: Service = Depends(get_service)):
    service.clock.pause()
    return simulation_status(service)


@router.post("/simulation/resume")
def resume(body: ResumeRequest = ResumeRequest(),
           service: Service = Depends(get_service)):
    service.clock.resume(body.speed)
    return simulation_status(service)


@router.post("/simulation/advance")
def advance(body: AdvanceRequest, service: Service = Depends(get_service)):
    with errors():
        return service.sim.advance(body.seconds)


@router.post("/simulation/reset")
def reset(body: ResetRequest = ResetRequest(),
          service: Service = Depends(get_service)):
    service.clock.pause()
    return service.sim.reset(body.delete_history)


# ---- events -------------------------------------------------------------
def _events(service, component_id=None, limit=200, current_run=False):
    events = service.sim.store.events(component_id)
    if current_run:
        run = service.sim.store.run_id()
        events = [e for e in events if e["run_id"] == run]
    return {"total": len(events), "events": events[-limit:]}


@router.get("/events")
def events(limit: int = Query(200, ge=1, le=5000), current_run: bool = False,
           service: Service = Depends(get_service)):
    return _events(service, None, limit, current_run)


@router.get("/events/component/{component_id}")
def component_events(component_id: str,
                     limit: int = Query(200, ge=1, le=5000),
                     current_run: bool = False,
                     service: Service = Depends(get_service)):
    if component_id not in _snapshot(service)[1]:
        raise HTTPException(404, f"Unknown component: {component_id}")
    return _events(service, component_id, limit, current_run)


@router.get("/events/{event_id}")
def event(event_id: int, service: Service = Depends(get_service)):
    for item in service.sim.store.events():
        if item["id"] == event_id:
            return item
    raise HTTPException(404, f"Unknown event: {event_id}")


# ---- electricity and water ----------------------------------------------
# Declared last, so "{network}" never captures the fixed paths above.
@router.get("/{network}/status")
def network_status(network: NetworkType, service: Service = Depends(get_service)):
    state = service.sim.state()
    result = state[network.value]
    return {"sim_time": state["sim_time"], "status": _network_status(result),
            "summary": result["summary"], "zones": result["zones"]}


@router.get("/{network}/network")
def network_graph(network: NetworkType, service: Service = Depends(get_service)):
    return _network_view(service, network)


@router.post("/{network}/components/{component_id}/fail")
def fail(network: NetworkType, component_id: str, body: FailRequest,
         service: Service = Depends(get_service)):
    return _operate(service, network, component_id, lambda: service.sim.fail(
        component_id, body.failure_type, body.severity, body.description))


@router.post("/{network}/components/{component_id}/repair")
def repair(network: NetworkType, component_id: str,
           service: Service = Depends(get_service)):
    return _operate(service, network, component_id,
                    lambda: service.sim.repair(component_id))


@router.post("/{network}/components/{component_id}/isolate")
def isolate(network: NetworkType, component_id: str,
            service: Service = Depends(get_service)):
    return _operate(service, network, component_id,
                    lambda: service.sim.isolate(component_id))


@router.post("/{network}/components/{component_id}/reconnect")
def reconnect(network: NetworkType, component_id: str,
              service: Service = Depends(get_service)):
    return _operate(service, network, component_id,
                    lambda: service.sim.reconnect(component_id))


@router.post("/{network}/components/{component_id}/maintenance/start")
def start_maintenance(network: NetworkType, component_id: str,
                      service: Service = Depends(get_service)):
    return _operate(service, network, component_id,
                    lambda: service.sim.start_maintenance(component_id))


@router.post("/{network}/components/{component_id}/maintenance/end")
def end_maintenance(network: NetworkType, component_id: str,
                    service: Service = Depends(get_service)):
    return _operate(service, network, component_id,
                    lambda: service.sim.end_maintenance(component_id))


@router.post("/{network}/components/{component_id}/demand")
def set_demand(network: NetworkType, component_id: str, body: DemandRequest,
               service: Service = Depends(get_service)):
    return _operate(service, network, component_id,
                    lambda: service.sim.set_demand(component_id, body.demand))


@router.post("/water/reservoirs/{component_id}")
def set_reservoir(component_id: str, body: ReservoirRequest,
                  service: Service = Depends(get_service)):
    return _operate(service, NetworkType.WATER, component_id,
                    lambda: service.sim.set_reservoir(
                        component_id, body.volume_m3, body.inflow_m3h))
