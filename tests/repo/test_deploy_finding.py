"""P2, C5: the server finds a new release, and accepts only what the app's own key signed."""

import json
from datetime import timedelta
from pathlib import Path

import pytest
from fake_programs import FakePrograms
from fake_web import FakeWeb
from vps_deploy.registry import (
    Registry,
    RegistryError,
    TooManyRequests,
    longer_wait,
    read_logins,
)
from vps_deploy.settings import App
from vps_deploy.signatures import Release, SignatureError, Signatures
from vps_deploy.web import Answer

DIGEST = "sha256:" + "4f" * 32
FOUND = Answer(200, {"docker-content-digest": DIGEST}, "")
IMAGE = "ghcr.io/example/blog"
ASKS_FOR_TOKEN = Answer(
    401,
    {
        "www-authenticate": 'Bearer realm="https://ghcr.io/token",service="ghcr.io",'
        'scope="repository:example/blog:pull"'
    },
    "",
)
BLOG = App.parse(
    {
        "name": "blog",
        "image": IMAGE,
        "key_file": "/etc/vps-deploy/blog.pub",
        "signed_for": "blog",
        "versions": [{"name": "", "service": "web", "tag": "release"}],
        "workers": ["mailer"],
        "port": 8080,
        "health": "/healthz",
        "domain": "blog.example.com",
    }
)


def test_P2_only_the_digest_is_asked_for() -> None:
    web = FakeWeb([FOUND])
    assert Registry(web, {}).digest(IMAGE, "release") == DIGEST
    question = web.questions[0]
    assert question.method == "HEAD"
    assert question.address == "https://ghcr.io/v2/example/blog/manifests/release"
    assert "application/vnd.oci.image.index.v1+json" in question.headers["Accept"]


def test_S10_a_private_image_is_asked_for_with_the_login() -> None:
    token = Answer(200, {}, json.dumps({"token": "short-lived"}))
    web = FakeWeb([ASKS_FOR_TOKEN, token, FOUND])
    assert Registry(web, {"ghcr.io": "bG9naW4="}).digest(IMAGE, "release") == DIGEST
    first, second, third = web.questions
    assert "Authorization" not in first.headers
    assert second.address == (
        "https://ghcr.io/token?service=ghcr.io&scope=repository%3Aexample%2Fblog%3Apull"
    )
    assert second.headers["Authorization"] == "Basic bG9naW4="
    assert third.headers["Authorization"] == "Bearer short-lived"


def test_S10_a_registry_without_tokens_gets_the_login_itself() -> None:
    web = FakeWeb([Answer(401, {"www-authenticate": 'Basic realm="x"'}, ""), FOUND])
    Registry(web, {"localhost:5000": "bG9naW4="}).digest("localhost:5000/blog", "b")
    assert web.questions[0].address == "http://localhost:5000/v2/blog/manifests/b"
    assert web.questions[1].headers["Authorization"] == "Basic bG9naW4="


def test_S10_the_login_is_never_sent_without_encryption() -> None:
    """The registry says where to get a token, and an attacker on the way could change it."""
    insecure = {"www-authenticate": 'Bearer realm="http://ghcr.io/token",service="x"'}
    web = FakeWeb([Answer(401, insecure, "")])
    with pytest.raises(RegistryError, match="http://ghcr.io/token.*expected https"):
        Registry(web, {"ghcr.io": "bG9naW4="}).digest(IMAGE, "release")
    assert len(web.questions) == 1


@pytest.mark.parametrize("status", [401, 403, 404, 500])
def test_P2_an_image_that_cannot_be_found_is_named(status: int) -> None:
    web = FakeWeb([Answer(status, {}, "")] * 2)
    with pytest.raises(RegistryError, match=f"{IMAGE}:release.*{status}"):
        Registry(web, {}).digest(IMAGE, "release")


def test_P2_an_answer_without_a_digest_is_refused() -> None:
    with pytest.raises(RegistryError, match="gave '' as its digest"):
        Registry(FakeWeb([Answer(200, {}, "")]), {}).digest(IMAGE, "release")


@pytest.mark.parametrize(
    "answers",
    [
        [Answer(429, {"retry-after": "90"}, "")],
        [ASKS_FOR_TOKEN, Answer(429, {"retry-after": "90"}, "")],
    ],
)
def test_P2_a_registry_that_wants_fewer_questions_says_how_long(
    answers: list[Answer],
) -> None:
    with pytest.raises(TooManyRequests) as error:
        Registry(FakeWeb(answers), {}).digest(IMAGE, "release")
    assert error.value.wait == timedelta(seconds=90)


def test_P2_the_wait_doubles_up_to_an_hour_unless_the_registry_names_one() -> None:
    minute = timedelta(minutes=1)
    assert longer_wait(None, None) == 2 * minute
    assert longer_wait(2 * minute, None) == 4 * minute
    assert longer_wait(40 * minute, None) == 60 * minute
    assert longer_wait(40 * minute, 5 * minute) == 5 * minute


def test_S10_logins_are_read_from_dockers_own_file(tmp_path: Path) -> None:
    file = tmp_path / "config.json"
    assert read_logins(file) == {}
    file.write_text(json.dumps({"auths": {"ghcr.io": {"auth": "bG9naW4="}}}))
    assert read_logins(file) == {"ghcr.io": "bG9naW4="}


def signed(**notes: str) -> dict[str, object]:
    """One signature, as cosign 3.1.7 prints it."""
    kind = "https://sigstore.dev/cosign/sign/v1"
    image = {"docker-manifest-digest": DIGEST}
    return {"critical": {"image": image, "type": kind}, "optional": notes}


def answer(*signatures: dict[str, object]) -> FakePrograms:
    return FakePrograms([(0, json.dumps(list(signatures)), "")])


def test_C5_a_signature_is_checked_for_this_app_and_tag_without_any_service() -> None:
    programs = answer(signed(app="blog", tag="release", number="7", commit="ab12"))
    release = Signatures(programs).newest(BLOG, "release", DIGEST)
    assert release == Release(DIGEST, 7, "ab12")
    command = programs.commands[0]
    assert command[:2] == ["cosign", "verify"]
    assert command[-1] == f"{IMAGE}@{DIGEST}"
    for words in (
        ["--key", "/etc/vps-deploy/blog.pub"],
        ["--rekor-threshold", "0"],
        ["--timestamp-threshold", "0"],
        ["--annotations", "app=blog"],
        ["--annotations", "tag=release"],
    ):
        assert words in [command[i : i + 2] for i in range(len(command))], words


def test_C5_the_newest_signature_for_this_tag_counts() -> None:
    """Promoting and going live again sign the same image once more."""
    programs = answer(
        signed(app="blog", tag="release", number="7", commit="ab12"),
        signed(app="blog", tag="release", number="9", commit="ab12"),
        signed(app="blog", tag="staging", number="11", commit="ab12"),
        signed(app="shop", tag="release", number="12", commit="ab12"),
    )
    assert Signatures(programs).newest(BLOG, "release", DIGEST).number == 9


@pytest.mark.parametrize("number", [None, "", "-1", "1e9", "soon", "0x10"])
def test_C5_a_signature_without_a_usable_number_is_refused(number: str | None) -> None:
    notes = {"app": "blog", "tag": "release", "commit": "ab12"}
    notes |= {"number": number} if number is not None else {}
    with pytest.raises(SignatureError, match="blog: .*no signature with a number"):
        Signatures(answer(signed(**notes))).newest(BLOG, "release", DIGEST)


def test_C5_an_image_without_a_valid_signature_is_refused() -> None:
    said = "main.go: warning\nerror during command execution: no signatures found"
    with pytest.raises(SignatureError, match="blog: .*no signatures found"):
        Signatures(FakePrograms([(10, "", said)])).newest(BLOG, "release", DIGEST)
