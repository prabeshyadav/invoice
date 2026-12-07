import hmac

from django.conf import settings
from django.http import JsonResponse


class ProxySecretMiddleware:
    """When PROXY_SECRET is set, only requests carrying it in X-Proxy-Secret
    (the Next.js proxy and the cron Worker) reach Django; the rest get 404.
    This keeps a publicly hosted backend (Render) private, so client IPs in
    X-Forwarded-For can't be forged. The health check stays open for the
    host's probes."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        secret = settings.PROXY_SECRET
        if secret and request.path != '/api/health/':
            given = request.headers.get('X-Proxy-Secret', '')
            if not hmac.compare_digest(given.encode(), secret.encode()):
                return JsonResponse({'detail': 'Not found.'}, status=404)
        return self.get_response(request)
