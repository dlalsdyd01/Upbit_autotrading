from app.crawlers.base import RSSCrawler


class BeInCryptoKRCrawler(RSSCrawler):
    source_name = "beincrypto_kr"
    feed_url = "https://kr.beincrypto.com/feed/"
