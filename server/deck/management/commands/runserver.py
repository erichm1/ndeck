"""runserver listens on the whole LAN by default (0.0.0.0), not only on this PC.

The deck asks this manager for the lock state, now playing, Claude usage... over WiFi. With
Django's default (127.0.0.1) the deck can't reach it: it stays locked and the web panel shows
"Deck offline". `manage.py runserver 8000` now means 0.0.0.0:8000; give an address to change it
(`runserver 127.0.0.1:8000` for this PC only). LocalOnlyMiddleware still keeps the web panel
for this PC: the LAN reaches only the deck's own /api/board/ and /api/launch/ endpoints.
"""
from django.contrib.staticfiles.management.commands.runserver import Command as StaticRunserver


class Command(StaticRunserver):
    default_addr = "0.0.0.0"

    def on_bind(self, server_port):
        """Listening now: tell the deck, so it unlocks at once instead of finding out by asking."""
        super().on_bind(server_port)
        if not self.addr.startswith("127.") and self.addr not in ("localhost", "::1"):
            from deck import lock
            lock.hello(server_port)
