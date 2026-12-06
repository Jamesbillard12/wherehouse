from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI

from app.api.dependencies import Principal, get_current_principal
from app.api.v1.routes import identifiers
from app.application.context import ActorContext
from app.application.identifiers.capabilities import InvalidIdentifierTransition
from app.application.printing import labels
from app.db.session import get_db_session
from app.models import IdentifierMedium


async def test_printing_sends_canonical_qr_with_workspace_scoped_operation(monkeypatch):
    workspace = uuid4()
    actor = ActorContext(user_id=uuid4(), client="user_session", workspace_id=workspace)
    identifier = SimpleNamespace(
        workspace_id=workspace,
        public_id="idn_canonical",
        payload_version=1,
        medium=IdentifierMedium.QR,
    )
    resolve = AsyncMock(return_value=(identifier, None))
    monkeypatch.setattr(labels, "resolve_identifier", resolve)
    printer = AsyncMock()
    printer.submit.return_value = labels.LabelPrintResult("queued", job_id="wherehouse-labels-1")
    operation = uuid4()
    session = object()

    for _ in range(2):
        result = await labels.print_identifier_label(
            session, actor, "idn_canonical", operation, printer
        )
        assert result.job_id == "wherehouse-labels-1"
    resolve.assert_awaited_with(session, actor, "idn_canonical")
    assert printer.submit.await_args_list[0] == printer.submit.await_args_list[1]
    assert printer.submit.await_args.args[1] == "wherehouse://identify/v1/idn_canonical"

    identifier.medium = IdentifierMedium.NFC
    with pytest.raises(InvalidIdentifierTransition):
        await labels.print_identifier_label(session, actor, "idn_canonical", operation, printer)
    assert printer.submit.await_count == 2


async def test_paired_device_cannot_print_in_another_workspace(monkeypatch):
    app = FastAPI()
    app.include_router(identifiers.router, prefix="/api/v1")
    workspace = uuid4()
    principal = Principal(SimpleNamespace(id=uuid4()), "device", device_workspace_id=workspace)
    app.dependency_overrides[get_current_principal] = lambda: principal
    app.dependency_overrides[get_db_session] = lambda: SimpleNamespace(
        scalar=AsyncMock(return_value=SimpleNamespace())
    )
    print_label = AsyncMock(
        return_value=labels.LabelPrintResult("offline", devices=("Brother QL-820NWB",))
    )
    monkeypatch.setattr(identifiers, "print_identifier_label", print_label)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        body = {"operation_id": str(uuid4())}
        path = f"/api/v1/workspaces/{uuid4()}/identifiers/idn_canonical/print"
        assert (await client.post(path, json=body)).status_code == 403
        print_label.assert_not_awaited()

        path = f"/api/v1/workspaces/{workspace}/identifiers/idn_canonical/print"
        response = await client.post(path, json=body)
        assert response.status_code == 200
        assert response.json()["status"] == "offline"
        assert response.json()["devices"] == ["Brother QL-820NWB"]
        assert print_label.await_args.args[1].workspace_id == workspace
