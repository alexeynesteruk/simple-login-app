from app import metrics
from app.events.event_dispatcher import EventDispatcher, Dispatcher
from app.events.generated.event_pb2 import EventContent, AliasCreated, AliasCreatedList
from app.log import LOG
from app.models import User, Alias


def send_alias_creation_events_for_user(
    user: User, dispatcher: Dispatcher, chunk_size=50
):
    if user.disabled:
        LOG.i("User {user} is disabled. Skipping sending events for that user")
        return
    chunk_size = min(chunk_size, 50)
    LOG.i("Sending alias create events for user {user}")
    # Keyset pagination by id instead of yield_per: MySQL server-side cursors
    # are invalidated by the interleaved PartnerUser lookup inside send_event
    # ("Previous unbuffered result was left incomplete"), silently truncating
    # the stream after the first chunk.
    last_id = 0
    while True:
        aliases = (
            Alias.filter(Alias.user_id == user.id, Alias.id > last_id)
            .enable_eagerloads(False)
            .order_by(Alias.id.asc())
            .limit(chunk_size)
            .all()
        )
        if not aliases:
            break
        event_list = [
            AliasCreated(
                id=alias.id,
                email=alias.email,
                note=alias.note,
                enabled=alias.enabled,
                created_at=int(alias.created_at.int_timestamp),
            )
            for alias in aliases
        ]
        LOG.i(f"Sending {len(event_list)} alias create event for {user}")
        EventDispatcher.send_event(
            user,
            EventContent(alias_create_list=AliasCreatedList(events=event_list)),
            dispatcher=dispatcher,
        )
        metrics.record_metric("Custom/event_alias_created_event", len(event_list))
        last_id = aliases[-1].id
        if len(aliases) < chunk_size:
            break
