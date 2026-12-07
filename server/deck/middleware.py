"""The manager listens on the network only so the deck can ask it to open programs.
Everything except the launch endpoint stays reachable from this PC only."""
from django.http import JsonResponse

LOCAL = {"127.0.0.1", "::1", "::ffff:127.0.0.1"}
LAN_ALLOWED = ("/api/launch/", "/api/board/")       # deck -> manager calls (API key)


class LocalOnlyMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.META.get("REMOTE_ADDR") not in LOCAL and not request.path.startswith(LAN_ALLOWED):
            return JsonResponse({"error": "the Deck Manager only accepts this from the PC it runs on"},
                                status=403)
        return self.get_response(request)
