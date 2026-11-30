"""Private, identity-scoped persistence for household meal planning."""
import json
from sqlalchemy import String, Text
from sqlalchemy.orm import Mapped, mapped_column
from app.db import Base, memory_session, memory_transaction
from sqlalchemy import select


class MealState(Base):
    __tablename__ = 'meal_states'
    user_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    payload: Mapped[str] = mapped_column(Text, default='{}')


def read(uid):
    with memory_session() as session:
        row = session.get(MealState, uid)
        return json.loads(row.payload) if row else {}


def update(uid, mutate):
    with memory_transaction() as session:
        row = session.get(MealState, uid)
        state = json.loads(row.payload) if row else {}
        result = mutate(state)
        if row is None:
            row = MealState(user_id=uid, payload='{}')
            session.add(row)
        row.payload = json.dumps(state, ensure_ascii=False)
        return result


def prune_all(prune):
    """Owner-scoped caller must use system_scope; only V1 records are pruned."""
    with memory_transaction() as session:
        for row in session.scalars(select(MealState)):
            state = json.loads(row.payload)
            if 'v1' not in state:
                continue
            before = json.dumps(state, ensure_ascii=False, sort_keys=True)
            prune(state)
            if before != json.dumps(state, ensure_ascii=False, sort_keys=True):
                row.payload = json.dumps(state, ensure_ascii=False)
