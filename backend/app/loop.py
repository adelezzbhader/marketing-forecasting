"""Windows-friendly asyncio loop factory for uvicorn.

Uvicorn defaults to ``ProactorEventLoop`` on Windows when reload/workers are
disabled. With Python 3.14's IOCP proactor, a browser that resets an idle
connection while the server is accepting can make asyncio log a noisy
``WinError 64`` traceback ("The specified network name is no longer
available") even though the request itself succeeded and the server keeps
running.

The selector loop handles the same client resets quietly and is otherwise
equivalent for this application (no subprocess APIs are used). Pass it to
uvicorn with::

    python -m uvicorn app.main:app --loop app.loop:selector_loop_factory
"""

from __future__ import annotations

import asyncio


def selector_loop_factory() -> asyncio.AbstractEventLoop:
    return asyncio.SelectorEventLoop()
