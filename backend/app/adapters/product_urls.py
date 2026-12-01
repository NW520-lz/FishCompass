"""Shared validation for listing and cover URLs from ingestion adapters."""

from urllib.parse import urlsplit


def validate_product_url(value: object, field: str) -> str | None:
    if value is None or isinstance(value, str) and not value.strip():
        return None
    error = f"{field} 必须是有效的 HTTP(S) 链接"
    if not isinstance(value, str) or "\\" in value or any(
        char.isspace() or ord(char) < 32 or 127 <= ord(char) <= 159 for char in value
    ):
        raise ValueError(error)
    try:
        url = urlsplit(value)
        port = url.port
    except ValueError:
        raise ValueError(error) from None
    if (
        url.scheme not in {"http", "https"} or not url.hostname or url.username is not None
        or url.netloc.endswith(":") or (port is not None and port == 0)
    ):
        raise ValueError(error)
    return value
