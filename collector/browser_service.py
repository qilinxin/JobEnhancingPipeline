"""Persistent container browser with local noVNC access and an internal CDP proxy."""
import asyncio
import json
import os
from pathlib import Path
import signal
import subprocess

from aiohttp import ClientSession, WSMsgType, web
from playwright.async_api import async_playwright

from collector.search_tabs import SEARCH_URLS, persist_search_urls


async def proxy(request):
    upstream = 'http://127.0.0.1:9222' + request.rel_url.path_qs
    session = request.app['http']
    if request.headers.get('Upgrade', '').lower() == 'websocket':
        async with session.ws_connect(upstream, max_msg_size=0) as remote:
            client = web.WebSocketResponse(max_msg_size=0)
            await client.prepare(request)

            async def relay(source, destination):
                async for message in source:
                    if message.type == WSMsgType.TEXT:
                        await destination.send_str(message.data)
                    elif message.type == WSMsgType.BINARY:
                        await destination.send_bytes(message.data)
                    else:
                        break
            tasks = [asyncio.create_task(relay(client, remote)), asyncio.create_task(relay(remote, client))]
            try:
                await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            finally:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                await client.close()
            return client
    async with session.request(request.method, upstream, data=await request.read()) as response:
        body = await response.read()
        if 'application/json' in response.headers.get('Content-Type', ''):
            body = body.replace(b'ws://127.0.0.1:9222', ('ws://' + request.host).encode())
            body = body.replace(b'ws://localhost:9222', ('ws://' + request.host).encode())
        return web.Response(body=body, status=response.status, content_type=response.content_type)


async def serve():
    directory = Path('/browser-data')
    directory.mkdir(exist_ok=True)
    os.umask(0o077)
    Path(os.environ.get('HOME', '/tmp/browser-home')).mkdir(parents=True, exist_ok=True)
    children = [subprocess.Popen(['Xvfb', ':99', '-screen', '0', '1440x1000x24', '-nolisten', 'tcp'])]
    stop = asyncio.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        asyncio.get_running_loop().add_signal_handler(sig, stop.set)
    try:
        for _ in range(50):
            if Path('/tmp/.X11-unix/X99').exists():
                break
            await asyncio.sleep(.1)
        children.append(subprocess.Popen(['x11vnc', '-display', ':99', '-localhost', '-rfbport', '5900',
                                         '-nopw', '-forever', '-shared', '-quiet'],
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        children.append(subprocess.Popen(['websockify', '--web=/usr/share/novnc', '7900', '127.0.0.1:5900'],
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        async with async_playwright() as playwright:
            context = await playwright.chromium.launch_persistent_context(
                str(directory / 'profile'), headless=False, viewport={'width': 1440, 'height': 940},
                args=['--remote-debugging-port=9222', '--remote-debugging-address=127.0.0.1'],
            )
            seed = directory / 'seed-state.json'
            if seed.is_file():
                state = json.loads(seed.read_text())
                await context.add_cookies(state.get('cookies', []))
                # Restore only approved job-board local storage, never arbitrary origins.
                for origin in state.get('origins', []):
                    from urllib.parse import urlsplit
                    host = urlsplit(origin['origin']).hostname or ''
                    if host in ('www.linkedin.com', 'au.indeed.com', 'www.seek.com.au', 'www.seek.com', 'au.seek.com'):
                        script = 'if(location.origin===' + json.dumps(origin['origin']) + '){for(const x of ' + json.dumps(origin.get('localStorage', [])) + '){localStorage.setItem(x.name,x.value)}}'
                        await context.add_init_script(script)
                seed.unlink()
            search_file = Path(os.environ.get('BROWSER_SEARCH_FILE', directory / 'searches.json'))
            searches = json.loads(search_file.read_text()) if search_file.is_file() else SEARCH_URLS
            # Do not reset existing tabs: they contain the user's active filters.
            # Async browser objects cannot use the sync helper; compare URL hosts/paths directly.
            from urllib.parse import urlsplit
            for source, url in searches.items():
                host = urlsplit(url).hostname
                matching = [page for page in context.pages if urlsplit(page.url).hostname == host]
                if not matching:
                    page = await context.new_page()
                    try:
                        await page.goto(url, wait_until='domcontentloaded', timeout=30000)
                    except Exception:
                        print(f'{source} search navigation incomplete; inspect the local browser UI.', flush=True)
            def save_current_searches():
                try:
                    persist_search_urls([page.url for page in context.pages], search_file)
                except ValueError:
                    pass  # Keep the last good filters while login or duplicate tabs are open.
            save_current_searches()
            async with ClientSession() as session:
                app = web.Application()
                app['http'] = session
                app.router.add_route('*', '/{path:.*}', proxy)
                runner = web.AppRunner(app, access_log=None)
                await runner.setup()
                await web.TCPSite(runner, '0.0.0.0', 9223).start()
                print('Container browser ready. Local login UI: http://localhost:7900/vnc.html', flush=True)
                stopped = asyncio.create_task(stop.wait())
                async def watch():
                    while not stop.is_set():
                        if any(child.poll() is not None for child in children):
                            raise RuntimeError('A browser display service exited.')
                        if not context.browser.is_connected():
                            raise RuntimeError('Chromium exited.')
                        save_current_searches()
                        await asyncio.sleep(2)
                watcher = asyncio.create_task(watch())
                try:
                    done, _ = await asyncio.wait([stopped, watcher], return_when=asyncio.FIRST_COMPLETED)
                    for task in done:
                        task.result()
                finally:
                    stopped.cancel()
                    watcher.cancel()
                    await asyncio.gather(stopped, watcher, return_exceptions=True)
                    await runner.cleanup()
                    save_current_searches()
                    await context.close()
    finally:
        for child in reversed(children):
            child.terminate()
        for child in children:
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


if __name__ == '__main__':
    asyncio.run(serve())
