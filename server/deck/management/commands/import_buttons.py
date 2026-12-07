from django.core.management.base import BaseCommand

from deck.importer import import_defaults
from deck.models import Device


class Command(BaseCommand):
    help = "Import the built-in pages from ../src/buttons.h into the first device (creates it if needed)."

    def add_arguments(self, parser):
        parser.add_argument("--device", type=int, help="device id (default: first device)")
        parser.add_argument("--append", action="store_true", help="keep existing pages")

    def handle(self, *args, device=None, append=False, **opts):
        dev = Device.objects.get(pk=device) if device else None
        dev = import_defaults(dev, replace=not append)
        pages = dev.pages.count()
        buttons = sum(p.buttons.count() for p in dev.pages.all())
        self.stdout.write(self.style.SUCCESS(f"{dev}: {pages} pages, {buttons} buttons imported"))
