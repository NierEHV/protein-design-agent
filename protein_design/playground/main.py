from __future__ import annotations
"""FastAPI application entry point for the Protein Design Agent Playground.

Start with: python -m protein_design.playground.main
"""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .deps import gateway, settings_bridge, store
from .routes import router


@asynccontextmanager
async def lifespan(_app: FastAPI):
    store.seed_defaults()
    settings_bridge.load(store)
    settings_bridge.apply_env_vars()
    gateway.refresh_client()
    yield


app = FastAPI(
    title="Protein Design Agent Playground",
    description="Interactive multi-agent protein design with LLM orchestration",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:5173",
        "http://localhost:5173",
        "null",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


app.include_router(router)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8100, log_level="info")
