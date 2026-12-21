from collections import Counter, defaultdict
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator

from .knowledge import ThemePack, read_json
from .perception import inspect_image
from .state import Contract, Count, Id

FieldName = Literal["floor", "life", "hope", "ingots"]
OptionKind = Literal["operator", "node", "collectible"]


class ScreenshotLabel(Contract):
    image: str = Field(min_length=1)
    fields: dict[FieldName, Count] = Field(default_factory=dict)
    options: dict[OptionKind, set[Id]] = Field(default_factory=dict)

    @model_validator(mode="after")
    def require_annotation(self):
        if not (self.fields or self.options):
            raise ValueError("each screenshot needs at least one annotation")
        return self


class ScreenshotDataset(Contract):
    schema_version: Literal[1]
    dataset_id: Id
    language: Literal["eng", "chi_sim", "eng+chi_sim"]
    samples: dict[Id, ScreenshotLabel] = Field(min_length=1)


def _ratio(matched: int, other: int) -> float | None:
    return matched / (matched + other) if matched + other else None


def benchmark_screenshots(manifest: Path, pack: ThemePack) -> dict:
    dataset = ScreenshotDataset.model_validate_json(read_json(manifest))
    directory = manifest.resolve().parent
    paths = set()
    statuses = Counter()
    fields = defaultdict(lambda: Counter(correct=0, wrong=0, missing=0))
    options = defaultdict(lambda: Counter(matched=0, extra=0, missing=0))
    results = {}
    for sample_id, sample in dataset.samples.items():
        relative = Path(sample.image)
        image = (directory / relative).resolve()
        if relative.anchor or not image.is_relative_to(directory):
            raise ValueError(f"screenshot must be inside the dataset directory: {sample_id}")
        if image in paths:
            raise ValueError(f"duplicate screenshot path: {sample_id}")
        paths.add(image)
        for kind, expected in sample.options.items():
            if any(key not in pack.entries or pack.entries[key].kind != kind for key in expected):
                raise ValueError(f"screenshot label does not match the theme pack: {sample_id}")

        draft = inspect_image(image, pack, dataset.language)
        status = draft["status"]
        statuses[status] += 1
        result = {"status": status}
        results[sample_id] = result
        if status != "ok":
            continue
        field_results = {}
        for key, expected in sample.fields.items():
            detected = draft["fields"].get(key)
            actual = detected["value"] if detected is not None else None
            outcome = "correct" if actual == expected else "missing" if actual is None else "wrong"
            fields[key][outcome] += 1
            field_results[key] = {"expected": expected, "actual": actual, "outcome": outcome}
        option_results = {}
        detected_ids = {item["option"]["target_id"] for item in draft["options"]}
        for kind, expected in sample.options.items():
            found = {key for key in detected_ids if pack.entries[key].kind == kind}
            groups = {
                "matched": found & expected,
                "extra": found - expected,
                "missing": expected - found,
            }
            options[kind].update({key: len(values) for key, values in groups.items()})
            option_results[kind] = {key: sorted(values) for key, values in groups.items()}
        result.update(fields=field_results, options=option_results)

    return {
        "schema_version": 1,
        "dataset_id": dataset.dataset_id,
        "language": dataset.language,
        "theme": {
            "id": pack.theme_id,
            "region": pack.region,
            "game_version": pack.game_version,
            "data_version": pack.data_version,
        },
        "images": len(dataset.samples),
        "status_counts": statuses,
        "fields": {
            key: {**counts, "accuracy": counts["correct"] / counts.total()}
            for key, counts in fields.items()
        },
        "options": {
            key: {
                **counts,
                "precision": _ratio(counts["matched"], counts["extra"]),
                "recall": _ratio(counts["matched"], counts["missing"]),
            }
            for key, counts in options.items()
        },
        "samples": results,
    }
