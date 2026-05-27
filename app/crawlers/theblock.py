from app.crawlers.base import RSSCrawler


class TheBlockCrawler(RSSCrawler):
    source_name = "theblock"
    feed_url = "https://www.theblock.co/rss.xml"
