"""AgentShield API entry point.

Run from the backend folder:
    uvicorn app.main:app --reload --port 8000
"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.routes import actions, agents, approvals, auth, dashboard, logs, policies

app = FastAPI(
    title="AgentShield API",
    description="Security and permission layer for autonomous AI agents.",
    version="0.1.0",
)

# Lets the Next.js app at localhost:3000 call this API during development.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(agents.router)
app.include_router(policies.router)
app.include_router(actions.router)
app.include_router(approvals.router)
app.include_router(logs.router)
app.include_router(dashboard.router)


@app.get("/health")
def health() -> dict[str, str]:
    """Confirms the API process is running. It does not check the database."""
    return {"status": "ok", "service": "agentshield-api"}
