from typing import Optional

from sqlalchemy import JSON, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.database import Base


class Service(Base):
    __tablename__ = "services"

    id: Mapped[int] = mapped_column(
        primary_key=True,
        index=True,
    )

    name: Mapped[str] = mapped_column(
        String(255),
        unique=True,
        nullable=False,
    )

    runtime: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
    )

    workload: Mapped[Optional["ServiceWorkload"]] = relationship(cascade="all, delete-orphan")
    repository: Mapped[Optional["ServiceRepository"]] = relationship(cascade="all, delete-orphan")


class ServiceWorkload(Base):
    __tablename__ = "service_workloads"

    service_id: Mapped[int] = mapped_column(ForeignKey("services.id"), primary_key=True)
    context: Mapped[str] = mapped_column(String(255))
    namespace: Mapped[str] = mapped_column(String(63))
    image: Mapped[str] = mapped_column(String(255))


class ServiceRepository(Base):
    __tablename__ = "service_repositories"

    service_id: Mapped[int] = mapped_column(ForeignKey("services.id"), primary_key=True)
    url: Mapped[str] = mapped_column(String(255))


class Team(Base):
    __tablename__ = "teams"

    name: Mapped[str] = mapped_column(String(50), primary_key=True)
    namespace: Mapped[str] = mapped_column(String(63), unique=True)
    uid: Mapped[str] = mapped_column(String(64), unique=True)
    context: Mapped[str] = mapped_column(String(255))
    cpu: Mapped[int]
    memory_gib: Mapped[int]
    members: Mapped[dict] = mapped_column(JSON)
