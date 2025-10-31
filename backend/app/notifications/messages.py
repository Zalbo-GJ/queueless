from app.models import NotificationKind

_TEMPLATES: dict[NotificationKind, str] = {
    NotificationKind.JOINED: (
        "You're in line for {service} — ticket {code}. We'll tell you when to head over."
    ),
    NotificationKind.ALMOST: "You're #{position} in line at {business} — get ready.",
    NotificationKind.LEAVE_NOW: "Time to leave for {business} — you're up in about {p50} min.",
    NotificationKind.YOUR_TURN: "It's your turn — go to {counter}.",
    NotificationKind.STILL_COMING: (
        "Are you still coming to {business}? Tap to confirm: {ticket_url}"
    ),
    NotificationKind.MOVED_BACK: (
        "We didn't hear from you, so we moved you back {places} {places_unit}."
    ),
    NotificationKind.NO_SHOW: "You were removed from the queue as a no-show.",
    NotificationKind.CANCELLED_BY_BUSINESS: (
        "{business} has closed the queue for today and cancelled your ticket."
    ),
}


def message(kind: NotificationKind, **fields: object) -> str:
    if kind == NotificationKind.MOVED_BACK:
        fields = {**fields, "places_unit": "place" if fields.get("places") == 1 else "places"}
    return _TEMPLATES[kind].format(**fields)
