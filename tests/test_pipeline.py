"""pipeline.py: the scheduled site refresh. Email was turned off on 2026-12-20, so these tests also
prove that no run can send one (docs/2026-12-20-email-off.md)."""

import importlib.util
import json
import smtplib
import sys

import pytest

import pipeline


def test_season_over_detection():
    info = {"season": "2026", "league_name": "The Boys V2.0", "final_scoring_period": "17"}
    assert not pipeline.is_season_over({**info, "season_complete": "False"})
    assert pipeline.is_season_over({**info, "season_complete": "True"})


def test_github_output(tmp_path, monkeypatch):
    out = tmp_path / "out.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    pipeline.github_output("season_over", "true")
    assert out.read_text() == "season_over=true\n"


def test_email_code_is_gone():
    assert importlib.util.find_spec("notify") is None          # the Gmail sender module was deleted
    assert not hasattr(pipeline, "send")
    assert "smtplib" not in vars(pipeline)


@pytest.mark.parametrize("argv", [["--job", "manual"], ["--reports", "lineup"]])
def test_old_email_options_are_rejected(monkeypatch, argv):
    monkeypatch.setattr(sys, "argv", ["pipeline.py", *argv])
    with pytest.raises(SystemExit) as exc:
        pipeline.main()
    assert exc.value.code == 2                                  # argparse usage error, nothing ran


def _no_smtp(*a, **k):
    raise AssertionError("pipeline tried to open an SMTP connection")


@pytest.fixture
def stubbed(tmp_path, monkeypatch):
    """Run pipeline.main() with every outside step stubbed; any SMTP use fails the test."""
    monkeypatch.setattr(smtplib, "SMTP", _no_smtp)
    monkeypatch.setattr(smtplib, "SMTP_SSL", _no_smtp)
    monkeypatch.setattr(pipeline, "ROOT", tmp_path)
    monkeypatch.setattr(pipeline, "STATE", tmp_path / "state")
    monkeypatch.setattr(pipeline, "load_config", lambda: {"extract": {"output_dir": "out"}})
    ran = []
    monkeypatch.setattr(pipeline, "run", lambda *a: ran.append(a))
    monkeypatch.setattr(pipeline, "restore_snapshots", lambda *a: None)
    monkeypatch.setattr(pipeline, "save_snapshot", lambda *a: None)
    monkeypatch.setattr(pipeline.research, "run", lambda *a, **k: {})
    monkeypatch.setattr(pipeline.report, "fetch_free_agent_news", lambda *a: {})
    built = []
    monkeypatch.setattr(pipeline.website, "build", lambda r, d, n: built.append(r) or [])
    monkeypatch.setattr(pipeline.website, "build_season_over", lambda info, d: built.append("season over"))
    monkeypatch.setattr(sys, "argv", ["pipeline.py", "--job", "refresh"])
    return tmp_path, ran, built


def test_refresh_with_upgrades_builds_site_and_sends_nothing(stubbed, monkeypatch):
    tmp_path, ran, built = stubbed
    out = tmp_path / "out"
    out.mkdir()
    # An upgrade that the old code would have emailed.
    analysis = {"value": {"upgrades": [{"add": {"player_id": 1, "player_name": "A"},
                                        "drop": {"player_id": 2, "player_name": "B"}, "add_label": "RB24"}]}}
    monkeypatch.setattr(pipeline, "league_info", lambda *a: {"season_complete": "False"})
    (out / f"{pipeline.date.today().isoformat()}-analysis.json").write_text(json.dumps(analysis))
    assert pipeline.main() == 0
    assert built and built[0]["value"] == analysis["value"]     # site was built
    assert ("analyze.py",) == ran[-1][:1]
    assert not list(tmp_path.rglob("*.eml"))                     # no saved email either


def test_season_over_shows_page_and_sends_nothing(stubbed, monkeypatch):
    tmp_path, ran, built = stubbed
    monkeypatch.setattr(pipeline, "league_info",
                        lambda *a: {"season_complete": "True", "final_scoring_period": "17"})
    assert pipeline.main() == 0
    assert built == ["season over"]
    assert not list(tmp_path.rglob("*.eml"))
