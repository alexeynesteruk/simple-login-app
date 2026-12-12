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

    def run(self, on_event: Callable[[SyncEvent], NoReturn]):
        LOG.info("Polling sync_event for unclaimed events")
        while True:
            try:
                ids = self.__poll()
                for (event_id,) in ids:
                    try:
                        event = SyncEvent.get(event_id)
                        if event and event.mark_as_taken():
                            on_event(event)
                        else:
                            LOG.info(f"Event {event_id} was handled by another runner")
                    except Exception as e:
                        LOG.warning(f"Error processing event {event_id}: {e}")
                    finally:
                        Session.close()
            except Exception as e:
                LOG.warning(f"Error polling events: {e}")
                ids = []
            finally:
                # Even an empty SELECT starts a repeatable-read transaction.
                # Release its snapshot before sleeping so new events appear.
                Session.close()
            if not ids:
                sleep(_POLL_INTERVAL_SECONDS)

    def __poll(self):
        # Keep IDs across session boundaries. Committing the first claim
        # expires ORM objects and closing its session detaches the rest.
        return (
            Session.query(SyncEvent.id)
            .filter(SyncEvent.taken_time.is_(None))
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
            except Exception as e:
                LOG.warning(f"Error getting dead letter event: {e}")
                events = []
            finally:
                Session.close()
            if not events:
                sleep(_DEAD_LETTER_INTERVAL_SECONDS)
