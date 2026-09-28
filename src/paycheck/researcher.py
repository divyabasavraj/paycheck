"""Rights Researcher: web search → short, sourced facts about pay rules and rights.

Four topics: a platform's rate card, its incentive terms, a state's gig-worker law, and the
grievance channels a worker can use. Facts feed the Advocate's appeals, so every one must be
checkable: the model has to cite a search result and copy a quote from it word for word, and
every number in the fact has to be in that quote. Code checks this; anything that fails is
dropped and listed in `rejected`, never shown as a fact.

Rates found on the web come back as *candidates* (verified=False). They never go into
data/rate_cards.json by themselves: a wrong number there would make the Auditor accuse a
platform of underpaying. A person checks the quote and the link first.

Search: DuckDuckGo (no key, no account) finds the pages and Jina Reader (also keyless) reads
them, keeping only the paragraphs about the topic. Search snippets alone are too short: the
IDRC deadlines are in section 22 of the Act, not in the first 300 characters. If a Tavily key
is set, Tavily does both steps instead. Results are cached in SQLite (same file as Memory),
so a repeat question costs nothing.
"""

import json
import re
import sqlite3
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Literal

import httpx
from pydantic import BaseModel

from paycheck.config import settings
from paycheck.evidence import parse_model_json
from paycheck.llm import get_client
from paycheck.memory import DEFAULT_DB
from paycheck.schemas import Platform

Topic = Literal["rate_card", "incentives", "law", "grievance"]

# Topic → (what each topic needs, search query, what the model should look for).
TOPICS: dict[str, tuple[tuple[str, ...], str, str]] = {
    "rate_card": (
        ("platform",),
        "{platform} delivery partner pay per order rate card minimum payout per km India",
        "how {platform} pays delivery partners per order: minimum pay per order, pay per km, "
        "waiting-time pay, long-distance pay",
    ),
    "incentives": (
        ("platform",),
        "{platform} delivery partner weekly incentive bonus target terms India",
        "{platform} delivery partner incentives and bonuses: targets, amounts, conditions, and "
        "when they are withheld",
    ),
    "law": (
        ("state",),
        "{state} platform based gig workers act rights payment deductions notice grievance",
        "gig and platform worker law in {state}, India: payment timing, deductions, notice of "
        "changes, social security, grievance process",
    ),
    "grievance": (
        ("platform", "state"),
        "{platform} delivery partner grievance complaint {state} internal dispute resolution committee",
        "how a {platform} delivery partner in {state} can complain about pay: in-app support, "
        "internal dispute resolution committee, labour department or welfare board, with deadlines",
    ),
}

# The RateCard fields a candidate may fill (see auditor.RateCard).
RATE_FIELDS = {"min_per_order", "per_km", "long_distance_km", "long_distance_pay",
               "free_wait_minutes", "wait_pay_per_minute"}

_NUMBER = re.compile(r"\d+(?:,\d+)*(?:\.\d+)?")
# Laws write numbers as words ("within forty five days"); a claim saying "45 days" must still match.
_UNITS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
          "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]
_TENS = ["twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
_TENS_WORD = re.compile(rf"\b({'|'.join(_TENS)})(?:[\s-]+({'|'.join(_UNITS[1:10])}))?\b", re.IGNORECASE)
_UNIT_WORD = re.compile(rf"\b({'|'.join(_UNITS)})\b", re.IGNORECASE)
_MAX_SOURCE_CHARS = 4000

SYSTEM_PROMPT = """You find facts for an assistant that helps Indian food and grocery delivery workers \
check their pay and claim their rights. Topic: {topic}.

Use ONLY the search results given. Return JSON:
{{"facts": [{{"claim": "...", "url": "...", "quote": "..."}}], "rates": [...]}}

Each fact:
- claim: one short, plain sentence a worker would understand.
- url: the url of the ONE search result it comes from.
- quote: copied word for word from that result's content (not the title), short, and containing \
every number in the claim. Never reword the quote.
Up to 8 facts. Skip results that are off topic, and skip anything you are unsure of.
{rates}"""

RATES_PROMPT = """
Also "rates": pay rules stated in the results, each {{"field": one of {fields}, "value": digits \
only, "effective_from": "YYYY-MM-DD" or null, "url": "...", "quote": word for word, containing the value}}. \
Use [] if no result states a rate."""

NO_RATES_PROMPT = 'Always return "rates": [].'


class Source(BaseModel):
    url: str
    title: str
    content: str


class Fact(BaseModel):
    claim: str
    url: str
    quote: str


class RateCandidate(BaseModel):
    platform: Platform
    field: str
    value: Decimal
    effective_from: date | None = None
    url: str
    quote: str
    verified: bool = False  # set by a person, never by code


class Brief(BaseModel):
    topic: Topic
    subject: str  # "karnataka", "swiggy", "swiggy/karnataka"
    query: str
    facts: list[Fact] = []
    rates: list[RateCandidate] = []
    sources: list[Source] = []
    rejected: list[str] = []  # what the model said that failed the checks, and why
    source: Literal["model", "sources"]  # "sources": only the raw search results, no checked facts
    problem: str | None = None
    fetched_at: datetime


def _subject(topic: str, platform: str | None, state: str | None) -> tuple[dict[str, str], str]:
    if topic not in TOPICS:
        raise ValueError(f"Unknown topic {topic!r}. Use one of: {', '.join(TOPICS)}.")
    given = {"platform": platform, "state": state}
    needs = TOPICS[topic][0]
    if missing := [n for n in needs if not given[n]]:
        raise ValueError(f"{topic} research needs: {', '.join(missing)}.")
    params = {n: given[n].strip().lower() for n in needs}
    if "platform" in params:
        params["platform"] = Platform(params["platform"]).value
    return params, "/".join(params[n] for n in needs)


def build_query(topic: str, platform: str | None = None, state: str | None = None) -> str:
    params, _ = _subject(topic, platform, state)
    return TOPICS[topic][1].format(**{k: v.title() for k, v in params.items()})


def numbers_in(text: str) -> set[Decimal]:
    """Every number in `text`, written as digits (₹1,250.50) or words (forty five)."""
    found = {Decimal(n.replace(",", "")) for n in _NUMBER.findall(text)}

    def tens(m: re.Match) -> str:
        found.add(Decimal(20 + 10 * _TENS.index(m[1].lower()) + (_UNITS.index(m[2].lower()) if m[2] else 0)))
        return " "  # so "forty five" isn't also read as 5

    for m in _UNIT_WORD.finditer(_TENS_WORD.sub(tens, text)):
        found.add(Decimal(_UNITS.index(m[1].lower())))
    return found


def _normal(text: str) -> str:
    return " ".join(text.lower().split())


def grounding_problem(claim: str, url: str, quote: str, sources: list[Source]) -> str | None:
    """Why this claim isn't backed by the search results, or None if it is."""
    source = next((s for s in sources if s.url == url), None)
    if source is None:
        return f"{url} is not one of the search results"
    if not quote.strip() or _normal(quote) not in _normal(source.content):
        return f"the quote isn't in {url}"
    if missing := numbers_in(claim) - numbers_in(quote):
        return "numbers not in the quote: " + ", ".join(str(n) for n in sorted(missing))
    return None


def best_passages(text: str, query: str, limit: int = _MAX_SOURCE_CHARS) -> str:
    """The paragraphs of a page that share the most words with the query, in page order."""
    terms = {w for w in re.findall(r"[a-z]+", query.lower()) if len(w) > 3}
    paragraphs = []
    for block in re.split(r"\n\s*\n", text):
        block = " ".join(block.split())
        paragraphs += [block[i : i + 800] for i in range(0, len(block), 800)]
    scored = []
    for i, p in enumerate(paragraphs):
        words = set(re.findall(r"[a-z]+", p.lower()))
        if score := len(terms & words):
            scored.append((-score, i, p))
    keep, used = [], 0
    for _, i, p in sorted(scored):
        if used + len(p) + 2 <= limit:
            keep.append((i, p))
            used += len(p) + 2
    return "\n\n".join(p for _, p in sorted(keep))


def read_page(url: str) -> str | None:
    """A page's text via Jina Reader (keyless; handles PDFs). None if it can't be read."""
    try:
        response = httpx.get(f"https://r.jina.ai/{url}", timeout=45)
    except httpx.HTTPError:
        return None
    text = response.text
    if response.status_code != 200 or "Warning: Target URL returned error" in text:
        return None  # e.g. a 500 page that comes back as the site's legal disclaimer
    _, _, body = text.partition("Markdown Content:")
    return body.strip() or None


def with_pages(sources: list[Source], query: str, read: Callable[[str], str | None] = read_page,
               pages: int = 3) -> list[Source]:
    """Add the relevant paragraphs of the top pages to their search snippets."""
    top = sources[:pages]
    with ThreadPoolExecutor(max_workers=pages or 1) as pool:
        texts = list(pool.map(read, [s.url for s in top]))
    out = []
    for source, text in zip(top, texts):
        passages = best_passages(text, query) if text else ""
        content = f"{source.content}\n\n{passages}" if passages else source.content
        out.append(source.model_copy(update={"content": content}))
    return out + sources[pages:]


def ddg_search(query: str, max_results: int = 5) -> list[Source]:
    from ddgs import DDGS  # imported here: slow to import and only needed for live searches

    try:
        results = DDGS().text(query, region="in-en", max_results=max_results)
    except Exception as e:  # ddgs raises its own exception types
        raise RuntimeError(f"DuckDuckGo search failed: {e}") from e
    return [Source(url=r["href"], title=r.get("title") or "", content=r.get("body") or "") for r in results]


def web_search(query: str) -> list[Source]:
    if settings.tavily_api_key:
        return tavily_search(query)
    return with_pages(ddg_search(query), query)


def tavily_search(query: str, max_results: int = 5) -> list[Source]:
    if not settings.tavily_api_key:
        raise RuntimeError("TAVILY_API_KEY is not set in .env (free key at https://app.tavily.com)")
    response = httpx.post(
        "https://api.tavily.com/search",
        headers={"Authorization": f"Bearer {settings.tavily_api_key}"},
        json={"query": query, "max_results": max_results, "search_depth": "advanced", "country": "india"},
        timeout=60,
    )
    response.raise_for_status()
    return [Source(url=r["url"], title=r.get("title") or "", content=r.get("content") or "")
            for r in response.json().get("results", [])]


class ResearchCache:
    def __init__(self, path: str | Path = DEFAULT_DB):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute("""CREATE TABLE IF NOT EXISTS research (
            topic TEXT NOT NULL,
            subject TEXT NOT NULL,
            brief TEXT NOT NULL,
            PRIMARY KEY (topic, subject))""")

    def get(self, topic: str, subject: str) -> Brief | None:
        row = self.db.execute("SELECT brief FROM research WHERE topic = ? AND subject = ?",
                              (topic, subject)).fetchone()
        return Brief.model_validate_json(row[0]) if row else None

    def put(self, brief: Brief) -> None:
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO research VALUES (?, ?, ?)",
                            (brief.topic, brief.subject, brief.model_dump_json()))


class Researcher:
    def __init__(
        self,
        cache: ResearchCache,
        search: Callable[[str], list[Source]] = web_search,
        client=None,
        model: str | None = None,
        max_age: timedelta = timedelta(days=7),
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ):
        self.cache, self.search, self.client = cache, search, client
        self.model = settings.text_model if model is None else model
        self.max_age, self.now = max_age, now

    def research(self, topic: Topic, platform: str | None = None, state: str | None = None,
                 refresh: bool = False) -> Brief:
        params, subject = _subject(topic, platform, state)
        if not refresh and (cached := self.cache.get(topic, subject)):
            if self.now() - cached.fetched_at <= self.max_age:
                return cached

        query = build_query(topic, platform, state)
        sources = self.search(query)  # a failed search raises: better no answer than a stale guess
        brief = Brief(topic=topic, subject=subject, query=query, sources=sources,
                      source="sources", fetched_at=self.now())
        if not sources:
            brief.problem = "No search results."
        else:
            self._read(brief, params)
        # Only a checked, model-read brief is cached; a fallback shouldn't block a better answer.
        if brief.source == "model":
            self.cache.put(brief)
        return brief

    def _read(self, brief: Brief, params: dict[str, str]) -> None:
        if not self.model:
            brief.problem = "TEXT_MODEL is not set."
            return
        topic = TOPICS[brief.topic][2].format(**{k: v.title() for k, v in params.items()})
        rates = RATES_PROMPT.format(fields=sorted(RATE_FIELDS)) if brief.topic == "rate_card" else NO_RATES_PROMPT
        results = [{"url": s.url, "title": s.title, "content": s.content[:_MAX_SOURCE_CHARS]}
                   for s in brief.sources]
        try:
            response = (self.client or get_client()).chat.completions.create(
                model=self.model,
                temperature=0,
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT.format(topic=topic, rates=rates)},
                    {"role": "user", "content": json.dumps(results, ensure_ascii=False, indent=1)},
                ],
            )
            reply = parse_model_json(response.choices[0].message.content or "")
        except Exception as e:  # any provider or format failure: the sources are still useful
            brief.problem = f"Model call failed: {e}"
            return

        brief.source = "model"
        for item in reply.get("facts") or []:
            claim, url, quote = (str(item.get(k, "")) for k in ("claim", "url", "quote"))
            if problem := grounding_problem(claim, url, quote, brief.sources):
                brief.rejected.append(f"{claim!r}: {problem}")
            else:
                brief.facts.append(Fact(claim=claim, url=url, quote=quote))
        if brief.topic == "rate_card":
            for item in reply.get("rates") or []:
                self._rate(brief, params["platform"], item)

    def _rate(self, brief: Brief, platform: str, item: dict) -> None:
        field, url, quote = (str(item.get(k, "")) for k in ("field", "url", "quote"))
        label = f"rate {field}={item.get('value')!r}"
        if field not in RATE_FIELDS:
            brief.rejected.append(f"{label}: {field} is not a rate card field")
            return
        try:
            value = Decimal(str(item.get("value")).replace(",", ""))
            effective = date.fromisoformat(item["effective_from"]) if item.get("effective_from") else None
        except (InvalidOperation, ValueError) as e:
            brief.rejected.append(f"{label}: unreadable value or date ({e})")
            return
        if problem := grounding_problem(str(value), url, quote, brief.sources):
            brief.rejected.append(f"{label}: {problem}")
            return
        brief.rates.append(RateCandidate(platform=platform, field=field, value=value,
                                         effective_from=effective, url=url, quote=quote))
