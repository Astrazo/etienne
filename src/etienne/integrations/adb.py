"""Launch Android TV apps over a reusable ADB connection."""

import asyncio
from shlex import quote

from adb_shell.adb_device_async import AdbDeviceTcpAsync
from adb_shell.auth.sign_pythonrsa import PythonRSASigner
from adb_shell.exceptions import (
    AdbConnectionError,
    AdbTimeoutError,
    DeviceAuthError,
    InvalidResponseError,
    TcpTimeoutException,
)

CONNECTION_ERRORS = (
    OSError,
    AdbConnectionError,
    AdbTimeoutError,
    DeviceAuthError,
    InvalidResponseError,
    TcpTimeoutException,
)


class AdbClient:
    def __init__(self, host: str, port: int):
        self._device = AdbDeviceTcpAsync(host, port=port, default_transport_timeout_s=5)
        self._signer = PythonRSASigner.FromRSAKeyPath(".adb/adbkey")
        self._launch_lock = asyncio.Lock()

    async def connect(self) -> None:
        """Connect using the configured key when there is no active connection."""
        if self._device.available:
            return

        try:
            connected = await self._device.connect(
                rsa_keys=[self._signer], auth_timeout_s=5, read_timeout_s=5
            )
        except CONNECTION_ERRORS as error:
            await self.close()
            raise ConnectionError("Could not connect to the TV over ADB") from error
        if not connected:
            await self.close()
            raise ConnectionError("Could not connect to the TV over ADB")

    async def open_app(self, package: str) -> None:
        """Start the installed package's Android TV launcher activity."""

        # Build the command
        launcher_intent = (
            "-a android.intent.action.MAIN -c android.intent.category.LEANBACK_LAUNCHER"
        )
        resolve_command = f"cmd package resolve-activity --brief {launcher_intent} -p {quote(package)}"

        # Keep launch requests from racing a reconnect on the same TV.
        async with self._launch_lock:
            for attempt in range(2):
                await self.connect()
                try:
                    # Resolve the launcher first so Activity Manager can start it explicitly.
                    resolution = await self._device.shell(resolve_command, timeout_s=5)
                    lines = resolution.strip().splitlines()
                    if not lines or not lines[-1].startswith(f"{package}/"):
                        raise RuntimeError(
                            f"No Android TV launcher activity found for {package}"
                        )
                    component = lines[-1]

                    # Launch the resolved component and wait for Android's result.
                    launch_command = (
                        f"am start -W {launcher_intent} -n {quote(component)}"
                    )
                    result = await self._device.shell(launch_command, timeout_s=10)
                    if "Status: ok" not in result.splitlines():
                        raise RuntimeError(
                            f"Android could not launch {package}: {result.strip()}"
                        )

                    # Dismiss the screensaver, which can stay in front of an app
                    # even after Android reports a successful launch.
                    await self._device.shell("input keyevent KEYCODE_WAKEUP", timeout_s=5)
                except CONNECTION_ERRORS as error:
                    # The TV may drop its ADB connection while asleep.
                    await self.close()
                    if attempt == 1:
                        raise ConnectionError("Lost the TV's ADB connection") from error
                else:
                    return

    async def close(self) -> None:
        await self._device.close()
