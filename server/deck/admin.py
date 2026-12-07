from django import forms
from django.contrib import admin, messages
from django.contrib.admin.helpers import ActionForm
from django.utils.html import format_html, format_html_join
from django.utils.safestring import mark_safe

from .board import BoardClient, BoardError
from .models import Button, Device, Macro, Page, Profile, SyncLog
from .stocks import MAX_STOCKS, catalog_choices, parse_symbols
from .weather import GeocodeError, geocode


def _locate(request, obj):
    """Typing a city in the admin looks up its coordinates, like the web page does."""
    city = (obj.weather_city or "").strip()
    if not city:
        obj.latitude = obj.longitude = None
        return
    try:
        place = geocode(city)
    except GeocodeError as e:
        messages.warning(request, f"{e} - the idle screen will show only the clock")
        obj.latitude = obj.longitude = None
        return
    obj.weather_city, obj.latitude, obj.longitude = place["label"], place["latitude"], place["longitude"]


def _preview(button, height=48):
    if not button.pk:
        return "-"
    return format_html('<img src="/api/buttons/{}/preview/" style="height:{}px;border-radius:6px">',
                       button.pk, height)


# ---------------- Stock picker: 3 dropdowns instead of a text box ----------------
class StocksWidget(forms.MultiWidget):
    def __init__(self, choices=()):
        super().__init__([forms.Select(choices=choices) for _ in range(MAX_STOCKS)])

    def decompress(self, value):
        return (parse_symbols(value or "") + [""] * MAX_STOCKS)[:MAX_STOCKS]


class StocksField(forms.MultiValueField):
    def __init__(self, extra=(), **kw):
        choices = catalog_choices(extra)
        super().__init__([forms.ChoiceField(choices=choices, required=False) for _ in range(MAX_STOCKS)],
                         require_all_fields=False, required=False, widget=StocksWidget(choices), **kw)

    def compress(self, values):
        return ", ".join(dict.fromkeys(v for v in values or [] if v))


class StocksForm(forms.ModelForm):
    """Device / Profile form whose 'stocks' is picked from a list (up to 3)."""
    def __init__(self, *args, **kw):
        super().__init__(*args, **kw)
        self.fields["stocks"] = StocksField(
            extra=parse_symbols(self.instance.stocks or ""), label="Stocks",
            help_text="Pick up to 3. Any other symbol can be found with the search in the web page "
                      "(Device settings).")


# ---------------- Buttons ----------------
class ButtonInline(admin.TabularInline):
    model = Button
    extra = 0
    fields = ["preview", "position", "label", "sublabel", "hide_label", "color", "icon_name", "icon_image",
              "action", "ctrl", "shift", "alt", "gui", "key", "media", "text", "app_target", "macro"]
    readonly_fields = ["preview"]

    @admin.display(description="Preview")
    def preview(self, obj):
        return _preview(obj, 36)


@admin.register(Button)
class ButtonAdmin(admin.ModelAdmin):
    list_display = ["preview", "label", "page", "position", "action", "icon", "hide_label"]
    list_display_links = ["preview", "label"]
    list_editable = ["hide_label"]
    list_filter = ["page__device", "page", "action", "hide_label"]
    search_fields = ["label", "sublabel", "icon_name", "app_target"]
    readonly_fields = ["big_preview"]
    fieldsets = [
        (None, {"fields": ["page", "position", "big_preview"]}),
        ("Text", {"fields": ["label", "sublabel", "hide_label"]}),
        ("Icon & colour", {"fields": ["color", "icon_name", "icon_image"],
                           "description": "Material icon name (e.g. volume_up) or your own picture. "
                                          "Theme and 'icons only' for the whole deck are set on the Device."}),
        ("Action", {"fields": ["action", ("ctrl", "shift", "alt", "gui"), "key", "media", "text"]}),
        ("Program on the PC", {"fields": ["app_target", "app_args"], "classes": ["collapse"]}),
        ("Macro", {"fields": ["macro"], "classes": ["collapse"],
                   "description": "Record macros on the web page (Macros tab)."}),
    ]

    @admin.display(description="Preview")
    def preview(self, obj):
        return _preview(obj, 36)

    @admin.display(description="Preview (device theme)")
    def big_preview(self, obj):
        return _preview(obj, 96)

    @admin.display(description="Icon")
    def icon(self, obj):
        return "picture" if obj.icon_image else (obj.icon_name or "-")


# ---------------- Macros ----------------
class MacroForm(forms.ModelForm):
    def clean_steps(self):
        from .macros import MacroError, clean_steps
        try:
            return clean_steps(self.cleaned_data["steps"])
        except MacroError as e:
            raise forms.ValidationError(str(e))


@admin.register(Macro)
class MacroAdmin(admin.ModelAdmin):
    form = MacroForm
    list_display = ["name", "steps_count", "play_mode", "repeat", "delay_mode", "used_by", "updated"]
    search_fields = ["name"]
    readonly_fields = ["summary"]
    fields = ["name", "play_mode", "repeat", "delay_mode", "fixed_delay_ms", "summary", "steps"]

    @admin.display(description="Steps")
    def steps_count(self, obj):
        return len(obj.steps or [])

    @admin.display(description="Used by")
    def used_by(self, obj):
        return ", ".join(f"{b.page.name} #{b.position + 1}" for b in obj.buttons.select_related("page")) or "-"

    @admin.display(description="What it does")
    def summary(self, obj):
        def one(s):
            return {"down": lambda: f"↓ {s['key']}", "up": lambda: f"↑ {s['key']}", "tap": lambda: s["key"],
                    "delay": lambda: f"⏱ {s['ms']} ms", "text": lambda: f"“{s['text']}”",
                    "media": lambda: s["media"]}.get(s.get("op"), lambda: "?")()
        return "  ›  ".join(one(s) for s in (obj.steps or [])) or "-"


# ---------------- Pages ----------------
@admin.register(Page)
class PageAdmin(admin.ModelAdmin):
    list_display = ["name", "device", "order"]
    list_filter = ["device"]
    inlines = [ButtonInline]


class PageInline(admin.TabularInline):
    model = Page
    extra = 0
    show_change_link = True


# ---------------- Devices ----------------
@admin.register(Device)
class DeviceAdmin(admin.ModelAdmin):
    form = StocksForm
    list_display = ["name", "host", "active_profile", "theme", "icons_only", "idle_minutes", "weather_city", "stocks",
                    "last_sync"]
    list_editable = ["theme", "icons_only"]
    readonly_fields = ["latitude", "longitude", "active_profile", "last_seen", "last_sync"]
    inlines = [PageInline]
    actions = ["sync_to_board", "save_as_profile"]
    fieldsets = [
        (None, {"fields": ["name", "host", "api_key", "active_profile"]}),
        ("Firmware", {"fields": ["firmware_auto_update"],
                      "description": "Updates over WiFi: the manager builds this project's firmware and the deck "
                                     "downloads it. The web panel's version badge has an 'Update now' button."}),
        ("Look", {"fields": ["theme", "icons_only", "key_opacity"],
                  "description": "Classic, Neon, Glossy or Light; 'icons only' hides the text of every "
                                 "button that has an icon. Press 'Sync to board' afterwards."}),
        ("Clock & weather screen", {"fields": ["idle_minutes", "weather_city", "fahrenheit",
                                                ("latitude", "longitude")]}),
        ("Music", {"fields": ["music_on_idle", "player_after_minutes"],
                   "description": "Song, artist and cover of what plays on this PC. Add an 'Audio player' "
                                  "key for the full player with controls."}),
        ("Stocks on the sleep screen", {"fields": ["stocks", "stock_range"],
                                        "description": "Shown as line charts on the clock screen. "
                                                       "Press 'Sync to board' afterwards."}),
        ("Opening programs", {"fields": ["pc_url"], "classes": ["collapse"]}),
        ("Status", {"fields": ["last_seen", "last_sync"], "classes": ["collapse"]}),
    ]

    def save_model(self, request, obj, form, change):
        if "weather_city" in form.changed_data:
            _locate(request, obj)
        super().save_model(request, obj, form, change)

    @admin.action(description="Sync to board (pages, icons, theme, settings)")
    def sync_to_board(self, request, queryset):
        for device in queryset:
            try:
                r = BoardClient(device).sync(int(request.get_port() or 8000), source="admin", client="desktop")
                messages.success(request, f"{device}: synced {r['pages']} pages and {r['icons']} icons")
                if r.get("warning"):
                    messages.warning(request, r["warning"])
            except BoardError as e:
                messages.error(request, f"{device}: {e}")

    @admin.action(description="Save as profile (settings + all buttons)")
    def save_as_profile(self, request, queryset):
        for device in queryset:
            base, n = f"{device.name} profile", 1
            name = base
            while Profile.objects.filter(name=name).exists():
                n += 1
                name = f"{base} {n}"
            Profile.from_device(device, name)
            messages.success(request, f"Saved '{name}'. Rename it under Profiles.")


# ---------------- Profiles ----------------
class ApplyForm(ActionForm):
    device = forms.ModelChoiceField(Device.objects.all(), required=False,
                                    empty_label="all devices", label="to")


@admin.register(Profile)
class ProfileAdmin(admin.ModelAdmin):
    form = StocksForm
    list_display = ["name", "theme", "icons_only", "idle_minutes", "weather_city", "stocks", "buttons", "updated"]
    list_editable = ["theme", "icons_only"]
    search_fields = ["name", "description"]
    readonly_fields = ["latitude", "longitude", "layout_summary", "created", "updated"]
    action_form = ApplyForm
    actions = ["apply_all", "apply_settings"]
    fieldsets = [
        (None, {"fields": ["name", "description"]}),
        ("Look", {"fields": ["theme", "icons_only"]}),
        ("Clock & weather screen", {"fields": ["idle_minutes", "weather_city", "fahrenheit",
                                                ("latitude", "longitude")]}),
        ("Stocks on the sleep screen", {"fields": ["stocks", "stock_range"]}),
        ("Music", {"fields": ["music_on_idle", "player_after_minutes"]}),
        ("Buttons", {"fields": ["layout_summary"],
                     "description": "Saved with 'Save as profile' on a Device. Applying the profile "
                                    "replaces that device's pages and buttons with these."}),
        (None, {"fields": ["created", "updated"]}),
    ]

    def save_model(self, request, obj, form, change):
        if "weather_city" in form.changed_data:
            _locate(request, obj)
        super().save_model(request, obj, form, change)

    @admin.display(description="Buttons")
    def buttons(self, obj):
        return obj.button_count if obj.layout else "settings only"

    @admin.display(description="Saved pages")
    def layout_summary(self, obj):
        if not obj.layout:
            return "None - this profile only holds settings."
        return format_html_join(mark_safe("<br>"), "<b>{}</b>: {}",
                                ((p["name"], ", ".join(b["label"] for b in p["buttons"])) for p in obj.layout))

    def _apply(self, request, queryset, with_layout):
        if queryset.count() != 1:
            messages.error(request, "Choose exactly one profile to apply.")
            return
        profile = queryset.get()
        device = request.POST.get("device")
        devices = Device.objects.filter(pk=device) if device else Device.objects.all()
        for d in devices:
            if with_layout:
                profile.activate_on(d)       # becomes the profile being edited on that device
            else:
                profile.apply_to(d, with_layout=False)
        what = "settings and buttons" if with_layout and profile.layout else "settings"
        messages.success(request, f"Applied '{profile}' ({what}) to {', '.join(map(str, devices))}. "
                                  "Use 'Sync to board' on the device to send it.")

    @admin.action(description="Apply profile (settings + buttons)")
    def apply_all(self, request, queryset):
        self._apply(request, queryset, True)

    @admin.action(description="Apply profile (settings only: theme, icons, idle screen)")
    def apply_settings(self, request, queryset):
        self._apply(request, queryset, False)


# ---------------- Sync logs ----------------
@admin.register(SyncLog)
class SyncLogAdmin(admin.ModelAdmin):
    """The search box takes the same query syntax as the Logs tab (deck/log_query.py),
    e.g. error:true since:24h  or  status:>=400 duration:>10000."""
    list_display = ["created_at", "device", "action", "client", "result", "status_code", "duration", "pages", "icons",
                    "icons_sent", "source", "short_error"]
    list_filter = ["ok", "action", "client", "source", "device"]
    search_fields = ["error"]          # replaced by the query syntax in get_search_results
    search_help_text = "Query: client:phone  action:press  status:>=400  error:true  since:24h  duration:>5000  step:/api/icons  json.pc_url:192.168  or any word"
    date_hierarchy = "created_at"
    readonly_fields = [f.name for f in SyncLog._meta.fields] + ["steps_table"]
    exclude = ["steps"]

    def has_add_permission(self, request):
        return False

    def get_search_results(self, request, queryset, search_term):
        from .log_query import filter_logs
        results, error = filter_logs(queryset, search_term)
        if error:
            messages.error(request, error)
            return queryset.none(), False
        if isinstance(results, list):           # json.* terms are matched in Python
            return queryset.filter(pk__in=[r.pk for r in results]), False
        return results, False

    @admin.display(description="Result", boolean=True, ordering="ok")
    def result(self, obj):
        return obj.ok

    @admin.display(description="Duration", ordering="duration_ms")
    def duration(self, obj):
        return f"{obj.duration_ms / 1000:.1f} s"

    @admin.display(description="Error / warning")
    def short_error(self, obj):
        text = obj.error or obj.warning
        return (text[:90] + "…") if len(text) > 90 else (text or "-")

    @admin.display(description="Requests to the deck")
    def steps_table(self, obj):
        rows = format_html_join(
            "", "<tr><td>{}</td><td>{}</td><td>{}</td><td>{} ms</td><td>{}</td><td>{}</td></tr>",
            ((s.get("method"), s.get("path"), s.get("status") or "-", s.get("ms"), s.get("bytes"), s.get("error", ""))
             for s in obj.steps or []))
        return format_html("<table><tr><th>Method</th><th>Path</th><th>Status</th><th>Time</th><th>Bytes</th>"
                           "<th>Error</th></tr>{}</table>", rows)


from .models import FirmwareSighting  # noqa: E402


@admin.register(FirmwareSighting)
class FirmwareSightingAdmin(admin.ModelAdmin):
    list_display = ["device", "version", "first_seen", "last_seen"]
    list_filter = ["device"]
