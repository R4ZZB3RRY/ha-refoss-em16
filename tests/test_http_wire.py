"""The bytes aiohttp writes must match the request this EM16 accepts."""

from __future__ import annotations

import asyncio
import json

import aiohttp


_SYSTEM_BODY = json.dumps(
    {
        "header": {"method": "GETACK"},
        "payload": {
            "all": {
                "system": {
                    "hardware": {
                        "type": "em16",
                        "subType": "us",
                        "version": "3.0.0",
                        "uuid": "25091705642473740701c4e7ae210408",
                        "macAddress": "c4:e7:ae:21:04:08",
                    },
                    "firmware": {"version": "3.1.12", "innerIp": "127.0.0.1"},
                }
            }
        },
    },
    separators=(",", ":"),
).encode()


class _RecordingProtocol(asyncio.Protocol):
    """Collect each TCP read so a split write is visible."""

    def __init__(self, sink: dict) -> None:
        self._sink = sink
        self.chunks: list[bytes] = []
        self.buf = b""

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        self.transport = transport
        self._sink["connections"] += 1

    def data_received(self, data: bytes) -> None:
        self.chunks.append(data)
        self.buf += data
        if b"\r\n\r\n" not in self.buf:
            return
        head, _, rest = self.buf.partition(b"\r\n\r\n")
        length = 0
        for line in head.split(b"\r\n")[1:]:
            name, _, value = line.partition(b":")
            if name.lower() == b"content-length":
                length = int(value.strip())
        if len(rest) < length:
            return
        self._sink["requests"].append(self.buf[: len(head) + 4 + length])
        self._sink["chunk_counts"].append(len(self.chunks))
        response = (
            b"HTTP/1.1 200 OK\r\n"
            b"Content-Type: application/json\r\n"
            b"Content-Length: " + str(len(_SYSTEM_BODY)).encode() + b"\r\n"
            b"Connection: close\r\n"
            b"\r\n" + _SYSTEM_BODY
        )
        self.transport.write(response)  # type: ignore[attr-defined]
        self.transport.close()  # type: ignore[attr-defined]


def test_post_is_one_compact_close_request(em16_client) -> None:
    """Headers and body go out together, with no Expect and no chunked encoding."""

    async def run() -> None:
        sink: dict = {"requests": [], "chunk_counts": [], "connections": 0}
        loop = asyncio.get_running_loop()
        server = await loop.create_server(
            lambda: _RecordingProtocol(sink), "127.0.0.1", 0
        )
        port = server.sockets[0].getsockname()[1]
        client = em16_client.EM16Client(f"127.0.0.1:{port}")
        try:
            info = await client.async_get_system()
            await client.async_get_system()
        finally:
            await client.async_close()
            server.close()
            await server.wait_closed()
        assert info.uuid == "25091705642473740701c4e7ae210408"
        assert sink["connections"] == 2
        assert len(sink["requests"]) == 2
        raw = sink["requests"][0]
        head, _, body = raw.partition(b"\r\n\r\n")
        header_lines = head.decode().split("\r\n")
        assert header_lines[0] == "POST /config HTTP/1.1"
        headers = {
            line.split(":", 1)[0].lower(): line.split(":", 1)[1].strip()
            for line in header_lines[1:]
        }
        assert headers["content-type"] == "application/json"
        assert headers["connection"] == "close"
        assert headers["content-length"] == str(len(body))
        assert "expect" not in headers
        assert "transfer-encoding" not in headers
        assert "accept-encoding" not in headers
        assert "accept" not in headers
        assert b" " not in body
        parsed = json.loads(body)
        assert parsed["header"]["namespace"] == "Appliance.System.All"
        assert parsed["header"]["sign"]
        assert parsed["payload"] == {}
        # aiohttp joins a small non-chunked body onto the header write.
        assert sink["chunk_counts"] == [1, 1]

    asyncio.run(run())


def test_describe_exception_includes_the_cause(errors) -> None:
    cause = ConnectionResetError("connection reset by peer")
    wrapped = errors.EM16ConnectionError("Server disconnected")
    wrapped.__cause__ = cause
    text = errors.describe_exception(wrapped)
    assert "EM16ConnectionError: Server disconnected" in text
    assert "ConnectionResetError: connection reset by peer" in text
