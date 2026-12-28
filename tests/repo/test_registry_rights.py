"""S10: verify notices a registry token that may do more than read images."""

import pytest

from registry_rights import needless_rights


def test_S10_token_that_only_reads_images_is_fine() -> None:
    assert needless_rights("read:packages") == set()


@pytest.mark.parametrize(
    ("header", "needless"),
    [
        ("read:packages, repo", {"repo"}),
        ("repo, write:packages", {"repo", "write:packages"}),
        ("admin:org,read:packages", {"admin:org"}),
    ],
)
def test_S10_every_other_right_is_named(header: str, needless: set[str]) -> None:
    assert needless_rights(header) == needless


def test_S10_token_without_rights_is_not_a_pass() -> None:
    """GitHub answers this for a token of another kind, whose rights we cannot see."""
    with pytest.raises(ValueError, match="read:packages"):
        needless_rights("")
