import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

from paycheck.researcher import (
    ResearchCache,
    Researcher,
    Source,
    best_passages,
    build_query,
    grounding_problem,
    numbers_in,
    rate_problem,
    source_kind,
    tavily_search,
    web_search,
    with_pages,
)

KA_LAW = Source(
    url="https://example.gov.in/karnataka-gig-act",
    title="Karnataka Platform Based Gig Workers Act, 2025",
    content="The Internal Dispute Resolution Committee shall respond within 14 days and resolve "
            "the grievance within 45 days. Deductions must be explained on the payment statement. "
            "Aggregators shall give 14 days' prior notice of any change to the contract.",
)
BLINKIT = Source(
    url="https://news.example.com/blinkit-payout",
    title="Blinkit riders strike over new payout",
    content="Blinkit cut the minimum payout per order to Rs 15 from Rs 25, riders said.",
)
SOURCES = [KA_LAW, BLINKIT]


class FakeClient:
    def __init__(self, reply: str | Exception):
        self.reply = reply
        self.calls = 0
        self.request = None
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.calls += 1
        self.request = kwargs
        if isinstance(self.reply, Exception):
            raise self.reply
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=self.reply))])


class FakeSearch:
    def __init__(self, sources=SOURCES):
        self.sources = sources
        self.queries = []

    def __call__(self, query: str) -> list[Source]:
        self.queries.append(query)
        return self.sources


def reply(facts=(), rates=()) -> str:
    return json.dumps({"facts": list(facts), "rates": list(rates)})


IDRC_FACT = {
    "claim": "The platform's IDRC must respond within 14 days and resolve within 45 days.",
    "url": KA_LAW.url,
    "quote": "shall respond within 14 days and resolve the grievance within 45 days",
}
BLINKIT_RATE = {
    "field": "min_per_order", "value": "15", "effective_from": None,
    "url": BLINKIT.url, "quote": "cut the minimum payout per order to Rs 15 from Rs 25",
}


@pytest.fixture
def cache(tmp_path):
    return ResearchCache(tmp_path / "research.db")


def researcher(cache, client, search=None, **kwargs):
    return Researcher(cache, search=search or FakeSearch(), client=client, model="test-model", **kwargs)


# --- Queries ------------------------------------------------------------------------------

def test_law_query_names_the_state():
    assert "Karnataka" in build_query("law", state="karnataka")


def test_grievance_query_names_platform_and_state():
    q = build_query("grievance", platform="swiggy", state="karnataka")
    assert "Swiggy" in q and "Karnataka" in q


@pytest.mark.parametrize("topic, kwargs", [
    ("rate_card", {}),
    ("incentives", {"state": "karnataka"}),
    ("law", {"platform": "swiggy"}),
    ("grievance", {"platform": "swiggy"}),
])
def test_query_needs_its_subject(topic, kwargs):
    with pytest.raises(ValueError):
        build_query(topic, **kwargs)


def test_unknown_topic_is_rejected():
    with pytest.raises(ValueError):
        build_query("weather", state="karnataka")


# --- Numbers and grounding ----------------------------------------------------------------

@pytest.mark.parametrize("text, expected", [
    ("within 14 days and 45 days", {Decimal("14"), Decimal("45")}),
    ("Rs 1,250.50 per week", {Decimal("1250.50")}),
    ("₹15 (was ₹25)", {Decimal("15"), Decimal("25")}),
    ("no numbers here", set()),
    ("within fourteen days", {Decimal("14")}),
    ("within forty five days, or forty-five", {Decimal("45")}),
    ("ninety days and thirty days", {Decimal("90"), Decimal("30")}),
    ("Twenty five rupees", {Decimal("25")}),
])
def test_numbers_in(text, expected):
    assert numbers_in(text) == expected


def test_grounded_fact_passes():
    assert grounding_problem(IDRC_FACT["claim"], IDRC_FACT["url"], IDRC_FACT["quote"], SOURCES) is None


def test_fact_citing_an_unknown_url_is_rejected():
    problem = grounding_problem(IDRC_FACT["claim"], "https://made-up.example", IDRC_FACT["quote"], SOURCES)
    assert "not one of the search results" in problem


def test_quote_not_in_the_source_is_rejected():
    problem = grounding_problem("Response within 14 days.", KA_LAW.url, "must respond in 14 days", SOURCES)
    assert "quote" in problem


def test_quote_match_ignores_case_and_whitespace():
    quote = "SHALL respond   within 14 days\nand resolve"
    assert grounding_problem("Respond within 14 days.", KA_LAW.url, quote, SOURCES) is None


def test_claim_number_missing_from_quote_is_rejected():
    # The quote is real, but the claim adds a number the quote doesn't say.
    problem = grounding_problem("The IDRC must respond within 7 days.", KA_LAW.url,
                                "shall respond within 14 days", SOURCES)
    assert "7" in problem


# --- Research: model path -----------------------------------------------------------------

def test_grounded_facts_are_kept_with_their_source(cache):
    brief = researcher(cache, FakeClient(reply([IDRC_FACT]))).research("law", state="karnataka")
    assert brief.source == "model"
    assert [f.claim for f in brief.facts] == [IDRC_FACT["claim"]]
    assert brief.facts[0].url == KA_LAW.url
    assert brief.rejected == []


def test_hallucinated_facts_are_dropped_and_reported(cache):
    made_up = {"claim": "Workers get ₹5,000 compensation.", "url": KA_LAW.url, "quote": "workers get compensation"}
    brief = researcher(cache, FakeClient(reply([IDRC_FACT, made_up]))).research("law", state="karnataka")
    assert [f.claim for f in brief.facts] == [IDRC_FACT["claim"]]
    assert len(brief.rejected) == 1 and "₹5,000" in brief.rejected[0]


def test_search_results_go_to_the_model(cache):
    client = FakeClient(reply([IDRC_FACT]))
    researcher(cache, client).research("law", state="karnataka")
    sent = json.dumps(client.request["messages"], ensure_ascii=False)
    assert KA_LAW.url in sent and "45 days" in sent


def test_sources_are_kept_even_when_no_fact_survives(cache):
    brief = researcher(cache, FakeClient(reply([]))).research("law", state="karnataka")
    assert brief.facts == []
    assert [s.url for s in brief.sources] == [KA_LAW.url, BLINKIT.url]


# --- Rate card candidates -----------------------------------------------------------------

def test_grounded_rate_becomes_an_unverified_candidate(cache):
    brief = researcher(cache, FakeClient(reply(rates=[BLINKIT_RATE]))).research("rate_card", platform="blinkit")
    [rate] = brief.rates
    assert rate.platform == "blinkit"
    assert rate.field == "min_per_order"
    assert rate.value == Decimal("15")
    assert rate.url == BLINKIT.url
    assert rate.verified is False  # a human checks before it reaches rate_cards.json


def test_rate_value_not_in_quote_is_rejected(cache):
    wrong = BLINKIT_RATE | {"value": "20"}
    brief = researcher(cache, FakeClient(reply(rates=[wrong]))).research("rate_card", platform="blinkit")
    assert brief.rates == []
    assert brief.rejected


def test_rate_for_a_field_the_auditor_does_not_know_is_rejected(cache):
    odd = BLINKIT_RATE | {"field": "joining_bonus"}
    brief = researcher(cache, FakeClient(reply(rates=[odd]))).research("rate_card", platform="blinkit")
    assert brief.rates == []
    assert "joining_bonus" in brief.rejected[0]


def test_rates_only_come_from_rate_card_research(cache):
    brief = researcher(cache, FakeClient(reply([IDRC_FACT], [BLINKIT_RATE]))).research("law", state="karnataka")
    assert brief.rates == []


# Real misreads from the Day 7 live run: every number is in the quote, but the meaning is wrong.
@pytest.mark.parametrize("field, value, quote, why", [
    ("min_per_order", "25", "₹25–₹50 per order", "range"),
    ("min_per_order", "20", "pays ₹20 to ₹40 for each order", "range"),
    ("per_km", "6", "plus ₹6-10 per km beyond 3 km", "range"),
    ("min_per_order", "15", "payout ranges from Rs 15 per order", "estimate"),
    ("per_km", "10", "earn up to ₹10 per km", "estimate"),
    ("min_per_order", "30", "an average of ₹30 per order", "estimate"),
    ("long_distance_pay", "6", "an extra ₹6 per km after 4 km", "per km"),
    ("per_km", "15", "cut the minimum payout per order to Rs 15", "per km"),
    ("wait_pay_per_minute", "2", "₹2 for waiting at the restaurant", "per minute"),
    ("free_wait_minutes", "10", "a flat ₹10 for waiting", "minutes"),
    ("long_distance_km", "5", "₹5 per km for long trips", "km"),
    ("min_per_order", "15", "a minimum of fifteen rupees per order", "digits"),
])
def test_rate_quote_that_is_not_a_rule_is_rejected(field, value, quote, why):
    problem = rate_problem(field, Decimal(value), quote)
    assert problem and why in problem


@pytest.mark.parametrize("field, value, quote", [
    ("min_per_order", "15", "cut the minimum payout per order to Rs 15 from Rs 25"),
    ("min_per_order", "30", "₹30 per order and ₹5 per km"),
    ("per_km", "5", "₹30 per order and ₹5 per km"),
    ("per_km", "6", "Rs. 6/km beyond the first 3 km"),
    ("long_distance_km", "3", "Rs. 6/km beyond the first 3 km"),
    ("wait_pay_per_minute", "1.5", "₹1.5 per minute of waiting"),
    ("free_wait_minutes", "10", "the first 10 minutes of waiting are free"),
    ("long_distance_pay", "40", "a ₹40 long-distance bonus on trips over 8 km"),
])
def test_rate_quote_that_states_a_rule_passes(field, value, quote):
    assert rate_problem(field, Decimal(value), quote) is None


@pytest.mark.parametrize("url, kind", [
    ("https://labour.karnataka.gov.in/act.pdf", "official"),
    ("https://www.indiacode.nic.in/handle/123", "official"),
    ("https://www.swiggy.com/delivery-partner", "official"),
    ("https://blog.zeptonow.com/pay", "official"),
    ("https://www.deccanherald.com/india/karnataka/gig", "news"),
    ("https://economictimes.indiatimes.com/tech/blinkit", "news"),
    ("https://www.thehindu.com/news/cities/bangalore/x", "news"),
    ("https://best-delivery-jobs.blogspot.com/swiggy-salary", "other"),
    ("https://fakeswiggy.com/pay", "other"),
])
def test_source_kind(url, kind):
    assert source_kind(url) == kind


def test_rates_are_ranked_official_then_news_then_other(cache):
    blog = Source(url="https://jobs-blog.example.com/swiggy", title="b", content="Swiggy pays ₹25 per order.")
    news = Source(url="https://www.thehindu.com/swiggy", title="n", content="Swiggy pays ₹20 per order now.")
    own = Source(url="https://www.swiggy.com/partner", title="o", content="Earn ₹22 per order.")
    rates = [{"field": "min_per_order", "value": v, "url": s.url, "quote": q}
             for v, s, q in [("25", blog, "₹25 per order"), ("20", news, "₹20 per order"), ("22", own, "₹22 per order")]]
    brief = researcher(cache, FakeClient(reply(rates=rates)), search=FakeSearch([blog, news, own])
                       ).research("rate_card", platform="swiggy")
    assert [(r.kind, r.value) for r in brief.rates] == [("official", 22), ("news", 20), ("other", 25)]


def test_facts_are_ranked_by_source_too(cache):
    blog_fact = {"claim": "Blinkit pays Rs 15.", "url": BLINKIT.url, "quote": "minimum payout per order to Rs 15"}
    brief = researcher(cache, FakeClient(reply([blog_fact, IDRC_FACT]))).research("law", state="karnataka")
    assert [f.kind for f in brief.facts] == ["official", "other"]


# --- Fallbacks ----------------------------------------------------------------------------

def test_model_failure_still_returns_sources(cache):
    brief = researcher(cache, FakeClient(RuntimeError("503"))).research("law", state="karnataka")
    assert brief.source == "sources"
    assert brief.facts == []
    assert len(brief.sources) == 2
    assert "503" in brief.problem


def test_model_reply_without_json_falls_back(cache):
    brief = researcher(cache, FakeClient("Sorry, I can't help.")).research("law", state="karnataka")
    assert brief.source == "sources" and brief.problem


def test_no_text_model_falls_back(cache):
    r = Researcher(cache, search=FakeSearch(), client=FakeClient(reply([IDRC_FACT])), model="")
    brief = r.research("law", state="karnataka")
    assert brief.source == "sources" and "TEXT_MODEL" in brief.problem


def test_reasoning_block_is_ignored(cache):
    raw = "<think>{not json}</think>" + reply([IDRC_FACT])
    brief = researcher(cache, FakeClient(raw)).research("law", state="karnataka")
    assert len(brief.facts) == 1


def test_no_search_results_skips_the_model(cache):
    client = FakeClient(reply([IDRC_FACT]))
    brief = researcher(cache, client, search=FakeSearch([])).research("law", state="karnataka")
    assert client.calls == 0
    assert brief.facts == [] and "No search results" in brief.problem


def test_failed_search_raises_and_is_not_cached(cache):
    def broken(query):
        raise RuntimeError("Tavily down")
    r = researcher(cache, FakeClient(reply([IDRC_FACT])), search=broken)
    with pytest.raises(RuntimeError):
        r.research("law", state="karnataka")
    assert cache.get("law", "karnataka") is None


# --- Cache --------------------------------------------------------------------------------

def test_second_ask_uses_the_cache(cache):
    search, client = FakeSearch(), FakeClient(reply([IDRC_FACT]))
    r = researcher(cache, client, search=search)
    first = r.research("law", state="karnataka")
    second = r.research("law", state="Karnataka")  # same subject, different case
    assert len(search.queries) == 1 and client.calls == 1
    assert second == first


def test_cache_survives_a_restart(tmp_path):
    path = tmp_path / "research.db"
    researcher(ResearchCache(path), FakeClient(reply([IDRC_FACT]))).research("law", state="karnataka")
    search = FakeSearch()
    brief = researcher(ResearchCache(path), FakeClient(reply([])), search=search).research("law", state="karnataka")
    assert search.queries == [] and len(brief.facts) == 1


def test_old_cache_entry_is_refetched(cache):
    now = datetime(2026, 9, 28, tzinfo=UTC)
    search = FakeSearch()
    researcher(cache, FakeClient(reply([IDRC_FACT])), search=search, now=lambda: now).research("law", state="karnataka")
    later = researcher(cache, FakeClient(reply([IDRC_FACT])), search=search,
                       now=lambda: now + timedelta(days=8), max_age=timedelta(days=7))
    later.research("law", state="karnataka")
    assert len(search.queries) == 2


def test_refresh_skips_the_cache(cache):
    search = FakeSearch()
    r = researcher(cache, FakeClient(reply([IDRC_FACT])), search=search)
    r.research("law", state="karnataka")
    r.research("law", state="karnataka", refresh=True)
    assert len(search.queries) == 2


def test_model_fallback_is_not_cached(cache):
    # A brief without facts because the model was down shouldn't block a better answer for a week.
    search = FakeSearch()
    researcher(cache, FakeClient(RuntimeError("503")), search=search).research("law", state="karnataka")
    researcher(cache, FakeClient(reply([IDRC_FACT])), search=search).research("law", state="karnataka")
    assert len(search.queries) == 2


def test_different_subjects_are_cached_separately(cache):
    search = FakeSearch()
    r = researcher(cache, FakeClient(reply([IDRC_FACT])), search=search)
    r.research("law", state="karnataka")
    r.research("law", state="rajasthan")
    assert len(search.queries) == 2


def test_law_written_in_words_backs_a_claim_in_digits():
    source = Source(url="https://ilo.example/ka", title="Act",
                    content="The Committee shall dispose of the petition within forty five days.")
    assert grounding_problem("The IDRC must decide within 45 days.", source.url,
                             "dispose of the petition within forty five days", [source]) is None


# --- Reading pages (DuckDuckGo only gives a short snippet) --------------------------------

LONG_PAGE = "\n\n".join([
    "Home | About | Contact",
    "The Act creates a Welfare Board and a welfare fund financed by a welfare fee.",
    "22. Redressal of grievances. The Internal Dispute Resolution Committee shall complete its "
    "proceedings within fourteen days of a grievance about payouts or deductions.",
    "Cookie policy and newsletter sign-up.",
] + ["Unrelated paragraph about something else entirely."] * 50)


def test_best_passages_keeps_the_relevant_paragraphs():
    text = best_passages(LONG_PAGE, "grievance dispute resolution committee payouts deductions", limit=400)
    assert "fourteen days" in text
    assert "Cookie" not in text and "Unrelated" not in text
    assert len(text) <= 400


def test_best_passages_keeps_page_order():
    text = best_passages(LONG_PAGE, "welfare board grievance committee", limit=1000)
    assert text.index("Welfare Board") < text.index("Redressal")


def test_pages_replace_the_snippet_with_relevant_text():
    snippet = Source(url="https://ilo.example/ka", title="Act", content="An Act to protect gig workers ...")
    [page] = with_pages([snippet], "grievance dispute resolution committee", read=lambda url: LONG_PAGE)
    assert "fourteen days" in page.content
    assert "An Act to protect gig workers" in page.content  # the snippet stays too


def test_unreadable_page_keeps_the_snippet():
    snippet = Source(url="https://x.example/a.pdf", title="PDF", content="Short snippet.")
    [page] = with_pages([snippet], "grievance", read=lambda url: None)
    assert page.content == "Short snippet."


def test_only_the_top_pages_are_read():
    sources = [Source(url=f"https://x.example/{i}", title=str(i), content="s") for i in range(5)]
    read = []
    with_pages(sources, "grievance", read=lambda url: read.append(url) or None, pages=3)
    assert sorted(read) == [s.url for s in sources[:3]]


def test_web_search_uses_duckduckgo_without_a_tavily_key(monkeypatch):
    from paycheck import researcher as r
    from paycheck.config import settings
    monkeypatch.setattr(settings, "tavily_api_key", "")
    monkeypatch.setattr(r, "ddg_search", lambda q: [Source(url="https://d.example", title="t", content="ddg")])
    monkeypatch.setattr(r, "read_page", lambda url: None)
    assert [s.content for s in web_search("q")] == ["ddg"]


# --- Tavily client ------------------------------------------------------------------------

def test_tavily_without_a_key_says_so(monkeypatch):
    from paycheck.config import settings
    monkeypatch.setattr(settings, "tavily_api_key", "")
    with pytest.raises(RuntimeError, match="TAVILY_API_KEY"):
        tavily_search("anything")
