# NEXUS Infrastructure: Milestones 1-4

## Model
- Anything that can fail (including lines and pipes) is a component (graph node).
  A connection is a plain directed link.
- A component holds three independent conditions: fault, isolated, maintenance.
  Status is derived, in this order: MAINTENANCE, FAILED (severity 1), ISOLATED,
  DEGRADED (severity below 1), OPERATIONAL.
- availability = 0 if isolated or in maintenance, otherwise 1 - severity.
- A node is reachable if a chain of in-service links and available nodes joins
  it to a main substation or reservoir. Loops and multiple sources are allowed.
- Time is integer simulation seconds. No wall clock and no randomness.
- Zones cannot be failed directly; they lose supply.

## Limits
- Water supply is calculated by the water engine, not by reachability.
- A degraded node counts as reachable; the engines will apply its reduced capacity.
- Links are one-way. Model a two-way tie as two links.
- Electricity-water dependencies will be explicit records, not connections.

## Persistence
`backend/infrastructure.db` (SQLite). Active state is replaced on save; events
are never updated, and are deleted only by reset(delete_history=True).
Failure and repair records are rows in `events`; a repair points to its failure
with `related_event_id`.

## Electricity calculation
- Max-flow over node and link capacities. Zones are served one at a time:
  critical, residential, commercial; then shortest feed; then id. Equal-priority zones are not
  shared proportionally. A zone attribute `priority` overrides the order.
- Where several paths exist the split is deterministic but not physical.
- Excess demand is shed. Nothing trips automatically; OVERLOAD is triggered
  by the user.
- `energised` means a path exists; `supply` says how much actually arrives.

## Water calculation
- Volume balance in 60-second steps; rates are constant within a step.
- Zones are served by priority (critical, residential, commercial, then id).
  Pumped water is used first, tanks cover the shortfall, surplus refills tanks.
- A tank or reservoir can give at most its remaining volume per step.
- Reservoir inflow is constant until changed; overflow is discarded.
- A reservoir "supply interruption" stops its outlet, not its inflow.
- A burst reduces pipe capacity by its severity. Leaked water is not modelled.
- `pressure_proxy` is the share of demand met. It is not a pressure.
- Demand is constant: there is no daily usage pattern yet.

## API
Prefix `/api/v1/infrastructure`; try it at `/docs`. Errors: 404 unknown id,
409 operation not allowed in the current state, 422 invalid input.
There is no authentication: run it for local development only.
The clock starts paused; `speed` is simulation seconds per real second.
Manual advance also works while it runs. Run a single server process.
