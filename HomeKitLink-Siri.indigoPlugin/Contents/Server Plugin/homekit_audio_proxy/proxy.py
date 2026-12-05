"""Async AudioProxy that manages the subprocess."""

from __future__ import annotations

import asyncio
import logging
import os
import sys

from ._worker import SRTP_OPUS_CLOCK_RATE, VIEWER_GONE_EXIT

_LOGGER = logging.getLogger(__name__)


class AudioProxy:
    """
    Proxy that converts FFmpeg's Opus RTP timestamps for HomeKit.

    Runs as a subprocess to keep crypto work off the caller's event loop.
    """

    def __init__(
        self,
        dest_addr: str,
        dest_port: int,
        srtp_key_b64: str,
        target_clock_rate: int,
        python_path: str | None = None,
        talkback: dict | None = None,
    ) -> None:
        """Initialize the audio proxy.

        Args:
            python_path: Path to the Python interpreter to use for the
                subprocess. Defaults to sys.executable. Indigo and other
                embedded hosts should pass the real Python 3 path here
                (e.g. sys.prefix + "/bin/python3").
        """
        self._dest_addr = dest_addr
        self._dest_port = dest_port
        self._srtp_key_b64 = srtp_key_b64
        self._target_clock_rate = target_clock_rate
        self._python_path = python_path or sys.executable
        talkback = dict(talkback) if talkback else None
        ## An object that lives as long as this proxy (HomeKitLink's AirPlay talk stream): closed in async_stop
        self._talk_owner = talkback.pop("_owner", None) if talkback else None
        self._talkback = talkback  ## two-way audio target (camera speaker), or None
        self._process: asyncio.subprocess.Process | None = None
        self._stderr_task: asyncio.Task[None] | None = None
        self.local_port: int = 0

    @property
    def viewer_gone(self) -> bool:
        """True once the proxy has exited because the viewer stopped sending reports."""
        return self._process is not None and self._process.returncode == VIEWER_GONE_EXIT

    async def async_start(self) -> None:
        """Start the proxy subprocess."""
        python = self._python_path
        # Verify the interpreter exists before spawning
        if not os.path.isfile(python):
            _LOGGER.error(
                "Audio proxy python interpreter not found: %s", python
            )
            return

        _LOGGER.debug(
            "Audio proxy launching subprocess: %s -m homekit_audio_proxy %s %s %s",
            python,
            self._dest_addr,
            self._dest_port,
            self._target_clock_rate,
        )

        self._process = await asyncio.create_subprocess_exec(
            python,
            "-m",
            "homekit_audio_proxy",
            self._dest_addr,
            str(self._dest_port),
            str(self._target_clock_rate),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        # Pass SRTP key via stdin to avoid exposing it in process args
        if self._process.stdin:
            self._process.stdin.write(self._srtp_key_b64.encode() + b"\n")
            # Optional two-way audio target, also via stdin as it carries an API key
            import json as _json
            self._process.stdin.write(
                (_json.dumps(self._talkback) if self._talkback else "").encode() + b"\n")
            await self._process.stdin.drain()
            self._process.stdin.close()

        if self._process.stdout is None:
            _LOGGER.error("Audio proxy subprocess has no stdout")
            await self.async_stop()
            return

        line = await self._process.stdout.readline()
        if not line:
            # Process exited before writing the port — read stderr for details
            stderr_output = b""
            if self._process.stderr:
                stderr_output = await self._process.stderr.read()
            _LOGGER.error(
                "Audio proxy subprocess failed to start: %s",
                stderr_output.decode(errors="replace").strip(),
            )
            await self.async_stop()
            return

        self.local_port = int(line.strip())

        # Log stderr in the background so errors are visible
        if self._process.stderr:
            self._stderr_task = asyncio.create_task(
                self._log_stderr(self._process.stderr)
            )

        _LOGGER.debug(
            "Audio proxy subprocess started (PID %d) on port %d -> %s:%d"
            " (clock %d->%d)",
            self._process.pid,
            self.local_port,
            self._dest_addr,
            self._dest_port,
            SRTP_OPUS_CLOCK_RATE,
            self._target_clock_rate,
        )

    @staticmethod
    async def _log_stderr(stderr: asyncio.StreamReader) -> None:
        """Forward subprocess stderr to logger."""
        while True:
            line = await stderr.readline()
            if not line:
                return
            text = line.decode(errors="replace").rstrip()
            level, _, msg = text.partition(" ")
            if level == "INFO":
                _LOGGER.info("%s", msg)
            elif level == "DEBUG":
                _LOGGER.debug("%s", msg)
            elif level == "WARNING":
                _LOGGER.warning("%s", msg)
            else:
                _LOGGER.warning("Audio proxy: %s", text)

    async def async_stop(self) -> None:
        """Stop the proxy subprocess and wait for port release."""
        if self._process is not None:
            if self._process.returncode is None:
                ## SIGTERM first so the worker can log its two-way audio summary, then kill
                self._process.terminate()
                try:
                    await asyncio.wait_for(self._process.wait(), timeout=1.0)
                except asyncio.TimeoutError:
                    self._process.kill()
                    await self._process.wait()
        if self._stderr_task and not self._stderr_task.done():
            try:
                await asyncio.wait_for(self._stderr_task, timeout=0.5)  ## let the last lines through
            except (asyncio.TimeoutError, asyncio.CancelledError):
                pass
            self._stderr_task = None
        self._process = None
        owner, self._talk_owner = self._talk_owner, None
        if owner is not None:
            try:
                await asyncio.get_running_loop().run_in_executor(None, owner.close)
            except Exception:
                _LOGGER.debug("Talk stream close failed", exc_info=True)