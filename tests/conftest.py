
import os
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

# Read the development URL without importing application settings yet.
env_config = {}

for line in Path(".env").read_text().splitlines():
    line = line.strip()

    if not line or line.startswith("#") or "=" not in line:
        continue

    key, value = line.split("=", 1)
    env_config[key.strip()] = value.strip().strip('"').strip("'")

if "DATABASE_URL" not in env_config:
    raise RuntimeError("DATABASE_URL is missing from .env")

# Override the URL before importing the application's database engine.
test_url = make_url(env_config["DATABASE_URL"]).set(
    database="agentguard_test"
)
os.environ["DATABASE_URL"] = test_url.render_as_string(
    hide_password=False
)

from backend.app.database.connection import engine
from backend.app.models.agent import Agent

# Fail immediately if pytest connects to the wrong database.
if engine.url.database != "agentguard_test":
    raise RuntimeError(
        f"Unsafe test database: {engine.url.database}"
    )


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
