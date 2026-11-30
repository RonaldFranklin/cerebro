"""The edition's activity stream rules, driven over ASGI with fakes for its collaborators."""

import asyncio
import threading
from collections.abc import MutableMapping
from datetime import UTC, datetime
from typing import Any

from cerebro.adapters.inbound.intranet_activity import intranet_activity
from cerebro.adapters.outbound.system.activity import MemoryActivityFeed
from cerebro.application.activity import ActivityEvent, VisibleActivityRequest
from cerebro.application.use_cases import FollowActivity
from cerebro.domain.access import AccessContext
from cerebro.domain.enums import Sensitivity
from cerebro.domain.note import NoteId


async def _api(scope: Any, receive: Any, send: Any) -> None:
    raise AssertionError("the stream path reached the API")


class Visible:
    def __init__(self, hidden: str) -> None:
        self.hidden = hidden
        self.threads: set[str] = set()

    def execute(self, request: VisibleActivityRequest, ctx: AccessContext) -> bool:
        assert ctx.is_owner
        assert ctx.ceiling.level is Sensitivity.RESTRICTED
        self.threads.add(threading.current_thread().name)
        return request.event.note_id.value != self.hidden


def test_hidden_events_are_not_sent_and_the_stream_ends_at_its_maximum_age() -> None:
    feed = MemoryActivityFeed()
    for number in range(3):
        feed.publish(
            ActivityEvent(
                note_id=NoteId(f"note-{number}"),
                verb="read",
                agent="codex",
                at=datetime(2026, 11, 30, tzinfo=UTC),
                sensitivity=Sensitivity.INTERNAL,
            )
        )
    visible = Visible("note-1")
    app = intranet_activity(_api, FollowActivity(feed), visible, lambda: False, tick=0.2, max_age=0.7, poll=0.05)
    sent: list[Any] = []

    async def receive() -> dict[str, Any]:
        await asyncio.sleep(60)
        return {"type": "http.disconnect"}

    async def send(message: MutableMapping[str, Any]) -> None:
        sent.append(message)

    scope = {"type": "http", "method": "GET", "path": "/api/activity", "query_string": b"", "headers": []}
    asyncio.run(asyncio.wait_for(app(scope, receive, send), 10))
    body = b"".join(message.get("body", b"") for message in sent)
    assert body.count(b"data:") == 2
    assert b"note-1" not in body
    assert b"keep-alive" in body
    assert sent[-1] == {"type": "http.response.body", "body": b"", "more_body": False}
    assert all(name.startswith("activity-stream") for name in visible.threads)
