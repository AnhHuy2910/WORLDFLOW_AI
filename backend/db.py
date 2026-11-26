from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.config import get_settings

engine = create_engine(get_settings().database_url, pool_pre_ping=True, hide_parameters=True)


def get_db():
    with Session(engine, expire_on_commit=False) as db:
        with db.begin():
            yield db
