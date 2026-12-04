from copy import deepcopy

from app.services.notification_delivery import send_optional_channels
from app.services.request_workflow import expire_bed_reservations


def deliver_notification(
    store,
    notification_id,
    request_record,
    config,
    actor,
    *,
    channels_to_send=None,
):
    requested = set(channels_to_send or ("email", "sms"))

    def claim(state):
        notification = next(
            (
                row
                for row in state["notifications"]
                if row["notification_id"] == notification_id
            ),
            None,
        )
        if notification is None:
            raise ValueError("Notification does not exist.")
        claimed = [
            channel
            for channel in requested
            if notification["channels"].get(channel) == "pending"
        ]
        for channel in claimed:
            notification["channels"][channel] = "sending"
        return state, {"notification": deepcopy(notification), "channels": claimed}

    claimed = store.mutate(
        "workflow.json",
        claim,
        actor=actor,
        action="notification_delivery_claim",
        resource_id=notification_id,
    )
    if not claimed["channels"]:
        return claimed["notification"]
    channels = send_optional_channels(
        claimed["notification"],
        request_record,
        config,
        channels_to_send=claimed["channels"],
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
