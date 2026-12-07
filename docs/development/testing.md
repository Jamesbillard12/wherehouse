# Testing

Run the narrowest relevant tests while iterating, then backend tests/Ruff and client tests/type checks
for affected packages. Business rules belong in application/domain tests; routes and components test
adapter behavior; critical workflows need integration and physical-device evidence.

For MVP validation, use the [release checklist](../product/mvp-release-checklist.md). A compiling
component or existing endpoint is not evidence of end-to-end, physical, or release validation.


### Transfer integration tests

Use a disposable PostgreSQL database. From `backend/`, run the migrations and pass the same
async PostgreSQL URL to the opt-in integration suite:

```sh
DATABASE_URL="$TRANSFER_TEST_DATABASE_URL" uv run alembic upgrade head
WHEREHOUSE_TEST_TRANSFERS_DB="$TRANSFER_TEST_DATABASE_URL" uv run pytest tests/test_inventory_transfers_postgres.py
```

The suite writes synthetic workspace data and checks the REST routes, rollback after a partial
write, and replay behavior. Run it against a fresh test database or container.
