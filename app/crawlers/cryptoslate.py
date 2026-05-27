from app.crawlers.base import RSSCrawler


class CryptoSlateCrawler(RSSCrawler):
    source_name = "cryptoslate"
    feed_url = "https://cryptoslate.com/feed/"
