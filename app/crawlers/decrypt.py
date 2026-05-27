from app.crawlers.base import RSSCrawler


class DecryptCrawler(RSSCrawler):
    source_name = "decrypt"
    feed_url = "https://decrypt.co/feed"
