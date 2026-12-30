"""Live project events for the workspace WebSocket.

Events are delivered to sockets in this process at once and also published on Redis
(`jarvis:ws:<project>`), so sockets held by other API processes get them too. Each process ignores its own
messages coming back from Redis. If Redis is down, live updates still work within one process; the web app
also re-reads on focus, so nothing is lost, only delayed.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import uuid
from collections import defaultdict
from typing import Any

from redis.asyncio import Redis
from redis.exceptions import RedisError

from jarvis.core.logging import get_logger

log = get_logger(__name__)

CHANNEL_PREFIX = "jarvis:ws:"
QUEUE_SIZE = 500
POLL_SECONDS = 1.0
STOP_WAIT = 5.0


class EventHub:
    def __init__(self) -> None:
        self.origin = uuid.uuid4().hex
        self._subscribers: dict[str, set[asyncio.Queue[dict[str, Any]]]] = defaultdict(set)
        self._redis: Redis | None = None
        self._listener: asyncio.Task[None] | None = None
        self._generation = 0  # bumped by stop(); a listener from an older generation exits
        # presence: project -> socket id -> {"who": ..., "path": ...}
        self.presence: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)

    # ---- lifecycle
    def start(self, redis_url: str) -> None:
        if self._listener is not None:
            return
        self._redis = Redis.from_url(redis_url, decode_responses=True, socket_connect_timeout=2)
        self._listener = asyncio.create_task(self._listen(self._generation), name="workspace-events")

    async def stop(self) -> None:
        self._generation += 1
        if self._listener is not None:
            listener, self._listener = self._listener, None
            listener.cancel()
            # A task cancelled inside a Redis read can stay stuck there; the listener also sees
            # the new generation within a second, and shutdown never waits more than a few seconds for it.
            await asyncio.wait({listener}, timeout=STOP_WAIT)
            if listener.done() and not listener.cancelled():
                with contextlib.suppress(Exception):
                    listener.result()
        if self._redis is not None:
            with contextlib.suppress(Exception):
                await self._redis.aclose()
            self._redis = None

    # ---- subscriptions
    def subscribe(self, project_id: str) -> asyncio.Queue[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(QUEUE_SIZE)
        self._subscribers[project_id].add(queue)
        return queue

    def unsubscribe(self, project_id: str, queue: asyncio.Queue[dict[str, Any]]) -> None:
        self._subscribers[project_id].discard(queue)
        if not self._subscribers[project_id]:
            self._subscribers.pop(project_id, None)

    def _deliver(self, project_id: str, event: dict[str, Any]) -> None:
        for queue in list(self._subscribers.get(project_id, ())):
            if queue.full():  # a stalled socket must not block others; it will re-sync on reconnect
                with contextlib.suppress(asyncio.QueueEmpty):
                    queue.get_nowait()
            queue.put_nowait(event)

    async def publish(self, project_id: uuid.UUID | str, event: dict[str, Any]) -> None:
        key = str(project_id)
        self._deliver(key, event)
        if self._redis is None:
            return
        try:
            payload = json.dumps({"origin": self.origin, "event": event}, default=str)
            await self._redis.publish(CHANNEL_PREFIX + key, payload)
        except (RedisError, OSError):
            log.warning("workspace_event_publish_failed", project_id=key)

    def _current(self, generation: int) -> bool:
        return generation == self._generation

    async def _listen(self, generation: int) -> None:
        delay = 1.0
        while self._redis is not None and self._current(generation):
            pubsub = self._redis.pubsub()
            try:
                await pubsub.psubscribe(CHANNEL_PREFIX + "*")
                delay = 1.0
                # Poll with a timeout rather than `pubsub.listen()`: a task cancelled while blocked in
                # listen() can hang (it held up app shutdown in CI), and the poll also notices stop().
                while self._current(generation):
                    message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=POLL_SECONDS)
                    if message is None or message.get("type") != "pmessage":
                        continue
                    try:
                        data = json.loads(message["data"])
                    except (TypeError, ValueError):
                        continue
                    if data.get("origin") == self.origin:
                        continue
                    self._deliver(str(message["channel"])[len(CHANNEL_PREFIX) :], data.get("event", {}))
            except asyncio.CancelledError:
                raise
            except (RedisError, OSError):
                if not self._current(generation):
                    return
                log.warning("workspace_event_listener_reconnecting", retry_in=delay)
                await asyncio.sleep(delay)
                delay = min(delay * 2, 30.0)
            finally:
                with contextlib.suppress(Exception):
                    await asyncio.wait_for(pubsub.aclose(), STOP_WAIT)


_hub = EventHub()


def hub() -> EventHub:
    return _hub


async def emit(project_id: uuid.UUID | str, kind: str, **data: Any) -> None:
    """Publish one event; never raises (live updates are best effort)."""
    try:
        await _hub.publish(project_id, {"type": kind, **data})
    except Exception:
        log.warning("workspace_event_failed", kind=kind)
