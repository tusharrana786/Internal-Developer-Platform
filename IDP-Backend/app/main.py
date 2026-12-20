from fastapi import Depends, FastAPI
from app.controllers.teams import authorize, router as team_router
from fastapi.middleware.cors import CORSMiddleware

from app.controllers.environmentController import router as environment_router
from app.controllers.healthController import router as health_router
from app.controllers.serviceController import router as service_router
from app.core.config import settings
from app.db.database import Base
from app.db.session import engine

Base.metadata.create_all(bind=engine)

app = FastAPI(
    title=settings.app_name
)


# Allow CORS from the frontend running on localhost:5173
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)



app.include_router(health_router)
app.include_router(team_router)
app.include_router(service_router, dependencies=[Depends(authorize)])
app.include_router(environment_router, dependencies=[Depends(authorize)])


@app.get("/")
async def root():
    return {
        "message": "Welcome to User Service"
    }
