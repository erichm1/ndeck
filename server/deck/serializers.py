import json

from rest_framework import serializers

from . import keymap
from .icons import codepoints
from .macros import DELAY_MODES, MAX_BOARD_OPS, MacroError, board_ops, clean_steps
from .models import Button, Device, Macro, OptimizedPage, Page, Photo, Profile, SyncLog, Wallpaper
from .stocks import MAX_STOCKS, StockError, parse_symbols, quote
from .weather import GeocodeError, geocode


class ButtonSerializer(serializers.ModelSerializer):
    preview_url = serializers.SerializerMethodField()
    clear_image = serializers.BooleanField(write_only=True, required=False, default=False)

    class Meta:
        model = Button
        fields = ["id", "page", "position", "label", "sublabel", "color",
                  "icon_name", "icon_image", "clear_image", "action",
                  "ctrl", "shift", "alt", "gui", "key", "media", "text",
                  "app_target", "app_args", "hide_label", "macro", "preview_url"]

    def get_preview_url(self, obj):
        return f"/api/buttons/{obj.pk}/preview/"

    def validate_icon_name(self, value):
        if value and value not in codepoints():
            raise serializers.ValidationError(f"unknown Material icon '{value}'")
        return value

    def validate(self, attrs):
        get = lambda k: attrs.get(k, getattr(self.instance, k, "") if self.instance else "")
        action = get("action") or "keys"
        if action in ("keys", "hold"):
            try:
                keymap.key_code(get("key"))
            except ValueError as e:
                raise serializers.ValidationError({"key": str(e)})
        if action == "media" and get("media") not in keymap.MEDIA_KEYS:
            raise serializers.ValidationError({"media": "choose a media key"})
        if action == "text" and not get("text"):
            raise serializers.ValidationError({"text": "text is required"})
        if action == "macro" and not get("macro"):
            raise serializers.ValidationError({"macro": "choose a macro"})
        if action == "app" and not (get("app_target") or "").strip():
            raise serializers.ValidationError({"app_target": "choose a program or type a path / URL"})
        return attrs

    def _apply_clear(self, instance, clear):
        if clear and instance.icon_image:
            name = instance.icon_image.name
            instance.icon_image = ""
            instance.save(update_fields=["icon_image"])
            # pasted pages and profiles share picture files: delete it only when nothing uses it
            if not Button.objects.filter(icon_image=name).exists() and                     not any(name in json.dumps(p.layout) for p in Profile.objects.only("layout")):
                instance.icon_image.storage.delete(name)

    def create(self, validated):
        clear = validated.pop("clear_image", False)
        obj = super().create(validated)
        self._apply_clear(obj, clear)
        return obj

    def update(self, instance, validated):
        clear = validated.pop("clear_image", False)
        obj = super().update(instance, validated)
        self._apply_clear(obj, clear)
        return obj


class MacroSerializer(serializers.ModelSerializer):
    step_count = serializers.SerializerMethodField()
    used_by = serializers.SerializerMethodField()

    class Meta:
        model = Macro
        fields = ["id", "name", "steps", "repeat", "play_mode", "delay_mode", "fixed_delay_ms",
                  "step_count", "used_by", "updated"]

    def get_step_count(self, obj):
        return len(obj.steps or [])

    def get_used_by(self, obj):
        return [f"{b.page.name} #{b.position + 1} {b.label}" for b in obj.buttons.select_related("page")]

    def validate_steps(self, value):
        try:
            return clean_steps(value)
        except MacroError as e:
            raise serializers.ValidationError(str(e))

    def validate(self, attrs):
        """A fixed delay adds a pause per step: the result must still fit on the deck."""
        get = lambda k, d: attrs.get(k, getattr(self.instance, k, d) if self.instance else d)
        ops = board_ops(get("steps", []), get("delay_mode", "record"), get("fixed_delay_ms", 0),
                        get("play_mode", "once") == "sequence")
        if len(ops) > MAX_BOARD_OPS:
            raise serializers.ValidationError(
                {"steps": f"macro too long for the deck with these settings (max {MAX_BOARD_OPS} key events)"})
        return attrs


class PlayMacroSerializer(serializers.Serializer):
    steps = serializers.JSONField()
    repeat = serializers.IntegerField(min_value=1, max_value=50, default=1)
    delay_mode = serializers.ChoiceField(choices=DELAY_MODES, default="record")
    fixed_delay_ms = serializers.IntegerField(min_value=0, max_value=60000, default=0)

    def validate_steps(self, value):
        try:
            steps = clean_steps(value)
        except MacroError as e:
            raise serializers.ValidationError(str(e))
        if not board_ops(steps):
            raise serializers.ValidationError("the macro is empty")
        return steps


class PageSerializer(serializers.ModelSerializer):
    buttons = ButtonSerializer(many=True, read_only=True)

    def validate(self, attrs):
        device = attrs.get("device")
        if self.instance is None and device and device.pages.count() >= Page.MAX_PER_DEVICE:
            raise serializers.ValidationError(f"the deck holds at most {Page.MAX_PER_DEVICE} pages: delete one first")
        return attrs

    class Meta:
        model = Page
        fields = ["id", "device", "name", "order", "buttons"]


class OptimizedPageSerializer(serializers.ModelSerializer):
    """A page in the Optimize list (with Optimize on, only these go to the deck)."""
    name = serializers.CharField(source="page.name", read_only=True)
    device = serializers.IntegerField(source="page.device_id", read_only=True)
    order = serializers.IntegerField(min_value=0, required=False)

    class Meta:
        model = OptimizedPage
        fields = ["id", "page", "name", "device", "order"]
        extra_kwargs = {"page": {"validators": []}}         # checked below, with a clearer message

    def validate_page(self, page):
        if self.instance is not None and page.device_id != self.instance.page.device_id:
            raise serializers.ValidationError("pick a page of the same deck")
        taken = OptimizedPage.objects.filter(page=page).exclude(pk=getattr(self.instance, "pk", None))
        if taken.exists():
            raise serializers.ValidationError(f"\"{page.name}\" is already in the list")
        if self.instance is None and OptimizedPage.of(page.device).count() >= OptimizedPage.MAX:
            raise serializers.ValidationError(
                f"Optimize sends at most {OptimizedPage.MAX} pages: remove one from the list first")
        return page


class DeviceSerializer(serializers.ModelSerializer):
    page_count = serializers.IntegerField(source="pages.count", read_only=True)
    active_profile_name = serializers.CharField(source="active_profile.name", read_only=True, default=None)

    class Meta:
        model = Device
        fields = ["id", "name", "host", "api_key", "pc_url", "idle_minutes", "weather_city",
                  "latitude", "longitude", "fahrenheit", "icons_only", "theme", "stocks", "stock_range", "music_on_idle", "player_after_minutes", "claude_on_idle", "show_position", "matrix_seconds", "page_count",
                  "wallpaper_keys", "wallpaper_clock", "photos_mode", "photo_seconds", "photo_effect", "key_opacity", "firmware_auto_update",
                  "active_profile", "active_profile_name", "optimize", "last_status", "last_seen", "last_sync"]
        read_only_fields = ["latitude", "longitude", "active_profile", "last_status", "last_seen", "last_sync"]

    def validate_stocks(self, value):
        symbols = parse_symbols(value)
        if len(symbols) > MAX_STOCKS:
            raise serializers.ValidationError(f"up to {MAX_STOCKS} stocks")
        for s in symbols:
            try:
                quote(s)
            except StockError as e:
                raise serializers.ValidationError(str(e))
        return ", ".join(symbols)

    def validate_pc_url(self, value):
        value = value.strip().rstrip("/")
        if value and not value.startswith("http://"):
            raise serializers.ValidationError("use http://<this PC's IP>:<port>, e.g. http://192.168.1.20:8000")
        return value

    def validate_optimize(self, value):
        if value and not (self.instance and OptimizedPage.of(self.instance).exists()):
            raise serializers.ValidationError(
                f"choose the pages for Optimize first (up to {OptimizedPage.MAX}): it sends only those to the deck")
        return value

    def validate(self, attrs):
        """Typing a city looks up its coordinates (the deck downloads the weather for them)."""
        city = attrs.get("weather_city")
        if city is not None:
            city = city.strip()
            if not city:
                attrs.update(weather_city="", latitude=None, longitude=None)
            elif not self.instance or city != self.instance.weather_city or self.instance.latitude is None:
                try:
                    place = geocode(city)
                except GeocodeError as e:
                    raise serializers.ValidationError({"weather_city": str(e)})
                attrs.update(weather_city=place["label"], latitude=place["latitude"],
                             longitude=place["longitude"])
        return attrs


class ProfileSerializer(serializers.ModelSerializer):
    button_count = serializers.IntegerField(read_only=True)
    page_count = serializers.IntegerField(read_only=True)
    active_on = serializers.PrimaryKeyRelatedField(many=True, read_only=True)
    page_names = serializers.SerializerMethodField()

    def get_page_names(self, obj):
        return [p["name"] for p in obj.layout or []]

    def validate_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("give the profile a name")
        return value
    theme_name = serializers.CharField(source="get_theme_display", read_only=True)
    stock_range_name = serializers.CharField(source="get_stock_range_display", read_only=True)

    class Meta:
        model = Profile
        fields = ["id", "name", "description", "theme", "theme_name", "icons_only", "idle_minutes", "fahrenheit",
                  "weather_city", "stocks", "stock_range", "stock_range_name", "button_count", "page_count",
                  "page_names", "active_on", "music_on_idle", "player_after_minutes", "claude_on_idle",
                  "matrix_seconds", "updated"]
        read_only_fields = ["theme", "icons_only", "idle_minutes", "fahrenheit", "weather_city", "stocks",
                            "stock_range", "music_on_idle", "player_after_minutes", "claude_on_idle",
                            "matrix_seconds", "updated"]


class PressSerializer(serializers.Serializer):
    page = serializers.IntegerField(min_value=0)
    index = serializers.IntegerField(min_value=0, max_value=11)


class BrightnessSerializer(serializers.Serializer):
    value = serializers.IntegerField(min_value=10, max_value=100)


class RotateSerializer(serializers.Serializer):
    value = serializers.ChoiceField(choices=[0, 180])


class WifiSerializer(serializers.Serializer):
    ssid = serializers.CharField(max_length=32)
    password = serializers.CharField(max_length=64, allow_blank=True, required=False, default="")


class SyncLogSerializer(serializers.ModelSerializer):
    device_name = serializers.CharField(source="device.name", read_only=True)

    class Meta:
        model = SyncLog
        fields = ["id", "created_at", "device", "device_name", "source", "action", "client", "host", "ok", "status_code",
                  "duration_ms", "pages", "icons", "icons_sent", "bytes_sent", "error", "warning", "steps", "details"]


class WallpaperSerializer(serializers.ModelSerializer):
    MAX_MB = 15
    preview_url = serializers.SerializerMethodField()
    used_for = serializers.SerializerMethodField()

    class Meta:
        model = Wallpaper
        fields = ["id", "name", "image", "fit", "position", "zoom", "brightness", "contrast", "saturation", "blur",
                  "preview_url", "used_for", "created_at", "updated_at"]
        read_only_fields = ["created_at", "updated_at"]

    def get_preview_url(self, obj):
        return f"/api/wallpapers/{obj.pk}/preview/?v={int(obj.updated_at.timestamp())}" if obj.pk else None

    def get_used_for(self, obj):
        used = set()
        for d in Device.objects.filter(models_q_wallpaper(obj)):
            if d.wallpaper_keys_id == obj.pk:
                used.add("keys")
            if d.wallpaper_clock_id == obj.pk:
                used.add("clock")
        return sorted(used)

    def validate_image(self, f):
        if f and f.size > self.MAX_MB * 1024 * 1024:
            raise serializers.ValidationError(f"the picture is larger than {self.MAX_MB} MB")
        return f

    def validate_name(self, v):
        v = v.strip()
        if not v:
            raise serializers.ValidationError("give it a name")
        return v


class PhotoSerializer(serializers.ModelSerializer):
    preview_url = serializers.SerializerMethodField()

    class Meta:
        model = Photo
        fields = ["id", "name", "image", "fit", "position", "on_deck", "order", "preview_url"]
        read_only_fields = ["order"]
        extra_kwargs = {"image": {"write_only": True}}

    def get_preview_url(self, obj):
        return f"/api/photos/{obj.pk}/preview/?v={int(obj.updated_at.timestamp() * 1000)}"

    validate_image = WallpaperSerializer.validate_image
    MAX_MB = WallpaperSerializer.MAX_MB
    validate_name = WallpaperSerializer.validate_name

    def validate_on_deck(self, v):
        from .photos import MAX_PHOTOS
        if v and self.instance is not None and not self.instance.on_deck \
                and Photo.objects.filter(on_deck=True).count() >= MAX_PHOTOS:
            raise serializers.ValidationError(
                f"the deck keeps at most {MAX_PHOTOS} photos: take one off the deck first")
        return v


def models_q_wallpaper(wp):
    from django.db.models import Q
    return Q(wallpaper_keys=wp) | Q(wallpaper_clock=wp)
