"""HTTP client for the legacy EM16 /config API."""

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
from .errors import EM16ConnectionError, EM16ResponseError
from .protocol import (
    ChannelReading,
    SystemInfo,
    build_request,
    electricity_request,
    endpoint_for_host,
    normalize_host,
    parse_electricity,
    parse_runtime,
    parse_system_all,
    payload_from_response,
)

_LOGGER = logging.getLogger(__name__)


class EM16Client:
    """Talk to one EM16 using Home Assistant's shared aiohttp session."""

    def __init__(self, session: aiohttp.ClientSession, host: str) -> None:
        """Store the session and the normalized host. The session is not closed."""
        self._session = session
        self._host = normalize_host(host)
        self._url = endpoint_for_host(self._host)

    @property
    def host(self) -> str:
        """Return the host used in request URLs."""
        return self._host

    async def async_get_system(self) -> SystemInfo:
        """Read Appliance.System.All."""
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
        timeout = aiohttp.ClientTimeout(total=REQUEST_TIMEOUT_SECONDS)
        try:
            async with self._session.post(
                self._url,
                json=envelope,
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
        except (TimeoutError, aiohttp.ClientError) as err:
            raise EM16ConnectionError(str(err) or err.__class__.__name__) from err

        try:
            return payload_from_response(data, message_id)
        except ValueError as err:
            raise EM16ResponseError(str(err)) from err
