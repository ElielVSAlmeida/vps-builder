"""Numbers in Prometheus' text format, which many programs can read (M8)."""

from dataclasses import dataclass

QUOTED = str.maketrans({"\\": r"\\", '"': r"\"", "\n": r"\n"})


@dataclass(frozen=True)
class Number:
    """Example: Number("vps_app_healthy", {"app": "blog", "container": "web"}, 1)"""

    name: str
    labels: dict[str, str]
    value: float

    @property
    def line(self) -> str:
        labels = ",".join(
            f'{name}="{text.translate(QUOTED)}"' for name, text in self.labels.items()
        )
        # Not in the form 1.7e+09, which would round a time.
        value = int(self.value) if self.value == int(self.value) else self.value
        return f"{self.name}{{{labels}}} {value}" if labels else f"{self.name} {value}"


def as_text(numbers: list[Number]) -> str:
    """All lines with the same name have to be together.

    Example: as_text([Number("vps_metrics_written_seconds", {}, 1767009600)])
    """
    ordered = sorted(numbers, key=lambda number: number.name)
    return "".join(f"{number.line}\n" for number in ordered)
