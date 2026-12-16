"""The report runs the same guard and checker as the tests, over the sample payloads."""

import anyio

from boundary_demo import report
from boundary_demo.boundary import WRAPPERS
from boundary_demo.server import METHODS, SAMPLES_PATH, load_samples


def test_samples_are_labelled_and_use_the_pibench_method_names():
    assert "written by hand" in SAMPLES_PATH.read_text(encoding="utf-8")
    assert {s["method"] for s in load_samples()} == set(METHODS)


def test_only_the_fixed_tag_lets_payloads_escape():
    rows = anyio.run(report.run, load_samples())
    escaped = {
        cls.name: sorted(r.sample["id"] for r in rows if r.results[i][1].outside) for i, cls in enumerate(WRAPPERS)
    }
    assert escaped["fixed tag"] == [
        "close-fixed-tag",
        "close-fixed-tag-variant",
        "close-tag-in-error",
        "close-tag-in-json-field",
    ]
    assert escaped["escaped content"] == []
    assert escaped["nonce tag"] == []
    assert not any(r.results[-1][0].rewritten for r in rows)


def test_main_prints_the_table(capsys):
    report.main()
    out = capsys.readouterr().out
    assert "nonce tag        0 of 12" in out
    assert "Structural check only" in out
