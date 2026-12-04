"""Verificação de origem para alterações administrativas no navegador."""

from urllib.parse import urlsplit


def panel_write_allowed(request, marker):
    try:
        origin = urlsplit(request.headers.get("origin", ""))
        same_origin = (origin.scheme == request.url.scheme
                       and origin.netloc == request.headers.get("host")
                       and not origin.query and not origin.fragment
                       and origin.path in {"", "/"})
    except ValueError:
        return False
    return (same_origin and request.headers.get(marker) == "1"
            and request.headers.get("sec-fetch-site", "same-origin") in {"same-origin", "none"})
