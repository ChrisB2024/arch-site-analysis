"""A run's stored options become the pipeline's (spec §5.3, §8). No database needed."""

import uuid

import pytest

from worker import job


def test_a_run_queued_before_diagrams_still_runs() -> None:
    options = job.options({"layers": ["site_base"], "formats": ["3dm", "dxf"], "unit": "ft"})
    assert (options.layers, options.formats, options.style) == (
        ("site_base",),
        ("3dm", "dxf"),
        "plain",
    )


def test_a_diagram_run_keeps_its_layers_and_style() -> None:
    options = job.options(
        {
            "layers": ["site_base", "solid_void"],
            "formats": ["dxf", "pdf"],
            "unit": "m",
            "style": "plain",
        }
    )
    assert (options.diagrams, options.unit) == (("solid_void",), "m")


def test_stored_options_the_pipeline_refuses_are_refused() -> None:
    with pytest.raises(ValueError, match="diagram"):
        job.options({"layers": ["site_base", "solid_void"], "formats": ["dxf"], "unit": "ft"})


def test_artifact_ids_differ_by_layer_and_keep_the_site_bases() -> None:
    run = uuid.uuid4()
    assert job.artifact_id(run, "site_base", "dxf") == uuid.uuid5(run, "dxf")  # as before
    ids = {
        job.artifact_id(run, layer, kind)
        for layer, kind in [("site_base", "dxf"), ("solid_void", "pdf"), ("climate", "pdf")]
    }
    assert len(ids) == 3
    assert job.artifact_id(run, "solid_void", "pdf") == job.artifact_id(run, "solid_void", "pdf")
