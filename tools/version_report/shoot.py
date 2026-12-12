"""Screenshots of one NDeck release's web panel, for the version report (tools/version_report/run.py).

    python shoot.py <release folder> <out folder> <port> [chrome.exe]

The release folder is that release's own files (git archive). Its manager runs on a fresh database
inside that folder, seeded the same way for every release (a device, three template pages, a
profile), with a throwaway admin login, on 127.0.0.1 only. Writes PNGs and info.json to <out>."""
import json, os, subprocess, sys, time, urllib.request

root, out, port = sys.argv[1], sys.argv[2], int(sys.argv[3])
chrome = sys.argv[4] if len(sys.argv) > 4 else r"C:\Program Files\Google\Chrome\Application\chrome.exe"
server = os.path.join(root, "server")
sys.path.insert(0, server)
os.chdir(server)
os.environ["DJANGO_SETTINGS_MODULE"] = "deckmanager.settings"
os.makedirs(out, exist_ok=True)
import django
django.setup()
from django.core.management import call_command
call_command("migrate", verbosity=0)

from django.conf import settings
from django.contrib.auth import get_user_model
from deck import page_templates
from deck.models import Device, Page

info = {"login": "deck.middleware.LoginRequiredMiddleware" in settings.MIDDLEWARE}
User = get_user_model()
user = User.objects.filter(username="report").first() or User.objects.create_superuser("report", "", "report-pass-123")
dev = Device.objects.first() or Device.objects.create(name="NDeck", host="127.0.0.1:9")
if not dev.pages.exists():
    cat = page_templates.catalog()
    ids = [t["id"] for t in cat]
    want = [i for i in ("work-coding-windows", "valorant", "tibia") if i in ids]
    kinds = {}
    for t in cat:
        kinds.setdefault(t.get("kind", "game"), t["id"])
    for i in want + list(kinds.values()):
        if dev.pages.count() >= 3:
            break
        if not dev.pages.filter(name=page_templates.get(i)["name"][:24]).exists():
            Page.from_layout(dev, page_templates.get(i))
from deck.models import Profile
if dev.active_profile is None:
    prof = Profile.objects.create(name="My deck")
    prof.capture(dev)
    dev.active_profile = prof
    dev.save()
info["pages"] = list(dev.pages.order_by("order").values_list("name", flat=True))
info["templates"] = len(page_templates.catalog())

srv = subprocess.Popen([sys.executable, "manage.py", "runserver", f"127.0.0.1:{port}", "--noreload"],
                       stdout=open(os.path.join(out, "server.log"), "w"), stderr=subprocess.STDOUT)
base = f"http://127.0.0.1:{port}"
for _ in range(120):
    try:
        urllib.request.urlopen(base + "/favicon.ico", timeout=1)
        break
    except urllib.error.HTTPError:
        break
    except Exception:
        time.sleep(0.5)

from django.contrib.sessions.models import Session
from django.test import Client
c = Client()
c.force_login(user)
sid = c.cookies["sessionid"].value
from playwright.sync_api import sync_playwright

INIT = ("try{localStorage.setItem('ndeckTourDone','1');localStorage.setItem('ndeck_lang','en');"
        "localStorage.setItem('remoteTipDone','1')}catch(e){}")
TABS = """() => [...document.querySelectorAll('[data-bs-toggle="tab"],[data-bs-toggle="pill"]')]
  .filter(e => e.offsetParent !== null || e.getClientRects().length)
  .map(e => ({text: e.textContent.replace(/\\s+/g, ' ').trim(), target: e.getAttribute('data-bs-target') || e.getAttribute('href')}))"""


def private(ctx):
    """The throwaway manager still reads this PC's Windows Location: its position and map never reach a picture."""
    ctx.route("**/api/geo/**", lambda route: route.abort())
    return ctx


try:
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=chrome)
        if info["login"]:
            ctx = private(b.new_context(viewport={"width": 1440, "height": 900}, color_scheme="dark"))
            ctx.add_init_script(INIT)
            pg = ctx.new_page()
            pg.goto(base + "/login/")
            pg.wait_for_timeout(1500)
            pg.screenshot(path=f"{out}/login.png")
            ctx.close()
        ctx = private(b.new_context(viewport={"width": 1440, "height": 900}, color_scheme="dark"))
        ctx.add_init_script(INIT)
        ctx.add_cookies([{"name": "sessionid", "value": sid, "url": base}])
        pg = ctx.new_page()
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(base + "/")
        pg.wait_for_timeout(5000)
        pg.keyboard.press("Escape")
        pg.wait_for_timeout(300)
        pg.screenshot(path=f"{out}/panel.png")
        info["title"] = pg.title()
        info["font"] = pg.evaluate("() => getComputedStyle(document.body).fontFamily")
        info["height"] = pg.evaluate("() => document.documentElement.scrollHeight")
        tabs = pg.evaluate(TABS)
        info["tabs"] = []
        for n, t in enumerate(tabs):
            try:
                pg.locator(f'[data-bs-target="{t["target"]}"], [href="{t["target"]}"]').first.click(timeout=3000)
                pg.wait_for_timeout(1500)
                pg.screenshot(path=f"{out}/tab_{n:02d}.png")
                info["tabs"].append(t["text"])
            except Exception as e:
                info["tabs"].append(t["text"] + " (not clickable)")
        info["errors"] = errors[:5]
        keys = pg.locator('[data-bs-target="#tabKeys"], [href="#tabKeys"]')
        if keys.count():
            keys.first.click(timeout=3000)
            pg.wait_for_timeout(2000)
        pg.screenshot(path=f"{out}/keys.png")
        scr = pg.locator("#screen")
        if scr.count() and scr.first.is_visible():
            scr.first.screenshot(path=f"{out}/deck.png", timeout=5000)
            info["deck_keys"] = pg.evaluate("() => document.querySelectorAll('#grid .key').length")
        ctx.close()
        for path, name in (("/m/", "phone_remote"), ("/", "phone_panel")):
            ctx = private(b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True,
                                has_touch=True, color_scheme="dark"))
            ctx.add_init_script(INIT)
            ctx.add_cookies([{"name": "sessionid", "value": sid, "url": base}])
            pg = ctx.new_page()
            r = pg.goto(base + path)
            pg.wait_for_timeout(3500)
            if r and r.status < 400 and not (path == "/m/" and "/m/" not in pg.url):
                pg.screenshot(path=f"{out}/{name}.png")
                info[name] = pg.url.replace(base, "")
            ctx.close()
        b.close()
finally:
    Session.objects.filter(session_key=sid).delete()
    srv.terminate()
    json.dump(info, open(os.path.join(out, "info.json"), "w"), indent=1)
    print(json.dumps(info))
