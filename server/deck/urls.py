from django.urls import include, path
from rest_framework.routers import DefaultRouter

from . import app_tokens, auth_views, icon_helper, remote, user_profile, vault_views, version_report, views, trading_views, forecast_views, prompt_views

router = DefaultRouter()
router.register("devices", views.DeviceViewSet)
router.register("pages", views.PageViewSet, basename="page")
router.register("optimize-pages", views.OptimizedPageViewSet, basename="optimizedpage")
router.register("buttons", views.ButtonViewSet, basename="button")
router.register("profiles", views.ProfileViewSet)
router.register("macros", views.MacroViewSet)
router.register("wallpapers", views.WallpaperViewSet)

urlpatterns = [
    path("", views.index, name="index"),
    path("login/", auth_views.login_view, name="login"),
    # phone remote (web app): see remote.py
    path("m/", remote.app, name="remote"),
    path("m/manifest.webmanifest", remote.manifest),
    path("favicon.ico", remote.favicon),                           # the logo, drawn (remote.py)
    path("logo/ndeck-<int:size>.png", remote.logo),
    path("logo/ndeck-<str:kind>-<int:size>.png", remote.logo),
    path("m/sw.js", remote.service_worker),
    path("m/icon-<int:size>.png", remote.icon),
    path("m/icon-<str:kind>-<int:size>.png", remote.icon),
    path("api/remote/", remote.state),
    path("api/remote/key/<int:button_id>.png", remote.key_png),
    path("api/remote/press/", remote.press),
    path("api/remote/page/", remote.page),
    path("api/remote/brightness/", remote.brightness),
    path("api/app/", app_tokens.me),                       # the Android remote app (android-remote/)
    path("api/app/login/", app_tokens.login),
    path("api/app/logout/", app_tokens.logout),
    path("logout/", auth_views.logout_view, name="logout"),
    path("register/", auth_views.register_view, name="register"),
    path("recover/", auth_views.recover_view, name="recover"),
    path("reset/", auth_views.reset_view, name="reset"),
    path("api/lock/", views.lock_state),
    path("api/me/", user_profile.me),                           # Profile & settings (user_profile.py)
    path("api/me/password/", user_profile.change_password),
    path("api/me/sign-out-others/", user_profile.sign_out_others),
    path("api/me/photo/", user_profile.photo),
    path("api/me/photo.jpg", user_profile.photo_image),
    path("api/password/", views.password),          # random password, shown here and on the deck (passgen.py)
    # Version & UI report (admins, this PC only): see version_report.py and tools/version_report/
    path("api/report/", version_report.report_status),
    path("api/report/build/", version_report.report_build),
    path("api/report/pdf/", version_report.report_pdf),
    # Vault (admins, this PC only, deck plugged in): see vault.py
    path("api/vault/", vault_views.status),
    path("api/vault/code/", vault_views.send_code),
    path("api/vault/unlock/", vault_views.unlock),
    path("api/vault/lock/", vault_views.lock_vault),
    path("api/vault/entries/", vault_views.entries),
    path("api/vault/entries/<int:pk>/", vault_views.entry),
    path("api/vault/entries/<int:pk>/launch/", vault_views.launch),       # open the site and type the login
    path("api/vault/launch/<str:job>/", vault_views.launch_state),
    path("api/board/vault/", vault_views.board_vault),       # the deck's keypad (X-Api-Key)
    # Trading (the Markets tab): locked like the Vault, its own time (vault.py, markets.py)
    path("api/trading/", vault_views.trading_status),
    path("api/trading/code/", vault_views.trading_code),
    path("api/trading/unlock/", vault_views.trading_unlock),
    path("api/trading/lock/", vault_views.trading_lock),
    path("api/trading/account/", trading_views.account),
    path("api/trading/wallet/", trading_views.wallet),
    path("api/trading/alerts/", trading_views.alerts),
    path("api/trading/alerts/delete/", trading_views.alert_delete),
    path("api/trading/alerts/fire/", trading_views.alert_fire),
    path("api/trading/bot/", trading_views.bot),
    path("api/trading/bot/stop/", trading_views.bot_stop),
    path("api/trading/strategies/", trading_views.strategies),
    path("api/trading/strategies/edit/", trading_views.strategy_edit),
    path("api/trading/strategies/seen/", trading_views.strategy_seen),
    path("api/trading/portfolios/", trading_views.portfolios),
    path("api/trading/portfolios/detail/", trading_views.portfolio_detail),
    path("api/trading/portfolios/action/", trading_views.portfolio_action),
    path("api/trading/portfolios/backtest/", trading_views.portfolio_backtest),
    path("api/prompts/", prompt_views.prompts),
    path("api/prompts/settings/", prompt_views.prompt_settings),
    path("api/prompts/gate/", vault_views.prompts_status),
    path("api/prompts/gate/code/", vault_views.prompts_code),
    path("api/prompts/gate/unlock/", vault_views.prompts_unlock),
    path("api/prompts/gate/lock/", vault_views.prompts_lock),
    path("api/prompts/knowledge/", prompt_views.knowledge),
    path("api/prompts/knowledge/<uuid:uid>/", prompt_views.knowledge_item),
    path("api/prompts/<str:what>/", prompt_views.prompt_action),
    path("api/geo/", prompt_views.geo_state),
    path("api/geo/map.png", prompt_views.geo_map_png),
    path("api/geo/log/", prompt_views.geo_log),
    path("api/trading/order/", trading_views.order),
    path("api/trading/close/", trading_views.close),
    path("api/trading/deposit/", trading_views.deposit),
    path("api/trading/reset/", trading_views.reset),
    # Forecasts of the Markets tab (deck/forecast): web panel only, behind the Trading lock
    path("api/forecast/", forecast_views.forecast),
    path("api/forecast/retrain/", forecast_views.retrain),
    path("api/forecast/simulate/", forecast_views.simulate),
    path("api/forecast/news/", forecast_views.news),
    path("api/forecast/context/", forecast_views.context),
    path("api/forecast/feed/", forecast_views.feed),
    path("api/board/markets/", trading_views.board_markets),
    path("api/board/markets/order/", trading_views.board_order),
    path("api/board/markets/close/", trading_views.board_close),
    path("api/board/prompt/", prompt_views.board_prompt),
    path("api/board/prompt/listen/", prompt_views.board_listen),
    path("api/board/prompt/speak/", prompt_views.board_speak),
    path("api/board/prompt/stop/", prompt_views.board_stop),
    path("api/board/prompt/confirm/", prompt_views.board_confirm),
    path("api/board/prompt/cancel/", prompt_views.board_cancel),
    path("api/board/prompt/audio/", prompt_views.board_audio),
    path("api/board/geo/map/", prompt_views.board_geo_map),
    path("api/board/lock/", views.board_lock),
    path("api/board/firmware/", views.board_firmware),
    path("api/board/optimize/", views.board_optimize),
    path("api/board/wallpaper/<str:slot>/", views.board_wallpaper),
    path("api/wallpapers/clear/", views.wallpaper_clear),
    path("api/wallpaper-presets/", views.wallpaper_presets),                       # ready-made pictures
    path("api/wallpaper-presets/<slug:preset_id>.png", views.wallpaper_preset_png),
    path("api/wallpaper-presets/<slug:preset_id>/add/", views.wallpaper_preset_add),
    path("api/meta/", views.meta),
    path("api/icons/", views.icon_search),
    path("api/icons/suggest/", icon_helper.icon_suggest),          # the key editor's icon helper
    path("api/icons/<str:name>.png", views.icon_png),
    path("api/programs/", views.program_list),
    path("api/programs/icon/", views.program_icon),
    path("api/launch/<int:button_id>/", views.launch),
    path("api/board/stocks/", views.board_stocks),
    path("api/board/claude/", views.board_claude),
    path("api/claude/usage/", views.claude_usage_view),
    path("api/board/nowplaying/", views.board_nowplaying),
    path("api/board/nowplaying/art/", views.board_nowplaying_art),
    path("api/board/media/<str:command>/", views.board_media),
    path("api/nowplaying/", views.now_playing),
    path("api/nowplaying/art.png", views.now_playing_art),
    path("api/nowplaying/control/", views.now_playing_control),
    path("api/stocks/", views.stock_quote),
    path("api/stocks/catalog/", views.stock_catalog),
    path("api/stocks/candles/", views.stock_candles),
    path("api/stocks/watch/", views.stock_watch),
    path("api/stocks/search/", views.stock_search),
    path("api/sync-logs/", views.sync_logs),
    path("api/page-templates/", views.page_template_list),
    path("api/store/", views.store_list),
    path("api/store/install/", views.store_install),
    path("api/store/remove/", views.store_remove),
    path("api/profiles/<int:pk>/pages/", views.profile_pages),
    path("api/", include(router.urls)),
]
