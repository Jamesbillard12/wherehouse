from dataclasses import asdict, dataclass
from typing import Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Area,
    Checkout,
    Container,
    ContainerPlacement,
    ContainerRelationship,
    Item,
    ItemPlacement,
    Zone,
)


class TransferConflict(Exception):
    pass


@dataclass(frozen=True)
class Location:
    kind: Literal["area", "zone", "container"]
    id: UUID

    def snapshot(self, label: str) -> dict:
        return {"kind": self.kind, "id": str(self.id), "label": label}

    @classmethod
    def from_snapshot(cls, snapshot: dict) -> "Location":
        return cls(snapshot["kind"], UUID(snapshot["id"]))


@dataclass(frozen=True)
class Entry:
    kind: Literal["item", "container"]
    id: UUID

    def snapshot(self, name: str, code: str) -> dict:
        return {**asdict(self), "id": str(self.id), "name": name, "code": code}

    def describe(self, subject: Item | Container) -> dict:
        snapshot = self.snapshot(subject.name, subject.code)
        if isinstance(subject, Item):
            snapshot["quantity"] = str(subject.quantity) if subject.quantity is not None else None
            snapshot["unit"] = subject.unit
        return snapshot


@dataclass
class TransferInventory:
    areas: dict[UUID, Area]
    zones: dict[UUID, Zone]
    containers: dict[UUID, Container]
    nesting: dict[UUID, ContainerPlacement]
    items: dict[UUID, Item]
    placements: dict[UUID, ItemPlacement]
    checked_out: set[UUID]

    @classmethod
    async def load(cls, session: AsyncSession, workspace_id: UUID) -> "TransferInventory":
        areas = {
            row.id: row
            for row in await session.scalars(
                select(Area)
                .where(Area.workspace_id == workspace_id)
                .order_by(Area.id)
                .with_for_update()
            )
        }
        zones = {
            row.id: row
            for row in await session.scalars(
                select(Zone).where(Zone.area_id.in_(areas)).order_by(Zone.id).with_for_update()
            )
        }
        containers = {
            row.id: row
            for row in await session.scalars(
                select(Container)
                .where(Container.area_id.in_(areas))
                .order_by(Container.id)
                .with_for_update()
            )
        }
        nesting = {
            row.container_id: row
            for row in await session.scalars(
                select(ContainerPlacement)
                .where(ContainerPlacement.container_id.in_(containers))
                .order_by(ContainerPlacement.container_id)
                .with_for_update()
            )
        }
        items = {
            row.id: row
            for row in await session.scalars(
                select(Item)
                .where(Item.workspace_id == workspace_id)
                .order_by(Item.id)
                .with_for_update()
            )
        }
        placements = {
            row.item_id: row
            for row in await session.scalars(
                select(ItemPlacement)
                .where(ItemPlacement.item_id.in_(items))
                .order_by(ItemPlacement.item_id)
                .with_for_update()
            )
        }
        checked_out = set(
            await session.scalars(
                select(Checkout.item_id).where(
                    Checkout.item_id.in_(items), Checkout.returned_at.is_(None)
                )
            )
        )
        return cls(areas, zones, containers, nesting, items, placements, checked_out)

    def ancestors(self, container_id: UUID) -> list[UUID]:
        path = []
        seen = set()
        while True:
            if container_id in seen or container_id not in self.containers:
                raise TransferConflict("The container hierarchy is invalid")
            path.append(container_id)
            seen.add(container_id)
            placement = self.nesting.get(container_id)
            if placement is None:
                return path
            container_id = placement.parent_container_id

    def coordinates(self, location: Location) -> tuple[UUID, UUID | None]:
        if location.kind == "area" and location.id in self.areas:
            return location.id, None
        if location.kind == "zone" and location.id in self.zones:
            return self.zones[location.id].area_id, location.id
        if location.kind == "container":
            container = self.containers.get(location.id)
            if container and not container.is_archived:
                return container.area_id, container.zone_id
        raise TransferConflict("A transfer location is no longer available in this workspace")

    def label(self, location: Location) -> str:
        area_id, zone_id = self.coordinates(location)
        names = [self.areas[area_id].name]
        if zone_id:
            if zone_id not in self.zones or self.zones[zone_id].area_id != area_id:
                raise TransferConflict("The location hierarchy is invalid")
            names.append(self.zones[zone_id].name)
        if location.kind == "container":
            path = [self.containers[ancestor] for ancestor in self.ancestors(location.id)]
            if any(
                container.is_archived
                or (container.area_id, container.zone_id) != (area_id, zone_id)
                for container in path
            ):
                raise TransferConflict("The container hierarchy is invalid")
            names.extend(container.name for container in reversed(path))
        return " > ".join(names)

    def immediate_location(self, entry: Entry) -> Location | None:
        if entry.kind == "container":
            container = self.containers.get(entry.id)
            if container is None:
                return None
            placement = self.nesting.get(entry.id)
            if placement:
                return Location("container", placement.parent_container_id)
            if container.zone_id:
                return Location("zone", container.zone_id)
            return Location("area", container.area_id)
        placement = self.placements.get(entry.id)
        if placement:
            if placement.container_id:
                return Location("container", placement.container_id)
            if placement.zone_id:
                return Location("zone", placement.zone_id)
            if placement.area_id:
                return Location("area", placement.area_id)
        return None

    def selected_contents(
        self, source: Location, destination: Location, entries: list[Entry]
    ) -> list[dict]:
        if source == destination:
            raise TransferConflict("Choose different source and destination locations")
        self.label(source)
        self.label(destination)
        if destination.kind == "container" and self.containers[destination.id].is_out_of_space:
            raise TransferConflict("The destination container is marked full")

        destination_ancestors = (
            self.ancestors(destination.id) if destination.kind == "container" else []
        )
        contents = []
        for entry in entries:
            subject = (
                self.items.get(entry.id) if entry.kind == "item" else self.containers.get(entry.id)
            )
            if subject is None or subject.is_archived or self.immediate_location(entry) != source:
                raise TransferConflict("Selected inventory is no longer at the source location")
            if entry.kind == "item" and entry.id in self.checked_out:
                raise TransferConflict("Return checked-out items before transferring them")
            if entry.kind == "container":
                if not self.containers[entry.id].is_movable:
                    raise TransferConflict("A selected container is marked immovable")
                if entry.id in destination_ancestors:
                    raise TransferConflict(
                        "Moving a container into itself or a descendant would create a cycle"
                    )
            contents.append(entry.describe(subject))
        return contents

    def container_subtree(self, roots: set[UUID]) -> set[UUID]:
        children: dict[UUID, list[UUID]] = {}
        for child, placement in self.nesting.items():
            children.setdefault(placement.parent_container_id, []).append(child)
        subtree = set(roots)
        remaining = list(roots)
        while remaining:
            parent = remaining.pop()
            for child in children.get(parent, []):
                if child in subtree:
                    raise TransferConflict("The selected container hierarchy is invalid")
                subtree.add(child)
                remaining.append(child)
        return subtree

    async def relocate(
        self, session: AsyncSession, source: Location, destination: Location, entries: list[Entry]
    ) -> list[dict]:
        area_id, zone_id = self.coordinates(destination)
        parent_id = destination.id if destination.kind == "container" else None
        roots = {entry.id for entry in entries if entry.kind == "container"}
        subtree = self.container_subtree(roots)
        carried = [Entry("container", key) for key in sorted(subtree - roots)]
        for item_id, placement in self.placements.items():
            if placement.container_id in subtree and not self.items[item_id].is_archived:
                if item_id in self.checked_out:
                    raise TransferConflict(
                        "Return checked-out items in selected containers before transferring them"
                    )
                carried.append(Entry("item", item_id))

        before = {}
        for entry in carried:
            origin = self.immediate_location(entry)
            assert origin is not None
            before[entry] = self.label(origin)
        for key in subtree:
            container = self.containers[key]
            if not container.is_movable:
                raise TransferConflict("A nested container is marked immovable")
            if (container.area_id, container.zone_id) != self.coordinates(source):
                raise TransferConflict("A selected container has inconsistent descendants")
        for key in subtree:
            self.containers[key].area_id = area_id
            self.containers[key].zone_id = zone_id

        for key in sorted(roots):
            placement = self.nesting.get(key)
            if parent_id:
                if placement is None:
                    placement = ContainerPlacement(container_id=key)
                    session.add(placement)
                    self.nesting[key] = placement
                placement.parent_container_id = parent_id
                placement.relationship_type = ContainerRelationship.IN
                placement.position = None
            elif placement is not None:
                await session.delete(placement)
                del self.nesting[key]

        for entry in entries:
            if entry.kind == "item":
                placement = self.placements[entry.id]
                placement.area_id = area_id if destination.kind == "area" else None
                placement.zone_id = zone_id if destination.kind == "zone" else None
                placement.container_id = parent_id
                placement.relationship_type = ContainerRelationship.IN if parent_id else None

        snapshots = []
        for entry in carried:
            subject = self.items[entry.id] if entry.kind == "item" else self.containers[entry.id]
            target = self.immediate_location(entry)
            assert target is not None
            snapshots.append(
                {
                    **entry.describe(subject),
                    "source_label": before[entry],
                    "destination_label": self.label(target),
                }
            )
        return snapshots
