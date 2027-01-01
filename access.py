"""AstrBot 4.30.5 session checks. Never call a plugin-supplied filter."""
from astrbot.core.utils import session_waiter as waiters


def permits(settings, origin):
    blocked = settings.get("id_blacklist") or []
    if not isinstance(blocked, list) or origin in {str(x).strip() for x in blocked}:
        return False
    if not settings["enable_id_white_list"]:
        return True
    items = settings["id_whitelist"]
    if not isinstance(items, list):
        return False
    allowed = {str(x).strip() for x in items} - {""}
    return not allowed or origin in allowed


def conflict(*origins):
    sessions = waiters.USER_SESSIONS
    if any(key in sessions for key in origins):
        return "SESSION_BUSY"
    # The dispatcher visits FILTERS before looking up the computed key.
    # A previous registration can outlive the dict entry it used to own.
    def standard(f):
        return type(f) is waiters.DefaultSessionFilter and "filter" not in vars(f)
    if (any(not standard(f) for f in waiters.FILTERS)
            or any(type(w) is not waiters.SessionWaiter or not standard(w.session_filter)
                   for w in sessions.values())):
        return "SESSION_FILTER_UNKNOWN"
    return ""