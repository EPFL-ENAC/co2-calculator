"""The API refuses clients that the load balancer marks as outside (#3196)."""

import pytest
from fastapi import FastAPI, WebSocket
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.core.client_network import ClientNetworkMiddleware

# An example name: the real one is a Helm value of the institution.
HEADER = "X-Example-Internal"


def _client(internal_header: str = HEADER) -> TestClient:
    app = FastAPI()
    app.add_middleware(ClientNetworkMiddleware, internal_header=internal_header)

    @app.get("/v1/units")
    def units() -> dict:
        return {"ok": True}

    @app.get("/healthz")
    def healthz() -> dict:
        return {"ok": True}

    @app.websocket("/ws")
    async def ws(websocket: WebSocket) -> None:
        await websocket.accept()
        await websocket.close()

    return TestClient(app)


@pytest.mark.parametrize("value", ["TRUE", "true", " True "])
def test_inside_client_reaches_the_api(value: str) -> None:
    response = _client().get("/v1/units", headers={HEADER: value})
    assert response.status_code == 200


@pytest.mark.parametrize("value", ["FALSE", "false", "maybe", "TRUE, FALSE"])
def test_outside_client_gets_403(value: str) -> None:
    response = _client().get("/v1/units", headers={HEADER: value})
    assert response.status_code == 403
    assert response.json() == {"detail": "Client network not allowed"}


def test_two_headers_are_refused() -> None:
    # A load balancer that appends to a client header must not let it in.
    headers = [(HEADER, "TRUE"), (HEADER, "TRUE")]
    assert _client().get("/v1/units", headers=headers).status_code == 403


def test_header_name_case_does_not_matter() -> None:
    response = _client().get("/v1/units", headers={HEADER.lower(): "FALSE"})
    assert response.status_code == 403


def test_no_header_is_a_direct_call() -> None:
    # The kubelet and the other pods do not pass the load balancer.
    assert _client().get("/healthz").status_code == 200
    assert _client().get("/v1/units").status_code == 200
    # nginx reads an empty value as no header: the API does the same.
    assert _client().get("/v1/units", headers={HEADER: ""}).status_code == 200


def test_outside_client_does_not_reach_a_probe() -> None:
    response = _client().get("/healthz", headers={HEADER: "FALSE"})
    assert response.status_code == 403


def test_empty_name_turns_the_check_off() -> None:
    response = _client("").get("/v1/units", headers={HEADER: "FALSE"})
    assert response.status_code == 200


def test_outside_client_cannot_open_a_websocket() -> None:
    with pytest.raises(WebSocketDisconnect) as refused:
        with _client().websocket_connect("/ws", headers={HEADER: "FALSE"}):
            pass
    assert refused.value.code == 1008


def test_inside_client_opens_a_websocket() -> None:
    with _client().websocket_connect("/ws", headers={HEADER: "TRUE"}):
        pass
