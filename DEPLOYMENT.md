# Deployment

## Shared database (HQ and Driver app)

The **HQ app** ([App.py](App.py)) and **Driver app** ([driverapp.py](driverapp.py)) must use the **same database** for missions and driver status to stay in sync.

- **Local (same machine):** Both apps use the same project folder, so they share `titan.db` (SQLite) by default. When a driver accepts or starts a mission, the server sees it immediately.
- **Different hosts (e.g. HQ on a server, drivers on tablets):** Set **`DATABASE_URL`** so both apps connect to the same PostgreSQL instance. If you don’t, each app will use its own SQLite file and they will **not** see each other’s missions or status.

Example (PostgreSQL):

```bash
export DATABASE_URL="postgresql://user:password@host:5432/dbname"
streamlit run App.py          # HQ
streamlit run driverapp.py    # Driver (from another machine, same DATABASE_URL)
```

Set `DATABASE_URL` in your environment or in Streamlit secrets (e.g. `.streamlit/secrets.toml`) so both HQ and driver instances use it.
