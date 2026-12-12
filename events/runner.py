import arrow

from app import metrics
from app.log import LOG
from app.db import Session
from app.models import SyncEvent
from app.monitor_utils import send_version_event
from events.event_sink import EventSink
from events.event_source import EventSource


class Runner:
    def __init__(self, source: EventSource, sink: EventSink, service_name: str = ""):
        self.__source = source
        self.__sink = sink
        self.__service_name = service_name

    def run(self):
        self.__source.run(self.__on_event)

    @metrics.background_task
    def __on_event(self, event: SyncEvent):
        if self.__service_name:
            send_version_event(self.__service_name)
        event_id = event.id
        event_created_at = event.created_at
        start_time = arrow.now()
        try:
            success = self.__sink.process(event)
        except Exception as e:
            Session.rollback()
            LOG.warning(f"Exception processing event [id={event_id}]: {e}")
            metrics.record_metric("Custom/sync_event_failed", 1)
            success = False
        if not success:
            # Timeouts and rejected responses both consume a retry.
            event.retry_count += 1
            Session.commit()
            return

        SyncEvent.delete(event_id, commit=True)
        LOG.info(f"Marked {event_id} as done")

        end_time = arrow.now() - start_time
        time_between_taken_and_created = start_time - event_created_at

        metrics.record_metric("Custom/sync_event_processed", 1)
        metrics.record_metric(
            "Custom/sync_event_process_time", end_time.total_seconds()
        )
        metrics.record_metric(
            "Custom/sync_event_elapsed_time",
            time_between_taken_and_created.total_seconds(),
        )
