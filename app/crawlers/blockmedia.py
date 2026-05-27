from app.crawlers.base import RSSCrawler


class BlockMediaCrawler(RSSCrawler):
    source_name = "blockmedia"
    feed_url = "https://www.blockmedia.co.kr/feed"
