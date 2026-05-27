from app.crawlers.base import RSSCrawler


class TokenPostCrawler(RSSCrawler):
    source_name = "tokenpost"
    feed_url = "https://www.tokenpost.kr/rss"
