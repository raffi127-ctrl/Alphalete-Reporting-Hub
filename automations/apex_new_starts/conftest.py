"""Every apex test writes its run manifest to a scratch folder.

make_button() writes output/manifests/apex-new-starts.json, and that file is
what the alert in #claudecorrections-and-requests is raised from. The tests
call make_button() on September weeks (WE 9.20, where Lian Reyes has no
packet), so a plain `pytest` run overwrote the REAL manifest with a test
week's "blocked" list — and the next alert pass posted it (12/9, 12/11,
12/12 twice). A test must never be able to page anybody.
"""
import pytest


@pytest.fixture(autouse=True)
def _manifests_in_tmp(tmp_path, monkeypatch):
    from automations.shared import run_manifest
    monkeypatch.setattr(run_manifest, "MANIFEST_DIR", tmp_path / "manifests")
    yield
