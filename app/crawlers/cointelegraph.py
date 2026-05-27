from app.crawlers.base import RSSCrawler


class CointelegraphCrawler(RSSCrawler):
    source_name = "cointelegraph"
    feed_url = "https://cointelegraph.com/rss"
