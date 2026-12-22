import os

from sqlalchemy import create_engine, event
from sqlalchemy.orm import declarative_base, sessionmaker


DATABASE_URL = os.getenv("PETFEEDER_DB_URL", "sqlite:///./petfeeder.db")
engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})


@event.listens_for(engine, "connect")
def enable_foreign_keys(connection, _record):
    # SQLite does not enforce foreign keys unless this setting is enabled
    connection.execute("PRAGMA foreign_keys=ON")


SessionLocal = sessionmaker(
    bind=engine, autoflush=False, expire_on_commit=False
)
Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
