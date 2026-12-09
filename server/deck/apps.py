from django.apps import AppConfig


class DeckConfig(AppConfig):
    name = 'deck'

    def ready(self):
        from . import user_profile  # noqa: F401  (records sign-ins: user_logged_in)
