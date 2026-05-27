from app.crawlers.base import RSSCrawler


class BitcoinistCrawler(RSSCrawler):
    source_name = "bitcoinist"
    feed_url = "https://bitcoinist.com/feed/"
