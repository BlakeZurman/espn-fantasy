"""Research agent with a fake Claude client: no network, no money spent."""

import json
from datetime import datetime, timedelta
from types import SimpleNamespace as NS

import pytest

import research
from report import decision_card, found, lineup_html, research_inline

NOW = datetime(2026, 12, 16, 9, 0)


def player(pid, name, availability="active", pos="RB", reason="", news=None):
    return {"player_id": pid, "name": name, "position": pos, "nfl_team": "CLE", "availability": availability,
            "availability_reason": reason, "injury_news": news, "latest_news": None, "projected": 10.0,
            "espn_typical_miss": 6.0}


def analysis():
    """A bye week: one questionable starter with a backup, one suggested pickup."""
    judkins = player(1, "Quinshon Judkins", "uncertain", reason="questionable", news="in concussion protocol")
    hill = player(2, "Justice Hill")
    return {
        "week": 15, "phase": {"target_week": 16, "bye": True, "no_game": False},
        "lineup": {"decisions": [{"slot": "RB", "starter": judkins, "alternative": hill, "lean": judkins["name"],
                                  "needs_attention": True, "reasons": ["x"], "notes": [], "commit": None,
                                  "flags": []}],
                   "changes": {"bench": [], "start": []}, "win_probability": None},
        "value": {"moves": [{"kind": "balance", "add": {"player_id": 3, "player_name": "Samaje Perine",
                                                        "position": "RB", "nfl_team": "CIN"}}]},
    }


ANSWER = ('{"outlook": "game-time decision", "one_line": "Still in protocol; <b>watch</b> Friday",'
          ' "summary": "Did not practice Wednesday (Dec 16).", "as_of": "2026-12-16"}')


def response(text=ANSWER, stop="end_turn", searches=1, cite="https://example.com/news"):
    citation = NS(url=cite, title="Team report")
    return NS(stop_reason=stop,
              content=[NS(type="web_search_tool_result", content=[NS(url="https://example.com/search", title="S")]),
                       NS(type="text", text=text, citations=[citation])],
              usage=NS(input_tokens=10_000, output_tokens=1_000, cache_creation_input_tokens=0,
                       cache_read_input_tokens=0, server_tool_use=NS(web_search_requests=searches)))


class FakeClient:
    def __init__(self, *responses, error=None):
        self.responses, self.error, self.calls = list(responses), error, []
        self.beta = NS(messages=NS(create=self.create))

    def create(self, **kw):
        self.calls.append(kw)
        if self.error:
            raise self.error
        return self.responses.pop(0) if self.responses else response()


def cfg(**over):
    return {"research": {"enabled": True, "monthly_budget_usd": 5.0, "refresh_hours": 12,
                         "max_players_per_run": 6, "max_searches_per_player": 3, **over}}


def test_off_by_default_and_without_key(tmp_path, monkeypatch):
    client = FakeClient()
    assert research.run(analysis(), {"research": {"enabled": False}}, tmp_path, NOW, client) == {}
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert research.run(analysis(), cfg(), tmp_path, NOW) == {}
    assert client.calls == [] and not (tmp_path / "research-spend.json").exists()


def test_targets_order_and_limit():
    t = research.targets(analysis(), 6)
    assert [x["player_id"] for x in t] == [1, 3, 2]  # questionable starter, pickup, then his backup
    assert "concussion protocol" in t[0]["context"]
    assert len(research.targets(analysis(), 2)) == 2


def test_cost_from_usage():
    # 10k input at $4/M + 1k output at $20/M + 1 search at $0.01
    assert research.cost_of(response().usage) == pytest.approx(0.04 + 0.02 + 0.01)
    assert research.cost_of({"input_tokens": 1_000_000}) == pytest.approx(4.0)


def test_run_researches_caches_and_records_spend(tmp_path):
    client = FakeClient()
    out = research.run(analysis(), cfg(), tmp_path, NOW, client)
    assert set(out) == {1, 2, 3} and len(client.calls) == 3
    assert out[1]["outlook"] == "game-time decision"
    assert out[1]["sources"] == [{"url": "https://example.com/news", "title": "Team report"}]  # cited, not searched
    call = client.calls[0]
    assert call["model"] == "claude-opus-5-5" and call["tools"][0]["max_uses"] == 3
    spend = json.loads((tmp_path / "research-spend.json").read_text())
    assert spend["2026-12"] == pytest.approx(3 * 0.07)

    # Same situation, an hour later: all from cache, no new calls, no new spend.
    again = FakeClient()
    assert research.run(analysis(), cfg(), tmp_path, NOW + timedelta(hours=1), again) == out
    assert again.calls == []
    assert json.loads((tmp_path / "research-spend.json").read_text())["2026-12"] == pytest.approx(0.21)


def test_new_news_or_old_research_triggers_a_new_call(tmp_path):
    research.run(analysis(), cfg(), tmp_path, NOW, FakeClient())
    changed = analysis()
    changed["lineup"]["decisions"][0]["starter"]["injury_news"] = "cleared protocol"
    client = FakeClient()
    research.run(changed, cfg(), tmp_path, NOW + timedelta(hours=1), client)
    assert len(client.calls) == 1  # only Judkins: his headline changed
    client = FakeClient()
    research.run(changed, cfg(), tmp_path, NOW + timedelta(hours=13), client)
    assert len(client.calls) == 3  # past refresh_hours: everyone again


def test_budget_stops_calls_and_marks_old_results_stale(tmp_path):
    research.run(analysis(), cfg(), tmp_path, NOW, FakeClient())
    changed = analysis()
    changed["lineup"]["decisions"][0]["starter"]["injury_news"] = "cleared protocol"
    client = FakeClient()
    out = research.run(changed, cfg(monthly_budget_usd=0.25), tmp_path, NOW + timedelta(hours=1), client)
    assert client.calls == []  # $0.21 spent + $0.10 estimate would pass $0.25
    assert out[1]["stale"] is True and "stale" not in out[3]


def test_offline_reads_cache_only(tmp_path):
    research.run(analysis(), cfg(), tmp_path, NOW, FakeClient())
    client = FakeClient()
    out = research.run(analysis(), cfg(), tmp_path, NOW, client, offline=True)
    assert client.calls == [] and set(out) == {1, 2, 3}


def test_pause_turn_is_resumed_then_capped(tmp_path):
    client = FakeClient(response(stop="pause_turn"), response())
    out = research.run(analysis(), cfg(max_players_per_run=1), tmp_path, NOW, client)
    assert len(client.calls) == 2 and out[1]["ok"]
    assert client.calls[1]["messages"][-1]["role"] == "assistant"
    client = FakeClient(*[response(stop="pause_turn")] * 3)
    assert research.run(analysis(), cfg(max_players_per_run=1), tmp_path / "b", NOW, client) == {}
    assert len(client.calls) == 3


def test_refusal_bad_json_and_errors_leave_the_page_without_research(tmp_path):
    assert research.run(analysis(), cfg(max_players_per_run=1), tmp_path / "a", NOW,
                        FakeClient(response(stop="refusal"))) == {}
    assert research.run(analysis(), cfg(max_players_per_run=1), tmp_path / "b", NOW,
                        FakeClient(response(text="no json here"))) == {}
    assert research.run(analysis(), cfg(), tmp_path / "c", NOW, FakeClient(error=TimeoutError("slow"))) == {}


def test_parse_rejects_unknown_outlook_and_non_http_links():
    r = research.parse(response(text=ANSWER.replace("game-time decision", "definitely out!"), cite="javascript:alert(1)"))
    assert r["outlook"] == "unclear"
    assert r["sources"] == [{"url": "https://example.com/search", "title": "S"}]  # falls back to searched pages


def test_report_shows_escaped_research_with_sources(tmp_path):
    r = analysis()
    r["research"] = research.run(r, cfg(), tmp_path, NOW, FakeClient())
    card = decision_card(r["lineup"]["decisions"][0], r["research"])
    assert "Research: game-time decision" in card and 'href="https://example.com/news"' in card
    assert "&lt;b&gt;watch&lt;/b&gt;" in card and "<b>watch</b>" not in card  # web text never becomes HTML
    line = research_inline(found(json.loads(json.dumps(r["research"])), 1))  # string keys (after a JSON round trip) work too
    assert "Still in protocol" in line
    assert research_inline(found({1: {"ok": False}}, 1)) == ""


def test_lineup_page_carries_research_from_real_data(tmp_path):
    from analytics.data import run_dates
    from analyze import analyze
    from extract import ROOT, load_config
    conf = load_config()
    out = ROOT / conf["extract"]["output_dir"]
    dates = run_dates(out, "upcoming-lineups") if out.exists() else []
    if not dates:
        pytest.skip("no extract in output/")
    r = analyze(out, dates[-1], conf, datetime(2026, 1, 1))
    r["research"] = research.run(r, cfg(), tmp_path, NOW, FakeClient())
    assert r["research"], "real data should have someone worth researching"
    html = lineup_html(r)
    assert html.count("Still in protocol") >= 1 and 'href="https://example.com/news"' in html


def no_source_response():
    return NS(stop_reason="end_turn", content=[NS(type="text", text=ANSWER, citations=[])],
              usage=NS(input_tokens=10_000, output_tokens=1_000, server_tool_use=NS(web_search_requests=0)))


def test_a_read_without_a_source_is_never_shown(tmp_path):
    assert research.parse(no_source_response()) == {"ok": False, "error": "no source to link"}
    assert research.run(analysis(), cfg(max_players_per_run=1), tmp_path, NOW,
                        FakeClient(no_source_response())) == {}


def test_failures_are_not_retried_until_news_or_time_changes(tmp_path):
    client = FakeClient(*[response(text="garbage")] * 3)
    research.run(analysis(), cfg(), tmp_path, NOW, client)
    assert len(client.calls) == 3
    again = FakeClient()
    assert research.run(analysis(), cfg(), tmp_path, NOW + timedelta(hours=1), again) == {}
    assert again.calls == []  # not paid for again an hour later
    later = FakeClient()
    assert len(research.run(analysis(), cfg(), tmp_path, NOW + timedelta(hours=13), later)) == 3


def test_failure_keeps_the_last_good_read_marked_out_of_date(tmp_path):
    research.run(analysis(), cfg(), tmp_path, NOW, FakeClient())
    changed = analysis()
    changed["lineup"]["decisions"][0]["starter"]["injury_news"] = "cleared protocol"
    out = research.run(changed, cfg(), tmp_path, NOW + timedelta(hours=1), FakeClient(error=TimeoutError("x")))
    assert out[1]["stale"] is True and "stale" not in out[3]
    line = research_inline(out[1])
    assert "may be out of date" in line and "news as of 2026-12-16" in line


def test_cost_of_paid_calls_counts_even_if_a_later_call_fails(tmp_path):
    class PauseThenFail(FakeClient):
        def create(self, **kw):
            self.calls.append(kw)
            if len(self.calls) == 1:
                return response(stop="pause_turn")
            raise ConnectionError("dropped")
    research.run(analysis(), cfg(max_players_per_run=1), tmp_path, NOW, PauseThenFail())
    assert json.loads((tmp_path / "research-spend.json").read_text())["2026-12"] == pytest.approx(0.07)


def test_new_headline_on_a_pickup_triggers_research(tmp_path):
    research.run(analysis(), cfg(), tmp_path, NOW, FakeClient())
    changed = analysis()
    changed["value"]["moves"][0]["add"]["news_headline"] = "named the starter"
    client = FakeClient()
    research.run(changed, cfg(), tmp_path, NOW + timedelta(hours=1), client)
    assert [c["messages"][0]["content"].count("Samaje Perine") for c in client.calls] == [1]


def test_prompt_names_the_target_week_and_lines_name_the_player(tmp_path):
    client = FakeClient()
    out = research.run(analysis(), cfg(max_players_per_run=1), tmp_path, NOW, client)
    prompt = client.calls[0]["messages"][0]["content"]
    assert "current NFL week is 15" in prompt and "decision is for NFL week 16" in prompt  # bye: week 15 not over
    assert "Research (Quinshon Judkins, game-time decision)" in research_inline(out[1], "Quinshon Judkins")


def test_model_setting_prices_and_cache():
    usage = {"input_tokens": 50_000, "output_tokens": 2_000, "server_tool_use": {"web_search_requests": 2}}
    assert research.cost_of(usage, "claude-haiku-5-5") == pytest.approx(0.005 + 0.001 + 0.02)
    big = {"input_tokens": 150_000, "output_tokens": 0}
    assert research.cost_of(big, "claude-haiku-5-5") == pytest.approx(0.075)  # over 100k: higher tier
    assert research.cost_of(usage, "claude-sonnet-5-5") == pytest.approx(0.10 + 0.02 + 0.02)


def test_model_change_reresearches_and_unknown_model_is_refused(tmp_path):
    research.run(analysis(), cfg(), tmp_path, NOW, FakeClient())
    client = FakeClient()
    research.run(analysis(), cfg(model="claude-haiku-5-5"), tmp_path, NOW + timedelta(hours=1), client)
    assert len(client.calls) == 3 and client.calls[0]["model"] == "claude-haiku-5-5"
    client = FakeClient()
    assert research.run(analysis(), cfg(model="gpt-9"), tmp_path, NOW, client) == {} and client.calls == []
