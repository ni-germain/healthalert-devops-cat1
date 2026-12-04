from copy import deepcopy

from app.services.notification_delivery import send_optional_channels
from app.services.request_workflow import expire_bed_reservations


def deliver_notification(store, notification_id, request_record, config, actor):
    channels = send_optional_channels(
        next(
            notification
            for notification in store.read("workflow.json")["notifications"]
            if notification["notification_id"] == notification_id
        ),
        request_record,
        config,
    )

    def update(state):
        notification = next(
            row for row in state["notifications"] if row["notification_id"] == notification_id
        )
        notification["channels"].update(channels)
        return state, notification

    return store.mutate(
        "workflow.json",
        update,
        actor=actor,
        action="notification_delivery",
        resource_id=notification_id,
    )


def expire_reservations(store):
    preview = deepcopy(store.read("workflow.json"))
    if not expire_bed_reservations(preview):
        return []

    def update(state):
        expired = expire_bed_reservations(state)
        return state, expired

    return store.mutate(
        "workflow.json",
        update,
        actor="system",
        action="expire_reservations",
        resource_id="beds",
    )
