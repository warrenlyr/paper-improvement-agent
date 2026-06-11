import logging

from fastapi import FastAPI

from app.api.papers import router as papers_router
from app.config import Settings
from app.external.openalex import OpenAlexClient
from app.external.semantic_scholar import SemanticScholarClient
from app.store.db import connect
from app.store.papers import PaperStore
from app.store.resolution_cache import ResolutionCache
from app.store.work_cache import WorkCache


def create_app(
    settings: Settings | None = None, *, openalex=None, s2=None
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

    @app.get("/api/health")
    def health() -> dict:
        return {"status": "ok"}

    app.include_router(papers_router)
    return app


app = create_app()
