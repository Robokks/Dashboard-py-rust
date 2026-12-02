"""Phase 1: thread-safe, hardware-independent signal catalog and simulator."""

from __future__ import annotations

import json
import math
import os
import tempfile
import threading
import time
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any


class Quality(str, Enum):
    GOOD = "Good"
    STALE = "Stale"
    DISCONNECTED = "Disconnected"
    INVALID = "Invalid"


@dataclass(frozen=True)
class Channel:
    id: str
    name: str
    unit: str
    kind: str  # float, integer, boolean, string
    source_id: str = "simulator_01"

    def __post_init__(self) -> None:
        if not self.id.strip() or not self.name.strip():
            raise ValueError("Channel id and name are required")
        if self.kind not in ("float", "integer", "boolean", "string"):
            raise ValueError(f"Unsupported channel kind: {self.kind}")


@dataclass(frozen=True)
class Sample:
    channel_id: str
    value: float | int | bool | str | None
    timestamp: datetime
    sequence: int
    quality: Quality = Quality.GOOD

    def __post_init__(self) -> None:
        if self.timestamp.tzinfo is None or self.timestamp.utcoffset() is None:
            raise ValueError("Sample timestamp must be timezone-aware")
        if self.sequence < 1:
            raise ValueError("Sample sequence must be positive")
        if not isinstance(self.quality, Quality):
            raise ValueError("Sample quality must be a Quality enum")


def _valid_type(channel: Channel, value: Any) -> bool:
    if channel.kind == "boolean":
        return type(value) is bool
    if channel.kind == "integer":
        return type(value) is int
    if channel.kind == "float":
        return type(value) in (int, float) and math.isfinite(value)
    return type(value) is str


class ChannelRegistry:
    """A bounded, thread-safe registry. UI consumers poll snapshots, not DAQ threads."""

    def __init__(self, max_history: int = 256, clock=None) -> None:
        if max_history < 1:
            raise ValueError("max_history must be positive")
        from collections import deque

        self._deque = deque
        self._max_history = max_history
        self._clock = clock or time.monotonic
        self._lock = threading.RLock()
        self._channels: dict[str, Channel] = {}
        self._latest: dict[str, Sample] = {}
        self._received: dict[str, float] = {}
        self._history: dict[str, Any] = {}

    def register(self, channel: Channel) -> None:
        with self._lock:
            if channel.id in self._channels:
                raise ValueError(f"Duplicate channel id: {channel.id}")
            self._channels[channel.id] = channel
            self._history[channel.id] = self._deque(maxlen=self._max_history)

    def channels(self) -> tuple[Channel, ...]:
        with self._lock:
            return tuple(self._channels.values())

    def publish(self, sample: Sample) -> None:
        with self._lock:
            channel = self._channels.get(sample.channel_id)
            if channel is None:
                raise KeyError(f"Unknown channel: {sample.channel_id}")
            previous = self._latest.get(sample.channel_id)
            if previous and sample.sequence <= previous.sequence:
                raise ValueError("Sequence numbers must increase per channel")
            if sample.quality == Quality.GOOD and not _valid_type(channel, sample.value):
                raise ValueError(f"Invalid GOOD value for {channel.id}: {sample.value!r}")
            self._latest[sample.channel_id] = sample
            self._received[sample.channel_id] = self._clock()
            self._history[sample.channel_id].append(sample)

    def snapshot(self, stale_after_s: float | None = 2.0,
                 channel_ids=None) -> dict[str, Sample]:
        """Latest samples; GOOD ones older than *stale_after_s* are reported STALE.

        *channel_ids* (optional iterable) restricts the result to those channels, so
        a caller that needs a handful of tags does not copy the whole registry.
        """
        if stale_after_s is not None and stale_after_s < 0:
            raise ValueError("stale_after_s cannot be negative")
        with self._lock:
            now = self._clock()
            result = {}
            if channel_ids is None:
                items = self._latest.items()
            else:
                items = [(cid, self._latest[cid]) for cid in dict.fromkeys(channel_ids)
                         if cid in self._latest]
            for cid, sample in items:
                if (stale_after_s is not None and sample.quality == Quality.GOOD
                        and now - self._received[cid] > stale_after_s):
                    result[cid] = replace(sample, quality=Quality.STALE)
                else:
                    result[cid] = sample
            return result

    def history(self, channel_id: str) -> tuple[Sample, ...]:
        with self._lock:
            return tuple(self._history[channel_id])

    # -- O(1) / O(new samples) accessors for high-tag-count consumers ---------
    def latest(self, channel_id: str) -> Sample | None:
        """Latest published sample of one channel (no staleness rewrite), or None."""
        with self._lock:
            return self._latest.get(channel_id)

    def latest_sequences(self) -> dict[str, int]:
        """Map channel id -> latest published sequence (channels never published omitted)."""
        with self._lock:
            return {cid: sample.sequence for cid, sample in self._latest.items()}

    def history_tail(self, channel_id: str, after_sequence: int) -> tuple[tuple[Sample, ...], int | None]:
        """Retained samples with ``sequence > after_sequence`` plus the oldest retained sequence.

        Sequences strictly increase per channel, so the history is walked from the
        newest end and stops at the first already-seen sample: the cost is
        proportional to the number of new samples, not to the history length.
        Both values are taken atomically under the registry lock.
        """
        with self._lock:
            history = self._history[channel_id]
            if not history:
                return (), None
            oldest = history[0].sequence
            if history[-1].sequence <= after_sequence:
                return (), oldest
            pending = []
            for sample in reversed(history):
                if sample.sequence <= after_sequence:
                    break
                pending.append(sample)
            pending.reverse()
            return tuple(pending), oldest

    def history_since(self, channel_id: str, after_sequence: int) -> tuple[Sample, ...]:
        """Retained samples of one channel with ``sequence > after_sequence`` (oldest first)."""
        return self.history_tail(channel_id, after_sequence)[0]

    def mark_disconnected(self, source_id: str) -> None:
        """Preserve last values for diagnosis but mark quality as disconnected."""
        with self._lock:
            timestamp = datetime.now(timezone.utc)
            for channel in self._channels.values():
                if channel.source_id != source_id:
                    continue
                previous = self._latest.get(channel.id)
                seq = (previous.sequence + 1) if previous else 1
                self.publish(Sample(channel.id, previous.value if previous else None,
                                    timestamp, seq, Quality.DISCONNECTED))


SIM_CHANNELS = (
    Channel("sim.motor.speed", "Motor Speed", "rpm", "float"),
    Channel("sim.motor.torque", "Motor Torque", "N·m", "float"),
    Channel("sim.oil.pressure", "Oil Pressure", "bar", "float"),
    Channel("sim.motor.temperature", "Motor Temperature", "°C", "float"),
    Channel("sim.encoder.counts", "Encoder Counts", "count", "integer"),
    Channel("sim.encoder.angle", "Encoder Angle", "deg", "float"),
    Channel("sim.encoder.rpm", "Encoder RPM", "rpm", "float"),
    Channel("sim.encoder.direction", "Encoder Direction", "", "string"),
)


class SimulatedAcquisition:
    """One background producer; no Qt dependency, no physical hardware access."""

    def __init__(self, registry: ChannelRegistry, rate_hz: float = 20.0,
                 register_channels: bool = True) -> None:
        if not 0 < rate_hz <= 200:
            raise ValueError("Simulator rate_hz must be within (0, 200]")
        self.registry = registry
        self.rate_hz = rate_hz
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._sequence = 0
        if register_channels:
            for channel in SIM_CHANNELS:
                self.registry.register(channel)
        else:
            known = {channel.id for channel in self.registry.channels()}
            missing = [channel.id for channel in SIM_CHANNELS if channel.id not in known]
            if missing:
                raise ValueError("Simulator registry is missing channels: " + ", ".join(missing))

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def sample_once(self, elapsed_s: float, timestamp: datetime | None = None) -> None:
        if elapsed_s < 0:
            raise ValueError("elapsed_s must be nonnegative")
        stamp = timestamp or datetime.now(timezone.utc)
        speed = 1400 + 100 * math.sin(0.9 * elapsed_s)
        counts = round((1400 * elapsed_s + (100 / 0.9) * (1 - math.cos(0.9 * elapsed_s)))
                       * 4096 / 60)
        values = (round(speed, 3), round(125 + 25 * math.cos(0.6 * elapsed_s), 3),
                  round(75 + 8 * math.sin(0.45 * elapsed_s), 3),
                  round(42 + 2 * math.sin(0.11 * elapsed_s), 3), counts,
                  round(counts * 360 / 4096, 3), round(speed, 3), "Forward")
        self._sequence += 1
        for channel, value in zip(SIM_CHANNELS, values):
            self.registry.publish(Sample(channel.id, value, stamp, self._sequence))

    def _run(self) -> None:
        start = time.monotonic()
        index = 0
        while not self._stop.is_set():
            try:
                self.sample_once(time.monotonic() - start)
            except Exception:
                self.registry.mark_disconnected("simulator_01")
                break
            index += 1
            deadline = start + index / self.rate_hz
            self._stop.wait(max(0.0, deadline - time.monotonic()))

    def start(self) -> None:
        if self.running:
            return
        # Disconnect markers occupy sequence numbers, too. Never reuse them.
        latest = self.registry.snapshot(stale_after_s=None)
        self._sequence = max((self._sequence, *(s.sequence for s in latest.values())))
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="simulated-acquisition", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3)
            if self._thread.is_alive():
                raise RuntimeError("Simulator thread did not stop")
        self.registry.mark_disconnected("simulator_01")


def telemetry_payload(channel: Channel, sample: Sample) -> dict[str, Any]:
    """Future dashboard gateway envelope; transport not implemented in Phase 1."""
    if channel.id != sample.channel_id:
        raise ValueError("Channel/sample mismatch")
    return {
        "type": "telemetry", "schema_version": 1, "tag": channel.id,
        "value": sample.value, "unit": channel.unit, "data_type": channel.kind,
        "quality": sample.quality.value, "timestamp": sample.timestamp.isoformat(),
        "sequence": sample.sequence, "source_id": channel.source_id,
    }


DEFAULT_BINDINGS = {
    "indicator_speed": "sim.motor.speed",
    "indicator_torque": "sim.motor.torque",
    "indicator_pressure": "sim.oil.pressure",
    "indicator_angle": "sim.encoder.angle",
}


@dataclass
class ProjectConfig:
    name: str = "Motor Test Bench"
    auto_connect_simulator: bool = True
    bindings: dict[str, str] | None = None
    ni_configuration: dict[str, Any] | None = None
    workspace_blueprint: dict[str, Any] | None = None

    def __post_init__(self) -> None:
        if self.bindings is None:
            self.bindings = dict(DEFAULT_BINDINGS)
        if self.ni_configuration is None:
            self.ni_configuration = {"task": {}, "channels": {}}
        if not self.name.strip():
            raise ValueError("Project name is required")
        if type(self.auto_connect_simulator) is not bool:
            raise ValueError("auto_connect_simulator must be a boolean")
        if not isinstance(self.ni_configuration,dict) or not isinstance(self.ni_configuration.get("task",{}),dict) or not isinstance(self.ni_configuration.get("channels",{}),dict):
            raise ValueError("Invalid NI configuration")

    def validate(self, registry: ChannelRegistry) -> None:
        known = {c.id for c in registry.channels()}
        for widget, channel_id in self.bindings.items():
            if not widget.strip() or channel_id not in known:
                raise ValueError(f"Invalid dashboard binding: {widget!r} -> {channel_id!r}")

    def to_dict(self) -> dict[str, Any]:
        return {"schema_version": 1, "name": self.name,
                "devices": [{"id": "simulator_01", "driver": "simulation",
                             "auto_connect": self.auto_connect_simulator}],
                "dashboard": {"bindings": dict(self.bindings)},
                "ni_daq": self.ni_configuration,
                "workspace_blueprint": self.workspace_blueprint}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ProjectConfig":
        if data.get("schema_version") != 1:
            raise ValueError("Unsupported project schema version")
        devices = data.get("devices")
        if (not isinstance(devices, list) or len(devices) != 1
                or not isinstance(devices[0], dict) or devices[0].get("driver") != "simulation"
                or devices[0].get("id") != "simulator_01"):
            raise ValueError("Phase 1 supports exactly one simulation device")
        bindings = data.get("dashboard", {}).get("bindings")
        if not isinstance(bindings, dict) or not all(isinstance(k, str) and isinstance(v, str)
                                                     for k, v in bindings.items()):
            raise ValueError("Invalid dashboard bindings")
        ni_configuration=data.get("ni_daq",{"task":{},"channels":{}})
        if not isinstance(ni_configuration,dict) or not isinstance(ni_configuration.get("task",{}),dict) or not isinstance(ni_configuration.get("channels",{}),dict):
            raise ValueError("Invalid NI configuration")
        workspace=data.get("workspace_blueprint")
        if workspace is not None and not isinstance(workspace,dict):raise ValueError("Invalid workspace blueprint")
        return cls(name=data["name"], auto_connect_simulator=devices[0]["auto_connect"],
                   bindings=bindings,ni_configuration=ni_configuration,workspace_blueprint=workspace)


def save_project(config: ProjectConfig, path: str | Path) -> None:
    """Atomic JSON configuration write; no logging data stored here."""
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_path = tempfile.mkstemp(prefix=".logger-", suffix=".tmp", dir=destination.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump(config.to_dict(), out, indent=2, ensure_ascii=False)
            out.write("\n")
            out.flush()
            os.fsync(out.fileno())
        os.replace(temp_path, destination)
    finally:
        if os.path.exists(temp_path):
            os.unlink(temp_path)


def load_project(path: str | Path) -> ProjectConfig:
    with Path(path).open(encoding="utf-8") as stream:
        data = json.load(stream)
    if not isinstance(data, dict):
        raise ValueError("Project JSON must be an object")
    return ProjectConfig.from_dict(data)
