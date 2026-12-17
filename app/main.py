from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import sessionmaker

from app.database import Base, make_engine
from app.routers import api, web
from app.seed import seed_initial_data


def create_app(db_path: Path | str | None = None) -> FastAPI:
    engine = make_engine(db_path)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        database = engine.url.database
        if database != ":memory:":
            Path(database).parent.mkdir(parents=True, exist_ok=True)
        try:
            Base.metadata.create_all(engine)
            with session_factory.begin() as session:
                seed_initial_data(session)
            yield
        finally:
            engine.dispose()

    application = FastAPI(title="EXPIM", lifespan=lifespan)
    application.state.session_factory = session_factory
    application.include_router(api.router)
    application.include_router(web.router)
    static = Path(__file__).resolve().parent / "static"
    if static.is_dir():
        application.mount("/static", StaticFiles(directory=static), name="static")
    return application


app = create_app()
