from contextlib import asynccontextmanager

import httpx
import pytest


@pytest.fixture
def client_for():
    @asynccontextmanager
    async def context(app):
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://engine.test",
            ) as client:
                yield client
    return context
