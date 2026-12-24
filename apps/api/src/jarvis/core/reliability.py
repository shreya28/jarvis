"""Reliability primitives: retry delays with jitter and circuit breakers.

Circuit breakers are kept per process. A breaker only decides whether JARVIS *tries* a provider; it never
hides a failure: callers get a clear "paused" error and the chain falls back to the next model.
"""

from __future__ import annotations

import random
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from jarvis.core.logging import get_logger

log = get_logger(__name__)

State = Literal["closed", "open", "half_open"]


def backoff_delay(
    attempt: int, base: float, *, cap: float = 60.0, rng: Callable[[], float] = random.random
) -> float:
    """Delay before retry number `attempt` (1-based): exponential with "equal jitter".

    Half of the exponential delay is fixed (so retries never hammer), the other half random (so many
    clients that failed together do not retry together).
    """
    if base <= 0:
        return 0.0
    exp = min(cap, base * 2 ** max(0, attempt - 1))
    return exp / 2 + rng() * exp / 2


@dataclass
class BreakerConfig:
    failure_threshold: int = 3
    window_seconds: float = 60.0
    cooldown_seconds: float = 30.0


class CircuitBreaker:
    """closed → (N failures within the window) → open → (cooldown) → half_open → one trial → closed/open."""

    def __init__(self, name: str, config: BreakerConfig, clock: Callable[[], float] = time.monotonic) -> None:
        self.name = name
        self.config = config
        self._clock = clock
        self._lock = threading.Lock()
        self._failures: deque[float] = deque()
        self._state: State = "closed"
        self._opened_at: float | None = None
        self._trial_in_flight = False
        self.last_error: str | None = None
        self.times_opened = 0
        self.total_failures = 0
        self.total_successes = 0

    @property
    def state(self) -> State:
        with self._lock:
            return self._current_state()

    def _current_state(self) -> State:
        if (
            self._state == "open"
            and self._opened_at is not None
            and self._clock() - self._opened_at >= self.config.cooldown_seconds
        ):
            self._state = "half_open"
            self._trial_in_flight = False
        return self._state

    def allow(self) -> bool:
        """May a call go through now? In half-open state exactly one trial call is let through."""
        with self._lock:
            state = self._current_state()
            if state == "closed":
                return True
            if state == "half_open" and not self._trial_in_flight:
                self._trial_in_flight = True
                return True
            return False

    def retry_in(self) -> float:
        with self._lock:
            if self._current_state() != "open" or self._opened_at is None:
                return 0.0
            return max(0.0, self.config.cooldown_seconds - (self._clock() - self._opened_at))

    def record_success(self) -> None:
        with self._lock:
            self.total_successes += 1
            if self._state != "closed":
                log.info("breaker_closed", breaker=self.name)
            self._state = "closed"
            self._failures.clear()
            self._opened_at = None
            self._trial_in_flight = False

    def record_failure(self, error: str | None = None) -> None:
        with self._lock:
            now = self._clock()
            self.total_failures += 1
            self.last_error = (error or "")[:300] or None
            state = self._current_state()
            if state == "half_open":
                self._open(now)
                return
            self._failures.append(now)
            while self._failures and now - self._failures[0] > self.config.window_seconds:
                self._failures.popleft()
            if state == "closed" and len(self._failures) >= self.config.failure_threshold:
                self._open(now)

    def _open(self, now: float) -> None:
        self._state = "open"
        self._opened_at = now
        self._trial_in_flight = False
        self._failures.clear()
        self.times_opened += 1
        log.warning("breaker_opened", breaker=self.name, error=self.last_error)

    def reset(self) -> None:
        with self._lock:
            self._state = "closed"
            self._failures.clear()
            self._opened_at = None
            self._trial_in_flight = False

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            state = self._current_state()
            retry_in = 0.0
            if state == "open" and self._opened_at is not None:
                retry_in = max(0.0, self.config.cooldown_seconds - (self._clock() - self._opened_at))
            return {
                "name": self.name,
                "state": state,
                "recent_failures": len(self._failures),
                "threshold": self.config.failure_threshold,
                "retry_in_seconds": round(retry_in, 1),
                "last_error": self.last_error,
                "times_opened": self.times_opened,
                "total_failures": self.total_failures,
                "total_successes": self.total_successes,
            }


class BreakerRegistry:
    def __init__(self, config: BreakerConfig, clock: Callable[[], float] = time.monotonic) -> None:
        self.config = config
        self._clock = clock
        self._breakers: dict[str, CircuitBreaker] = {}
        self._lock = threading.Lock()

    def get(self, name: str) -> CircuitBreaker:
        with self._lock:
            breaker = self._breakers.get(name)
            if breaker is None:
                breaker = self._breakers[name] = CircuitBreaker(name, self.config, self._clock)
            return breaker

    def known(self, name: str) -> bool:
        return name in self._breakers

    def all(self) -> list[CircuitBreaker]:
        with self._lock:
            return sorted(self._breakers.values(), key=lambda b: b.name)


_registry: BreakerRegistry | None = None


def breakers(settings: Any | None = None) -> BreakerRegistry:
    """The process-wide registry (configured from settings the first time)."""
    global _registry
    if _registry is None or (settings is not None and _config(settings) != _registry.config):
        _registry = BreakerRegistry(_config(settings) if settings is not None else BreakerConfig())
    return _registry


def _config(settings: Any) -> BreakerConfig:
    return BreakerConfig(
        failure_threshold=int(settings.breaker_failure_threshold),
        window_seconds=float(settings.breaker_window_seconds),
        cooldown_seconds=float(settings.breaker_cooldown_seconds),
    )


def reset_breakers() -> None:
    """Forget all breaker state (tests, and a fresh app instance)."""
    global _registry
    _registry = None
