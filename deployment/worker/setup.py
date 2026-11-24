"""Prepare private worker mounts; optionally seed only job-board sessions and CLI auth."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def private_write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.is_symlink():
        raise ValueError('Private destinations must not be symlinks.')
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
        temporary.write(data)
        target = Path(temporary.name)
    target.chmod(0o600)
    target.replace(path)


def prepare(from_host=False, cdp='http://127.0.0.1:9222'):
    for name in ('container_codex', 'container_browser', 'worker_runs'):
        directory = ROOT / 'local' / name
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        if directory.is_symlink():
            raise ValueError('Worker private mounts must not be symlinks.')
        directory.chmod(0o700)
    config = ROOT / 'local/container_codex/config.toml'
    if not config.exists():
        private_write(config, (ROOT / 'config/worker_codex.toml').read_bytes())
    if not from_host:
        print('Worker private directories ready; existing runtime credentials preserved.')
        return
    auth = ROOT / 'local/container_codex/auth.json'
    if not auth.exists():
        source = Path.home() / '.codex/auth.json'
        if source.is_file():
            private_write(auth, source.read_bytes())
            print('Dedicated worker auth cache seeded; no host configuration or chat history copied.')
        else:
            print('No host auth cache found. Use the worker login command.')
    # Explicit migration copies only supported job-board state, never a full Chrome profile.
    from playwright.sync_api import sync_playwright
    from workflow.daily_pipeline import search_tabs
    from storage.postgres import search_url_without_selection
    with sync_playwright() as playwright:
        browser = playwright.chromium.connect_over_cdp(cdp, timeout=5000)
        tabs = search_tabs(browser)
        searches, state = {}, {'cookies': [], 'origins': []}
        seen_cookies, seen_origins = set(), set()
        for source, pages in tabs.items():
            if len(pages) != 1:
                raise ValueError(f'Expected exactly one host {source} search tab.')
            searches[{'linkedin':'LinkedIn','seek':'SEEK','indeed':'Indeed'}[source]] = search_url_without_selection(pages[0].url)
        for context in browser.contexts:
            saved = context.storage_state()
            for cookie in saved['cookies']:
                host = cookie['domain'].lstrip('.')
                if any(host == domain or host.endswith('.' + domain) for domain in ('linkedin.com','seek.com.au','seek.com','indeed.com')):
                    key = cookie['domain'], cookie['path'], cookie['name']
                    if key not in seen_cookies:
                        state['cookies'].append(cookie); seen_cookies.add(key)
            for origin in saved.get('origins', []):
                host = urlsplit(origin['origin']).hostname or ''
                if any(host == domain or host.endswith('.' + domain) for domain in ('linkedin.com','seek.com.au','seek.com','indeed.com')):
                    if origin['origin'] not in seen_origins:
                        state['origins'].append(origin); seen_origins.add(origin['origin'])
        if not searches:
            raise ValueError('No supported host search tabs found; no browser seed written.')
        private_write(ROOT/'local/container_browser/searches.json', json.dumps(searches).encode())
        seed = ROOT/'local/container_browser/seed-state.json'
        if not (ROOT/'local/container_browser/profile').exists() and not seed.exists():
            private_write(seed,json.dumps(state).encode())
        print('Saved search filters and supported job-board sessions prepared. Sign-in may still require confirmation in the container browser.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--from-host', action='store_true')
    parser.add_argument('--cdp', default='http://127.0.0.1:9222')
    args = parser.parse_args()
    prepare(args.from_host, args.cdp)
