import re

PAT = (r'https?://[A-Za-z0-9.-]+(/lp/[A-Za-z0-9_-]+/book)', r'\1')


def test_absolute_book_links_become_relative():
    html = '<a href="https://digigrowth-brain-production.up.railway.app/lp/x-5/book">Book</a>'
    assert re.sub(*PAT, html) == '<a href="/lp/x-5/book">Book</a>'


def test_landing_pages_router_uses_the_rewrite():
    src = open("routers/landing_pages.py", encoding="utf-8").read()
    assert PAT[0] in src
