import base64
import binascii
import hashlib
import hmac
from io import BytesIO
import json
import os
import secrets
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, Header, HTTPException, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
import qrcode
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import business
import llm
import models
import schemas
from database import Base, engine, get_db


Base.metadata.create_all(bind=engine)
app = FastAPI(title="PetFeeder API", version="0.3.0")
WEB_ROOT = Path(__file__).resolve().parents[1] / "web"
app.mount("/static", StaticFiles(directory=WEB_ROOT), name="static")


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(WEB_ROOT / "index.html")


def pairing_qr(feeder_id: int, device_key: str):
    data = json.dumps({
        "feeder_id": feeder_id,
        "device_key": device_key,
    }, separators=(",", ":"))
    image = qrcode.make(data)
    output = BytesIO()
    image.save(output, format="PNG")
    return base64.b64encode(output.getvalue()).decode("ascii")


def key_hash(value: str):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def save(db: Session, item):
    db.add(item)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Duplicate or related record") from exc
    db.refresh(item)
    return item


def delete(db: Session, item):
    db.delete(item)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Related records prevent deletion") from exc


def find_or_404(db: Session, model, item_id: int):
    item = db.get(model, item_id)
    if item is None:
        raise HTTPException(404, f"{model.__name__} not found")
    return item


def require_owner(
    x_api_key: str | None = Header(default=None),
    db: Session = Depends(get_db),
):
    if not x_api_key:
        raise HTTPException(401, "X-API-Key is required")
    user = db.scalar(
        select(models.User).where(
            models.User.api_key_hash == key_hash(x_api_key)
        )
    )
    if user is None or not user.active:
        raise HTTPException(401, "Invalid or inactive API key")
    return user


def require_device(
    x_device_key: str | None = Header(default=None),
    db: Session = Depends(get_db),
):
    if not x_device_key:
        raise HTTPException(401, "X-Device-Key is required")
    feeder = db.scalar(
        select(models.Feeder).where(
            models.Feeder.device_key_hash == key_hash(x_device_key)
        )
    )
    if feeder is None:
        raise HTTPException(401, "Invalid device key")
    pet = db.get(models.Pet, feeder.pet_id)
    owner = db.get(models.User, pet.owner_id)
    if not owner.active:
        raise HTTPException(401, "Device owner is inactive")
    return feeder


def require_admin(x_admin_key: str | None = Header(default=None)):
    expected = os.getenv("PETFEEDER_ADMIN_KEY")
    if not expected:
        raise HTTPException(503, "Administrator key is not configured")
    if not x_admin_key or not hmac.compare_digest(x_admin_key, expected):
        raise HTTPException(403, "Administrator key is invalid")


def owner_pet(db: Session, pet_id: int, owner: models.User):
    pet = find_or_404(db, models.Pet, pet_id)
    if pet.owner_id != owner.id:
        raise HTTPException(404, "Pet not found")
    return pet


def owner_feeder(db: Session, feeder_id: int, owner: models.User):
    feeder = find_or_404(db, models.Feeder, feeder_id)
    owner_pet(db, feeder.pet_id, owner)
    return feeder


def owner_plan(db: Session, plan_id: int, owner: models.User):
    plan = find_or_404(db, models.FeedingPlan, plan_id)
    owner_feeder(db, plan.feeder_id, owner)
    return plan


def owner_command(db: Session, command_id: int, owner: models.User):
    command = find_or_404(db, models.DispenseCommand, command_id)
    owner_feeder(db, command.feeder_id, owner)
    return command


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/users", response_model=schemas.UserRegistered, status_code=201)
def register_user(data: schemas.UserCreate, db: Session = Depends(get_db)):
    token = secrets.token_urlsafe(32)
    user = save(db, models.User(
        **data.model_dump(),
        role="owner",
        api_key_hash=key_hash(token),
    ))
    return {**schemas.UserRead.model_validate(user).model_dump(),
            "api_key": token}


@app.get("/users/me", response_model=schemas.UserRead)
def get_me(owner: models.User = Depends(require_owner)):
    return owner


@app.put("/users/me", response_model=schemas.UserRead)
def update_me(
    data: schemas.UserCreate,
    owner: models.User = Depends(require_owner),
    db: Session = Depends(get_db),
):
    owner.name, owner.email = data.name, data.email
    return save(db, owner)


@app.post("/pets", response_model=schemas.PetRead, status_code=201)
def create_pet(
    data: schemas.PetCreate,
    owner: models.User = Depends(require_owner),
    db: Session = Depends(get_db),
):
    return save(db, models.Pet(**data.model_dump(), owner_id=owner.id))


@app.get("/pets", response_model=list[schemas.PetRead])
def list_pets(
    owner: models.User = Depends(require_owner),
    db: Session = Depends(get_db),
):
    return db.scalars(select(models.Pet).where(
        models.Pet.owner_id == owner.id
    ).order_by(models.Pet.id)).all()


@app.get("/pets/{pet_id}", response_model=schemas.PetRead)
def get_pet(
    pet_id: int,
    owner: models.User = Depends(require_owner),
    db: Session = Depends(get_db),
):
    return owner_pet(db, pet_id, owner)


@app.put("/pets/{pet_id}", response_model=schemas.PetRead)
def update_pet(
    pet_id: int,
    data: schemas.PetData,
    owner: models.User = Depends(require_owner),
    db: Session = Depends(get_db),
):
    pet = owner_pet(db, pet_id, owner)
    pet.name, pet.species = data.name, data.species
    return save(db, pet)


@app.delete("/pets/{pet_id}", status_code=204)
def delete_pet(
    pet_id: int,
    owner: models.User = Depends(require_owner),
    db: Session = Depends(get_db),
):
    delete(db, owner_pet(db, pet_id, owner))
    return Response(status_code=204)


@app.post("/feeders", response_model=schemas.FeederRegistered, status_code=201)
def create_feeder(
    data: schemas.FeederCreate,
    owner: models.User = Depends(require_owner),
    db: Session = Depends(get_db),
):
    owner_pet(db, data.pet_id, owner)
    token = secrets.token_urlsafe(32)
    feeder = save(db, models.Feeder(
        **data.model_dump(),
        device_key_hash=key_hash(token),
        status="offline",
    ))
    return {**schemas.FeederRead.model_validate(feeder).model_dump(),
            "device_key": token,
            "pairing_qr_png": pairing_qr(feeder.id, token)}


@app.get("/feeders", response_model=list[schemas.FeederRead])
def list_feeders(
    owner: models.User = Depends(require_owner),
    db: Session = Depends(get_db),
):
    return db.scalars(select(models.Feeder).join(models.Pet).where(
        models.Pet.owner_id == owner.id
    ).order_by(models.Feeder.id)).all()


@app.get("/feeders/{feeder_id}", response_model=schemas.FeederRead)
def get_feeder(
    feeder_id: int,
    owner: models.User = Depends(require_owner),
    db: Session = Depends(get_db),
):
    return owner_feeder(db, feeder_id, owner)


@app.put("/feeders/{feeder_id}", response_model=schemas.FeederRead)
def update_feeder(
    feeder_id: int,
    data: schemas.FeederData,
    owner: models.User = Depends(require_owner),
    db: Session = Depends(get_db),
):
    feeder = owner_feeder(db, feeder_id, owner)
    plans = db.scalars(select(models.FeedingPlan).where(
        models.FeedingPlan.feeder_id == feeder.id
    )).all()
    total = sum(plan.portion_grams for plan in plans if plan.enabled)
    if data.daily_limit_grams + 0.001 < total:
        raise HTTPException(422, "Daily limit is below enabled plans")
    if any(plan.timezone != data.timezone for plan in plans):
        raise HTTPException(422, "Update plan timezones first")
    if data.timezone != feeder.timezone and db.scalar(
        select(models.DispenseCommand.id).where(
            models.DispenseCommand.feeder_id == feeder.id
        ).limit(1)
    ) is not None:
        raise HTTPException(409, "Timezone cannot change after dispensing")
    feeder.name = data.name
    feeder.timezone = data.timezone
    feeder.daily_limit_grams = data.daily_limit_grams
    return save(db, feeder)


@app.delete("/feeders/{feeder_id}", status_code=204)
def delete_feeder(
    feeder_id: int,
    owner: models.User = Depends(require_owner),
    db: Session = Depends(get_db),
):
    delete(db, owner_feeder(db, feeder_id, owner))
    return Response(status_code=204)


@app.post("/plans", response_model=schemas.PlanRead, status_code=201)
def create_plan(
    data: schemas.PlanCreate,
    owner: models.User = Depends(require_owner),
    db: Session = Depends(get_db),
):
    feeder = owner_feeder(db, data.feeder_id, owner)
    if data.timezone != feeder.timezone:
        raise HTTPException(422, "Plan timezone must match feeder timezone")
    business.check_plan_total(
        db, feeder, data.portion_grams, data.enabled
    )
    return save(db, models.FeedingPlan(**data.model_dump(mode="json")))


@app.get("/plans", response_model=list[schemas.PlanRead])
def list_plans(
    feeder_id: int | None = None,
    owner: models.User = Depends(require_owner),
    db: Session = Depends(get_db),
):
    query = select(models.FeedingPlan).join(models.Feeder).join(models.Pet)
    query = query.where(models.Pet.owner_id == owner.id)
    if feeder_id is not None:
        owner_feeder(db, feeder_id, owner)
        query = query.where(models.FeedingPlan.feeder_id == feeder_id)
    return db.scalars(query.order_by(models.FeedingPlan.id)).all()


@app.get("/plans/{plan_id}", response_model=schemas.PlanRead)
def get_plan(
    plan_id: int,
    owner: models.User = Depends(require_owner),
    db: Session = Depends(get_db),
):
    return owner_plan(db, plan_id, owner)


@app.put("/plans/{plan_id}", response_model=schemas.PlanRead)
def update_plan(
    plan_id: int,
    data: schemas.PlanData,
    owner: models.User = Depends(require_owner),
    db: Session = Depends(get_db),
):
    plan = owner_plan(db, plan_id, owner)
    feeder = owner_feeder(db, plan.feeder_id, owner)
    if data.timezone != feeder.timezone:
        raise HTTPException(422, "Plan timezone must match feeder timezone")
    business.check_plan_total(
        db, feeder, data.portion_grams, data.enabled, plan.id
    )
    for field, value in data.model_dump(mode="json").items():
        setattr(plan, field, value)
    plan.version += 1
    return save(db, plan)


@app.delete("/plans/{plan_id}", status_code=204)
def delete_plan(
    plan_id: int,
    owner: models.User = Depends(require_owner),
    db: Session = Depends(get_db),
):
    delete(db, owner_plan(db, plan_id, owner))
    return Response(status_code=204)


@app.post("/commands", response_model=schemas.CommandRead, status_code=201)
def create_command(
    data: schemas.CommandCreate,
    owner: models.User = Depends(require_owner),
    db: Session = Depends(get_db),
):
    feeder = owner_feeder(db, data.feeder_id, owner)
    if db.scalar(select(models.DispenseCommand.id).where(
        models.DispenseCommand.operation_id == data.operation_id
    )) is not None:
        raise HTTPException(409, "Operation ID already exists")
    now = datetime.now(timezone.utc)
    business.validate_command(db, data, feeder, now)
    command = models.DispenseCommand(
        **data.model_dump(),
        pet_id=feeder.pet_id,
        created_at=now.isoformat(timespec="seconds"),
    )
    return save(db, command)


@app.get("/device/plans", response_model=list[schemas.DevicePlanRead])
def device_plans(
    device: models.Feeder = Depends(require_device),
    db: Session = Depends(get_db),
):
    plans = db.scalars(select(models.FeedingPlan).where(
        models.FeedingPlan.feeder_id == device.id,
        models.FeedingPlan.enabled == 1,
    ).order_by(models.FeedingPlan.id)).all()
    now = datetime.now(timezone.utc).astimezone(ZoneInfo(device.timezone))
    result = []
    for plan in plans:
        next_run = datetime.combine(
            now.date(), time.fromisoformat(plan.local_time),
            ZoneInfo(device.timezone)
        )
        if next_run <= now:
            next_run += timedelta(days=1)
        result.append({
            **schemas.PlanRead.model_validate(plan).model_dump(),
            "next_run_epoch": int(next_run.timestamp()),
        })
    return result


@app.get("/device/commands/next", response_model=schemas.CommandRead | None)
def device_next_command(
    device: models.Feeder = Depends(require_device),
    db: Session = Depends(get_db),
):
    return db.scalar(select(models.DispenseCommand).where(
        models.DispenseCommand.feeder_id == device.id,
        models.DispenseCommand.status == "pending",
    ).order_by(models.DispenseCommand.id))


@app.get("/device/commands/by-operation/{operation_id}",
         response_model=schemas.CommandRead)
def device_command_by_operation(
    operation_id: str,
    device: models.Feeder = Depends(require_device),
    db: Session = Depends(get_db),
):
    command = db.scalar(select(models.DispenseCommand).where(
        models.DispenseCommand.operation_id == operation_id,
        models.DispenseCommand.feeder_id == device.id,
    ))
    if command is None:
        raise HTTPException(404, "Command not found")
    return command


@app.post(
    "/device/commands", response_model=schemas.CommandRead, status_code=201
)
def device_create_command(
    data: schemas.CommandCreate,
    device: models.Feeder = Depends(require_device),
    db: Session = Depends(get_db),
):
    if data.feeder_id != device.id:
        raise HTTPException(403, "Command belongs to another device")
    if data.source != "schedule":
        raise HTTPException(422, "Device can only create scheduled commands")
    if db.scalar(select(models.DispenseCommand.id).where(
        models.DispenseCommand.operation_id == data.operation_id
    )) is not None:
        raise HTTPException(409, "Operation ID already exists")
    now = datetime.now(timezone.utc)
    business.validate_command(db, data, device, now)
    command = models.DispenseCommand(
        **data.model_dump(),
        pet_id=device.pet_id,
        created_at=now.isoformat(timespec="seconds"),
    )
    return save(db, command)


@app.get("/commands", response_model=list[schemas.CommandRead])
def list_commands(
    feeder_id: int | None = None,
    owner: models.User = Depends(require_owner),
    db: Session = Depends(get_db),
):
    query = select(models.DispenseCommand).join(models.Feeder).join(models.Pet)
    query = query.where(models.Pet.owner_id == owner.id)
    if feeder_id is not None:
        owner_feeder(db, feeder_id, owner)
        query = query.where(models.DispenseCommand.feeder_id == feeder_id)
    return db.scalars(query.order_by(models.DispenseCommand.id)).all()


@app.get("/commands/{command_id}", response_model=schemas.CommandRead)
def get_command(
    command_id: int,
    owner: models.User = Depends(require_owner),
    db: Session = Depends(get_db),
):
    return owner_command(db, command_id, owner)


@app.get("/commands/{command_id}/summary")
def command_summary(
    command_id: int,
    owner: models.User = Depends(require_owner),
    db: Session = Depends(get_db),
):
    command = owner_command(db, command_id, owner)
    return {
        "requested_grams": command.requested_grams,
        "actual_grams": command.actual_grams,
        "difference_grams": (
            round(command.actual_grams - command.requested_grams, 3)
            if command.actual_grams is not None else None
        ),
        "status": command.status,
        "failure_reason": command.failure_reason,
    }


@app.post("/commands/{command_id}/explanation")
def command_explanation(
    command_id: int,
    owner: models.User = Depends(require_owner),
    db: Session = Depends(get_db),
):
    command = owner_command(db, command_id, owner)
    if command.status == "pending":
        raise HTTPException(409, "Command has not finished yet")
    events = db.scalars(select(models.DeviceEvent).where(
        models.DeviceEvent.command_id == command.id
    ).order_by(models.DeviceEvent.id.desc()).limit(10)).all()
    return {"explanation": llm.explain_command(command, events)}


@app.post(
    "/measurements", response_model=schemas.MeasurementRead, status_code=201
)
def create_measurement(
    data: schemas.MeasurementCreate,
    device: models.Feeder = Depends(require_device),
    db: Session = Depends(get_db),
):
    command = find_or_404(db, models.DispenseCommand, data.command_id)
    if command.feeder_id != device.id:
        raise HTTPException(403, "Command belongs to another device")
    if command.status != "pending":
        raise HTTPException(409, "Command is already finished")
    measurements = db.scalars(select(models.Measurement).where(
        models.Measurement.command_id == command.id
    )).all()
    if any(item.phase == data.phase for item in measurements):
        raise HTTPException(409, "Measurement phase already exists")
    if data.phase == "after" and not any(
        item.phase == "before" for item in measurements
    ):
        raise HTTPException(422, "Before measurement is required first")
    measurement = models.Measurement(**data.model_dump())
    db.add(measurement)
    if data.phase == "after":
        before = next(item for item in measurements if item.phase == "before")
        business.finish_command(db, command, before, measurement)
    return save(db, measurement)


@app.get("/measurements", response_model=list[schemas.MeasurementRead])
def list_measurements(
    command_id: int,
    owner: models.User = Depends(require_owner),
    db: Session = Depends(get_db),
):
    owner_command(db, command_id, owner)
    return db.scalars(select(models.Measurement).where(
        models.Measurement.command_id == command_id
    ).order_by(models.Measurement.id)).all()


@app.post("/events", response_model=schemas.EventRead, status_code=201)
def create_event(
    data: schemas.EventCreate,
    device: models.Feeder = Depends(require_device),
    db: Session = Depends(get_db),
):
    if data.feeder_id != device.id:
        raise HTTPException(403, "Event belongs to another device")
    if data.command_id is not None:
        command = find_or_404(db, models.DispenseCommand, data.command_id)
        if command.feeder_id != device.id:
            raise HTTPException(422, "Command belongs to another device")
    return save(db, models.DeviceEvent(**data.model_dump()))


@app.get("/events", response_model=list[schemas.EventRead])
def list_events(
    feeder_id: int,
    owner: models.User = Depends(require_owner),
    db: Session = Depends(get_db),
):
    owner_feeder(db, feeder_id, owner)
    return db.scalars(select(models.DeviceEvent).where(
        models.DeviceEvent.feeder_id == feeder_id
    ).order_by(models.DeviceEvent.id)).all()


@app.post(
    "/maintenance", response_model=schemas.MaintenanceRead, status_code=201
)
def create_maintenance(
    data: schemas.MaintenanceCreate,
    owner: models.User = Depends(require_owner),
    db: Session = Depends(get_db),
):
    owner_feeder(db, data.feeder_id, owner)
    if data.photo_base64 is not None:
        if data.action != "refill" or len(data.photo_base64) > 1_500_000:
            raise HTTPException(422, "Invalid refill photo")
        try:
            photo = base64.b64decode(data.photo_base64, validate=True)
        except (ValueError, binascii.Error) as exc:
            raise HTTPException(422, "Invalid photo encoding") from exc
        if not (
            photo.startswith(b"\xff\xd8\xff")
            or photo.startswith(b"\x89PNG\r\n\x1a\n")
        ):
            raise HTTPException(422, "Photo must be JPEG or PNG")
    return save(db, models.MaintenanceRecord(**data.model_dump()))


@app.get("/maintenance", response_model=list[schemas.MaintenanceRead])
def list_maintenance(
    feeder_id: int,
    owner: models.User = Depends(require_owner),
    db: Session = Depends(get_db),
):
    owner_feeder(db, feeder_id, owner)
    return db.scalars(select(models.MaintenanceRecord).where(
        models.MaintenanceRecord.feeder_id == feeder_id
    ).order_by(models.MaintenanceRecord.id)).all()


@app.get("/admin/users", response_model=list[schemas.UserRead])
def admin_users(
    _: None = Depends(require_admin),
    db: Session = Depends(get_db),
):
    return db.scalars(select(models.User).order_by(models.User.id)).all()


@app.put("/admin/users/{user_id}/active", response_model=schemas.UserRead)
def admin_user_active(
    user_id: int,
    data: schemas.UserActive,
    _: None = Depends(require_admin),
    db: Session = Depends(get_db),
):
    user = find_or_404(db, models.User, user_id)
    user.active = data.active
    return save(db, user)


@app.put(
    "/admin/feeders/{feeder_id}/status", response_model=schemas.FeederRead
)
def admin_feeder_status(
    feeder_id: int,
    data: schemas.FeederStatus,
    _: None = Depends(require_admin),
    db: Session = Depends(get_db),
):
    feeder = find_or_404(db, models.Feeder, feeder_id)
    feeder.status = data.status
    return save(db, feeder)


@app.get("/admin/settings", response_model=schemas.ToleranceSetting)
def admin_get_settings(
    _: None = Depends(require_admin),
    db: Session = Depends(get_db),
):
    return {"tolerance_grams": business.get_tolerance(db)}


@app.put("/admin/settings", response_model=schemas.ToleranceSetting)
def admin_set_settings(
    data: schemas.ToleranceSetting,
    _: None = Depends(require_admin),
    db: Session = Depends(get_db),
):
    setting = db.get(models.SystemSetting, "tolerance_grams")
    if setting is None:
        setting = models.SystemSetting(name="tolerance_grams")
    setting.value = data.tolerance_grams
    save(db, setting)
    return data


@app.get("/admin/events", response_model=list[schemas.EventRead])
def admin_events(
    feeder_id: int | None = None,
    _: None = Depends(require_admin),
    db: Session = Depends(get_db),
):
    query = select(models.DeviceEvent)
    if feeder_id is not None:
        query = query.where(models.DeviceEvent.feeder_id == feeder_id)
    return db.scalars(query.order_by(models.DeviceEvent.id)).all()


@app.get("/admin/stats")
def admin_stats(
    _: None = Depends(require_admin),
    db: Session = Depends(get_db),
):
    return {
        "users": db.scalar(select(func.count()).select_from(models.User)),
        "feeders": db.scalar(select(func.count()).select_from(models.Feeder)),
        "commands": db.scalar(
            select(func.count()).select_from(models.DispenseCommand)
        ),
        "events": db.scalar(
            select(func.count()).select_from(models.DeviceEvent)
        ),
    }


@app.get("/admin/export")
def admin_export(
    _: None = Depends(require_admin),
    db: Session = Depends(get_db),
):
    export_models = (
        models.User, models.Pet, models.Feeder, models.FeedingPlan,
        models.DispenseCommand, models.Measurement, models.DeviceEvent,
        models.MaintenanceRecord, models.SystemSetting,
    )
    result = {}
    for model in export_models:
        names = [column.name for column in model.__table__.columns]
        names = [name for name in names if not name.endswith("key_hash")]
        result[model.__tablename__] = [
            {name: getattr(row, name) for name in names}
            for row in db.scalars(select(model))
        ]
    return result


@app.get("/admin/backup.sql")
def admin_backup(
    _: None = Depends(require_admin),
    db: Session = Depends(get_db),
):
    connection = db.connection().connection.driver_connection
    sql = "\n".join(connection.iterdump())
    return Response(
        content=sql,
        media_type="application/sql",
        headers={
            "Content-Disposition": 'attachment; filename="petfeeder.sql"'
        },
    )
