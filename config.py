import os

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IMAGE_DIR = os.path.join(BASE, "static", "product_images")
IMAGE_REL = "product_images"

USER_AGENT = os.environ.get(
    "SCRAPER_USER_AGENT",
    "ITRecommenderBot/1.0 (student project; set SCRAPER_USER_AGENT with your contact email)",
)
DELAY = float(os.environ.get("SCRAPER_DELAY", "3"))
TIMEOUT = 20
MAX_IMAGE_BYTES = 3 * 1024 * 1024

DEFAULT_SITES = ["microless", "newegg"]
DEFAULT_PAGES = 2
DEFAULT_LIMIT = 40
IN_STOCK_QTY = 10

USD_AED = 3.6725

QUERIES = {
    "Laptop": ["laptop"],
    "Accessory": ["wireless mouse", "laptop backpack"],
}
