from fastapi import Depends, FastAPI, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import models
import schemas
from database import Base, engine, get_db


Base.metadata.create_all(bind=engine)
app = FastAPI(title="PetFeeder API", version="0.2.0")


def find_or_404(db: Session, model, item_id: int):
    item = db.get(model, item_id)
    if item is None:
        raise HTTPException(
            status_code=404, detail=f"{model.__name__} not found"
        )
    return item


def save(db: Session, item):
    db.add(item)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Duplicate value or related records prevent this change",
        ) from exc
    db.refresh(item)
    return item


def delete(db: Session, item):
    db.delete(item)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409, detail="Delete related records first"
        ) from exc


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/users", response_model=schemas.UserRead, status_code=201)
def create_user(data: schemas.UserCreate, db: Session = Depends(get_db)):
    return save(db, models.User(**data.model_dump()))


@app.get("/users", response_model=list[schemas.UserRead])
def list_users(db: Session = Depends(get_db)):
    return db.scalars(select(models.User).order_by(models.User.id)).all()


@app.get("/users/{user_id}", response_model=schemas.UserRead)
def get_user(user_id: int, db: Session = Depends(get_db)):
    return find_or_404(db, models.User, user_id)


@app.put("/users/{user_id}", response_model=schemas.UserRead)
def update_user(
    user_id: int, data: schemas.UserCreate, db: Session = Depends(get_db)
):
    user = find_or_404(db, models.User, user_id)
    user.name, user.email = data.name, data.email
    return save(db, user)


@app.delete("/users/{user_id}", status_code=204)
def delete_user(user_id: int, db: Session = Depends(get_db)):
    delete(db, find_or_404(db, models.User, user_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.post("/pets", response_model=schemas.PetRead, status_code=201)
def create_pet(data: schemas.PetCreate, db: Session = Depends(get_db)):
    find_or_404(db, models.User, data.owner_id)
    return save(db, models.Pet(**data.model_dump()))


@app.get("/pets", response_model=list[schemas.PetRead])
def list_pets(owner_id: int | None = None, db: Session = Depends(get_db)):
    query = select(models.Pet).order_by(models.Pet.id)
    if owner_id is not None:
        query = query.where(models.Pet.owner_id == owner_id)
    return db.scalars(query).all()


@app.get("/pets/{pet_id}", response_model=schemas.PetRead)
def get_pet(pet_id: int, db: Session = Depends(get_db)):
    return find_or_404(db, models.Pet, pet_id)


@app.put("/pets/{pet_id}", response_model=schemas.PetRead)
def update_pet(
    pet_id: int, data: schemas.PetData, db: Session = Depends(get_db)
):
    pet = find_or_404(db, models.Pet, pet_id)
    pet.name, pet.species = data.name, data.species
    return save(db, pet)


@app.delete("/pets/{pet_id}", status_code=204)
def delete_pet(pet_id: int, db: Session = Depends(get_db)):
    delete(db, find_or_404(db, models.Pet, pet_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.post("/feeders", response_model=schemas.FeederRead, status_code=201)
def create_feeder(data: schemas.FeederCreate, db: Session = Depends(get_db)):
    find_or_404(db, models.Pet, data.pet_id)
    return save(db, models.Feeder(**data.model_dump()))


@app.get("/feeders", response_model=list[schemas.FeederRead])
def list_feeders(owner_id: int | None = None, db: Session = Depends(get_db)):
    query = select(models.Feeder).order_by(models.Feeder.id)
    if owner_id is not None:
        query = query.join(
            models.Pet, models.Feeder.pet_id == models.Pet.id
        ).where(models.Pet.owner_id == owner_id)
    return db.scalars(query).all()


@app.get("/feeders/{feeder_id}", response_model=schemas.FeederRead)
def get_feeder(feeder_id: int, db: Session = Depends(get_db)):
    return find_or_404(db, models.Feeder, feeder_id)


@app.put("/feeders/{feeder_id}", response_model=schemas.FeederRead)
def update_feeder(
    feeder_id: int, data: schemas.FeederData, db: Session = Depends(get_db)
):
    feeder = find_or_404(db, models.Feeder, feeder_id)
    largest_portion = db.scalar(
        select(models.FeedingPlan.portion_grams)
        .where(models.FeedingPlan.feeder_id == feeder_id)
        .order_by(models.FeedingPlan.portion_grams.desc())
        .limit(1)
    )
    if (
        largest_portion is not None
        and data.daily_limit_grams < largest_portion
    ):
        raise HTTPException(
            status_code=422, detail="Daily limit is below an existing portion"
        )
    feeder.name = data.name
    feeder.status = data.status
    feeder.daily_limit_grams = data.daily_limit_grams
    return save(db, feeder)


@app.delete("/feeders/{feeder_id}", status_code=204)
def delete_feeder(feeder_id: int, db: Session = Depends(get_db)):
    delete(db, find_or_404(db, models.Feeder, feeder_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.post("/plans", response_model=schemas.PlanRead, status_code=201)
def create_plan(data: schemas.PlanCreate, db: Session = Depends(get_db)):
    feeder = find_or_404(db, models.Feeder, data.feeder_id)
    if data.portion_grams > feeder.daily_limit_grams:
        raise HTTPException(
            status_code=422, detail="Portion exceeds feeder daily limit"
        )
    # JSON mode turns the time value into text for the SQLite column
    return save(db, models.FeedingPlan(**data.model_dump(mode="json")))


@app.get("/plans", response_model=list[schemas.PlanRead])
def list_plans(feeder_id: int | None = None, db: Session = Depends(get_db)):
    query = select(models.FeedingPlan).order_by(models.FeedingPlan.id)
    if feeder_id is not None:
        query = query.where(models.FeedingPlan.feeder_id == feeder_id)
    return db.scalars(query).all()


@app.get("/plans/{plan_id}", response_model=schemas.PlanRead)
def get_plan(plan_id: int, db: Session = Depends(get_db)):
    return find_or_404(db, models.FeedingPlan, plan_id)


@app.put("/plans/{plan_id}", response_model=schemas.PlanRead)
def update_plan(
    plan_id: int, data: schemas.PlanData, db: Session = Depends(get_db)
):
    plan = find_or_404(db, models.FeedingPlan, plan_id)
    feeder = find_or_404(db, models.Feeder, plan.feeder_id)
    if data.portion_grams > feeder.daily_limit_grams:
        raise HTTPException(
            status_code=422, detail="Portion exceeds feeder daily limit"
        )
    for field, value in data.model_dump(mode="json").items():
        setattr(plan, field, value)
    plan.version += 1
    return save(db, plan)


@app.delete("/plans/{plan_id}", status_code=204)
def delete_plan(plan_id: int, db: Session = Depends(get_db)):
    delete(db, find_or_404(db, models.FeedingPlan, plan_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.post("/commands", response_model=schemas.CommandRead, status_code=201)
def create_command(data: schemas.CommandCreate, db: Session = Depends(get_db)):
    feeder = find_or_404(db, models.Feeder, data.feeder_id)
    if data.source == "schedule" and data.plan_id is None:
        raise HTTPException(
            status_code=422, detail="Scheduled command requires plan_id"
        )
    if data.plan_id is not None:
        plan = find_or_404(db, models.FeedingPlan, data.plan_id)
        if plan.feeder_id != feeder.id:
            raise HTTPException(
                status_code=422, detail="Plan belongs to another feeder"
            )
    command = models.DispenseCommand(**data.model_dump(), pet_id=feeder.pet_id)
    return save(db, command)


@app.get("/commands", response_model=list[schemas.CommandRead])
def list_commands(feeder_id: int | None = None, db: Session = Depends(get_db)):
    query = select(models.DispenseCommand).order_by(models.DispenseCommand.id)
    if feeder_id is not None:
        query = query.where(models.DispenseCommand.feeder_id == feeder_id)
    return db.scalars(query).all()


@app.get("/commands/{command_id}", response_model=schemas.CommandRead)
def get_command(command_id: int, db: Session = Depends(get_db)):
    return find_or_404(db, models.DispenseCommand, command_id)


@app.post(
    "/measurements", response_model=schemas.MeasurementRead, status_code=201
)
def create_measurement(
    data: schemas.MeasurementCreate, db: Session = Depends(get_db)
):
    find_or_404(db, models.DispenseCommand, data.command_id)
    return save(db, models.Measurement(**data.model_dump()))


@app.get("/measurements", response_model=list[schemas.MeasurementRead])
def list_measurements(
    command_id: int | None = None, db: Session = Depends(get_db)
):
    query = select(models.Measurement).order_by(models.Measurement.id)
    if command_id is not None:
        query = query.where(models.Measurement.command_id == command_id)
    return db.scalars(query).all()


@app.post("/events", response_model=schemas.EventRead, status_code=201)
def create_event(data: schemas.EventCreate, db: Session = Depends(get_db)):
    find_or_404(db, models.Feeder, data.feeder_id)
    if data.command_id is not None:
        command = find_or_404(db, models.DispenseCommand, data.command_id)
        if command.feeder_id != data.feeder_id:
            raise HTTPException(
                status_code=422, detail="Command belongs to another feeder"
            )
    return save(db, models.DeviceEvent(**data.model_dump()))


@app.get("/events", response_model=list[schemas.EventRead])
def list_events(feeder_id: int | None = None, db: Session = Depends(get_db)):
    query = select(models.DeviceEvent).order_by(models.DeviceEvent.id)
    if feeder_id is not None:
        query = query.where(models.DeviceEvent.feeder_id == feeder_id)
    return db.scalars(query).all()


@app.post(
    "/maintenance", response_model=schemas.MaintenanceRead, status_code=201
)
def create_maintenance(
    data: schemas.MaintenanceCreate, db: Session = Depends(get_db)
):
    find_or_404(db, models.Feeder, data.feeder_id)
    return save(db, models.MaintenanceRecord(**data.model_dump()))


@app.get("/maintenance", response_model=list[schemas.MaintenanceRead])
def list_maintenance(
    feeder_id: int | None = None, db: Session = Depends(get_db)
):
    query = select(models.MaintenanceRecord).order_by(
        models.MaintenanceRecord.id
    )
    if feeder_id is not None:
        query = query.where(models.MaintenanceRecord.feeder_id == feeder_id)
    return db.scalars(query).all()
