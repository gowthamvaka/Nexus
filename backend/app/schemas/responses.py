"""Version 1 response contracts. Monetary amounts use integer minor units."""

from typing import Any, Literal
from datetime import datetime
from uuid import UUID
from pydantic import BaseModel, ConfigDict


class Response(BaseModel):
    model_config = ConfigDict(extra="allow")


class RunResponse(Response):
    id: UUID
    scenario_id: UUID
    status: Literal["CREATED", "STABLE", "PAUSED", "REPLANNING", "COMPLETED"]
    tick: int
    version: int
    seed: int
    seq: int


class ShipmentResponse(Response):
    retailer: str
    supplier: str
    carrier: str
    qty: int
    dispatch_day: int
    arrive_day: int
    status: Literal["PLANNED", "DISPATCHED", "DELIVERED", "CANCELLED"]


class QuantityResponse(Response):
    requested: int
    allocated: int
    dispatched: int
    delivered: int
    credited: int
    excess: int
    unfilled: int
    unallocated: int


class MetricsResponse(Response):
    version: int
    input_hash: str
    filled: int
    demand: int
    fulfilment: float
    resource_cost: int
    priority_units: int
    fairness: float | None
    requested: dict[str, int]
    allocations: dict[str, int]
    costs: dict[str, int]
    quantities: dict[str, QuantityResponse]
    termination_counts: dict[str, int] | None = None
    round_limit_rate: float | None = None


class NegotiationResponse(Response):
    id: UUID
    code: str
    buyer: str
    seller: str
    status: str
    agreement_status: str | None
    current_agreement_status: str | None
    plan_status: str | None
    quantity: int | None
    unit_price: int | None
    day: int | None


class AllocationResponse(Response):
    version: int
    shipments: list[ShipmentResponse]
    reservations: list[dict[str, Any]]
    transport_schedule: list[dict[str, Any]]
    agreement_plan_states: list[dict[str, Any]]
    reconstructed: bool
    unmet: dict[str, int]


class DashboardResponse(Response):
    run: RunResponse
    metrics: MetricsResponse
    previous: MetricsResponse | None
    allocations: AllocationResponse
    threads: list[NegotiationResponse]
    execution: dict[str, QuantityResponse] | None


class ErrorResponse(Response):
    code: int
    message: str
    details: dict[str, Any]


class ScenarioSummary(Response):
    id: UUID
    name: str


class RunSummary(ScenarioSummary):
    version: int
    status: str
    tick: int
    seed: int


class EventResponse(Response):
    run_id: UUID
    seq: int
    type: str
    version: int
    cause_seq: int | None
    payload: dict[str, Any]


class MessageResponse(Response):
    id: UUID
    negotiation_id: UUID
    seq: int
    sender: str
    recipient: str
    type: str
    terms: dict[str, Any] | None
    tick: int
    scenario_version: int
    reason_code: str | None
    decision: dict[str, Any] | None = None


class InventoryResponse(Response):
    reconciled: bool
    mismatches: list[dict[str, Any]]


class BenchmarkResponse(Response):
    run_id: UUID
    version: int
    input_hash: str
    model_version: str
    dependency_version: str
    result: dict[str, Any]
    constrained: dict[str, Any]


class ComparisonResponse(Response):
    version: int
    negotiated: dict[str, Any]
    baseline: dict[str, Any]
    constrained: dict[str, Any]
    model_version: str
    dependency_version: str


class SessionResponse(Response):
    name: str
    role: Literal[
        "administrator", "operator", "manager", "analyst", "auditor", "viewer"
    ]


class OperatorResponse(Response):
    id: UUID
    name: str
    role: str
    active: bool
    created_at: datetime


class OperatorChangeResponse(Response):
    id: UUID
    name: str | None = None
    role: str | None = None
    active: bool | None = None
    token: str | None = None


class AccessAuditResponse(Response):
    id: int
    actor: str
    action: str
    subject: str
    created_at: datetime


class DisruptionResponse(Response):
    id: UUID | None
    version: int
    unchanged: bool = False


class HealthResponse(Response):
    status: str


class PublicRun(BaseModel):
    id: UUID
    status: str
    tick: int
    version: int
    seq: int


class OverviewResponse(BaseModel):
    run: PublicRun
    quantities: dict[str, QuantityResponse]


CommandResult = RunResponse | BenchmarkResponse | DisruptionResponse | ScenarioSummary
