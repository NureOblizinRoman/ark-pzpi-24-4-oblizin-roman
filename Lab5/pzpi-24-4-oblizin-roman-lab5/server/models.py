from datetime import datetime, timezone

from sqlalchemy import (
    CheckConstraint,
    Column,
    ForeignKey,
    Integer,
    REAL,
    Text,
)

from database import Base


def now_utc():
    # Keep the UTC offset because timestamps are stored as TEXT
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True)
    name = Column(Text, nullable=False)
    email = Column(Text, unique=True, nullable=False)
    role = Column(Text, nullable=False, default="owner")
    api_key_hash = Column(Text, unique=True, nullable=False)
    active = Column(Integer, nullable=False, default=1)
    __table_args__ = (
        CheckConstraint("active IN (0, 1)", name="user_active_boolean"),
    )


class Pet(Base):
    __tablename__ = "pets"

    id = Column(Integer, primary_key=True)
    owner_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    name = Column(Text, nullable=False)
    species = Column(Text, nullable=False)
    __table_args__ = (
        CheckConstraint("species IN ('cat', 'dog')", name="pet_species"),
    )


class Feeder(Base):
    __tablename__ = "feeders"

    id = Column(Integer, primary_key=True)
    pet_id = Column(
        Integer,
        ForeignKey("pets.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    name = Column(Text, nullable=False)
    serial_number = Column(Text, unique=True, nullable=False)
    status = Column(Text, nullable=False, default="offline")
    timezone = Column(Text, nullable=False, default="Europe/Kyiv")
    device_key_hash = Column(Text, unique=True, nullable=False)
    daily_limit_grams = Column(REAL, nullable=False)
    __table_args__ = (
        CheckConstraint("daily_limit_grams > 0", name="feeder_positive_limit"),
    )


class FeedingPlan(Base):
    __tablename__ = "feeding_plans"

    id = Column(Integer, primary_key=True)
    feeder_id = Column(
        Integer,
        ForeignKey("feeders.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    local_time = Column(Text, nullable=False)
    timezone = Column(Text, nullable=False)
    portion_grams = Column(REAL, nullable=False)
    enabled = Column(Integer, nullable=False, default=1)
    version = Column(Integer, nullable=False, default=1)
    __table_args__ = (
        CheckConstraint("portion_grams > 0", name="plan_positive_portion"),
        CheckConstraint("enabled IN (0, 1)", name="plan_enabled_boolean"),
    )


class DispenseCommand(Base):
    __tablename__ = "dispense_commands"

    id = Column(Integer, primary_key=True)
    operation_id = Column(Text, unique=True, nullable=False)
    feeder_id = Column(
        Integer,
        ForeignKey("feeders.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    pet_id = Column(
        Integer,
        ForeignKey("pets.id", ondelete="RESTRICT"),
        nullable=False,
    )
    plan_id = Column(
        Integer,
        ForeignKey("feeding_plans.id", ondelete="RESTRICT"),
        nullable=True,
    )
    requested_grams = Column(REAL, nullable=False)
    source = Column(Text, nullable=False)
    status = Column(Text, nullable=False, default="pending")
    plan_version = Column(Integer, nullable=True)
    actual_grams = Column(REAL, nullable=True)
    failure_reason = Column(Text, nullable=True)
    created_at = Column(Text, nullable=False, default=now_utc)
    __table_args__ = (
        CheckConstraint("requested_grams > 0", name="command_positive_mass"),
    )


class Measurement(Base):
    __tablename__ = "measurements"

    id = Column(Integer, primary_key=True)
    command_id = Column(
        Integer,
        ForeignKey("dispense_commands.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    phase = Column(Text, nullable=False)
    mass_grams = Column(REAL, nullable=False)
    reliable = Column(Integer, nullable=False)
    recorded_at = Column(Text, nullable=False, default=now_utc)
    __table_args__ = (
        CheckConstraint(
            "phase IN ('before', 'after')", name="measurement_phase"
        ),
        CheckConstraint("mass_grams >= 0", name="measurement_nonnegative"),
        CheckConstraint(
            "reliable IN (0, 1)", name="measurement_reliable_boolean"
        ),
    )


class DeviceEvent(Base):
    __tablename__ = "device_events"

    id = Column(Integer, primary_key=True)
    feeder_id = Column(
        Integer,
        ForeignKey("feeders.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    command_id = Column(
        Integer,
        ForeignKey("dispense_commands.id", ondelete="RESTRICT"),
        nullable=True,
    )
    event_type = Column(Text, nullable=False)
    details = Column(Text, nullable=False, default="")
    created_at = Column(Text, nullable=False, default=now_utc)


class MaintenanceRecord(Base):
    __tablename__ = "maintenance_records"

    id = Column(Integer, primary_key=True)
    feeder_id = Column(
        Integer,
        ForeignKey("feeders.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    action = Column(Text, nullable=False)
    note = Column(Text, nullable=False, default="")
    photo_base64 = Column(Text, nullable=True)
    created_at = Column(Text, nullable=False, default=now_utc)


class SystemSetting(Base):
    __tablename__ = "system_settings"

    name = Column(Text, primary_key=True)
    value = Column(REAL, nullable=False)
