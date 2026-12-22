from datetime import datetime
from math import isclose
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

import models
import schemas


def check_plan_total(
    db: Session,
    feeder: models.Feeder,
    portion_grams: float,
    enabled: bool,
    excluded_plan_id: int | None = None,
):
    query = select(models.FeedingPlan).where(
        models.FeedingPlan.feeder_id == feeder.id,
        models.FeedingPlan.enabled == 1,
    )
    total = sum(
        plan.portion_grams
        for plan in db.scalars(query)
        if plan.id != excluded_plan_id
    )
    if enabled:
        total += portion_grams
    if total > feeder.daily_limit_grams + 0.001:
        raise HTTPException(422, "Enabled plans exceed the daily limit")


def daily_used(db: Session, feeder: models.Feeder, now: datetime):
    local_day = now.astimezone(ZoneInfo(feeder.timezone)).date()
    commands = db.scalars(
        select(models.DispenseCommand).where(
            models.DispenseCommand.feeder_id == feeder.id
        )
    )
    total = 0.0
    for command in commands:
        created = datetime.fromisoformat(command.created_at)
        if created.astimezone(ZoneInfo(feeder.timezone)).date() != local_day:
            continue
        if command.status == "pending" or command.actual_grams is None:
            total += command.requested_grams
        elif command.actual_grams is not None:
            total += command.actual_grams
    return round(total, 3)


def validate_command(
    db: Session,
    data: schemas.CommandCreate,
    feeder: models.Feeder,
    now: datetime,
):
    if feeder.status != "online":
        raise HTTPException(409, "Feeder is not online")
    if data.source == "schedule":
        if data.plan_id is None or data.plan_version is None:
            raise HTTPException(
                422, "Scheduled command needs a plan and version"
            )
        plan = db.get(models.FeedingPlan, data.plan_id)
        if plan is None or plan.feeder_id != feeder.id:
            raise HTTPException(422, "Plan does not belong to this feeder")
        if not plan.enabled:
            raise HTTPException(409, "Plan is disabled")
        if plan.version != data.plan_version:
            raise HTTPException(409, "Plan version is outdated")
        if not isclose(
            data.requested_grams, plan.portion_grams, abs_tol=0.001
        ):
            raise HTTPException(422, "Requested mass differs from the plan")
    elif data.plan_id is not None or data.plan_version is not None:
        raise HTTPException(422, "Manual command must not reference a plan")
    if (
        daily_used(db, feeder, now) + data.requested_grams
        > feeder.daily_limit_grams + 0.001
    ):
        raise HTTPException(409, "Daily limit would be exceeded")


def get_tolerance(db: Session):
    setting = db.get(models.SystemSetting, "tolerance_grams")
    return setting.value if setting is not None else 2.0


def finish_command(
    db: Session,
    command: models.DispenseCommand,
    before: models.Measurement,
    after: models.Measurement,
):
    if (
        not before.reliable or not after.reliable
        or after.mass_grams < before.mass_grams
    ):
        command.status = "invalid"
        command.failure_reason = "Unreliable or decreasing measurement"
        command.actual_grams = None
    else:
        command.actual_grams = round(after.mass_grams - before.mass_grams, 3)
        difference = command.actual_grams - command.requested_grams
        tolerance = get_tolerance(db)
        if difference < -tolerance:
            command.status = "underfilled"
            command.failure_reason = "Actual mass is below the target"
        elif difference > tolerance:
            command.status = "overfilled"
            command.failure_reason = "Actual mass is above the target"
        else:
            command.status = "completed"
            command.failure_reason = None
    db.add(models.DeviceEvent(
        feeder_id=command.feeder_id,
        command_id=command.id,
        event_type="dispense_result",
        details=command.status,
    ))
