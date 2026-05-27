from app.crawlers.base import RSSCrawler


class CoinDeskCrawler(RSSCrawler):
    source_name = "coindesk"
    feed_url = "https://www.coindesk.com/arc/outboundfeeds/rss/"
