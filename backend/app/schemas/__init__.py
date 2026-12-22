from typing import Annotated, Literal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field, model_validator

Amount = Annotated[int, Field(strict=True, ge=0, le=1000000)]
Positive = Annotated[int, Field(strict=True, gt=0, le=1000000)]
Seed = Annotated[int, Field(strict=True, ge=0, lt=2**63)]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Scenario(Model):
    name: str = Field(default="Controller demo", min_length=1, max_length=100)
    seed: Seed = 42
    s1: Amount = 180
    s2: Amount = 100
    casings: Amount = 150
    factory: Amount = 60
    road: Amount = 80
    express: Amount = 40
    r1: Amount = 60
    r2: Amount = 50
    priority1: Positive = 3
    priority2: Positive = 1
    chip1_cost: Amount = 4000
    chip2_cost: Amount = 4600
    casing_cost: Amount = 2200
    road_cost: Amount = 350
    express_cost: Amount = 700
    assembly: Amount = 2000
    late: Amount = 600
    procurement_budget: Annotated[int, Field(strict=True, ge=0, le=10**15)] | None = (
        None
    )
    retailer1_budget: Annotated[int, Field(strict=True, ge=0, le=10**15)] | None = None
    retailer2_budget: Annotated[int, Field(strict=True, ge=0, le=10**15)] | None = None


class RunRequest(Model):
    scenario_id: UUID
    seed: Seed | None = None


class Target(Model):
    agent: Literal["S1", "S2", "M1", "L1", "L2", "R1", "R2"]
    product: Literal["CHIP", "CASING", "CONTROLLER"] = "CONTROLLER"


class Disruption(Model):
    type: Literal["SUPPLY_CUT", "SUPPLY", "DEMAND", "CAPACITY", "COST"]
    target: Target
    new_value: Amount
    expected_version: Positive

    @property
    def field(self):
        agent = self.target.agent
        if self.type == "DEMAND":
            return {"R1": "r1", "R2": "r2"}.get(agent)
        if self.type == "CAPACITY":
            return {"M1": "factory", "L1": "road", "L2": "express"}.get(agent)
        if self.type == "COST" and agent in ("L1", "L2", "M1"):
            return {"L1": "road_cost", "L2": "express_cost", "M1": "assembly"}[agent]
        pair = (agent, self.target.product)
        item = {
            ("S1", "CHIP"): ("s1", "chip1_cost"),
            ("S2", "CHIP"): ("s2", "chip2_cost"),
            ("S2", "CASING"): ("casings", "casing_cost"),
        }.get(pair)
        return item[int(self.type == "COST")] if item else None

    @model_validator(mode="after")
    def valid_target(self):
        if not self.field or (
            self.target.agent not in ("S1", "S2")
            and self.target.product != "CONTROLLER"
        ):
            raise ValueError("unsupported target")
        return self


class DisruptionBatch(Model):
    changes: Annotated[list[Disruption], Field(min_length=1, max_length=20)]
