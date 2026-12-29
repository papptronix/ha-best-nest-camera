"""Best Nest Camera constants."""
from typing import Final

DOMAIN: Final = "best_nest"
ROOT: Final = "bestnest"            # the add-on's folder in the media folder (local/<ROOT>)
URL_BASE: Final = "/best_nest"      # the card's files
CARD: Final = "best-nest-history-card.js"
PANEL_URL: Final = "best-nest"      # the sidebar page
EVENT_UPDATE: Final = "bestnest_update"  # the add-on fires it for every file it adds
EVENT_RECORDING: Final = "bestnest_recording"  # the add-on: a recording started, or another event joined it
CONF_AI_TASK: Final = "ai_task_entity"   # optional: AI captions on the timeline
ADDON_CGI: Final = "http://127.0.0.1:1986/cgi-bin"  # the add-on's alert views (it runs on the host network)
SLOTS: Final = 10                     # alert views that go round (default; option alert_views)
CONF_SLOTS: Final = "alert_views"
EVENT_ALERT: Final = "bestnest_alert"  # the add-on: an alert's still is ready / its recording is done
EVENT_SNAPSHOT: Final = "bestnest_snapshot"   # the add-on saved a camera's frame {stream, t}
EVENT_LOOK: Final = "bestnest_look_ready"     # a quick look is ready {name, file, stream, ok}
CONF_CARS: Final = "known_vehicles"     # optional: the household's cars, for the AI (text, or an input_text entity)
CONF_RULES: Final = "rules"           # alert rules (rules.py)
CONF_SECURITY: Final = "security"     # their settings: presence, guest, night, notify...
CONF_TITLE: Final = "title"           # optional: the page's name in the sidebar and its header
DEFAULT_TITLE: Final = "Best Nest Camera"
CONF_TABS: Final = "camera_tabs"     # optional: the page's camera tabs [{name, cameras: [stream...]}]
CONF_REC_ALWAYS: Final = "record_always"   # cameras that record also while someone is home
CONF_REC_NEVER: Final = "record_never"     # cameras that never record (the rest: only while away)
