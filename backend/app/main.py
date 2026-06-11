import logging

from fastapi import FastAPI

from app.agent.claude import ClaudeClient
from app.api.commands import router as commands_router
from app.api.export import router as export_router
from app.api.papers import router as papers_router
from app.api.review import router as review_router
from app.config import Settings
from app.external.openalex import OpenAlexClient
from app.external.semantic_scholar import SemanticScholarClient
from app.store.claim_cache import ClaimVerificationCache
from app.store.commands import CommandStore
from app.store.db import connect
from app.store.papers import PaperStore
from app.store.resolution_cache import ResolutionCache
from app.store.reviews import ReviewStore
from app.store.work_cache import WorkCache


def create_app(
    settings: Settings | None = None, *, openalex=None, s2=None, claude=None
) -> FastAPI:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s — %(message)s"
    )
    settings = settings or Settings()
    app = FastAPI(title="Paper Improvement Agent")

    conn = connect(settings.db_path)
    app.state.settings = settings
    app.state.papers = PaperStore(conn)
    app.state.work_cache = WorkCache(conn)
    app.state.resolution_cache = ResolutionCache(conn)
    app.state.openalex = openalex or OpenAlexClient(settings.openalex_api_key)
    app.state.s2 = s2 or SemanticScholarClient(settings.semantic_scholar_api_key)
    app.state.claim_cache = ClaimVerificationCache(conn)
    app.state.reviews = ReviewStore(conn)
    app.state.commands = CommandStore(conn)
    if claude is not None:
        app.state.claude = claude
    elif settings.anthropic_api_key:
        app.state.claude = ClaudeClient(settings.anthropic_api_key, settings.anthropic_model)
    else:
        app.state.claude = None  # review endpoint 503s honestly

    @app.get("/api/health")
    def health() -> dict:
        return {"status": "ok"}

    app.include_router(papers_router)
    app.include_router(review_router)
    app.include_router(commands_router)
    app.include_router(export_router)
    return app


app = create_app()
