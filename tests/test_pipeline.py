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


def test_upgrade_alerts_are_emailed_once(tmp_path, monkeypatch):
    import pipeline
    monkeypatch.setattr(pipeline, "STATE", tmp_path)
    monkeypatch.setattr(pipeline, "ALERTED", tmp_path / "alerted-upgrades.txt")
    up = {"add": {"player_id": 1, "player_name": "Cam Skattebo"}, "drop": {"player_id": 9, "player_name": "Tyler Allgeier"},
          "add_label": "RB24", "drop_label": "RB42"}
    r = {"value": {"upgrades": [up]}}
    assert pipeline.new_upgrade_alerts(r) == [up]
    pipeline.remember_alerts([up])
    assert pipeline.new_upgrade_alerts(r) == []                      # later refresh: no repeat
    other_drop = {**up, "drop": {"player_id": 8, "player_name": "J.K. Dobbins"}}
    assert pipeline.new_upgrade_alerts({"value": {"upgrades": [other_drop]}}) == [other_drop]
    assert pipeline.upgrade_subject([up]) == "Waiver upgrade: add Cam Skattebo (RB24), drop Tyler Allgeier"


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


def test_lineup_subject_on_a_playoff_bye_has_no_win_chance():
    r = {"week": 15, "phase": {"bye": True, "target_week": 16},
         "lineup": {"win_probability": None, "changes": {"start": []}, "decisions": []},
         "waivers": {"holes": [{"week": 16, "position": "RB"}], "hidden": []}}
    assert subject("lineup", r) == "Week 15 lineup: playoff bye, moves for week 16"
    assert subject("waivers", r) == "Week 15 waivers: 0 hidden-value adds, need RB"
