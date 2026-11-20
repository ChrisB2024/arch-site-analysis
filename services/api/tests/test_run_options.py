"""Run options as the API reads them (spec §5.3, §8). No database needed."""

from typing import get_args

import pytest

from api import runs
from sitekit import pipeline
from sitekit.presets import PRESETS


def test_the_api_offers_exactly_what_the_pipeline_builds() -> None:
    assert set(get_args(runs.Layer)) == set(pipeline.LAYERS)
    assert set(get_args(runs.Format)) == set(pipeline.FORMATS)
    assert set(get_args(runs.Style)) == set(PRESETS)
    assert set(runs.MEDIA_TYPES) == set(pipeline.FORMATS)


def test_order_repeats_and_a_missing_site_base_dont_change_the_request() -> None:
    one = runs.canonical(runs.RunIn(layers=["solid_void"], formats=["pdf", "dxf", "pdf"]))
    two = runs.canonical(
        runs.RunIn(layers=["solid_void", "site_base"], formats=["dxf", "pdf"], style="plain")
    )
    assert (
        one
        == two
        == {
            "layers": ["site_base", "solid_void"],
            "formats": ["dxf", "pdf"],
            "unit": "ft",
            "style": "plain",
        }
    )


def test_a_run_without_a_diagram_has_no_style() -> None:
    plain = runs.canonical(runs.RunIn(formats=["dxf"], style="plain"))
    assert plain == runs.canonical(runs.RunIn(formats=["dxf"]))
    assert "style" not in plain


@pytest.mark.parametrize(
    ("body", "rule"),
    [
        ({"formats": ["svg"]}, "format"),
        ({"layers": ["solid_void"], "formats": ["dxf", "3dm"]}, "diagram"),
    ],
)
def test_the_pipelines_rules_are_checked_at_submit(body: dict, rule: str) -> None:
    with pytest.raises(ValueError) as refused:
        runs.canonical(runs.RunIn(**body))
    assert runs._reason(refused.value) == runs.REASONS[rule]
