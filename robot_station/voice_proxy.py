"""Loopback-only WebSocket proxy to the Pi voice service.

Foxglove connects over plain WS on this PC. The proxy accepts only localhost
connections and makes the WSS connection to the Pi while tolerating its private
self-signed certificate. It does not inspect, store, or log message contents.
"""
import argparse
import asyncio
import ssl

from websockets.asyncio.client import connect
from websockets.asyncio.server import serve


async def relay(source, destination):
    async for message in source:
        await destination.send(message)


async def proxy(client, upstream_url):
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    try:
        async with connect(upstream_url, ssl=context, max_size=6_000_000,
                           open_timeout=15, ping_interval=20) as upstream:
            left = asyncio.create_task(relay(client, upstream))
            right = asyncio.create_task(relay(upstream, client))
            done, pending = await asyncio.wait((left, right),
                                               return_when=asyncio.FIRST_COMPLETED)
            for task in pending:
                task.cancel()
            await asyncio.gather(*done, *pending, return_exceptions=True)
    except Exception as error:
        await client.close(1011, f'Pi voice unavailable: {type(error).__name__}')


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, default=18443)
    parser.add_argument('--upstream', default='wss://100.123.136.69:8443/ws/stream')
    args = parser.parse_args()
    async with serve(lambda client: proxy(client, args.upstream), '127.0.0.1',
                     args.port, max_size=6_000_000, ping_interval=20):
        print(f'Voice proxy: ws://127.0.0.1:{args.port}/ws/stream -> {args.upstream}', flush=True)
        await asyncio.Future()


if __name__ == '__main__':
    asyncio.run(main())
