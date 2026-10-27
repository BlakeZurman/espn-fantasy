from notify import build
from pipeline import subject

BASE = {
    "week": 8,
    "lineup": {
        "win_probability": 0.52,
        "changes": {"start": [], "bench": [], "gain": 0},
        "decisions": [{"slot": "RB", "needs_attention": True, "lean": "Jeremiyah Love",
                       "starter": {"name": "Jeremiyah Love", "availability": "uncertain",
                                   "injury_news": "Love (ankle) will take part in Wednesday's practice."}}],
    },
    "waivers": {"holes": [{"week": 8, "position": "TE"}], "hidden": [{}, {}]},
    "drops": {"dropped": [{"player_name": "Kendrick Bourne", "alert": True}]},
}


def test_drop_alerts_are_emailed_once(tmp_path, monkeypatch):
    import pipeline
    monkeypatch.setattr(pipeline, "STATE", tmp_path)
    monkeypatch.setattr(pipeline, "ALERTED", tmp_path / "alerted-drops.txt")
    r = {"drops": {"compared_to": "2026-10-27", "dropped": [
        {"player_id": 1, "player_name": "Kendrick Bourne", "alert": True},
        {"player_id": 2, "player_name": "Nobody", "alert": False}]}}
    first = pipeline.new_drop_alerts(r)
    assert [d["player_id"] for d in first] == [1]
    pipeline.remember_alerts(r, first)
    assert pipeline.new_drop_alerts(r) == []                       # later refresh, same day
    next_day = {"drops": {**r["drops"], "compared_to": "2026-10-28"}}
    assert [d["player_id"] for d in pipeline.new_drop_alerts(next_day)] == [1]


def test_season_over_detection_and_email():
    from pipeline import is_season_over, season_over_html
    info = {"season": "2026", "league_name": "The Boys V2.0", "final_scoring_period": "17"}
    assert not is_season_over({**info, "season_complete": "False"})
    assert is_season_over({**info, "season_complete": "True"})
    html = season_over_html(info)
    assert "2026 fantasy season is complete" in html and "Enable workflow" in html


def test_github_output(tmp_path, monkeypatch):
    from pipeline import github_output
    out = tmp_path / "out.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    github_output("season_over", "true")
    assert out.read_text() == "season_over=true\n"


def test_subjects():
    assert subject("lineup", BASE) == "Week 8 lineup: 1 to review, 52% to win"
    assert subject("waivers", BASE) == "Week 8 waivers: 2 hidden-value adds, need TE"
    assert subject("drops", BASE) == "Drop alert: Kendrick Bourne"


def test_email_has_html_and_attachment(tmp_path):
    csv = tmp_path / "x.csv"
    csv.write_text("a,b\n1,2\n")
    msg = build("s", "<p>hi</p>", "from@example.com", "to@example.com", [csv])
    parts = [p.get_content_type() for p in msg.walk()]
    assert "text/html" in parts and "text/csv" in parts
