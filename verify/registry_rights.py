"""What the server's token for GitHub's image registry may do (S10)."""

READ_IMAGES = "read:packages"


def needless_rights(header: str) -> set[str]:
    """Every right besides reading images, from GitHub's X-OAuth-Scopes header.

    Example: needless_rights("read:packages, repo") == {"repo"}
    """
    rights = {right.strip() for right in header.split(",") if right.strip()}
    if not rights:
        raise ValueError(
            f"GitHub lists no rights ({header!r}): expected a classic token with {READ_IMAGES}"
        )
    return rights - {READ_IMAGES}
