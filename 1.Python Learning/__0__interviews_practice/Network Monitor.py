#!/usr/bin/env python3
"""Modular, zero-dependency Python network monitoring agent.

Supports asynchronous monitoring of:
  1. HTTP/HTTPS endpoints (status code, response latency, SSL/connection errors)
  2. TCP ports (host/port reachability and connect latency)
  3. Host ICMP ping (cross-platform Linux, macOS, and Windows support)

Features configurable latency and failure thresholds (anti-flapping),
state-change detection (DOWN / DEGRADED / RECOVERED), structured JSON or
human-readable console logging, optional webhook alerts (Slack/Discord/generic
JSON), and single-pass (`--once`) or continuous polling modes.

Quick Start:
    # 1. Generate a starter configuration file:
    python3 network_monitor.py --init-config monitor_config.json

    # 2. Run a single check pass:
    python3 network_monitor.py --config monitor_config.json --once

    # 3. Run continuously with structured JSON logs:
    python3 network_monitor.py --config monitor_config.json --log-format json

Inline Sample Configuration:
    SAMPLE_CONFIG = {
        "interval_seconds": 30,
        "warn_latency_ms": 500.0,
        "failure_threshold": 2,
        "recovery_threshold": 1,
        "webhook_url": None,
        "targets": [
            {
                "name": "Example HTTPS",
                "type": "http",
                "url": "https://example.com",
                "expected_status": [200],
                "timeout_s": 5.0,
                "warn_latency_ms": 400.0,
            },
            {
                "name": "Local SSH Port",
                "type": "tcp",
                "host": "127.0.0.1",
                "port": 22,
                "timeout_s": 3.0,
            },
            {
                "name": "Loopback Ping",
                "type": "ping",
                "host": "127.0.0.1",
                "timeout_s": 2.0,
            },
        ],
    }
"""

from __future__ import annotations

import argparse
import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import json
import logging
from pathlib import Path
import platform
import re
import signal
import socket
import ssl
import sys
import time
from typing import Any, Callable
import urllib.error
import urllib.request


# ---------------------------------------------------------------------------
# Sample Configuration
# ---------------------------------------------------------------------------

SAMPLE_CONFIG: dict[str, Any] = {
    "interval_seconds": 30,
    "warn_latency_ms": 500.0,
    "failure_threshold": 2,
    "recovery_threshold": 1,
    "webhook_url": None,
    "targets": [
        {
            "name": "Example Website",
            "type": "http",
            "url": "https://example.com",
            "method": "GET",
            "expected_status": [200],
            "verify_ssl": True,
            "timeout_s": 5.0,
            "warn_latency_ms": 400.0,
        },
        {
            "name": "Cloudflare DNS TCP",
            "type": "tcp",
            "host": "1.1.1.1",
            "port": 443,
            "timeout_s": 3.0,
            "warn_latency_ms": 200.0,
        },
        {
            "name": "Loopback ICMP",
            "type": "ping",
            "host": "127.0.0.1",
            "timeout_s": 2.0,
            "warn_latency_ms": 100.0,
        },
    ],
}


# ---------------------------------------------------------------------------
# Data Models
# ---------------------------------------------------------------------------


class TargetState(str, Enum):
    """Confirmed operational state of a monitored target."""

    UNKNOWN = "UNKNOWN"
    UP = "UP"
    DEGRADED = "DEGRADED"
    DOWN = "DOWN"


class StateEvent(str, Enum):
    """Alertable state-transition events."""

    DOWN = "DOWN"
    DEGRADED = "DEGRADED"
    RECOVERED = "RECOVERED"


@dataclass(slots=True)
class TargetConfig:
    """Configuration for a single monitoring target."""

    name: str
    type: str  # "http", "tcp", or "ping"
    timeout_s: float = 5.0
    warn_latency_ms: float | None = None
    failure_threshold: int | None = None
    recovery_threshold: int | None = None
    # HTTP-specific
    url: str | None = None
    method: str = "GET"
    headers: dict[str, str] = field(default_factory=dict)
    expected_status: list[int] = field(default_factory=lambda: [200])
    verify_ssl: bool = True
    # TCP / Ping-specific
    host: str | None = None
    port: int | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TargetConfig:
        target_type = str(data.get("type", "")).lower().strip()
        if target_type not in {"http", "tcp", "ping"}:
            raise ValueError(f"Unsupported target type: {target_type!r}")

        expected = data.get("expected_status", [200])
        if isinstance(expected, int):
            expected = [expected]

        cfg = cls(
            name=str(data.get("name") or data.get("url") or data.get("host") or "unnamed"),
            type=target_type,
            timeout_s=float(data.get("timeout_s", 5.0)),
            warn_latency_ms=(
                float(data["warn_latency_ms"])
                if data.get("warn_latency_ms") is not None
                else None
            ),
            failure_threshold=(
                int(data["failure_threshold"])
                if data.get("failure_threshold") is not None
                else None
            ),
            recovery_threshold=(
                int(data["recovery_threshold"])
                if data.get("recovery_threshold") is not None
                else None
            ),
            url=data.get("url"),
            method=str(data.get("method", "GET")).upper(),
            headers=dict(data.get("headers") or {}),
            expected_status=[int(code) for code in expected],
            verify_ssl=bool(data.get("verify_ssl", True)),
            host=data.get("host"),
            port=int(data["port"]) if data.get("port") is not None else None,
        )
        cfg.validate()
        return cfg

    def validate(self) -> None:
        if self.type == "http" and not self.url:
            raise ValueError(f"HTTP target {self.name!r} requires 'url'")
        if self.type == "tcp" and (not self.host or self.port is None):
            raise ValueError(f"TCP target {self.name!r} requires 'host' and 'port'")
        if self.type == "ping" and not self.host:
            raise ValueError(f"Ping target {self.name!r} requires 'host'")
        if self.timeout_s <= 0:
            raise ValueError(f"Target {self.name!r} timeout_s must be positive")


@dataclass(slots=True)
class MonitorConfig:
    """Top-level monitor configuration."""

    targets: list[TargetConfig]
    interval_seconds: float = 30.0
    warn_latency_ms: float = 500.0
    failure_threshold: int = 2
    recovery_threshold: int = 1
    webhook_url: str | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> MonitorConfig:
        raw_targets = data.get("targets", [])
        if not raw_targets:
            raise ValueError("Configuration must define at least one target")
        targets = [TargetConfig.from_dict(item) for item in raw_targets]
        return cls(
            targets=targets,
            interval_seconds=max(1.0, float(data.get("interval_seconds", 30.0))),
            warn_latency_ms=float(data.get("warn_latency_ms", 500.0)),
            failure_threshold=max(1, int(data.get("failure_threshold", 2))),
            recovery_threshold=max(1, int(data.get("recovery_threshold", 1))),
            webhook_url=data.get("webhook_url"),
        )


@dataclass(slots=True)
class CheckResult:
    """Outcome of a single probe against a target."""

    target_name: str
    target_type: str
    ok: bool
    latency_ms: float | None
    status_code: int | None = None
    detail: str = ""
    timestamp: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )


@dataclass(slots=True)
class TargetTracker:
    """Tracks consecutive failures/recoveries and confirmed state for a target."""

    state: TargetState = TargetState.UNKNOWN
    consecutive_failures: int = 0
    consecutive_successes: int = 0


@dataclass(slots=True)
class StateTransition:
    """Represents an alert-worthy state transition."""

    target_name: str
    target_type: str
    event: StateEvent
    previous_state: TargetState
    current_state: TargetState
    latency_ms: float | None
    detail: str
    timestamp: str


# ---------------------------------------------------------------------------
# Logging Setup
# ---------------------------------------------------------------------------


class JsonFormatter(logging.Formatter):
    """Formats log records as single-line JSON objects."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(
                record.created, tz=timezone.utc
            ).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        extra_fields = getattr(record, "extra_fields", None)
        if isinstance(extra_fields, dict):
            payload.update(extra_fields)
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


class ConsoleFormatter(logging.Formatter):
    """Human-readable console formatter with compact timestamps."""

    def format(self, record: logging.LogRecord) -> str:
        ts = datetime.fromtimestamp(record.created).strftime("%Y-%m-%d %H:%M:%S")
        base = f"[{ts}] {record.levelname:<7} {record.getMessage()}"
        if record.exc_info:
            base += "\n" + self.formatException(record.exc_info)
        return base


def configure_logging(log_format: str = "text", log_level: str = "INFO") -> logging.Logger:
    """Configures and returns the root monitor logger."""
    logger = logging.getLogger("network_monitor")
    logger.handlers.clear()
    logger.setLevel(getattr(logging, log_level.upper(), logging.INFO))
    logger.propagate = False

    handler = logging.StreamHandler(sys.stdout)
    if log_format == "json":
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(ConsoleFormatter())
    logger.addHandler(handler)
    return logger


# ---------------------------------------------------------------------------
# Probes (HTTP/HTTPS, TCP, ICMP Ping)
# ---------------------------------------------------------------------------


def _sync_http_probe(target: TargetConfig) -> CheckResult:
    """Blocking HTTP/HTTPS probe executed inside a thread executor."""
    assert target.url is not None
    req = urllib.request.Request(
        url=target.url,
        method=target.method,
        headers={"User-Agent": "NetworkMonitorAgent/1.0", **target.headers},
    )
    ssl_ctx = None
    if target.url.lower().startswith("https://"):
        ssl_ctx = (
            ssl.create_default_context()
            if target.verify_ssl
            else ssl._create_unverified_context()
        )

    start = time.perf_counter()
    try:
        with urllib.request.urlopen(
            req, timeout=target.timeout_s, context=ssl_ctx
        ) as resp:
            elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)
            code = int(resp.status)
            ok = code in target.expected_status
            detail = (
                f"HTTP {code}"
                if ok
                else f"Unexpected HTTP {code} (expected {target.expected_status})"
            )
            return CheckResult(
                target_name=target.name,
                target_type=target.type,
                ok=ok,
                latency_ms=elapsed_ms,
                status_code=code,
                detail=detail,
            )
    except urllib.error.HTTPError as exc:
        elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)
        ok = exc.code in target.expected_status
        return CheckResult(
            target_name=target.name,
            target_type=target.type,
            ok=ok,
            latency_ms=elapsed_ms,
            status_code=int(exc.code),
            detail=f"HTTP {exc.code}: {exc.reason}",
        )
    except (urllib.error.URLError, ssl.SSLError, TimeoutError, socket.timeout) as exc:
        elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)
        reason = getattr(exc, "reason", exc)
        return CheckResult(
            target_name=target.name,
            target_type=target.type,
            ok=False,
            latency_ms=elapsed_ms,
            detail=f"Connection/SSL error: {reason}",
        )
    except Exception as exc:  # pragma: no cover - defensive fallback
        elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)
        return CheckResult(
            target_name=target.name,
            target_type=target.type,
            ok=False,
            latency_ms=elapsed_ms,
            detail=f"HTTP probe error: {exc}",
        )


async def check_http(target: TargetConfig) -> CheckResult:
    """Asynchronously checks an HTTP/HTTPS endpoint."""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, _sync_http_probe, target)


async def check_tcp(target: TargetConfig) -> CheckResult:
    """Asynchronously checks TCP port reachability and connect latency."""
    assert target.host is not None and target.port is not None
    start = time.perf_counter()
    writer: asyncio.StreamWriter | None = None
    try:
        _, writer = await asyncio.wait_for(
            asyncio.open_connection(target.host, target.port),
            timeout=target.timeout_s,
        )
        elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)
        return CheckResult(
            target_name=target.name,
            target_type=target.type,
            ok=True,
            latency_ms=elapsed_ms,
            detail=f"TCP {target.host}:{target.port} reachable",
        )
    except asyncio.TimeoutError:
        elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)
        return CheckResult(
            target_name=target.name,
            target_type=target.type,
            ok=False,
            latency_ms=elapsed_ms,
            detail=f"TCP {target.host}:{target.port} timed out after {target.timeout_s}s",
        )
    except OSError as exc:
        elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)
        return CheckResult(
            target_name=target.name,
            target_type=target.type,
            ok=False,
            latency_ms=elapsed_ms,
            detail=f"TCP {target.host}:{target.port} error: {exc}",
        )
    finally:
        if writer is not None:
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass


_PING_RTT_RE = re.compile(r"time[=<]\s*([\d.]+)\s*ms", re.IGNORECASE)


def _build_ping_command(host: str, timeout_s: float) -> list[str]:
    """Builds a cross-platform ping command for Linux, macOS, and Windows."""
    system = platform.system().lower()
    if system == "windows":
        timeout_ms = max(500, int(timeout_s * 1000))
        return ["ping", "-n", "1", "-w", str(timeout_ms), host]
    if system == "darwin":
        timeout_ms = max(500, int(timeout_s * 1000))
        return ["ping", "-c", "1", "-W", str(timeout_ms), host]
    # Linux / other POSIX
    timeout_sec = max(1, int(round(timeout_s)))
    return ["ping", "-c", "1", "-W", str(timeout_sec), host]


async def check_ping(target: TargetConfig) -> CheckResult:
    """Asynchronously checks host reachability using the system ping binary."""
    assert target.host is not None
    cmd = _build_ping_command(target.host, target.timeout_s)
    start = time.perf_counter()
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout_bytes, stderr_bytes = await asyncio.wait_for(
            proc.communicate(),
            timeout=target.timeout_s + 1.5,
        )
        wall_ms = round((time.perf_counter() - start) * 1000.0, 2)
        stdout_text = stdout_bytes.decode("utf-8", errors="replace")
        stderr_text = stderr_bytes.decode("utf-8", errors="replace").strip()

        if proc.returncode == 0:
            match = _PING_RTT_RE.search(stdout_text)
            rtt_ms = round(float(match.group(1)), 2) if match else wall_ms
            return CheckResult(
                target_name=target.name,
                target_type=target.type,
                ok=True,
                latency_ms=rtt_ms,
                detail=f"ICMP reply from {target.host}",
            )

        reason = stderr_text or f"ping exited with code {proc.returncode}"
        return CheckResult(
            target_name=target.name,
            target_type=target.type,
            ok=False,
            latency_ms=wall_ms,
            detail=f"ICMP ping failed for {target.host}: {reason}",
        )
    except asyncio.TimeoutError:
        wall_ms = round((time.perf_counter() - start) * 1000.0, 2)
        return CheckResult(
            target_name=target.name,
            target_type=target.type,
            ok=False,
            latency_ms=wall_ms,
            detail=f"ICMP ping timed out for {target.host}",
        )
    except FileNotFoundError:
        return CheckResult(
            target_name=target.name,
            target_type=target.type,
            ok=False,
            latency_ms=None,
            detail="System 'ping' binary not found",
        )


PROBE_REGISTRY: dict[str, Callable[[TargetConfig], Any]] = {
    "http": check_http,
    "tcp": check_tcp,
    "ping": check_ping,
}


# ---------------------------------------------------------------------------
# Webhook Alerting
# ---------------------------------------------------------------------------


def _sync_send_webhook(webhook_url: str, transition: StateTransition) -> None:
    """Sends a JSON alert payload compatible with Slack, Discord, and generic hooks."""
    emoji = {
        StateEvent.DOWN: "🔴",
        StateEvent.DEGRADED: "🟡",
        StateEvent.RECOVERED: "🟢",
    }[transition.event]
    latency_str = (
        f"{transition.latency_ms:.1f} ms" if transition.latency_ms is not None else "n/a"
    )
    summary = (
        f"{emoji} [{transition.event.value}] {transition.target_name} "
        f"({transition.target_type.upper()}): {transition.detail} "
        f"(latency: {latency_str})"
    )
    payload = {
        "text": summary,     # Slack-compatible
        "content": summary,  # Discord-compatible
        "event": transition.event.value,
        "target": transition.target_name,
        "type": transition.target_type,
        "previous_state": transition.previous_state.value,
        "current_state": transition.current_state.value,
        "latency_ms": transition.latency_ms,
        "detail": transition.detail,
        "timestamp": transition.timestamp,
    }
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url=webhook_url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "User-Agent": "NetworkMonitorAgent/1.0",
        },
    )
    with urllib.request.urlopen(req, timeout=5.0):
        pass


# ---------------------------------------------------------------------------
# Core Monitoring Agent
# ---------------------------------------------------------------------------


class NetworkMonitorAgent:
    """Coordinates concurrent checks, state transitions, logging, and alerts."""

    def __init__(
        self,
        config: MonitorConfig,
        logger: logging.Logger,
        single_pass: bool = False,
    ) -> None:
        self.config = config
        self.logger = logger
        self.single_pass = single_pass
        self._trackers: dict[str, TargetTracker] = {
            t.name: TargetTracker() for t in config.targets
        }

    def _evaluate_transition(
        self, target: TargetConfig, result: CheckResult
    ) -> tuple[TargetState, StateTransition | None]:
        """Updates target state with anti-flapping thresholds and detects transitions."""
        tracker = self._trackers[target.name]
        prev_state = tracker.state

        warn_ms = (
            target.warn_latency_ms
            if target.warn_latency_ms is not None
            else self.config.warn_latency_ms
        )
        fail_threshold = (
            1
            if self.single_pass
            else (
                target.failure_threshold
                if target.failure_threshold is not None
                else self.config.failure_threshold
            )
        )
        recovery_threshold = (
            1
            if self.single_pass
            else (
                target.recovery_threshold
                if target.recovery_threshold is not None
                else self.config.recovery_threshold
            )
        )

        if not result.ok:
            tracker.consecutive_failures += 1
            tracker.consecutive_successes = 0
            if tracker.consecutive_failures >= fail_threshold:
                tracker.state = TargetState.DOWN
        else:
            tracker.consecutive_failures = 0
            tracker.consecutive_successes += 1
            is_slow = (
                result.latency_ms is not None and result.latency_ms >= warn_ms
            )
            desired_state = TargetState.DEGRADED if is_slow else TargetState.UP

            if prev_state == TargetState.UNKNOWN:
                tracker.state = desired_state
            elif prev_state == TargetState.DOWN:
                if tracker.consecutive_successes >= recovery_threshold:
                    tracker.state = desired_state
            else:
                tracker.state = desired_state

        new_state = tracker.state
        event: StateEvent | None = None
        if new_state != prev_state:
            if new_state == TargetState.DOWN:
                event = StateEvent.DOWN
            elif new_state == TargetState.DEGRADED:
                event = StateEvent.DEGRADED
            elif new_state == TargetState.UP and prev_state in {
                TargetState.DOWN,
                TargetState.DEGRADED,
            }:
                event = StateEvent.RECOVERED

        transition = (
            StateTransition(
                target_name=target.name,
                target_type=target.type,
                event=event,
                previous_state=prev_state,
                current_state=new_state,
                latency_ms=result.latency_ms,
                detail=result.detail,
                timestamp=result.timestamp,
            )
            if event is not None
            else None
        )
        return new_state, transition

    async def _dispatch_webhook(self, transition: StateTransition) -> None:
        if not self.config.webhook_url:
            return
        loop = asyncio.get_running_loop()
        try:
            await loop.run_in_executor(
                None, _sync_send_webhook, self.config.webhook_url, transition
            )
            self.logger.debug(
                "Webhook alert sent for %s (%s)",
                transition.target_name,
                transition.event.value,
            )
        except Exception as exc:
            self.logger.error(
                "Failed to send webhook alert for %s: %s",
                transition.target_name,
                exc,
            )

    async def run_once(self) -> list[tuple[CheckResult, TargetState]]:
        """Executes one concurrent pass across all configured targets."""
        tasks = [PROBE_REGISTRY[t.type](t) for t in self.config.targets]
        results: list[CheckResult] = await asyncio.gather(*tasks)

        outcomes: list[tuple[CheckResult, TargetState]] = []
        webhook_tasks: list[asyncio.Task[None]] = []

        for target, result in zip(self.config.targets, results):
            state, transition = self._evaluate_transition(target, result)
            outcomes.append((result, state))

            latency_str = (
                f"{result.latency_ms:.1f}ms"
                if result.latency_ms is not None
                else "n/a"
            )
            log_extra = {
                "extra_fields": {
                    "target": result.target_name,
                    "type": result.target_type,
                    "state": state.value,
                    "ok": result.ok,
                    "latency_ms": result.latency_ms,
                    "status_code": result.status_code,
                    "detail": result.detail,
                }
            }

            if state == TargetState.DOWN:
                self.logger.error(
                    "%s [%s] state=%s latency=%s detail=%s",
                    result.target_name,
                    result.target_type.upper(),
                    state.value,
                    latency_str,
                    result.detail,
                    extra=log_extra,
                )
            elif state == TargetState.DEGRADED or not result.ok:
                self.logger.warning(
                    "%s [%s] state=%s latency=%s detail=%s",
                    result.target_name,
                    result.target_type.upper(),
                    state.value,
                    latency_str,
                    result.detail,
                    extra=log_extra,
                )
            else:
                self.logger.info(
                    "%s [%s] state=%s latency=%s detail=%s",
                    result.target_name,
                    result.target_type.upper(),
                    state.value,
                    latency_str,
                    result.detail,
                    extra=log_extra,
                )

            if transition is not None:
                self.logger.warning(
                    "STATE CHANGE: %s %s -> %s (%s)",
                    transition.target_name,
                    transition.previous_state.value,
                    transition.current_state.value,
                    transition.event.value,
                    extra={
                        "extra_fields": {
                            "event": transition.event.value,
                            "target": transition.target_name,
                            "previous_state": transition.previous_state.value,
                            "current_state": transition.current_state.value,
                            "latency_ms": transition.latency_ms,
                        }
                    },
                )
                if self.config.webhook_url:
                    webhook_tasks.append(
                        asyncio.create_task(self._dispatch_webhook(transition))
                    )

        if webhook_tasks:
            await asyncio.gather(*webhook_tasks)

        return outcomes

    async def run_forever(self, stop_event: asyncio.Event) -> None:
        """Polls all targets on the configured interval until stop_event is set."""
        self.logger.info(
            "Starting network monitor (%d targets, interval=%.1fs)",
            len(self.config.targets),
            self.config.interval_seconds,
        )
        while not stop_event.is_set():
            cycle_start = time.monotonic()
            await self.run_once()
            elapsed = time.monotonic() - cycle_start
            sleep_for = max(0.0, self.config.interval_seconds - elapsed)
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=sleep_for)
            except asyncio.TimeoutError:
                continue
        self.logger.info("Network monitor stopped cleanly.")


# ---------------------------------------------------------------------------
# CLI & Entrypoint
# ---------------------------------------------------------------------------


def write_sample_config(path: Path) -> None:
    """Writes SAMPLE_CONFIG to disk as formatted JSON."""
    path.write_text(json.dumps(SAMPLE_CONFIG, indent=2) + "\n", encoding="utf-8")


def load_config(path: Path | None) -> MonitorConfig:
    """Loads configuration from a JSON file, or falls back to SAMPLE_CONFIG."""
    if path is None:
        return MonitorConfig.from_dict(SAMPLE_CONFIG)
    raw = json.loads(path.read_text(encoding="utf-8"))
    return MonitorConfig.from_dict(raw)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Zero-dependency async Python network monitoring agent."
    )
    parser.add_argument(
        "-c",
        "--config",
        type=Path,
        default=None,
        help="Path to JSON configuration file (defaults to built-in SAMPLE_CONFIG).",
    )
    parser.add_argument(
        "--init-config",
        nargs="?",
        const="monitor_config.json",
        default=None,
        metavar="PATH",
        help="Write a starter JSON config file (default: monitor_config.json) and exit.",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run a single monitoring pass and exit (0 if healthy, 1 if any target is DOWN).",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=None,
        help="Override polling interval in seconds.",
    )
    parser.add_argument(
        "--webhook-url",
        type=str,
        default=None,
        help="Optional webhook URL for state-change alerts (Slack/Discord/JSON POST).",
    )
    parser.add_argument(
        "--log-format",
        choices=("text", "json"),
        default="text",
        help="Output log format (default: text).",
    )
    parser.add_argument(
        "--log-level",
        choices=("DEBUG", "INFO", "WARNING", "ERROR"),
        default="INFO",
        help="Logging verbosity (default: INFO).",
    )
    return parser.parse_args(argv)


async def _async_main(args: argparse.Namespace) -> int:
    logger = configure_logging(log_format=args.log_format, log_level=args.log_level)

    try:
        config = load_config(args.config)
    except Exception as exc:
        logger.error("Failed to load configuration: %s", exc)
        return 2

    if args.interval is not None:
        config.interval_seconds = max(1.0, args.interval)
    if args.webhook_url is not None:
        config.webhook_url = args.webhook_url

    agent = NetworkMonitorAgent(config=config, logger=logger, single_pass=args.once)

    if args.once:
        outcomes = await agent.run_once()
        has_down = any(state == TargetState.DOWN for _, state in outcomes)
        return 1 if has_down else 0

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            # Windows event loop may not support add_signal_handler
            pass

    await agent.run_forever(stop_event)
    return 0


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.init_config is not None:
        out_path = Path(args.init_config)
        write_sample_config(out_path)
        print(f"Wrote starter configuration to {out_path}")
        return 0
    try:
        return asyncio.run(_async_main(args))
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())