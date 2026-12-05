from urllib.parse import quote


def encode_path_segment(value: object) -> str:
    """Encode one URL path segment, including the special dot segments."""
    encoded = quote(str(value), safe="")
    if encoded in (".", ".."):
        return encoded.replace(".", "%2E")
    return encoded
