"""News-Parser: robuste Yahoo-Felder, Google-Suffix, Dubletten."""
from app.sources import news

RSS = """<?xml version="1.0"?><rss version="2.0"><channel><title>t</title>
<item><title>Apple beats estimates - Reuters</title><link>https://example.org/a</link>
<pubDate>Wed, 25 Nov 2026 10:00:00 GMT</pubDate><source url="https://reuters.com">Reuters</source></item>
<item><title>Apple beats estimates - Reuters</title><link>https://example.org/b</link>
<pubDate>Wed, 25 Nov 2026 09:00:00 GMT</pubDate><source url="https://reuters.com">Reuters</source></item>
<item><title>iPhone sales slow - Some Blog - Bloggy</title><link>https://example.org/c</link>
<pubDate>Tue, 24 Nov 2026 09:00:00 GMT</pubDate><source url="https://b.example">Bloggy</source></item>
</channel></rss>"""


def test_google_suffix_and_dedupe():
    items = news.parse_google_feed(RSS, "en")
    assert items[0]["title"] == "Apple beats estimates"
    assert items[0]["publisher"] == "Reuters"
    assert items[0]["published"].startswith("2026-11-25T10:00:00")
    assert items[2]["title"] == "iPhone sales slow - Some Blog"
    top = news.dedupe_newest(items)
    assert len(top) == 2 and top[0]["link"] == "https://example.org/a"


def test_yahoo_new_structure():
    item = {"id": "x", "content": {"title": "T1", "pubDate": "2026-11-26T13:47:33Z",
                                   "provider": {"displayName": "IBD"},
                                   "canonicalUrl": {"url": "https://example.org/x"}}}
    p = news.parse_yahoo_item(item)
    assert p == {"title": "T1", "publisher": "IBD", "link": "https://example.org/x",
                 "published": "2026-11-26T13:47:33+00:00", "source": "Yahoo", "lang": "en"}


def test_yahoo_old_structure():
    item = {"title": "T2", "publisher": "Reuters", "link": "https://example.org/y", "providerPublishTime": 0}
    p = news.parse_yahoo_item(item)
    assert p["publisher"] == "Reuters" and p["published"] == "1970-01-01T00:00:00+00:00"
    assert news.parse_yahoo_item({"content": {}}) is None
