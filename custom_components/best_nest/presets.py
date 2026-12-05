"""Starting points for the alert rules: the author's own house rules, made generic.

Pick a level and which cameras watch what; the rules are written into the options, where they can then be edited.
- away:  alerts while nobody's home (yard and inside critical, the front time-sensitive: deliveries and gardeners)
- night: + overnight (someone home, night time): the yard critical unless a door was just used ("probably one of us"),
         the front time-sensitive at night, with "Snooze 1/3 hours" for when it's one of you out there
- full:  + yard evenings while home, and "someone walking around the house" (a person on two sides within 3 minutes)
"""
from __future__ import annotations

import json
from typing import Any

PRESETS = ["away", "night", "full"]
NIGHT = "{{ now().hour >= 23 or now().hour < 6 }}"   # overnight mode; change it to your bedtime (or a helper's state)
NOBODY = "{{ camera_name }} · Nobody's home. Check the camera now!"


def _door_used(doors: list[str]) -> str:
    """A door opened, closed, locked or unlocked in the last 10 minutes: probably someone from inside."""
    return (f"{{{{ expand({json.dumps(doors)}) | selectattr('state', 'in', ['on', 'off', 'locked', 'unlocked']) "
            "| selectattr('last_changed', 'gt', now() - timedelta(minutes=10)) | list | count > 0 }}")


def build(preset: str, front: list[str], yard: list[str], inside: list[str], doors: list[str], motion: list[str],
          notify: list[str], guest: str | None = None) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Rules + settings for a preset. front/yard/inside: camera streams; doors/motion: binary sensor entities."""
    rules: list[dict[str, Any]] = []
    show = (yard + front + inside or [""])[0]
    if yard:
        rules.append({"id": "yard_away", "name": "Yard person while away", "cameras": yard, "when": ["away"],
                      "level": "critical", "message": NOBODY, "buttons": ["reset", "snooze"], "cooldown": 5})
    if front:
        rules.append({"id": "front_away", "name": "Front of the house while away", "cameras": front,
                      "events": ["person", "ring"], "when": ["away"], "level": "time-sensitive",
                      "message": "{{ camera_name }} · Nobody's home", "buttons": ["snooze"], "cooldown": 5})
    if doors:
        rules.append({"id": "doors_away", "name": "Door opened while away", "entities": doors, "when": ["away"],
                      "level": "critical", "title": "{{ entity_name }} opened!",
                      "message": "The {{ entity_name | lower }} opened and nobody's home. Check the cameras now!",
                      **({"camera": show} if show else {}), "buttons": ["reset"]})
    if inside or motion:
        rules.append({"id": "house_away", "name": "Someone inside while away", "cameras": inside, "entities": motion,
                      "when": ["away"], "level": "critical",
                      **({"camera": "{{ camera or '" + (inside or [show])[0] + "' }}"} if (inside or show) else {}),
                      "message": "{{ camera_name }} · Inside, nobody's home. Check the cameras now!",
                      "buttons": ["reset", "snooze"], "cooldown": 0.5})
    if preset in ("night", "full"):
        quiet = _door_used(doors) if doors else None
        if yard:
            rules.append({"id": "yard_overnight", "name": "Yard person overnight", "cameras": yard, "when": ["night"],
                          "conditions": ["{{ home }}"], "level": "critical", "buttons": ["its_me", "snooze"],
                          **({"quiet_when": quiet} if quiet else {}),
                          "title": "\U0001F6A8 {{ event_title }}", "message": "{{ camera_name }} · Overnight",
                          "cooldown": 2})
        if front:
            rules.append({"id": "front_home", "name": "Front of the house while home", "cameras": front,
                          "events": ["person", "ring"], "when": ["home"],
                          "level": "{{ 'time-sensitive' if night else 'active' }}", "always": ["ring"],
                          "buttons": ["snooze"], "snooze_hours": [3], "cooldown": 5, **({"quiet_when": quiet} if quiet else {})})
    if preset == "full":
        if yard:
            rules.append({"id": "yard_evening", "name": "Yard person while home, evenings", "cameras": yard,
                          "when": ["home"], "conditions": ["{{ not night }}", "{{ now().hour >= 20 or now().hour < 6 }}"],
                          "level": "time-sensitive", "buttons": ["its_me", "snooze"], "message": "{{ camera_name }} · Evening",
                          "cooldown": 5, **({"quiet_when": _door_used(doors)} if doors else {})})
        sides = {**({"front": front} if front else {}), **{y: [y] for y in yard}}
        if len(sides) > 1:
            rules.append({"id": "perimeter", "name": "Someone walking around the house", "cameras": front + yard,
                          "when": ["night", "away"], "snooze": False, "level": "critical",
                          "perimeter": {"sides": sides, "window": 180,
                                        "names": {k: ("front of the house" if k == "front" else k.replace("_", " ")) for k in sides}},
                          **({"quiet_when": "{{ not away and (snoozed or " + _door_used(doors)[3:-3] + ") }}"} if doors
                             else {"quiet_when": "{{ not away and snoozed }}"}),
                          "buttons": "{{ ['reset', 'snooze'] if away else ['its_me', 'snooze'] }}",
                          "title": "\U0001F6A8 Person walking around the house",
                          "message": ("{{ camera_name }} now, {{ names[others[0][1]] }} at "
                                      "{{ others[0][0] | timestamp_custom('%-I:%M %p') }} · "
                                      "{{ \"Nobody's home\" if away else 'Overnight' }}"),
                          "cooldown": 10})
    settings: dict[str, Any] = {"notify": notify, "night": NIGHT}
    if guest:
        settings["guest"] = guest
    return rules, settings
