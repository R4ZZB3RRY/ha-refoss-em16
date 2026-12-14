"""HTTP client for the legacy EM16 /config API.

refoss_ha posts with aiohttp's ``json=`` argument. That writes spaced JSON
(``": "`` and ``", "``), ``Accept`` and ``Accept-Encoding``, and leaves the
connection keep-alive. Home Assistant's shared session adds the same headers
and reuses sockets. This firmware (the one that answers ``POST /config``)
closes those requests with an empty reply. A compact body, an explicit
Content-Length, no Expect and no Accept-Encoding, and Connection: close on a
new TCP connection is the request that returns GETACK.
"""

from __future__ import annotations

import asyncio
import logging

import aiohttp

from .const import (
    NS_RUNTIME,
    NS_SYSTEM_ALL,
    REQUEST_RETRIES,
    REQUEST_TIMEOUT_SECONDS,
    RETRY_DELAY_SECONDS,
)
from .errors import EM16ConnectionError, EM16ResponseError, describe_exception
from .protocol import (
    ChannelReading,
    SystemInfo,
    build_request,
    electricity_request,
    encode_payload,
    endpoint_for_host,
    normalize_host,
    parse_electricity,
    parse_runtime,
    parse_system_all,
    payload_from_response,
)

_LOGGER = logging.getLogger(__name__)

# Headers aiohttp would otherwise add. Accept-Encoding in particular is not
# in the request this device accepts.
_SKIP_AUTO_HEADERS = frozenset({"Accept", "Accept-Encoding", "User-Agent"})


class EM16Client:
    """Talk to one EM16. Each request opens its own TCP connection."""

    def __init__(self, host: str) -> None:
        """Store the normalized host. The session is created on first use."""
        self._host = normalize_host(host)
        self._url = endpoint_for_host(self._host)
        self._session: aiohttp.ClientSession | None = None

    @property
    def host(self) -> str:
        """Return the host used in request URLs."""
        return self._host

    async def async_close(self) -> None:
        """Close the session. Safe to call more than once."""
        session = self._session
        self._session = None
        if session is not None and not session.closed:
            await session.close()

    async def async_get_system(self) -> SystemInfo:
        """Read Appliance.System.All. The request is signed, like ElectricityX."""
        payload = await self._async_command(NS_SYSTEM_ALL, {})
        try:
            return parse_system_all(payload)
        except ValueError as err:
            raise EM16ResponseError(str(err)) from err

    async def async_get_electricity(self) -> dict[int, ChannelReading]:
        """Read every channel from Appliance.Control.ElectricityX."""
        namespace, body = electricity_request()
        payload = await self._async_command(namespace, body)
        try:
            return parse_electricity(payload)
        except ValueError as err:
            raise EM16ResponseError(str(err)) from err

    async def async_get_signal(self) -> int | None:
        """Read the Wi-Fi signal percentage from Appliance.System.Runtime."""
        payload = await self._async_command(NS_RUNTIME, {})
        return parse_runtime(payload)

    async def _async_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            # force_close drops the socket after every response so a dead
            # keep-alive connection is never reused.
            connector = aiohttp.TCPConnector(force_close=True)
            self._session = aiohttp.ClientSession(
                connector=connector,
                skip_auto_headers=_SKIP_AUTO_HEADERS,
            )
        return self._session

    async def _async_command(
        self, namespace: str, payload: dict[str, object]
    ) -> dict[str, object]:
        """POST one signed command, then retry once if the link drops."""
        attempts = REQUEST_RETRIES + 1
        last_error: EM16ConnectionError | EM16ResponseError | None = None
        for attempt in range(attempts):
            try:
                return await self._async_command_once(namespace, payload)
            except (EM16ConnectionError, EM16ResponseError) as err:
                last_error = err
                if attempt + 1 >= attempts:
                    break
                _LOGGER.debug(
                    "EM16 %s request %s failed (%s); retrying",
                    self._host,
                    namespace,
                    err,
                )
                await asyncio.sleep(RETRY_DELAY_SECONDS)
        assert last_error is not None
        raise last_error

    async def _async_command_once(
        self, namespace: str, payload: dict[str, object]
    ) -> dict[str, object]:
        envelope = build_request(namespace, payload)
        header = envelope["header"]
        if not isinstance(header, dict):
            raise EM16ResponseError("request envelope was not built")
        message_id = str(header["messageId"])
        body = encode_payload(envelope)
        timeout = aiohttp.ClientTimeout(
            total=REQUEST_TIMEOUT_SECONDS,
            connect=REQUEST_TIMEOUT_SECONDS,
            sock_connect=REQUEST_TIMEOUT_SECONDS,
            sock_read=REQUEST_TIMEOUT_SECONDS,
        )
        _LOGGER.debug(
            "POST %s %s (%s bytes, Connection: close)",
            self._url,
            namespace,
            len(body),
        )
        session = await self._async_session()
        try:
            async with session.post(
                self._url,
                data=body,
                headers={
                    "Content-Type": "application/json",
                    "Content-Length": str(len(body)),
                    "Connection": "close",
                },
                skip_auto_headers=_SKIP_AUTO_HEADERS,
                timeout=timeout,
            ) as response:
                if response.status >= 400:
                    raise EM16ConnectionError(
                        f"HTTP {response.status} from {self._host}"
                    )
                try:
                    data = await response.json(content_type=None)
                except (aiohttp.ContentTypeError, ValueError) as err:
                    raise EM16ResponseError("response was not JSON") from err
        except EM16ConnectionError:
            raise
        except EM16ResponseError:
            raise
        except (TimeoutError, aiohttp.ClientError, OSError) as err:
            raise EM16ConnectionError(describe_exception(err)) from err

        try:
            return payload_from_response(data, message_id)
        except ValueError as err:
            raise EM16ResponseError(str(err)) from err
