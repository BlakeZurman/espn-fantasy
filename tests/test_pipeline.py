import copy

from notify import build
from pipeline import lineup_fingerprint, subject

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


def test_fingerprint_ignores_noise_but_catches_new_news():
    same = copy.deepcopy(BASE)
    same["lineup"]["win_probability"] = 0.55          # projections moved, advice didn't
    assert lineup_fingerprint(same) == lineup_fingerprint(BASE)

    news = copy.deepcopy(BASE)
    news["lineup"]["decisions"][0]["starter"]["injury_news"] = "Love (ankle) won't play Sunday."
    assert lineup_fingerprint(news) != lineup_fingerprint(BASE)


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
