import html


def feed_xml(config: dict, posts) -> str:
    base = config["base_url"].rstrip("/")
    items = "".join(
        f"<item><title>{html.escape(p.title)}</title><link>{base}/{p.url}</link>"
        f"<pubDate>{p.date.isoformat()}</pubDate></item>"
        for p in posts
    )
    return (f'<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel>'
            f"<title>{html.escape(config['title'])}</title><link>{base}/</link>{items}</channel></rss>")
