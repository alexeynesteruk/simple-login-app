from unittest.mock import Mock

import pytest

from app.db import Session
from app.models import SyncEvent
from events import event_source
from events.event_source import PollingEventSource
from events.runner import Runner


class StopListener(BaseException):
    pass


def test_polling_releases_idle_snapshot(flask_client, monkeypatch):
    SyncEvent.filter().delete()
    Session.commit()
    transactions = []

    def stop(_):
        transactions.append(Session().in_transaction())
        raise StopListener

    monkeypatch.setattr(event_source, "sleep", stop)
    with pytest.raises(StopListener):
        PollingEventSource().run(lambda event: None)
    assert transactions == [False]


def test_polling_drains_batch_and_counts_failed_deliveries(flask_client, monkeypatch):
    SyncEvent.filter().delete()
    for content in (b"first", b"timeout", b"rejected", b"last"):
        SyncEvent.create(content=content)
    Session.commit()

    def stop(_):
        raise StopListener

    monkeypatch.setattr(event_source, "sleep", stop)
    seen = []

    def process(event):
        seen.append(event.content)
        if event.content == b"timeout":
            raise TimeoutError()
        return event.content != b"rejected"

    sink = Mock()
    sink.process.side_effect = process
    with pytest.raises(StopListener):
        Runner(PollingEventSource(), sink).run()
    assert seen == [b"first", b"timeout", b"rejected", b"last"]
    pending = SyncEvent.order_by(SyncEvent.id).all()
    assert [(e.content, e.retry_count) for e in pending] == [
        (b"timeout", 1),
        (b"rejected", 1),
    ]
    assert all(e.taken_time is not None for e in pending)
