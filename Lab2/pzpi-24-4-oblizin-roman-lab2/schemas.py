from datetime import datetime, time
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator


class FromDatabase(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class UserCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=255)


class UserRead(UserCreate, FromDatabase):
    id: int
    role: str


class PetData(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    species: Literal["cat", "dog"]


class PetCreate(PetData):
    owner_id: int = Field(gt=0)


class PetRead(PetCreate, FromDatabase):
    id: int


class FeederData(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    status: Literal["online", "offline", "error"] = "offline"
    daily_limit_grams: float = Field(gt=0, allow_inf_nan=False)


class FeederCreate(FeederData):
    pet_id: int = Field(gt=0)
    serial_number: str = Field(min_length=1, max_length=80)


class FeederRead(FeederCreate, FromDatabase):
    id: int


class PlanData(BaseModel):
    local_time: time
    timezone: str = Field(min_length=1, max_length=64)
    portion_grams: float = Field(gt=0, allow_inf_nan=False)
    enabled: bool = True

    @field_validator("timezone")
    @classmethod
    def valid_timezone(cls, value):
        try:
            ZoneInfo(value)
        except ZoneInfoNotFoundError as exc:
            raise ValueError("Unknown IANA timezone") from exc
        return value


class PlanCreate(PlanData):
    feeder_id: int = Field(gt=0)


class PlanRead(PlanCreate, FromDatabase):
    id: int
    version: int


class CommandCreate(BaseModel):
    operation_id: str = Field(min_length=1, max_length=80)
    feeder_id: int = Field(gt=0)
    plan_id: int | None = Field(default=None, gt=0)
    requested_grams: float = Field(gt=0, allow_inf_nan=False)
    source: Literal["manual", "schedule"]


class CommandRead(CommandCreate, FromDatabase):
    id: int
    pet_id: int
    status: str
    created_at: datetime


class MeasurementCreate(BaseModel):
    command_id: int = Field(gt=0)
    phase: Literal["before", "after"]
    mass_grams: float = Field(ge=0, allow_inf_nan=False)
    reliable: bool


class MeasurementRead(MeasurementCreate, FromDatabase):
    id: int
    recorded_at: datetime


class EventCreate(BaseModel):
    feeder_id: int = Field(gt=0)
    command_id: int | None = Field(default=None, gt=0)
    event_type: str = Field(min_length=1, max_length=50)
    details: str = Field(default="", max_length=500)


class EventRead(EventCreate, FromDatabase):
    id: int
    created_at: datetime


class MaintenanceCreate(BaseModel):
    feeder_id: int = Field(gt=0)
    action: Literal["refill", "tare", "stop", "inspection"]
    note: str = Field(default="", max_length=500)


class MaintenanceRead(MaintenanceCreate, FromDatabase):
    id: int
    created_at: datetime
