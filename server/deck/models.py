import re
import uuid

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.core.files.storage import default_storage
from django.db import models

from . import keymap


def default_api_key():
    """New devices start with the key from .env (DECK_API_KEY), the one the firmware is built with."""
    return settings.DECK_API_KEY


def default_host():
    return f"{settings.DECK_HOSTNAME}.local"


class Device(models.Model):
    """A NDeck board on the network."""
    name = models.CharField(max_length=60, default="NDeck")
    host = models.CharField(max_length=120, default=default_host,
                            help_text="Hostname or IP shown in the deck's Settings screen")
    api_key = models.CharField(max_length=60, default=default_api_key,
                               help_text="DECK_API_KEY from the .env file (the key flashed into the deck)")
    pc_url = models.CharField(max_length=120, blank=True,
                              help_text="Address the deck uses to reach this manager to open programs, "
                                        "e.g. http://192.168.1.20:8000. Blank = found automatically on sync.")
    # Idle screen (clock + weather)
    idle_minutes = models.PositiveSmallIntegerField(
        default=5, validators=[MaxValueValidator(240)],
        help_text="Show the clock & weather after this many minutes without a touch (0 = never)")
    weather_city = models.CharField(max_length=80, blank=True)
    latitude = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)
    THEMES = [(0, "Classic"), (1, "Neon"), (2, "Glossy"), (3, "Light"), (4, "E-ink"), (5, "HD")]
    theme = models.PositiveSmallIntegerField(default=0, choices=THEMES, help_text="Look of the buttons")
    icons_only = models.BooleanField(default=False,
                                     help_text="Hide the text of every button that has an icon")
    fahrenheit = models.BooleanField(default=False, help_text="°F and mph instead of °C and km/h")
    STOCK_RANGES = [("1d", "1 day"), ("5d", "5 days"), ("1mo", "1 month"), ("6mo", "6 months"), ("1y", "1 year")]
    stocks = models.CharField(max_length=60, blank=True,
                              help_text="Up to 3 stock symbols for the sleep screen, e.g. AAPL, MSFT, PETR4.SA")
    stock_range = models.CharField(max_length=4, default="1d", choices=STOCK_RANGES,
                                   help_text="Time span of the stock charts")
    music_on_idle = models.BooleanField(default=True, verbose_name="Music on the clock screen",
                                        help_text="While music plays on the PC (Spotify, Deezer, Apple Music, a browser...), "
                                                  "the clock screen shows the song, artist and cover")
    claude_on_idle = models.BooleanField(default=False, verbose_name="Claude Code usage on the clock screen",
                                         help_text="Tokens used by Claude Code on this PC (current 5-hour block and today)")
    show_position = models.BooleanField(default=True, verbose_name="Position and map on the clock screen",
                                        help_text="This PC's latitude and longitude (Windows Location) and a small "
                                                  "OpenStreetMap map around it")
    MATRIX_TIMES = [(0, "Disabled"), (30, "30 s"), (60, "1 min"), (180, "3 min")]
    matrix_seconds = models.PositiveSmallIntegerField(
        default=0, choices=MATRIX_TIMES, verbose_name="Matrix screen saver on the clock screen",
        help_text="Green falling characters take the whole screen for this long after the last card "
                  "(after Claude Code), then the clock comes back. 0 = off")
    player_after_minutes = models.PositiveSmallIntegerField(
        default=4, validators=[MaxValueValidator(240)], verbose_name="Show the player after (minutes)",
        help_text="While music plays and nobody touches the deck for this long, the audio player takes the "
                  "screen (also over the clock screen). 0 = never")
    active_profile = models.ForeignKey("Profile", null=True, blank=True, on_delete=models.SET_NULL,
                                       related_name="active_on",
                                       help_text="The profile being edited: the keys and settings of this device "
                                                 "are saved into it (on sync and when switching profiles)")
    wallpaper_keys = models.ForeignKey("Wallpaper", null=True, blank=True, on_delete=models.SET_NULL,
                                       related_name="+", verbose_name="Wallpaper behind the keys")
    wallpaper_clock = models.ForeignKey("Wallpaper", null=True, blank=True, on_delete=models.SET_NULL,
                                        related_name="+", verbose_name="Wallpaper of the clock screen")
    PHOTO_MODES = [(0, "Off"), (1, "In turn with the clock"), (2, "Photos only")]
    PHOTO_TIMES = [(10, "10 s"), (20, "20 s"), (30, "30 s"), (60, "1 min"), (180, "3 min"), (600, "10 min")]
    photos_mode = models.PositiveSmallIntegerField(
        default=0, choices=PHOTO_MODES, verbose_name="Photos on the standby screen",
        help_text="Full-screen photos of the library (with the time in a corner), after the clock's cards or "
                  "instead of the clock")
    photo_seconds = models.PositiveSmallIntegerField(default=30, choices=PHOTO_TIMES,
                                                     verbose_name="Show each photo for")
    PHOTO_EFFECTS = [(0, "None"), (1, "Fade through black"), (2, "Crossfade"), (3, "Slide"), (4, "Wipe"), (5, "Split"),
                     (6, "Box"), (7, "Blinds"), (8, "Checkerboard"), (9, "Dissolve"), (10, "Random")]   # FX_ in src/photo_fx.h
    photo_effect = models.PositiveSmallIntegerField(default=0, choices=PHOTO_EFFECTS, verbose_name="Photo transition",
                                                    help_text="How one photo turns into the next")
    key_opacity = models.PositiveSmallIntegerField(
        default=100, validators=[MinValueValidator(20), MaxValueValidator(100)],
        verbose_name="Key opacity (%)",
        help_text="100 = solid keys. Less lets the keys wallpaper show through the keys (E-ink stays solid).")
    firmware_auto_update = models.BooleanField(
        default=True, verbose_name="Update the firmware automatically",
        help_text="When this project has a newer firmware (FW_VERSION), build it and send it to the deck over WiFi.")
    optimize = models.BooleanField(
        default=False, verbose_name="Optimize",
        help_text="Faster syncs: only the pages chosen for Optimize (at most 4) go to the deck, in a compact "
                  "config, with the new icons compressed in one upload; a config the deck already has is not sent again.")
    last_status = models.JSONField(null=True, blank=True)
    last_seen = models.DateTimeField(null=True, blank=True)
    last_sync = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return self.name

    def deck_pages(self):
        """The pages the deck gets, in deck order: all of them, or with Optimize only the ones in
        its list (the first OptimizedPage.MAX pages while the list is empty)."""
        pages = self.pages.prefetch_related("buttons")
        if not self.optimize:
            return list(pages)
        chosen = list(pages.filter(optimized__isnull=False).order_by("optimized__order", "optimized__id"))
        return chosen[:OptimizedPage.MAX] or list(pages[:OptimizedPage.MAX])

    def deck_index(self, index):
        """The deck's index of the page at this index in the manager (None: not on the deck)."""
        ids = list(self.pages.values_list("id", flat=True))
        if not 0 <= index < len(ids):
            return None
        if not self.optimize:
            return index
        deck = [p.id for p in self.deck_pages()]
        return deck.index(ids[index]) if ids[index] in deck else None


class Page(models.Model):
    MAX_PER_DEVICE = 10       # the deck keeps all pages in one RAM block (~1.2 KB each) next to BLE + WiFi
    device = models.ForeignKey(Device, related_name="pages", on_delete=models.CASCADE)
    name = models.CharField(max_length=24)
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["device", "order", "id"]

    def __str__(self):
        return f"{self.device} / {self.name}"

    def to_layout(self):
        """This page in the Profile.layout format (what copy / paste and templates use)."""
        return {"name": self.name, "buttons": [
            {**{f: getattr(b, f) for f in LAYOUT_FIELDS}, "icon_image": b.icon_image.name or ""}
            for b in self.buttons.all()]}

    @classmethod
    def from_layout(cls, device, data, order=None, name=None):
        """A new page on the device from {"name", "buttons": [...]} (a profile's page, a template
        or a copied page). Unknown fields are ignored; a deleted macro leaves the key without one."""
        if order is None:
            last = device.pages.order_by("-order").first()
            order = last.order + 1 if last else 0
        page = cls.objects.create(device=device, name=str(name or data.get("name") or "Page")[:24], order=order)
        used = set()
        for b in data.get("buttons", []):
            fields = {f: b[f] for f in LAYOUT_FIELDS if f in b}
            pos = fields.get("position")
            if not isinstance(pos, int) or not 0 <= pos < 12 or pos in used:
                continue
            used.add(pos)
            if fields.get("macro_id") and not Macro.objects.filter(pk=fields["macro_id"]).exists():
                fields["macro_id"] = None
            Button.objects.create(page=page, icon_image=_safe_icon(b.get("icon_image")), **_clean(fields))
        return page


class OptimizedPage(models.Model):
    """A page in the Optimize list: with Optimize on, only these pages go to the deck, in this order."""
    MAX = 4
    page = models.OneToOneField(Page, related_name="optimized", on_delete=models.CASCADE)
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order", "id"]

    def __str__(self):
        return f"{self.page} (Optimize #{self.order + 1})"

    @classmethod
    def of(cls, device):
        return cls.objects.filter(page__device=device).select_related("page")


def _clean(fields):
    """Fit pasted / imported key data to the model (the clipboard text can be edited by hand)."""
    for f in Button._meta.concrete_fields:
        v = fields.get(f.name)
        if v is None:
            continue
        if isinstance(f, models.CharField):
            fields[f.name] = str(v)[:f.max_length]
        elif isinstance(f, models.BooleanField):
            fields[f.name] = bool(v)
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", fields.get("color", "#000000")):
        fields.pop("color")
    if fields.get("action") not in dict(Button.ACTIONS):
        fields["action"] = "none"
    if fields.get("key"):
        try:
            keymap.key_code(fields["key"])
        except ValueError:
            fields["key"] = ""
    if fields.get("media") and fields["media"] not in keymap.MEDIA_KEYS:
        fields["media"] = ""
    if not isinstance(fields.get("macro_id"), (int, type(None))):
        fields["macro_id"] = None
    fields["label"] = fields.get("label") or "Key"
    return fields


def _safe_icon(name):
    """A stored picture icon by name, only if it is one of ours and still on disk."""
    name = str(name or "")
    if not re.fullmatch(r"icons/[\w.\- ]+", name) or not default_storage.exists(name):
        return ""
    return name


hex_color = RegexValidator(r"^#[0-9a-fA-F]{6}$", "Use a colour like #2e8b57")


class Macro(models.Model):
    """Recorded / edited key sequence the deck plays over Bluetooth (see deck/macros.py)."""
    name = models.CharField(max_length=40, unique=True)
    steps = models.JSONField(default=list, blank=True)
    PLAY_MODES = [
        ("once", "Play once"),
        ("repeat", "Repeat a number of times"),
        ("toggle", "Toggle: start / stop with a touch"),
        ("hold", "While the key is held"),
        ("sequence", "Sequence: one step per touch"),
    ]
    DELAY_MODES = [
        ("record", "Recorded delays"),
        ("fixed", "Fixed delay between steps"),
        ("none", "No delays"),
    ]
    repeat = models.PositiveSmallIntegerField(default=1, validators=[MinValueValidator(1), MaxValueValidator(50)],
                                              help_text="Play it this many times (Repeat mode)")
    play_mode = models.CharField(max_length=10, choices=PLAY_MODES, default="once",
                                 help_text="What a touch of its key does")
    delay_mode = models.CharField(max_length=10, choices=DELAY_MODES, default="record",
                                  help_text="Pauses between the steps")
    fixed_delay_ms = models.PositiveIntegerField(default=50, validators=[MaxValueValidator(60000)],
                                                 help_text="Pause between steps (Fixed delay mode)")
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    def board_ops(self):
        from .macros import board_ops
        return board_ops(self.steps, self.delay_mode, self.fixed_delay_ms, self.play_mode == "sequence")

    @property
    def board_mode(self) -> int:
        from .macros import PLAY_MODES
        return PLAY_MODES.index(self.play_mode) if self.play_mode in PLAY_MODES else 0


class Button(models.Model):
    ACTIONS = [
        ("keys", "Keyboard shortcut (tap)"),
        ("macro", "Macro (recorded key sequence)"),
        ("app", "Open a program / file / website on the PC"),
        ("hold", "Keyboard shortcut (hold while touching)"),
        ("media", "Media key"),
        ("text", "Type text"),
        ("sleep", "Sleep: show the clock & weather screen"),
        ("player", "Audio player: what is playing on the PC"),
        ("claude", "Claude Code: usage view on the deck"),
        ("markets", "Markets: a stock's chart and paper trades on the deck"),
        ("prompt", "Prompt: ask the local AI (Ollama) from the deck"),
        ("monitor", "Monitor: this PC and the deck, live"),
        ("pc", "PC companion only (serial)"),
        ("none", "Label only"),
    ]
    MEDIA_CHOICES = [(k, k.replace("_", " ").title()) for k in keymap.MEDIA_KEYS]

    page = models.ForeignKey(Page, related_name="buttons", on_delete=models.CASCADE)
    position = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(0), MaxValueValidator(11)],
        help_text="0..11, left to right, top to bottom")
    label = models.CharField(max_length=12)
    sublabel = models.CharField(max_length=14, blank=True)
    color = models.CharField(max_length=7, default="#52555a", validators=[hex_color])

    icon_name = models.CharField(max_length=60, blank=True,
                                 help_text="Material icon name, e.g. volume_up (tinted white)")
    icon_image = models.ImageField(upload_to="icons/", blank=True,
                                   help_text="Your own picture (PNG with transparency works best). "
                                             "Overrides icon_name.")

    action = models.CharField(max_length=8, choices=ACTIONS, default="keys")
    ctrl = models.BooleanField(default=False)
    shift = models.BooleanField(default=False)
    alt = models.BooleanField(default=False)
    gui = models.BooleanField(default=False, help_text="Windows / Cmd key")
    key = models.CharField(max_length=12, blank=True, help_text="a, 1, F1, ESC, TAB, SPACE, UP ...")
    media = models.CharField(max_length=40, blank=True, choices=MEDIA_CHOICES)
    text = models.CharField(max_length=200, blank=True, help_text="\\n presses Enter")
    app_target = models.CharField(max_length=500, blank=True,
                                  help_text="Program, shortcut, file, folder or URL to open on the PC")
    hide_label = models.BooleanField(default=False, help_text="Show only the icon (no text)")
    app_args = models.CharField(max_length=300, blank=True, help_text="Command-line arguments (optional)")
    macro = models.ForeignKey(Macro, null=True, blank=True, on_delete=models.SET_NULL, related_name="buttons",
                              help_text="For the Macro action")

    class Meta:
        ordering = ["page", "position"]
        constraints = [
            models.UniqueConstraint(fields=["page", "position"], name="unique_button_position"),
        ]

    def __str__(self):
        return f"{self.page} #{self.position} {self.label}"

    @property
    def has_icon(self):
        return bool(self.icon_image) or bool(self.icon_name)

    @property
    def icon_only(self):
        """Drawn without text: the button (or the whole deck) is set to icons only."""
        return self.has_icon and (self.hide_label or self.page.device.icons_only)

    @property
    def icon_filename(self):
        return f"b{self.pk}.ic" if self.has_icon else ""

    @property
    def mods(self):
        return sum(bit for name, bit in keymap.MOD_BITS.items() if getattr(self, name))

    def to_board(self):
        """JSON object for the firmware (see parseConfig in src/main.cpp)."""
        d = {
            "label": self.label,
            "sub": self.sublabel,
            "color": keymap.hex_to_rgb565(self.color),
            "type": keymap.ACTION_TYPES[self.action],
        }
        if self.has_icon:
            d["icon"] = self.icon_filename
        if self.hide_label:
            d["hide"] = True
        if self.action in ("keys", "hold"):
            d["mods"] = self.mods
            d["key"] = keymap.key_code(self.key)
        elif self.action == "media":
            d["media"] = list(keymap.MEDIA_KEYS[self.media])
        elif self.action == "text":
            d["text"] = self.text.replace("\\n", "\n")
        elif self.action == "app":
            d["id"] = self.pk            # the deck asks the manager to open button <id>
        elif self.action == "macro":
            if self.macro is None:
                d["type"] = keymap.ACTION_TYPES["none"]
            else:
                d["macro"] = self.macro.board_ops()
                d["rep"] = self.macro.repeat if self.macro.play_mode == "repeat" else 1
                d["mode"] = self.macro.board_mode
        return d


# Button fields stored in a profile's layout snapshot
LAYOUT_FIELDS = ["position", "label", "sublabel", "hide_label", "color", "icon_name", "action",
                 "ctrl", "shift", "alt", "gui", "key", "media", "text", "app_target", "app_args", "macro_id"]
SETTING_FIELDS = ["theme", "icons_only", "idle_minutes", "fahrenheit",
                  "weather_city", "latitude", "longitude", "stocks", "stock_range", "music_on_idle",
                  "player_after_minutes", "claude_on_idle", "matrix_seconds"]


class Profile(models.Model):
    """A saved deck configuration: look (theme, icons only), idle screen and, optionally,
    all pages and buttons. Apply it to a device from the admin, then sync."""
    name = models.CharField(max_length=60, unique=True)
    description = models.CharField(max_length=200, blank=True)
    theme = models.PositiveSmallIntegerField(default=0, choices=Device.THEMES)
    icons_only = models.BooleanField(default=False, help_text="Hide the text of every button that has an icon")
    idle_minutes = models.PositiveSmallIntegerField(default=5, validators=[MaxValueValidator(240)],
                                                    help_text="Clock & weather after N minutes (0 = never)")
    fahrenheit = models.BooleanField(default=False)
    stocks = models.CharField(max_length=60, blank=True)
    stock_range = models.CharField(max_length=4, default="1d", choices=Device.STOCK_RANGES)
    music_on_idle = models.BooleanField(default=True, verbose_name="Music on the clock screen")
    player_after_minutes = models.PositiveSmallIntegerField(default=4, validators=[MaxValueValidator(240)],
                                                            verbose_name="Show the player after (minutes)")
    claude_on_idle = models.BooleanField(default=False, verbose_name="Claude Code usage on the clock screen")
    matrix_seconds = models.PositiveSmallIntegerField(default=0, choices=Device.MATRIX_TIMES,
                                                      verbose_name="Matrix screen saver on the clock screen")
    weather_city = models.CharField(max_length=80, blank=True)
    latitude = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)
    layout = models.JSONField(null=True, blank=True,
                              help_text="Pages and buttons saved with the profile (empty = settings only)")
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    @property
    def button_count(self):
        return sum(len(p["buttons"]) for p in self.layout or [])

    @property
    def page_count(self):
        return len(self.layout or [])

    def page_layout(self, index, device=None):
        """One saved page (the live one when the profile is the device's active profile)."""
        if device is not None and device.active_profile_id == self.pk:
            pages = list(device.pages.prefetch_related("buttons"))
            return pages[index].to_layout() if 0 <= index < len(pages) else None
        layout = self.layout or []
        return layout[index] if 0 <= index < len(layout) else None

    @staticmethod
    def layout_of(device):
        return [p.to_layout() for p in device.pages.prefetch_related("buttons")]

    @classmethod
    def from_device(cls, device, name, with_layout=True):
        profile = cls(name=name, **{f: getattr(device, f) for f in SETTING_FIELDS})
        if with_layout:
            profile.layout = cls.layout_of(device)
        profile.save()
        return profile

    def capture(self, device):
        """Save the device's current settings, pages and keys into this profile."""
        for f in SETTING_FIELDS:
            setattr(self, f, getattr(device, f))
        self.layout = self.layout_of(device)
        self.save()

    def activate_on(self, device):
        """Make this the device's profile: the edits of the profile active until now are saved into
        it, then this profile's settings and keys are loaded (a settings-only profile keeps the keys)."""
        from django.db import transaction
        with transaction.atomic():
            current = device.active_profile
            if current is not None and current.pk != self.pk:
                current.capture(device)
            if current is None or current.pk != self.pk:
                self.apply_to(device, with_layout=bool(self.layout))
            if not self.layout:              # from now on it has its own keys
                self.capture(device)
            device.active_profile = self
            device.save(update_fields=["active_profile"])

    def apply_to(self, device, with_layout=True):
        """Copy the settings (and the saved pages/buttons, replacing the device's) to a device."""
        from django.db import transaction
        with transaction.atomic():
            for f in SETTING_FIELDS:
                setattr(device, f, getattr(self, f))
            device.save()
            if with_layout and self.layout:
                device.pages.all().delete()
                for order, p in enumerate(self.layout):
                    Page.from_layout(device, p, order=order)


class SyncLog(models.Model):
    """One call to the deck: a 'Sync to deck' (what was sent), or a key press, page change, brightness...
    from the web panel or the phone remote. Every request to the board, how long it took, why it
    failed, and which app asked. Searched with the query bar in the Logs tab (see deck/log_query.py)."""
    SOURCES = [("web", "Web page"), ("admin", "Admin"), ("api", "API")]
    CLIENTS = [("desktop", "Web panel"), ("phone", "Phone"), ("", "Other")]   # clients.py: D / P
    KEEP = 1000                       # newest logs kept; older ones are deleted on each sync

    device = models.ForeignKey(Device, on_delete=models.CASCADE, related_name="sync_logs")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    source = models.CharField(max_length=10, choices=SOURCES, default="api")
    action = models.CharField(max_length=20, default="sync", db_index=True,
                              help_text="sync, press, page, brightness, macro, player, claude, idle...")
    client = models.CharField(max_length=10, choices=CLIENTS, blank=True, db_index=True,
                              help_text="The app that called the deck (empty: the admin, a script, the manager)")
    host = models.CharField(max_length=120, blank=True)
    ok = models.BooleanField(default=False)
    status_code = models.PositiveSmallIntegerField(null=True, blank=True,
                                                   help_text="Last HTTP status the deck answered (empty = no answer)")
    duration_ms = models.FloatField(default=0)
    pages = models.PositiveSmallIntegerField(default=0)
    icons = models.PositiveSmallIntegerField(default=0)
    icons_sent = models.PositiveSmallIntegerField(default=0)
    bytes_sent = models.PositiveIntegerField(default=0)
    error = models.TextField(blank=True)
    warning = models.TextField(blank=True)
    steps = models.JSONField(default=list, blank=True,
                             help_text="Every request: method, path, status, ms, bytes, error")
    details = models.JSONField(default=dict, blank=True, help_text="The sync result (searchable with json.<path>)")

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.created_at:%Y-%m-%d %H:%M:%S} {self.device} {'ok' if self.ok else 'failed'}"

    @classmethod
    def prune(cls):
        old = cls.objects.order_by("-created_at").values_list("pk", flat=True)[cls.KEEP:cls.KEEP + 500]
        cls.objects.filter(pk__in=list(old)).delete()


class FirmwareSighting(models.Model):
    """Version tracker: each firmware version the manager has seen on a deck, first and last time."""
    device = models.ForeignKey(Device, on_delete=models.CASCADE, related_name="firmware_seen")
    version = models.CharField(max_length=20)
    first_seen = models.DateTimeField(auto_now_add=True)
    last_seen = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-first_seen"]
        unique_together = [("device", "version")]

    def __str__(self):
        return f"{self.device} v{self.version}"

    @classmethod
    def note(cls, device, version):
        if not version or not device or not device.pk:
            return
        from .changelog import normalize
        obj, created = cls.objects.get_or_create(device=device, version=normalize(version)[:20])
        if not created:
            obj.save(update_fields=["last_seen"])


class Wallpaper(models.Model):
    """A picture for the deck (320x240): behind the keys and/or on the clock screen. The upload is kept
    as it is; the formatting below is applied when it is sent (see wallpapers.py)."""
    FITS = [("cover", "Fill (crop)"), ("contain", "Fit (bars)"), ("stretch", "Stretch")]
    POSITIONS = [("center", "Center"), ("top", "Top"), ("bottom", "Bottom"), ("left", "Left"), ("right", "Right")]
    name = models.CharField(max_length=60)
    image = models.ImageField(upload_to="wallpapers/")
    fit = models.CharField(max_length=8, choices=FITS, default="cover")
    position = models.CharField(max_length=8, choices=POSITIONS, default="center")
    zoom = models.PositiveSmallIntegerField(default=100, validators=[MinValueValidator(100), MaxValueValidator(300)],
                                            help_text="% (100 = the whole picture)")
    brightness = models.SmallIntegerField(default=0, validators=[MinValueValidator(-80), MaxValueValidator(80)],
                                          help_text="-80 (darker, keeps keys and text readable) to +80")
    contrast = models.SmallIntegerField(default=0, validators=[MinValueValidator(-80), MaxValueValidator(80)])
    saturation = models.SmallIntegerField(default=0, validators=[MinValueValidator(-100), MaxValueValidator(100)],
                                          help_text="-100 = black and white")
    blur = models.PositiveSmallIntegerField(default=0, validators=[MaxValueValidator(20)], help_text="pixels")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]

    def __str__(self):
        return self.name


class Photo(models.Model):
    """A photo of the library for the standby screen. The upload is kept as it is; the deck gets a small
    320x240 JPEG of it (see photos.py)."""
    name = models.CharField(max_length=60)
    image = models.ImageField(upload_to="photos/")
    fit = models.CharField(max_length=8, choices=Wallpaper.FITS, default="cover")
    position = models.CharField(max_length=8, choices=Wallpaper.POSITIONS, default="center")
    on_deck = models.BooleanField(default=True, verbose_name="Show it on the deck")
    order = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    # the rest of a wallpaper's formatting (wallpapers.formatted): photos are shown as they are
    zoom, brightness, contrast, saturation, blur = 100, 0, 0, 0, 0

    class Meta:
        ordering = ["order", "pk"]

    def __str__(self):
        return self.name


class PasswordResetCode(models.Model):
    """'Forgot password': a 6-digit code shown on the deck (and emailed when SMTP is set), valid 10 minutes."""
    TTL_MINUTES = 10
    MAX_TRIES = 5
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="reset_codes")
    code = models.CharField(max_length=6)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    tries = models.PositiveSmallIntegerField(default=0)
    used = models.BooleanField(default=False)

    class Meta:
        ordering = ["-created_at"]

    @classmethod
    def active(cls):
        from django.utils import timezone
        return cls.objects.filter(used=False, expires_at__gt=timezone.now(), tries__lt=cls.MAX_TRIES).first()


class VaultCode(models.Model):
    """Vault 2FA, both ways: a 6-digit code shown on the deck and typed into the web panel's Vault tab,
    or shown in the Vault tab and typed on the deck's keypad. Valid 5 minutes, 5 tries. It opens the
    vault for the login session that asked for it (vault.py)."""
    TTL_MINUTES = 5
    MAX_TRIES = 5
    VIA = [("deck", "Shown on the deck, typed on the PC"), ("pc", "Shown on the PC, typed on the deck's keypad")]
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="vault_codes")
    session_key = models.CharField(max_length=40)
    via = models.CharField(max_length=4, choices=VIA, default="deck")
    PURPOSES = [("vault", "The Vault"), ("trading", "Trading (the Markets tab)"), ("prompts", "Prompts")]
    purpose = models.CharField(max_length=8, choices=PURPOSES, default="vault")   # which lock it opens
    code = models.CharField(max_length=6)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    tries = models.PositiveSmallIntegerField(default=0)
    used = models.BooleanField(default=False)

    class Meta:
        ordering = ["-created_at"]

    @classmethod
    def active(cls):
        """The code the deck shows now (one at a time), or None."""
        from django.utils import timezone
        return cls.objects.filter(used=False, expires_at__gt=timezone.now(), tries__lt=cls.MAX_TRIES).first()


class VaultEntry(models.Model):
    """A Vault item (admins only). Everything typed into it is encrypted in data (vault.py, with
    DECK_VAULT_KEY from .env): title, username, password, address, notes, folder and extra fields.
    Only its kind, the favourite star and the dates are plain."""
    KINDS = [("login", "Login"), ("card", "Payment card"), ("wifi", "WiFi"), ("server", "Server"),
             ("note", "Secure note"), ("other", "Other")]
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="vault_entries")
    kind = models.CharField(max_length=10, choices=KINDS, default="login")
    favorite = models.BooleanField(default=False)
    data = models.TextField(help_text="Encrypted (Fernet)")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-favorite", "-updated_at"]
        verbose_name_plural = "vault entries"

    def __str__(self):
        return f"Vault entry {self.pk} ({self.kind})"


class UserSettings(models.Model):
    """A login's own settings, from the web panel's Profile & settings (user_profile.py)."""
    TABS = [("home", "Home"), ("profiles", "Profiles"), ("keys", "Keys"), ("macros", "Macros"), ("music", "Music"),
            ("clock", "Clock screen"), ("claude", "Claude"), ("wallpapers", "Wallpapers"), ("device", "Device"),
            ("logs", "Logs")]
    TIME_FORMATS = [("", "As the language does"), ("24h", "24-hour"), ("12h", "12-hour (AM / PM)")]
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="ndeck_settings")
    avatar_color = models.CharField(max_length=7, default="#44d62c")
    photo = models.BinaryField(null=True, blank=True, editable=False,
                               help_text="Profile photo: a 256 x 256 JPEG (user_profile.photo); none = the initial on the colour")
    photo_at = models.DateTimeField(null=True, blank=True, editable=False, help_text="When the photo was set (its URL changes with it)")
    language = models.CharField(max_length=8, blank=True, help_text="'' = the language picked in this browser")
    start_tab = models.CharField(max_length=12, choices=TABS, default="home")
    time_format = models.CharField(max_length=3, choices=TIME_FORMATS, blank=True, default="")
    pw_length = models.PositiveSmallIntegerField(default=14, validators=[MinValueValidator(8), MaxValueValidator(14)],
                                                 help_text="The password generator's starting length")
    vault_minutes = models.PositiveSmallIntegerField(default=0, validators=[MaxValueValidator(120)],
                                                     help_text="The Vault locks after this many idle minutes "
                                                               "(0 = the manager's DECK_VAULT_MINUTES)")
    vault_launch_delay = models.PositiveSmallIntegerField(default=4, validators=[MinValueValidator(2), MaxValueValidator(15)],
                                                          help_text="Vault Launch: seconds the page gets to load")
    vault_launch_submit = models.BooleanField(default=True, help_text="Vault Launch presses Enter after the password")
    notify_sync = models.BooleanField(default=True, help_text="A toast when a sync is done")
    notify_deck = models.BooleanField(default=True, help_text="A toast when the deck goes offline or comes back")
    notify_firmware = models.BooleanField(default=True, help_text="A toast about firmware updates")
    notify_trades_bot = models.BooleanField(default=True, help_text="A toast when the bot buys, sells or closes a trade")
    notify_trades_me = models.BooleanField(default=True, help_text="A toast when you (or a strategy) buy, sell or close a trade")

    class Meta:
        verbose_name_plural = "user settings"

    def __str__(self):
        return f"Settings of {self.user}"


class LoginEvent(models.Model):
    """A sign-in, for the Security list in Profile & settings (the last LoginEvent.KEEP per login)."""
    KEEP = 20
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="ndeck_logins")
    at = models.DateTimeField(auto_now_add=True)
    ip = models.CharField(max_length=45, blank=True)
    client = models.CharField(max_length=10, blank=True)      # "desktop" (this PC) or "phone"
    agent = models.CharField(max_length=160, blank=True)

    class Meta:
        ordering = ["-at"]


class PaperAccount(models.Model):
    """The Markets tab's practice account (deck/paper.py): paper money in US dollars, one per login.
    balance = money put in + closed trades' profit; the open trades are valued live."""
    START = 10_000
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="paper_account")
    balance = models.FloatField(default=START)
    deposited = models.FloatField(default=START)          # all the money put in (start + deposits)
    created = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Paper account of {self.user}"


class PaperTrade(models.Model):
    """One paper trade. Prices are in the symbol's currency; fx is US dollars per unit of it."""
    account = models.ForeignKey(PaperAccount, on_delete=models.CASCADE, related_name="trades")
    symbol = models.CharField(max_length=20)
    side = models.SmallIntegerField()                     # +1 buy (long), -1 sell (short)
    qty = models.FloatField()
    entry = models.FloatField()
    sl = models.FloatField(null=True, blank=True)         # stop loss
    tp = models.FloatField(null=True, blank=True)         # take profit
    currency = models.CharField(max_length=8, default="USD")
    fx_entry = models.FloatField(default=1)
    opened = models.DateTimeField(auto_now_add=True)
    via = models.CharField(max_length=8, default="panel")  # "panel" or "deck"
    closed = models.DateTimeField(null=True, blank=True)
    exit = models.FloatField(null=True, blank=True)
    profit = models.FloatField(null=True, blank=True)     # in US dollars, when closed
    why = models.CharField(max_length=16, blank=True)     # Closed, Stop loss, Take profit, Stop out, Reset
    uid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)           # the opening transaction
    close_uid = models.UUIDField(null=True, blank=True, unique=True, editable=False)  # the closing one

    class Meta:
        ordering = ["-opened"]


class PaperDeposit(models.Model):
    """Money put into a paper account (the start, an admin's test deposit, a reset)."""
    account = models.ForeignKey(PaperAccount, on_delete=models.CASCADE, related_name="deposits")
    amount = models.FloatField()
    kind = models.CharField(max_length=8, default="deposit")   # start, deposit, reset
    at = models.DateTimeField(auto_now_add=True)
    uid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)

    class Meta:
        ordering = ["-at"]


class PriceAlert(models.Model):
    """A price the Markets tab watches for (deck/alerts.py): a buy alert fires when the price falls to it
    or below, a sell alert when it rises to it or above. It fires once; the panel shows a window."""
    SIDES = [("buy", "Buy"), ("sell", "Sell")]
    uid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="price_alerts")
    symbol = models.CharField(max_length=20)
    side = models.CharField(max_length=4, choices=SIDES)
    price = models.FloatField()
    note = models.CharField(max_length=80, blank=True)       # why: "Lower Bollinger band", the user's words
    price_then = models.FloatField(null=True, blank=True)    # the price when it was set
    created = models.DateTimeField(auto_now_add=True)
    fired_at = models.DateTimeField(null=True, blank=True)
    fired_price = models.FloatField(null=True, blank=True)

    class Meta:
        ordering = ["-created"]


class TradingBot(models.Model):
    """The Markets bot of one login (deck/bot.py): it trades the paper account by itself while `on`,
    from the stocks' forecasts, confirmed by the trend. Only its own trades (via "bot")."""
    HORIZONS = [("1w", "1 week"), ("1m", "1 month"), ("3m", "3 months")]
    SKILLS = [("none", "Any forecast"), ("weak", "Weak skill or better"), ("some", "Some skill")]
    PACES = [("careful", "Careful"), ("active", "Active"), ("always", "Always in the market")]
    ROUNDS = [(1, "Every minute"), (5, "Every 5 minutes"), (15, "Every 15 minutes")]
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="trading_bot")
    on = models.BooleanField(default=False)
    symbols = models.JSONField(default=list, blank=True)
    horizon = models.CharField(max_length=2, choices=HORIZONS, default="1m")
    min_chance = models.FloatField(default=0.58)            # the forecast's chance of a rise to buy (of a fall to sell)
    min_skill = models.CharField(max_length=4, choices=SKILLS, default="none")
    risk_pct = models.FloatField(default=1.0)               # of the equity lost if a stop loss is hit
    max_alloc_pct = models.FloatField(default=20.0)         # of the equity in one symbol at most
    max_positions = models.SmallIntegerField(default=30)
    allow_short = models.BooleanField(default=False)
    learn = models.BooleanField(default=False)              # filter its signals with what it learned (forecast/learn.py)
    loss_limit_pct = models.FloatField(default=10.0)        # the bot turns itself off after losing this much
    pace = models.CharField(max_length=8, choices=PACES, default="careful")   # how picky it is (deck/bot.py)
    round_min = models.SmallIntegerField(choices=ROUNDS, default=1)          # a round every this many minutes
    started = models.DateTimeField(null=True, blank=True)
    start_equity = models.FloatField(null=True, blank=True)
    last_run = models.DateTimeField(null=True, blank=True)
    state = models.JSONField(default=dict, blank=True)      # what it thinks of each symbol now
    error = models.CharField(max_length=200, blank=True)


class BotLog(models.Model):
    """What the bot did: on, off, buy, sell, close, skip, error. `data` holds the numbers behind it."""
    bot = models.ForeignKey(TradingBot, on_delete=models.CASCADE, related_name="log")
    at = models.DateTimeField(auto_now_add=True)
    symbol = models.CharField(max_length=20, blank=True)
    act = models.CharField(max_length=8)
    note = models.CharField(max_length=40, blank=True)      # the reason, as a key the panel words
    data = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-at", "-id"]


class PromptSettings(models.Model):
    """Prompts (deck/llm.py): the local model that answers, and how prompts are spoken and heard.
    One row (pk=1)."""
    SPEAK = [("off", "Off"), ("pc", "PC speakers"), ("deck", "Deck speaker"), ("both", "PC and deck")]
    LANGS = [("pt", "Português"), ("en", "English"), ("es", "Español"), ("fr", "Français"), ("de", "Deutsch"),
             ("it", "Italiano")]
    ollama_url = models.CharField(max_length=120, default="http://127.0.0.1:11434")
    model = models.CharField(max_length=80, default="qwen2.5:1.5b")
    system = models.TextField(max_length=1000, blank=True, default="")      # extra instructions for the model
    speak = models.CharField(max_length=4, choices=SPEAK, default="pc")    # where answers are read aloud
    auto_speak = models.BooleanField(default=False)                         # read every answer when it ends
    voice = models.CharField(max_length=80, blank=True)                     # a Windows voice ("" = one for the language)
    lang = models.CharField(max_length=2, choices=LANGS, default="pt")      # speech to text, and the voice
    max_words = models.PositiveSmallIntegerField(default=120)               # answers short enough for the deck
    # memory (deck/rag.py): the conversation, and what the model looks up before it answers
    conversation = models.ForeignKey("Conversation", null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="+")                       # the one prompts go on in now
    memory_turns = models.PositiveSmallIntegerField(default=6)              # earlier turns sent again (0: none)
    memory_minutes = models.PositiveSmallIntegerField(default=60)           # quiet this long: a new conversation
    rag = models.BooleanField(default=True)                                 # look things up before answering
    rag_chats = models.BooleanField(default=True)                           # in older conversations
    rag_notes = models.BooleanField(default=True)                           # in the notes and files
    rag_config = models.BooleanField(default=True)                          # in the deck's configuration
    rag_market = models.BooleanField(default=True)                          # in the markets: NUI.os, Trading open
    rag_k = models.PositiveSmallIntegerField(default=4)                     # pieces added to a prompt at most
    embed_model = models.CharField(max_length=80, default="nomic-embed-text")
    actions = models.BooleanField(default=True)                             # prompts may act (deck/actions.py)

    @classmethod
    def get(cls):
        return cls.objects.get_or_create(pk=1)[0]


class Prompt(models.Model):
    """A prompt for the local model, typed (or spoken) on the deck or in the web panel, and its answer."""
    STATES = [("wait", "Waiting"), ("run", "Answering"), ("done", "Done"), ("error", "Failed"), ("stop", "Stopped"),
              ("ask", "Waiting for Confirm")]
    uid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    device = models.ForeignKey(Device, null=True, blank=True, on_delete=models.SET_NULL)
    source = models.CharField(max_length=5, default="deck")                 # deck or web
    text = models.TextField(max_length=2000)
    answer = models.TextField(blank=True)
    model = models.CharField(max_length=80, blank=True)
    state = models.CharField(max_length=5, choices=STATES, default="wait")
    error = models.CharField(max_length=200, blank=True)
    created = models.DateTimeField(auto_now_add=True)
    finished = models.DateTimeField(null=True, blank=True)
    conversation = models.ForeignKey("Conversation", null=True, blank=True, on_delete=models.CASCADE,
                                     related_name="prompts")
    sources = models.JSONField(default=list, blank=True)                    # what was looked up: [{kind, title, score}]
    action = models.JSONField(null=True, blank=True)       # a change waiting for Confirm: {name, args, what, result}

    class Meta:
        ordering = ["-created", "-id"]


class Conversation(models.Model):
    """Prompts that follow one another: each one is sent with the turns before it."""
    uid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    title = models.CharField(max_length=120, blank=True)
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-updated", "-id"]


class Knowledge(models.Model):
    """A note written in the Prompts tab, or the text of a file sent there: the model looks it up."""
    KINDS = [("note", "Note"), ("file", "File")]
    STATES = [("wait", "Waiting"), ("index", "Indexing"), ("ready", "Ready"), ("error", "Failed")]
    uid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    kind = models.CharField(max_length=4, choices=KINDS, default="note")
    title = models.CharField(max_length=160)
    text = models.TextField(blank=True)
    filename = models.CharField(max_length=200, blank=True)
    size = models.PositiveIntegerField(default=0)                           # bytes of the file sent
    state = models.CharField(max_length=5, choices=STATES, default="wait")
    error = models.CharField(max_length=200, blank=True)
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated", "-id"]


class MemoryChunk(models.Model):
    """A piece of what the model can look up (deck/rag.py), with its embedding (float32, normalised)."""
    KINDS = [("note", "Note or file"), ("chat", "Conversation"), ("config", "Deck configuration")]
    kind = models.CharField(max_length=6, choices=KINDS, db_index=True)
    knowledge = models.ForeignKey(Knowledge, null=True, blank=True, on_delete=models.CASCADE, related_name="chunks")
    prompt = models.ForeignKey(Prompt, null=True, blank=True, on_delete=models.CASCADE, related_name="chunks")
    conversation = models.ForeignKey(Conversation, null=True, blank=True, on_delete=models.CASCADE, related_name="+")
    title = models.CharField(max_length=160, blank=True)
    text = models.TextField()
    vector = models.BinaryField(blank=True, default=b"")
    model = models.CharField(max_length=80, blank=True)                     # the embedding model ("": none yet)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]


class GeoLog(models.Model):
    """One reading of this PC's position (deck/geo.py, every 2 minutes), with the street nearby.
    Shown only in NUI.os on this PC, to admins; kept for geo.LOG_DAYS days."""
    at = models.DateTimeField(auto_now_add=True, db_index=True)
    lat = models.FloatField()
    lon = models.FloatField()
    acc = models.IntegerField(null=True, blank=True)                  # metres
    street = models.CharField(max_length=200, blank=True)             # "" when not looked up
    source = models.CharField(max_length=12, default="windows")

    class Meta:
        ordering = ["-at"]


class AppToken(models.Model):
    """A phone signed in to the Android remote app (deck/app_tokens.py). Only the token's SHA-256 is kept."""
    KEEP = 10                                                           # per login: older ones end
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="ndeck_app_tokens")
    key_hash = models.CharField(max_length=64, unique=True)
    name = models.CharField(max_length=60, blank=True)                  # the phone, as the app names it
    created = models.DateTimeField(auto_now_add=True)
    last_used = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created"]


class Strategy(models.Model):
    """A strategy drawn on a Markets chart (deck/strategies.py): an entry line, and a stop loss and take profit,
    each a price level or a trendline through two points of the chart ({"kind": "level", "price"} or
    {"kind": "line", "a": {"t", "p"}, "b": {"t", "p"}}, t in Unix seconds). The manager watches the price and
    trades the paper account at those lines, while `on`."""
    STATES = [("waiting", "Waiting for its entry"), ("open", "In a trade"), ("done", "Done"), ("off", "Off")]
    TRIGGERS = [("breakout", "Breakout"), ("pullback", "Pullback")]
    uid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="strategies")
    name = models.CharField(max_length=60, blank=True)
    symbol = models.CharField(max_length=20)
    tf = models.CharField(max_length=3, default="H1")
    side = models.SmallIntegerField(default=1)                          # 1 buy, -1 sell
    trigger = models.CharField(max_length=8, choices=TRIGGERS, default="breakout")
    entry = models.JSONField()
    stop = models.JSONField(null=True, blank=True)
    take = models.JSONField(null=True, blank=True)
    qty = models.FloatField(default=1)
    repeat = models.BooleanField(default=False)                         # wait for the next entry after a trade
    on = models.BooleanField(default=True)
    state = models.CharField(max_length=8, choices=STATES, default="waiting")
    trade_id = models.IntegerField(null=True, blank=True)               # its open PaperTrade
    last_price = models.FloatField(null=True, blank=True)               # at the last check: a cross is between two
    last_check = models.DateTimeField(null=True, blank=True)
    error = models.CharField(max_length=200, blank=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created"]


class StrategyEvent(models.Model):
    """What a strategy did: its entry, its exit (stop loss, take profit) or a problem. The panel shows a window
    for each one it hasn't shown yet (`seen`), and the deck a message."""
    strategy = models.ForeignKey(Strategy, on_delete=models.CASCADE, related_name="events")
    at = models.DateTimeField(auto_now_add=True)
    kind = models.CharField(max_length=8)                               # "entry", "exit", "error"
    price = models.FloatField(null=True, blank=True)
    profit = models.FloatField(null=True, blank=True)
    text = models.CharField(max_length=200)
    seen = models.BooleanField(default=False)

    class Meta:
        ordering = ["-at"]


class Portfolio(models.Model):
    """A paper portfolio for investing (deck/portfolio.py), apart from the trading account: target weights,
    its own cash (deposits and monthly contributions, in USD), rebalanced on request."""
    uid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="portfolios")
    name = models.CharField(max_length=60)
    cash = models.FloatField(default=0)                                 # USD not invested
    contributed = models.FloatField(default=0)                          # USD put in: deposits + contributions
    realized = models.FloatField(default=0)                             # USD profit of what was sold
    benchmark = models.CharField(max_length=20, default="^GSPC")
    monthly = models.FloatField(default=0)                              # USD added every month (0: off)
    monthly_day = models.PositiveSmallIntegerField(default=1)           # 1..28
    last_monthly = models.DateField(null=True, blank=True)
    last_snapshot = models.DateField(null=True, blank=True)
    error = models.CharField(max_length=200, blank=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created"]


class PortfolioTarget(models.Model):
    portfolio = models.ForeignKey(Portfolio, on_delete=models.CASCADE, related_name="targets")
    symbol = models.CharField(max_length=20)
    weight = models.FloatField()                                        # % of the portfolio

    class Meta:
        ordering = ["-weight"]


class PortfolioHolding(models.Model):
    portfolio = models.ForeignKey(Portfolio, on_delete=models.CASCADE, related_name="holdings")
    symbol = models.CharField(max_length=20)
    qty = models.FloatField(default=0)
    cost = models.FloatField(default=0)                                 # USD paid for the qty held (average cost)
    currency = models.CharField(max_length=8, default="USD")


class PortfolioTxn(models.Model):
    """Every money move of a portfolio, with its own ID: deposit, contribution (monthly), buy, sell."""
    uid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    portfolio = models.ForeignKey(Portfolio, on_delete=models.CASCADE, related_name="txns")
    at = models.DateTimeField(auto_now_add=True)
    kind = models.CharField(max_length=12)
    symbol = models.CharField(max_length=20, blank=True)
    qty = models.FloatField(null=True, blank=True)
    price = models.FloatField(null=True, blank=True)                    # in the symbol's currency
    amount = models.FloatField()                                        # USD: + into the cash, - out of it
    why = models.CharField(max_length=20, blank=True)                   # "invest", "rebalance", "monthly", "sell all"

    class Meta:
        ordering = ["-at", "-id"]


class PortfolioSnapshot(models.Model):
    """The portfolio's value once a day (the value-over-time chart and its comparison with the benchmark)."""
    portfolio = models.ForeignKey(Portfolio, on_delete=models.CASCADE, related_name="snapshots")
    day = models.DateField()
    value = models.FloatField()                                         # USD: holdings + cash
    contributed = models.FloatField()

    class Meta:
        ordering = ["day"]
        constraints = [models.UniqueConstraint(fields=["portfolio", "day"], name="one_snapshot_a_day")]


class InstalledAddon(models.Model):
    """An add-on from the Store (deck/store.py) installed on a deck: the pages and macros it added,
    so it can be updated or removed again."""
    device = models.ForeignKey(Device, related_name="addons", on_delete=models.CASCADE)
    addon_id = models.CharField(max_length=40)
    name = models.CharField(max_length=40)
    version = models.CharField(max_length=20)
    pages = models.JSONField(default=list, blank=True)        # Page ids it added
    macros = models.JSONField(default=list, blank=True)       # Macro ids it added
    installed_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["device", "addon_id"], name="one_install_per_deck")]

    def __str__(self):
        return f"{self.device} / {self.name} {self.version}"
