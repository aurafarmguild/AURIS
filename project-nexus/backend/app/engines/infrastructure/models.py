"""Data models for infrastructure components and connections."""
from enum import Enum
from typing import Dict, Optional

from pydantic import BaseModel, ConfigDict, Field, computed_field


class NetworkType(str, Enum):
    ELECTRICITY = "electricity"
    WATER = "water"


class ComponentType(str, Enum):
    # Electricity
    MAIN_SUBSTATION = "main_substation"
    SECONDARY_SUBSTATION = "secondary_substation"
    TRANSFORMER = "transformer"
    DISTRIBUTION_LINE = "distribution_line"
    CIRCUIT_BREAKER = "circuit_breaker"
    # Water
    RESERVOIR = "reservoir"
    TREATMENT_FACILITY = "treatment_facility"
    PUMPING_STATION = "pumping_station"
    PIPELINE = "pipeline"
    VALVE = "valve"
    STORAGE_TANK = "storage_tank"
    # Service zones (either network)
    RESIDENTIAL_ZONE = "residential_zone"
    COMMERCIAL_ZONE = "commercial_zone"
    CRITICAL_ZONE = "critical_zone"


T, N = ComponentType, NetworkType

ZONE_TYPES = frozenset({T.RESIDENTIAL_ZONE, T.COMMERCIAL_ZONE, T.CRITICAL_ZONE})
SOURCE_TYPES = frozenset({T.MAIN_SUBSTATION, T.RESERVOIR})

TYPES_BY_NETWORK = {
    N.ELECTRICITY: ZONE_TYPES | {
        T.MAIN_SUBSTATION, T.SECONDARY_SUBSTATION, T.TRANSFORMER,
        T.DISTRIBUTION_LINE, T.CIRCUIT_BREAKER,
    },
    N.WATER: ZONE_TYPES | {
        T.RESERVOIR, T.TREATMENT_FACILITY, T.PUMPING_STATION,
        T.PIPELINE, T.VALVE, T.STORAGE_TANK,
    },
}


class ComponentStatus(str, Enum):
    OPERATIONAL = "OPERATIONAL"
    FAILED = "FAILED"
    DEGRADED = "DEGRADED"
    MAINTENANCE = "MAINTENANCE"
    ISOLATED = "ISOLATED"


class FailureType(str, Enum):
    EQUIPMENT_FAILURE = "equipment_failure"
    TRANSFORMER_FAILURE = "transformer_failure"
    LINE_FAILURE = "distribution_line_failure"
    BREAKER_TRIP = "circuit_breaker_trip"
    OVERLOAD = "overload"
    PIPE_BURST = "pipeline_burst"
    PUMP_FAILURE = "pump_failure"
    VALVE_FAILURE = "valve_failure"
    SUPPLY_INTERRUPTION = "reservoir_supply_interruption"
    TREATMENT_FAILURE = "treatment_facility_failure"


# Which component types each failure may be applied to. Zones are consumers
# and cannot be failed. EQUIPMENT_FAILURE applies to any non-zone component.
FAILURE_TARGETS = {
    FailureType.EQUIPMENT_FAILURE: frozenset(ComponentType) - ZONE_TYPES,
    FailureType.TRANSFORMER_FAILURE: {T.TRANSFORMER},
    FailureType.LINE_FAILURE: {T.DISTRIBUTION_LINE},
    FailureType.BREAKER_TRIP: {T.CIRCUIT_BREAKER},
    FailureType.OVERLOAD: {
        T.MAIN_SUBSTATION, T.SECONDARY_SUBSTATION, T.TRANSFORMER,
        T.DISTRIBUTION_LINE, T.CIRCUIT_BREAKER,
    },
    FailureType.PIPE_BURST: {T.PIPELINE},
    FailureType.PUMP_FAILURE: {T.PUMPING_STATION},
    FailureType.VALVE_FAILURE: {T.VALVE},
    FailureType.SUPPLY_INTERRUPTION: {T.RESERVOIR},
    FailureType.TREATMENT_FAILURE: {T.TREATMENT_FACILITY},
}

# These always remove the component completely (severity must be 1.0).
TOTAL_FAILURES = frozenset({FailureType.BREAKER_TRIP})


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True,
                              allow_inf_nan=False)


class Fault(Model):
    failure_type: FailureType
    severity: float = Field(gt=0, le=1)  # fraction of capability lost
    started_at: int = Field(ge=0)        # simulation seconds
    description: str = ""


class Component(Model):
    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    component_type: ComponentType
    network: NetworkType
    zone_id: Optional[str] = None  # geographic area, for NEXUS CITY later
    capacity: Optional[float] = Field(default=None, ge=0)  # kW or m3/h
    demand: float = Field(default=0, ge=0)                 # kW or m3/h
    attributes: Dict[str, float] = Field(default_factory=dict)

    # Independent conditions. `status` is derived from them, so repairing a
    # fault can never silently re-close a switch, and vice versa.
    fault: Optional[Fault] = None
    isolated: bool = False
    in_maintenance: bool = False
    last_updated: int = Field(default=0, ge=0)  # simulation seconds

    @computed_field
    @property
    def status(self) -> ComponentStatus:
        if self.in_maintenance:
            return ComponentStatus.MAINTENANCE
        if self.fault and self.fault.severity >= 1:
            return ComponentStatus.FAILED
        if self.isolated:
            return ComponentStatus.ISOLATED
        if self.fault:
            return ComponentStatus.DEGRADED
        return ComponentStatus.OPERATIONAL

    @computed_field
    @property
    def availability(self) -> float:
        """Fraction of rated capability currently usable (0 to 1)."""
        if self.in_maintenance or self.isolated:
            return 0.0
        return 1.0 - (self.fault.severity if self.fault else 0.0)


class Connection(Model):
    """A directed link. Things that can fail (lines, pipes) are components."""
    id: str = Field(min_length=1)
    source_id: str
    target_id: str
    connection_type: str = "link"
    capacity: Optional[float] = Field(default=None, ge=0)
    in_service: bool = True
    flow: float = Field(default=0, ge=0)  # filled in by the engines
