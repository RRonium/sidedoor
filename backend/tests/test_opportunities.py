"""Opportunities: tag matching, the three parsers on recorded live pages, ranking, and the API."""

import json

import pytest
from fastapi.testclient import TestClient

from sidedoor import opportunities as opp
from sidedoor.api.main import create_app
from sidedoor.opportunities import OpportunityFinder, OpportunityQuery
from tests.conftest import FROZEN, ReplayTinyFish, load


def test_specific_skills_match_literally_and_broad_interests_expand():
    assert opp.tag_terms("React") == ["react"]
    ai = opp.tag_terms("AI and machine learning")
    assert {"ai", "machine learning", "deep learning", "nlp"} <= set(ai) and "agent" not in ai
    assert opp.match_tags(["Python"], "Python Development Internship") == ["Python"]
    assert opp.match_tags(["AI and machine learning"], "Deep Learning Intern") == ["AI and machine learning"]
    assert opp.match_tags(["AI and machine learning"], "Maintain the main site") == []  # "ai" inside a word
    assert opp.match_tags(["React"], "Web Development Internship") == []  # a skill does not widen to its field
    assert opp.search_terms(["AI and machine learning", "Python", "Web"]) == ["machine learning", "python", "web development"]


def test_internshala_cards_parse_from_a_recorded_listing():
    d = load("internshala_python.json")
    items = opp.parse_internshala(d["text"], d["links"], d["url"], FROZEN)
    assert len(items) == 9
    by = {(i.title, i.company): i for i in items}
    ml = by[("Machine Learning Internship", "Qubixo")]
    assert ml.work_mode == "remote" and ml.stipend == "₹12,000 to ₹24,000 a month" and ml.stipend_inr_month == 24000
    assert ml.duration == "3 Months" and ml.posted == "Just now" and "Deep Learning" in ml.tags
    assert ml.url.endswith("work-from-home-machine-learning-internship-at-qubixo1797226655")
    py = by[("Python Development Internship", "UV Farms Private Limited")]
    assert py.work_mode == "hybrid" and any("Job offer" in p for p in py.perks)
    unpaid = by[("Information Technology Internship", "Unessa Foundation")]
    assert unpaid.paid is False and unpaid.stipend == "Unpaid" and unpaid.stipend_inr_month is None
    assert all(i.source == "internshala" and i.url.startswith("https://internshala.com/internship/detail/") for i in items)


def test_internshala_parser_survives_junk_and_misaligned_links():
    assert opp.parse_internshala("", None, "https://x", FROZEN) == []
    assert opp.parse_internshala("Join the pool of students\n\n4.4\n\nGet it on Google Play", [], "https://x", FROZEN) == []
    d = load("internshala_python.json")
    items = opp.parse_internshala(d["text"], d["links"][:3], d["url"], FROZEN)  # fewer links than cards
    assert len(items) == 9 and items[0].url.endswith("falcon-square1796444742")


def test_unstop_internships_parse():
    text = json.dumps(load("unstop_internships.json"))
    items = opp.parse_unstop(text, "https://unstop.com/api/x", FROZEN)
    assert len(items) == 8
    web = next(i for i in items if i.title == "Web Development Internship")
    assert web.company == "Confluent Solutions" and web.work_mode == "remote" and web.paid is False
    assert "React.js" in web.tags and web.url.startswith("https://unstop.com/internships/") and web.days_left is not None
    paid = next(i for i in items if i.company == "Avient Technologies Private Limited")
    assert paid.stipend == "₹10,000 to ₹15,000 a month" and paid.stipend_inr_month == 15000 and paid.work_mode == "on-site"
    assert opp.parse_unstop("not json", "u", FROZEN) == []


def test_careers_boards_are_found_and_only_entry_level_roles_kept():
    urls = ["https://boards.greenhouse.io/acme/jobs/1", "https://jobs.lever.co/beta/abc", "https://jobs.ashbyhq.com/gamma",
            "https://example.com/careers", "https://boards.greenhouse.io/acme/jobs/2"]
    assert opp.boards_in(urls) == [("greenhouse", "acme"), ("lever", "beta"), ("ashby", "gamma")]
    roles = opp.parse_board("greenhouse", "acme", (load.__globals__["FIX"] / "greenhouse_jobs.json").read_text(), "api", FROZEN)
    assert roles and all("intern" in r.title.lower() or "graduate" in r.title.lower() for r in roles)


def test_ranking_prefers_matches_pay_and_job_offers():
    d = load("internshala_python.json")
    q = OpportunityQuery(tags=["Python", "AI and machine learning"])
    ranked = opp.refine(opp.parse_internshala(d["text"], d["links"], d["url"], FROZEN), q)
    counts = [len(r.matched) for r in ranked]
    assert counts == sorted(counts, reverse=True) and not hasattr(ranked[0], "score")  # most tags matched first
    assert all(r.matched and r.reasons[0].startswith(f"Matches {len(r.matched)} of your 2 tags") for r in ranked)
    top = ranked[0]
    assert set(top.matched) == {"Python", "AI and machine learning"}
    unpaid = next(r for r in ranked if r.paid is False)
    assert "Unpaid" in unpaid.reasons
    level = [r for r in ranked if len(r.matched) == len(unpaid.matched) and r.in_title == unpaid.in_title and r.paid is not False]
    assert all(ranked.index(r) < ranked.index(unpaid) for r in level)  # paid before unpaid, all else equal
    offer = next(r for r in ranked if any("Job offer" in p for p in r.perks))
    assert "A job offer is possible after the internship" in offer.reasons
    assert opp.refine(opp.parse_internshala(d["text"], d["links"], d["url"], FROZEN), OpportunityQuery(tags=["Rust"])) == []
    paid_only = opp.refine(opp.parse_internshala(d["text"], d["links"], d["url"], FROZEN),
                           OpportunityQuery(tags=["Python"], paid_only=True))
    assert paid_only and all(r.paid for r in paid_only)


def test_query_validation():
    assert OpportunityQuery(tags=[" Python ", "python", "React"]).tags == ["Python", "React"]
    with pytest.raises(ValueError):
        OpportunityQuery(tags=["  "])


async def test_finder_streams_sources_then_ranked_results_on_free_calls(client, replay):
    finder = OpportunityFinder(client.s, client)
    msgs = [m async for m in finder.run(OpportunityQuery(tags=["Python", "React", "AI and machine learning"]))]
    kinds = [m["type"] for m in msgs]
    assert kinds[0] == "opp_started" and kinds[-2:] == ["opp_results", "done"] and "opp_partial" in kinds
    sources = {m["source"]: m for m in msgs if m["type"] == "opp_source"}
    assert set(sources) == {"unstop", "internshala", "careers"} and sources["internshala"]["kept"] >= 5
    res = msgs[-2]
    assert res["summary"]["shown"] == len(res["items"]) >= 6
    assert len({(i["title"], i["company"]) for i in res["items"]}) == len(res["items"])  # no duplicates
    # Efficient: every tag in one Fetch per source; nothing paid.
    assert replay.calls["agent"] == 0 and replay.calls["fetch"] <= 3 and replay.calls["search"] <= 2
    assert res["ledger"]["total_cost_usd"] == 0
    assert finder.gate.active == 0


async def test_one_failing_source_does_not_stop_the_others(settings):
    class NoInternshala(ReplayTinyFish):
        async def handle_async_request(self, request):
            if b"internshala" in request.content:
                raise RuntimeError("boom")
            return await super().handle_async_request(request)

    from sidedoor.store import Store
    from sidedoor.tinyfish import TinyFishClient

    c = TinyFishClient(settings.model_copy(update={"retry_attempts": 1}), Store(":memory:"), transport=NoInternshala())
    msgs = [m async for m in OpportunityFinder(c.s, c).run(OpportunityQuery(tags=["React", "Marketing"]))]
    sources = {m["source"]: m for m in msgs if m["type"] == "opp_source"}
    assert sources["internshala"]["state"] == "failed" and sources["unstop"]["state"] == "ok"
    assert msgs[-2]["items"] and msgs[-1] == {"type": "done", "ok": True}


def test_api_stream_export_and_busy(settings, client):
    with TestClient(create_app(settings, client=client)) as http:
        assert http.get("/api/opportunities/export.csv").status_code == 404
        bad = http.post("/api/opportunities", json={"tags": []})
        assert bad.status_code == 422 and bad.json()["error"]["code"] == "invalid_input"
        r = http.post("/api/opportunities", json={"tags": ["Python", "React"]})
        msgs = [json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ")]
        assert msgs[-1] == {"type": "done", "ok": True}
        assert http.get("/api/opportunities/export.csv").status_code == 404  # the search's own id is needed
        csv = http.get("/api/opportunities/export.csv", params={"search_id": msgs[-2]["summary"]["search_id"]})
        assert csv.status_code == 200 and csv.text.startswith("title,company,") and "internshala" in csv.text
        lease = http.app.state.finder.gate.try_acquire()
        busy = http.post("/api/opportunities", json={"tags": ["Python"]})
        assert busy.status_code == 429 and busy.json()["error"]["code"] == "search_busy"
        lease.release()


def test_short_and_symbol_tags_match_whole_tokens_only():
    assert opp.match_tags(["C"], "C++ Developer Intern") == [] and opp.match_tags(["C"], "C# Intern") == []
    assert opp.match_tags(["C"], "Embedded C Intern") == ["C"]
    assert opp.match_tags(["C++", "C#", ".NET", "Node.js"], "C++ and C# on ASP.NET with Node.js") == ["C++", "C#", ".NET", "Node.js"]
    assert opp.match_tags(["Node"], "Node.js Backend Intern") == ["Node"]
    assert opp.match_tags(["Web development"], "Frontend Intern (React)") == ["Web development"]
    assert opp.match_tags(["Cyber security"], "CTF and Infosec Intern") == ["Cyber security"]


def test_unstop_rows_with_odd_shapes_do_not_cost_the_feed():
    rows = {"data": {"data": [
        {"title": "A Intern", "jobDetail": None},
        {"title": "B Intern", "jobDetail": {"min_salary": "15,000", "max_salary": "", "paid_unpaid": "paid",
                                            "locations": [{"city": "X"}, "Pune"]}, "organisation": None,
         "required_skills": [None, {"skill": None}], "filters": [None], "workfunction": None, "regnRequirements": None},
        {"title": "C Intern", "jobDetail": {"locations": "Delhi"}},
        "junk", {"no": "title"},
    ]}}
    items = opp.parse_unstop(json.dumps(rows), "u", FROZEN)
    assert [i.title for i in items] == ["A Intern", "B Intern", "C Intern"]
    assert items[1].stipend == "₹15,000 a month" and items[1].location == "Pune" and items[2].location == "Delhi"
    assert opp.parse_unstop(json.dumps({"data": {"data": None}}), "u", FROZEN) == []


def test_only_entry_level_jobs_are_kept():
    rows = {"data": {"data": [{"title": "Senior Python Engineer", "jobDetail": {"min_experience": 5}},
                              {"title": "Graduate Python Engineer", "jobDetail": {"min_experience": 0}}]}}
    assert [i.title for i in opp.parse_unstop(json.dumps(rows), "u", FROZEN, "job")] == ["Graduate Python Engineer"]


def test_malformed_careers_boards_are_skipped():
    from sidedoor.pipeline.sponsors import parse_roles

    assert parse_roles("greenhouse", json.dumps({"jobs": None})) == []
    assert parse_roles("greenhouse", json.dumps({"jobs": ["a", {"title": "Intern", "location": "Pune"}]}))[0]["title"] == "Intern"
    assert parse_roles("ashby", "[]") == [] and parse_roles("lever", json.dumps({"x": 1})) == []
    assert opp._ELSEWHERE.search("Remote - US") and not opp._ELSEWHERE.search("Remote, India")
