import arrow

from abc import ABC, abstractmethod

from app import metrics
from app.db import Session
from app.log import LOG
from app.models import SyncEvent
from time import sleep
from typing import Callable, NoReturn

_DEAD_LETTER_THRESHOLD_MINUTES = 10
_DEAD_LETTER_INTERVAL_SECONDS = 30
_DEAD_LETTER_BATCH_SIZE = 10

# MySQL has no LISTEN/NOTIFY: poll sync_event for unclaimed rows instead.
_POLL_INTERVAL_SECONDS = 5
_POLL_BATCH_SIZE = 10


class EventSource(ABC):
    @abstractmethod
    def run(self, on_event: Callable[[SyncEvent], NoReturn]):
        pass


class PollingEventSource(EventSource):
    """Poll sync_event for unclaimed rows (taken_time IS NULL) and claim
    each atomically via SyncEvent.mark_as_taken() before handing it to
    on_event. MySQL has no LISTEN/NOTIFY equivalent.
    """

    def __init__(self):
        pass

    def run(self, on_event: Callable[[SyncEvent], NoReturn]):
        LOG.info("Polling sync_event for unclaimed events")
        while True:
            try:
                events = self.__poll()
                for event in events:
                    try:
                        if event.mark_as_taken():
                            on_event(event)
                        else:
                            LOG.info(f"Event {event.id} was handled by another runner")
                    except Exception as e:
                        LOG.warning(f"Error processing event {event.id}: {e}")
                    Session.close()  # Ensure we get a new connection and we don't leave a dangling tx
                if not events:
                    sleep(_POLL_INTERVAL_SECONDS)
            except Exception as e:
                LOG.warning(f"Error polling events: {e}")
                Session.close()
                sleep(_POLL_INTERVAL_SECONDS)

    def __poll(self):
        # Poll for unclaimed events (oldest first), bounded to a batch so a
        # backlog is drained promptly while idle polling stays cheap.
        # mark_as_taken() re-checks taken_time IS NULL atomically, so
        # concurrent runners cannot claim the same event.
        return (
            SyncEvent.filter(SyncEvent.taken_time.is_(None))
            .order_by(SyncEvent.id)
            .limit(_POLL_BATCH_SIZE)
            .all()
        )


class DeadLetterEventSource(EventSource):
    def __init__(self, max_retries: int):
        self.__max_retries = max_retries

    def execute_loop(
        self, on_event: Callable[[SyncEvent], NoReturn]
    ) -> list[SyncEvent]:
        threshold = arrow.utcnow().shift(minutes=-_DEAD_LETTER_THRESHOLD_MINUTES)
        events = SyncEvent.claim_dead_letter(
            older_than=threshold,
            max_retries=self.__max_retries,
            limit=_DEAD_LETTER_BATCH_SIZE,
        )
        if events:
            LOG.info(f"Got {len(events)} dead letter events")
            metrics.record_metric("Custom/dead_letter_events_to_process", len(events))
            for event in events:
                on_event(event)
        return events

    @metrics.background_task
    def run(self, on_event: Callable[[SyncEvent], NoReturn]):
        while True:
            try:
                events = self.execute_loop(on_event)
                Session.close()  # Ensure that we have a new connection and we don't have a dangling tx with a lock
                if not events:
                    LOG.debug("No dead letter events")
                    sleep(_DEAD_LETTER_INTERVAL_SECONDS)
            except Exception as e:
                LOG.warning(f"Error getting dead letter event: {e}")
                sleep(_DEAD_LETTER_INTERVAL_SECONDS)
