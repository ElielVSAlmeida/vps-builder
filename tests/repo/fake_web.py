"""Stands in for a registry, so the deploy program can be tested without one."""

from dataclasses import dataclass, field

from vps_deploy.web import Answer


@dataclass
class Question:
    method: str
    address: str
    headers: dict[str, str]


@dataclass
class FakeWeb:
    """Answers each question with the next answer.

    Example: FakeWeb([Answer(200, {"docker-content-digest": "sha256:1"}, "")])
    """

    answers: list[Answer]
    questions: list[Question] = field(default_factory=list)

    def ask(self, method: str, address: str, headers: dict[str, str]) -> Answer:
        self.questions.append(Question(method, address, headers))
        return self.answers.pop(0)
