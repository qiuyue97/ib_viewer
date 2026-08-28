import os
from datetime import date, datetime, timezone

from sqlalchemy import Column, Date, DateTime, Float, Integer, String, create_engine
from sqlalchemy.orm import DeclarativeBase, Session


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)

DB_PATH = os.getenv("DB_PATH", "ib_viewer.db")
engine = create_engine(f"sqlite:///{DB_PATH}", connect_args={"check_same_thread": False})


class Base(DeclarativeBase):
    pass


class CapitalInjectionRow(Base):
    __tablename__ = "capital_injections"
    id = Column(Integer, primary_key=True, autoincrement=True)
    amount_cny = Column(Float, nullable=False)
    injected_on = Column(Date, nullable=False)
    note = Column(String, default="")


class NavHistoryRow(Base):
    __tablename__ = "nav_history"
    d = Column(Date, primary_key=True)
    nav_usd = Column(Float, nullable=False)
    nav_cny = Column(Float, nullable=False)
    usdcnh = Column(Float, nullable=False)
    source = Column(String, nullable=False)      # 'flex' | 'snapshot'
    updated_at = Column(DateTime, default=_utcnow)


def init_db():
    Base.metadata.create_all(engine)


# CRUD helpers

def get_all_injections() -> list[CapitalInjectionRow]:
    with Session(engine) as s:
        return s.query(CapitalInjectionRow).order_by(CapitalInjectionRow.injected_on).all()


def add_injection(amount_cny: float, injected_on: date, note: str) -> CapitalInjectionRow:
    with Session(engine) as s:
        row = CapitalInjectionRow(amount_cny=amount_cny, injected_on=injected_on, note=note)
        s.add(row)
        s.commit()
        s.refresh(row)
        return row


def delete_injection(injection_id: int) -> bool:
    with Session(engine) as s:
        row = s.get(CapitalInjectionRow, injection_id)
        if row is None:
            return False
        s.delete(row)
        s.commit()
        return True


def upsert_nav(d: date, nav_usd: float, nav_cny: float, usdcnh: float, source: str) -> None:
    with Session(engine) as s:
        row = s.get(NavHistoryRow, d)
        if row is None:
            s.add(NavHistoryRow(
                d=d, nav_usd=nav_usd, nav_cny=nav_cny, usdcnh=usdcnh,
                source=source, updated_at=_utcnow(),
            ))
        else:
            if row.source == "flex" and source == "snapshot":
                return  # 实时快照不覆盖权威的 flex 行
            row.nav_usd = nav_usd
            row.nav_cny = nav_cny
            row.usdcnh = usdcnh
            row.source = source
            row.updated_at = _utcnow()
        s.commit()


def get_nav_history() -> list[NavHistoryRow]:
    with Session(engine) as s:
        return s.query(NavHistoryRow).order_by(NavHistoryRow.d).all()
