import os
from pathlib import Path

from sqlalchemy.engine import make_url

config = {}

for line in Path(".env").read_text().splitlines():
    line = line.strip()
    if not line or line.startswith("#") or "=" not in line:
        continue

    key, value = line.split("=", 1)
    config[key.strip()] = value.strip().strip('"').strip("'")

url = make_url(config["DATABASE_URL"]).set(database="agentguard_test")

os.environ["DATABASE_URL"] = url.render_as_string(hide_password=False)

from alembic.config import Config
from alembic import command

alembic_cfg = Config("alembic.ini")
command.upgrade(alembic_cfg, "head")

print("Test database migrations completed.")
