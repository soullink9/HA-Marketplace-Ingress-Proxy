"""sessions.py: the panel session tokens open one app, for one user, run out, and are cleaned up."""

from common import check

from custom_components.ingress_proxy import sessions
from custom_components.ingress_proxy.const import SESSION_TTL_SECONDS


def test_sessions():
    """Tokens open one app, run out, and are cleaned up."""
    clock = {"now": 1000.0}
    store = sessions.SessionStore(clock=lambda: clock["now"])
    token = store.create("music", "ann")
    check(
        "session: found for its app, with its user",
        store.find(token, "music") == sessions.Session("music", "ann", 1000.0 + SESSION_TTL_SECONDS),
    )
    check("session: not for another app", store.find(token, "z2m") is None)
    check("session: missing token", store.find(None, "music") is None and store.find("", "music") is None)
    check("session: unknown token", store.find("made-up", "music") is None)
    check("session: tokens differ", store.create("music", "ann") != token)
    clock["now"] += SESSION_TTL_SECONDS
    check("session: runs out", store.find(token, "music") is None)
    store.create("z2m", "ann")
    check("session: expired ones cleaned up on create", len(store) == 1)
    second = store.create("music", "ann")
    store.forget_app("z2m")
    check("session: forget one app", len(store) == 1 and store.find(second, "music") is not None)
    bobs = store.create("music", "bob")
    store.forget_user("ann")
    check("session: forget one user", store.find(second, "music") is None and store.find(bobs, "music") is not None)
