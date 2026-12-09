"""SQLAlchemy 2.0 declarative base shared by all modules."""

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass
