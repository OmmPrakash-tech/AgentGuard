
import pytest
from sqlalchemy.orm import Session

from backend.app.database.connection import engine
from backend.app.models.agent import Agent


@pytest.fixture
def db_session():
    connection = engine.connect()
    transaction = connection.begin()
    session = Session(
    bind=connection,
    join_transaction_mode="create_savepoint",
)

    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


@pytest.fixture
def registered_agent(db_session):
    agent = Agent(
        name="Authorization Test Agent",
        description="Temporary test agent",
        is_active=True,
    )
    db_session.add(agent)
    db_session.flush()

    return agent
