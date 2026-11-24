"""Persist active container search URLs without changing filters or credentials."""
import json
import os
from pathlib import Path
from playwright.sync_api import sync_playwright
from storage.postgres import search_url_without_selection
from workflow.daily_pipeline import search_tabs


def main():
    target=Path(os.environ.get('BROWSER_SEARCH_FILE','/browser-data/searches.json'))
    with sync_playwright() as playwright:
        browser=playwright.chromium.connect_over_cdp('http://127.0.0.1:9223')
        from collector.search_tabs import persist_search_urls
        persist_search_urls([page.url for context in browser.contexts for page in context.pages],target)
        print('Active search filters saved for browser restarts.')


if __name__=='__main__':
    main()
