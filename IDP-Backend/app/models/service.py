from typing import Optional

from sqlalchemy import ForeignKey, String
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


class ServiceWorkload(Base):
    __tablename__ = "service_workloads"

    service_id: Mapped[int] = mapped_column(ForeignKey("services.id"), primary_key=True)
    context: Mapped[str] = mapped_column(String(255))
    namespace: Mapped[str] = mapped_column(String(63))
    image: Mapped[str] = mapped_column(String(255))
