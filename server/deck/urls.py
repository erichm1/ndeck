from django.urls import include, path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("devices", views.DeviceViewSet)
router.register("pages", views.PageViewSet, basename="page")
router.register("buttons", views.ButtonViewSet, basename="button")
router.register("profiles", views.ProfileViewSet)
router.register("macros", views.MacroViewSet)

urlpatterns = [
    path("", views.index, name="index"),
    path("api/meta/", views.meta),
    path("api/icons/", views.icon_search),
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
    path("api/stocks/search/", views.stock_search),
    path("api/sync-logs/", views.sync_logs),
    path("api/page-templates/", views.page_template_list),
    path("api/profiles/<int:pk>/pages/", views.profile_pages),
    path("api/", include(router.urls)),
]
