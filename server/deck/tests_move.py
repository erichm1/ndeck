"""Moving keys (POST /api/buttons/<id>/move/): to a free slot, swapping with a key, to another page, full pages."""
from unittest import mock

from django.contrib.auth.models import User
from django.test import Client, TestCase

from deck.models import Button, Device, Page


class MoveKeyTests(TestCase):
    def setUp(self):
        p = mock.patch("deck.lock.push")
        p.start()
        self.addCleanup(p.stop)
        self.dev = Device.objects.create(api_key="k" * 20)
        self.a = Page.objects.create(device=self.dev, name="A", order=0)
        self.b = Page.objects.create(device=self.dev, name="B", order=1)
        self.c = Client()
        self.c.force_login(User.objects.create_user("ana", password="pw-123456", is_staff=True))

    def key(self, page, pos, label):
        return Button.objects.create(page=page, position=pos, label=label, action="keys", key="F1")

    def move(self, btn, **data):
        return self.c.post(f"/api/buttons/{btn.pk}/move/", data, content_type="application/json")

    def where(self, btn):
        btn.refresh_from_db()
        return btn.page.name, btn.position

    def test_to_a_free_slot_on_the_same_page(self):
        k = self.key(self.a, 0, "one")
        r = self.move(k, page=self.a.pk, position=7)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self.where(k), ("A", 7))
        self.assertIsNone(r.json()["swapped"])

    def test_two_keys_swap_on_a_full_page(self):
        keys = [self.key(self.a, i, f"k{i}") for i in range(12)]
        r = self.move(keys[2], page=self.a.pk, position=9)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((self.where(keys[2]), self.where(keys[9])), (("A", 9), ("A", 2)))

    def test_to_another_page_and_swapping_across_full_pages(self):
        full_a = [self.key(self.a, i, f"a{i}") for i in range(12)]
        full_b = [self.key(self.b, i, f"b{i}") for i in range(12)]
        r = self.move(full_a[0], page=self.b.pk, position=5)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((self.where(full_a[0]), self.where(full_b[5])), (("B", 5), ("A", 0)))
        self.assertEqual((self.a.buttons.count(), self.b.buttons.count()), (12, 12))

    def test_first_free_slot_of_another_page(self):
        self.key(self.b, 0, "b0")
        k = self.key(self.a, 4, "x")
        r = self.move(k, page=self.b.pk)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self.where(k), ("B", 1))

    def test_a_full_page_without_a_slot_is_refused(self):
        for i in range(12):
            self.key(self.b, i, f"b{i}")
        k = self.key(self.a, 0, "x")
        r = self.move(k, page=self.b.pk)
        self.assertEqual(r.status_code, 409)
        self.assertEqual(self.where(k), ("A", 0))

    def test_only_pages_of_the_same_deck_and_real_slots(self):
        other = Page.objects.create(device=Device.objects.create(api_key="j" * 20), name="Other")
        k = self.key(self.a, 0, "x")
        self.assertEqual(self.move(k, page=other.pk, position=1).status_code, 400)
        self.assertEqual(self.move(k, page=self.a.pk, position=12).status_code, 400)
        self.assertEqual(self.move(k, page=self.a.pk, position="x").status_code, 400)
        self.assertEqual(self.where(k), ("A", 0))
