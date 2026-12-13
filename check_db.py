from pathlib import Path
from sqlalchemy.engine import make_url

config = {}

for line in Path(".env").read_text().splitlines():
    line = line.strip()

    if not line or line.startswith("#") or "=" not in line:
        continue

    key, value = line.split("=", 1)
    config[key.strip()] = value.strip().strip('"').strip("'")

postgres_db = config.get("POSTGRES_DB", "")
database_url = make_url(config["DATABASE_URL"])

print("POSTGRES_DB:", postgres_db)
print("DATABASE_URL database:", database_url.database)
print("Same database:", postgres_db == database_url.database)
