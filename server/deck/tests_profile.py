"""Profile & settings (user_profile.py): account, preferences, security (Vault minutes, sessions, recent
logins) and notifications; the Matrix screen saver's time; the Vault's own idle minutes."""
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from . import vault
from .models import LoginEvent, UserSettings

H = {"HTTP_X_NDECK_PANEL": "1"}
PASSWORD = "Correct-Horse-42"


class ProfileTests(TestCase):
    def setUp(self):
        p = mock.patch("deck.lock.push")
        p.start()
        self.addCleanup(p.stop)
        self.user = get_user_model().objects.create_user("ana", "ana@example.com", PASSWORD)
        self.c = APIClient()
        self.assertTrue(self.c.login(username="ana", password=PASSWORD))

    def get(self):
        return self.c.get("/api/me/", **H)

    def patch(self, data):
        return self.c.patch("/api/me/", data, format="json", **H)

    def test_defaults(self):
        r = self.get()
        self.assertEqual(r.status_code, 200, r.content)
        me = r.json()
        self.assertEqual((me["username"], me["email"]), ("ana", "ana@example.com"))
        s = me["settings"]
        self.assertEqual((s["start_tab"], s["pw_length"], s["vault_minutes"], s["notify_sync"]), ("keys", 14, 0, True))
        self.assertEqual(r["Cache-Control"], "no-store")

    def test_change_settings_and_email(self):
        r = self.patch({"email": "new@example.com", "settings": {"language": "pt-BR", "start_tab": "music",
                        "time_format": "12h", "pw_length": 10, "vault_minutes": 30, "notify_deck": False,
                        "avatar_color": "#3f6fd8", "vault_launch_delay": 6, "vault_launch_submit": False}})
        self.assertEqual(r.status_code, 200, r.content)
        s = UserSettings.objects.get(user=self.user)
        self.assertEqual((s.language, s.start_tab, s.time_format, s.pw_length, s.vault_minutes, s.notify_deck),
                         ("pt-BR", "music", "12h", 10, 30, False))
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, "new@example.com")

    def test_bad_values(self):
        for bad in ({"settings": {"pw_length": 7}}, {"settings": {"pw_length": 15}}, {"settings": {"language": "xx"}},
                    {"settings": {"avatar_color": "red"}}, {"settings": {"start_tab": "vault"}},
                    {"settings": {"vault_launch_delay": 1}}, {"email": "not-an-email"}):
            self.assertEqual(self.patch(bad).status_code, 400, bad)

    def test_only_the_panel_and_a_login(self):
        self.assertEqual(self.c.get("/api/me/").status_code, 403)                       # no X-NDeck-Panel
        self.assertEqual(APIClient().get("/api/me/", **H).status_code, 401)

    def test_change_password(self):
        r = self.c.post("/api/me/password/", {"current": "wrong", "new": "Another-Pass-77"}, format="json", **H)
        self.assertEqual(r.status_code, 400)
        r = self.c.post("/api/me/password/", {"current": PASSWORD, "new": "123"}, format="json", **H)
        self.assertEqual(r.status_code, 400)                                           # Django's own rules
        r = self.c.post("/api/me/password/", {"current": PASSWORD, "new": "Another-Pass-77"}, format="json", **H)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self.get().status_code, 200)                                  # this session stays in
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("Another-Pass-77"))

    def test_sign_out_other_sessions_and_recent_logins(self):
        other = APIClient()
        other.login(username="ana", password=PASSWORD)
        bob = get_user_model().objects.create_user("bob", "", PASSWORD)
        third = APIClient()
        third.login(username="bob", password=PASSWORD)
        self.assertEqual(self.get().json()["other_sessions"], 1)                       # not bob's
        self.c.post("/login/", {"username": "ana", "password": PASSWORD})             # a real sign-in is recorded
        r = self.c.post("/api/me/sign-out-others/", **H)
        self.assertEqual(r.json()["count"], 1)
        self.assertEqual(other.get("/api/me/", **H).status_code, 401)                 # signed out
        self.assertEqual(self.get().status_code, 200)                                 # this one stays
        self.assertEqual(third.get("/api/me/", **H).status_code, 200)                 # another login's stays
        self.assertTrue(LoginEvent.objects.filter(user=self.user).exists())
        self.assertEqual(self.get().json()["logins"][0]["agent"], "A browser")
        self.assertEqual(Session.objects.count(), 2)
        del bob

    def test_logins_keep_the_last_20(self):
        for _ in range(25):
            self.c.post("/login/", {"username": "ana", "password": PASSWORD})
            self.c.logout()
        self.assertEqual(LoginEvent.objects.filter(user=self.user).count(), LoginEvent.KEEP)

    @override_settings(DECK_VAULT_MINUTES=15)
    def test_vault_minutes_follow_the_login(self):
        session = {"_auth_user_id": str(self.user.pk)}
        self.assertEqual(vault.minutes(session), 15)
        self.patch({"settings": {"vault_minutes": 60}})
        self.assertEqual(vault.minutes(session), 60)
        self.assertEqual(vault.minutes(), 15)                                          # no login: the default


class AgentTests(TestCase):
    def test_short_names(self):
        from .user_profile import _agent
        self.assertEqual(_agent("Mozilla/5.0 (Windows NT 10.0) AppleWebKit/537.36 Chrome/131 Safari/537.36 Edg/131"), "Edge on Windows")
        self.assertEqual(_agent("Mozilla/5.0 (Linux; Android 14) Chrome/131 Mobile Safari/537.36"), "Chrome on Android")
        self.assertEqual(_agent(""), "A browser")
