"""Run with WHEREHOUSE_TEST_TRANSFERS_DB pointing to a disposable, migrated database."""

import asyncio
import os
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.api.dependencies import Principal, get_current_principal
from app.db.session import get_db_session
from app.main import app
from app.models import (
    Area,
    Container,
    ContainerPlacement,
    ContainerRelationship,
    ContainerType,
    Item,
    ItemPlacement,
    User,
    Workspace,
    WorkspaceMembership,
    WorkspaceRole,
)

DATABASE_URL = os.environ.get("WHEREHOUSE_TEST_TRANSFERS_DB")
pytestmark = pytest.mark.skipif(
    not DATABASE_URL, reason="A disposable PostgreSQL test database is required"
)


@pytest.fixture
async def db(monkeypatch):
    engine = create_async_engine(DATABASE_URL)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    owner, borrower, workspace, other = [uuid4() for _ in range(4)]
    source, destination, outside, container, nested, item, carried = [uuid4() for _ in range(7)]
    async with sessions.begin() as session:
        session.add_all(
            [
                Workspace(id=workspace, name="Home"),
                Workspace(id=other, name="Other"),
                User(id=owner, email=f"{owner}@example.com", display_name="Owner"),
                User(id=borrower, email=f"{borrower}@example.com", display_name="Borrower"),
            ]
        )
        await session.flush()
        session.add_all(
            [
                WorkspaceMembership(
                    workspace_id=workspace, user_id=owner, role=WorkspaceRole.OWNER
                ),
                WorkspaceMembership(
                    workspace_id=workspace, user_id=borrower, role=WorkspaceRole.BORROWER
                ),
                WorkspaceMembership(workspace_id=other, user_id=owner, role=WorkspaceRole.OWNER),
                Area(id=source, workspace_id=workspace, name="Garage"),
                Area(id=destination, workspace_id=workspace, name="Trailer"),
                Area(id=outside, workspace_id=other, name="Elsewhere"),
                Item(id=item, workspace_id=workspace, name="Drill", code=f"ITM-{item}"),
                Item(id=carried, workspace_id=workspace, name="Saw", code=f"ITM-{carried}"),
            ]
        )
        await session.flush()
        session.add_all(
            [
                Container(
                    id=container,
                    area_id=source,
                    name="Crate",
                    code=f"BIN-{container}",
                    container_type=ContainerType.BIN,
                ),
                Container(
                    id=nested,
                    area_id=source,
                    name="Tray",
                    code=f"BIN-{nested}",
                    container_type=ContainerType.BIN,
                ),
            ]
        )
        await session.flush()
        session.add_all(
            [
                ItemPlacement(item_id=item, area_id=source),
                ItemPlacement(item_id=carried, container_id=nested),
                ContainerPlacement(
                    container_id=nested,
                    parent_container_id=container,
                    relationship_type=ContainerRelationship.IN,
                ),
            ]
        )

    async def dependency():
        async with sessions() as session:
            yield session

    events = AsyncMock()
    monkeypatch.setattr("app.api.v1.routes.transfers.realtime_hub.publish", events)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        app.dependency_overrides[get_db_session] = dependency
        app.dependency_overrides[get_current_principal] = lambda: Principal(
            SimpleNamespace(id=owner), "user_session"
        )
        try:
            yield SimpleNamespace(
                sessions=sessions,
                client=client,
                route=f"/api/v1/workspaces/{workspace}/transfers",
                other_route=f"/api/v1/workspaces/{other}/transfers",
                borrower=borrower,
                source=source,
                destination=destination,
                outside=outside,
                container=container,
                nested=nested,
                item=item,
                carried=carried,
                events=events,
            )
        finally:
            app.dependency_overrides.pop(get_db_session)
            app.dependency_overrides.pop(get_current_principal)
            await engine.dispose()


def draft(db, *, destination=None, kind="area"):
    return {
        "operation_id": str(uuid4()),
        "source": {"kind": "area", "id": str(db.source)},
        "destination": {"kind": kind, "id": str(destination or db.destination)},
        "entries": [
            {"kind": "container", "id": str(db.container)},
            {"kind": "item", "id": str(db.item)},
        ],
        "notes": "Weekend trip",
    }


async def placement(db):
    async with db.sessions() as session:
        direct = await session.scalar(select(ItemPlacement).where(ItemPlacement.item_id == db.item))
        carried = await session.scalar(
            select(ItemPlacement).where(ItemPlacement.item_id == db.carried)
        )
        nested = await session.get(Container, db.nested)
        return direct.area_id, carried.container_id, nested.area_id


async def test_create_edit_complete_history_and_idempotent_retry(db):
    payload = draft(db)
    created = await db.client.post(db.route, json=payload)
    assert created.status_code == 201, created.text
    record = created.json()
    url = f"{db.route}/{record['id']}"
    assert (await db.client.post(db.route, json=payload)).json()["id"] == record["id"]
    assert (await db.client.get(f"{db.other_route}/{record['id']}")).status_code == 404
    assert await placement(db) == (db.source, db.nested, db.source)

    first = await db.client.put(
        url, json={**payload, "entries": payload["entries"][:1], "revision": 1}
    )
    assert first.status_code == 200, first.text
    edited = await db.client.put(url, json={**payload, "revision": 2})
    assert edited.status_code == 200, edited.text
    assert (await db.client.post(f"{url}/complete", json={"revision": 1})).status_code == 409
    completed = await db.client.post(f"{url}/complete", json={"revision": 3})
    assert completed.status_code == 200, completed.text
    assert completed.json()["closed_by"]["name"] == "Owner"
    assert completed.json()["carried_contents"][1]["destination_label"] == "Trailer > Crate > Tray"
    assert await placement(db) == (db.destination, db.nested, db.destination)
    assert (
        await db.client.post(f"{url}/complete", json={"revision": 3})
    ).json() == completed.json()
    assert len((await db.client.get(db.route, params={"status": "completed"})).json()) == 1
    assert [call.kwargs["event_type"] for call in db.events.await_args_list] == [
        "transfer.created",
        "transfer.updated",
        "transfer.updated",
        "transfer.completed",
        "inventory.changed",
    ]


async def test_cancel_permissions_cycles_and_cross_workspace_destination(db):
    for target, kind in ((db.outside, "area"), (db.nested, "container")):
        assert (
            await db.client.post(db.route, json=draft(db, destination=target, kind=kind))
        ).status_code == 409
    created = (await db.client.post(db.route, json=draft(db))).json()
    url = f"{db.route}/{created['id']}"
    assert (await db.client.post(f"{url}/cancel", json={"revision": 1})).json()[
        "status"
    ] == "cancelled"
    assert (await db.client.post(f"{url}/complete", json={"revision": 1})).status_code == 409
    assert await placement(db) == (db.source, db.nested, db.source)
    app.dependency_overrides[get_current_principal] = lambda: Principal(
        SimpleNamespace(id=db.borrower), "user_session"
    )
    assert (await db.client.get(db.route)).status_code == 403


async def test_transaction_failure_leaves_every_placement_unchanged(db, monkeypatch):
    from app.application.transfers.inventory import TransferInventory

    created = (await db.client.post(db.route, json=draft(db))).json()
    apply = TransferInventory.relocate

    async def fail_after_flush(inventory, session, *args):
        await apply(inventory, session, *args)
        await session.flush()
        raise RuntimeError("simulated persistence failure")

    monkeypatch.setattr(TransferInventory, "relocate", fail_after_flush)
    with pytest.raises(RuntimeError, match="simulated persistence failure"):
        await db.client.post(f"{db.route}/{created['id']}/complete", json={"revision": 1})
    assert await placement(db) == (db.source, db.nested, db.source)
    assert (await db.client.get(f"{db.route}/{created['id']}")).json()["status"] == "pending"
    assert [call.kwargs["event_type"] for call in db.events.await_args_list] == ["transfer.created"]


async def test_concurrent_completion_and_cancellation_have_one_winner(db):
    created = (await db.client.post(db.route, json=draft(db))).json()
    url = f"{db.route}/{created['id']}"
    completions = await asyncio.gather(
        db.client.post(f"{url}/complete", json={"revision": 1}),
        db.client.post(f"{url}/cancel", json={"revision": 1}),
    )
    assert sorted(response.status_code for response in completions) == [200, 409]
    persisted = (await db.client.get(url)).json()
    if persisted["status"] == "completed":
        assert await placement(db) == (db.destination, db.nested, db.destination)
    else:
        assert persisted["status"] == "cancelled"
        assert await placement(db) == (db.source, db.nested, db.source)
    assert (
        sum(
            call.kwargs["event_type"] in {"transfer.completed", "transfer.cancelled"}
            for call in db.events.await_args_list
        )
        == 1
    )
