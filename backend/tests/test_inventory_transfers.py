from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.application.context import ActorContext
from app.application.transfers.capabilities import TransferAccessDenied, TransferService
from app.application.transfers.inventory import Entry, Location, TransferConflict, TransferInventory
from app.models import Area, Container, ContainerPlacement, Item, ItemPlacement, WorkspaceRole


def inventory():
    source, destination, outer, inner, item = [uuid4() for _ in range(5)]
    snapshot = TransferInventory(
        areas={
            source: Area(id=source, name="Garage"),
            destination: Area(id=destination, name="Trailer"),
        },
        zones={},
        containers={
            outer: Container(
                id=outer,
                area_id=source,
                name="Crate",
                code="BIN-1",
                is_movable=True,
                is_archived=False,
            ),
            inner: Container(
                id=inner,
                area_id=source,
                name="Tray",
                code="BIN-2",
                is_movable=True,
                is_archived=False,
            ),
        },
        nesting={inner: ContainerPlacement(container_id=inner, parent_container_id=outer)},
        items={item: Item(id=item, name="Drill", code="ITM-1", is_archived=False)},
        placements={item: ItemPlacement(item_id=item, container_id=inner)},
        checked_out=set(),
    )
    return snapshot, source, destination, outer, inner, item


async def test_container_transfer_carries_nested_inventory_and_records_before_after_paths():
    snapshot, source, destination, outer, inner, item = inventory()
    origin = Location("area", source)
    target = Location("area", destination)
    entries = [Entry("container", outer)]
    assert snapshot.selected_contents(origin, target, entries)[0]["name"] == "Crate"
    assert snapshot.containers[inner].area_id == source

    carried = await snapshot.relocate(SimpleNamespace(), origin, target, entries)
    assert snapshot.containers[inner].area_id == destination
    assert snapshot.placements[item].container_id == inner
    assert snapshot.nesting[inner].parent_container_id == outer
    assert carried[1]["source_label"] == "Garage > Crate > Tray"
    assert carried[1]["destination_label"] == "Trailer > Crate > Tray"


def test_rejects_cycle_stale_inventory_and_foreign_location():
    snapshot, source, destination, outer, inner, item = inventory()
    with pytest.raises(TransferConflict, match="cycle"):
        snapshot.selected_contents(
            Location("area", source), Location("container", inner), [Entry("container", outer)]
        )
    with pytest.raises(TransferConflict, match="no longer at"):
        snapshot.selected_contents(
            Location("area", source), Location("area", destination), [Entry("item", item)]
        )
    with pytest.raises(TransferConflict, match="no longer available"):
        snapshot.selected_contents(Location("area", source), Location("area", uuid4()), [])


async def test_refuses_to_move_a_container_with_a_checked_out_item():
    snapshot, source, destination, outer, _, item = inventory()
    snapshot.checked_out.add(item)

    with pytest.raises(TransferConflict, match="checked-out"):
        await snapshot.relocate(
            SimpleNamespace(),
            Location("area", source),
            Location("area", destination),
            [Entry("container", outer)],
        )
    assert snapshot.containers[outer].area_id == source


async def test_permissions_reject_other_workspaces_and_borrowers():
    workspace = uuid4()
    session = SimpleNamespace(scalar=AsyncMock(return_value=WorkspaceRole.BORROWER))
    foreign = TransferService(
        session, ActorContext(uuid4(), "device", workspace_id=uuid4()), workspace, AsyncMock()
    )
    with pytest.raises(TransferAccessDenied):
        await foreign.list("pending")
    session.scalar.assert_not_awaited()

    borrower = TransferService(
        session,
        ActorContext(uuid4(), "user_session", workspace_id=workspace),
        workspace,
        AsyncMock(),
    )
    with pytest.raises(TransferAccessDenied):
        await borrower.list("pending")


async def test_completion_rolls_back_on_persistence_failure_without_publishing(monkeypatch):
    snapshot, source, destination, outer, _, _ = inventory()
    workspace, owner, transfer_id = uuid4(), uuid4(), uuid4()
    actor = ActorContext(owner, "user_session", workspace_id=workspace)
    transfer = SimpleNamespace(
        id=transfer_id,
        status="pending",
        revision=2,
        source=Location("area", source).snapshot("Garage"),
        destination=Location("area", destination).snapshot("Trailer"),
        contents=[Entry("container", outer).snapshot("Crate", "BIN-1")],
    )
    session = SimpleNamespace(
        scalar=AsyncMock(side_effect=[WorkspaceRole.OWNER, workspace, transfer]),
        get=AsyncMock(return_value=SimpleNamespace(id=owner, display_name="Alex")),
        flush=AsyncMock(side_effect=RuntimeError("write failed")),
        rollback=AsyncMock(),
        commit=AsyncMock(),
    )
    events = SimpleNamespace(publish=AsyncMock())
    monkeypatch.setattr(TransferInventory, "load", AsyncMock(return_value=snapshot))

    with pytest.raises(RuntimeError, match="write failed"):
        await TransferService(session, actor, workspace, events).close(transfer_id, 2, "completed")
    session.rollback.assert_awaited_once()
    session.commit.assert_not_called()
    events.publish.assert_not_called()
