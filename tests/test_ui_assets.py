import threading
import unittest
from html.parser import HTMLParser
from pathlib import Path
from urllib.request import urlopen

from monitor.server import make_server


class UIAssetTests(unittest.TestCase):
    def test_flight_helpers_are_served_under_the_existing_csp(self):
        root = Path(__file__).resolve().parents[1]
        server = make_server(None, None, None, None, root, port=0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{server.server_port}"
            for name in ("app.js", "itinerary.js", "quote-layout.js", "ui-lifecycle.js"):
                with urlopen(base + "/web/" + name) as response:
                    self.assertEqual(response.status, 200)
                    self.assertIn("text/javascript", response.headers["Content-Type"])
                    self.assertNotIn("unsafe-inline", response.headers["Content-Security-Policy"])
                    self.assertEqual(response.read(), (root / "web" / name).read_bytes())
            class Entry(HTMLParser):
                def __init__(self):
                    super().__init__()
                    self.scripts, self.styles, self.roots = [], [], []

                def handle_starttag(self, tag, attributes):
                    attrs = dict(attributes)
                    if tag == "script":
                        self.scripts.append(attrs)
                    if tag == "link" and attrs.get("rel") == "stylesheet":
                        self.styles.append(attrs.get("href"))
                    if tag == "div" and attrs.get("id") == "root":
                        self.roots.append(attrs)

            with urlopen(base + "/") as response:
                entry = Entry()
                entry.feed(response.read().decode())
                self.assertEqual(len(entry.roots), 1)
                self.assertEqual(entry.scripts, [{"type": "module", "crossorigin": None, "src": "/web/app.js"}])
                self.assertEqual(entry.styles, ["/web/style.css"])
            with urlopen(base + entry.styles[0]) as response:
                self.assertIn("text/css", response.headers["Content-Type"])
                self.assertEqual(response.read(), (root / "web/style.css").read_bytes())
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)
