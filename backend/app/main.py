"""AgentShield API entry point.

Run from the backend folder:
    uvicorn app.main:app --reload --port 8000
"""

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from sqlalchemy.orm import Session

from app.config import settings
from app.database.connection import get_db
from app.routes import actions, agents, approvals, auth, dashboard, logs, policies
from app.security.schema_readiness import require_authorization_schema
from app.security.body_limit import BodyLimitMiddleware
from app.security.headers import SecurityHeadersMiddleware

def documentation_urls(environment: str, enabled: bool) -> dict[str, str | None]:
    """Development keeps the docs. Production hides them unless explicitly enabled."""
    show = environment.strip().lower() != "production" or enabled
    if not show:
        return {"docs_url": None, "redoc_url": None, "openapi_url": None}
    return {"docs_url": "/docs", "redoc_url": "/redoc", "openapi_url": "/openapi.json"}


_docs = documentation_urls(settings.environment, settings.api_docs_enabled)

app = FastAPI(
    title="AgentShield API",
    description="Security and permission layer for autonomous AI agents.",
    version="0.1.0",
    **_docs,
)

# Lets the Next.js app at localhost:3000 call this API during development.
app.add_middleware(BodyLimitMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-CSRF-Token"],
    expose_headers=["Retry-After", "X-Total-Count", "X-Limit", "X-Offset", "X-Next-Cursor"],
)
app.add_middleware(SecurityHeadersMiddleware)

app.include_router(auth.router)
app.include_router(agents.router)
app.include_router(policies.router)
app.include_router(actions.router)
app.include_router(approvals.router)
app.include_router(logs.router)
app.include_router(dashboard.router)


_SAFE_VALIDATOR_MESSAGES = {
    "The arguments are too large.",
    "The value is too deeply nested.",
    "The value has too many fields.",
    "The value has too many items.",
    "A text value is too long.",
    "The value is not supported.",
}
_SAFE_ERROR_TYPES = {
    "missing": "A required field is missing.",
    "string_too_short": "The value is too short.",
    "string_too_long": "The value is too long.",
    "string_type": "The value must be text.",
    "int_type": "The value must be a whole number.",
    "int_parsing": "The value must be a whole number.",
    "greater_than_equal": "The value is too small.",
    "less_than_equal": "The value is too large.",
    "enum": "The value is not an allowed choice.",
    "literal_error": "The value is not an allowed choice.",
    "uuid_parsing": "The value is not a valid id.",
    "uuid_type": "The value is not a valid id.",
    "bool_parsing": "The value must be true or false.",
    "dict_type": "The value must be an object.",
    "list_type": "The value must be a list.",
    "extra_forbidden": "The field is not allowed.",
    "value_error": "The value is invalid.",
}


def _safe_validation_message(error: dict) -> str:
    """Return a fixed message. Validator text is kept only from a known list."""
    message = str(error.get("msg") or "")
    if message.startswith("Value error, "):
        message = message.removeprefix("Value error, ")
    if message in _SAFE_VALIDATOR_MESSAGES:
        return message
    return _SAFE_ERROR_TYPES.get(str(error.get("type") or ""), "The value is invalid.")


@app.exception_handler(RequestValidationError)
async def hide_rejected_input(request: Request, exc: RequestValidationError) -> JSONResponse:
    """Return field locations and safe categories without the rejected values."""
    detail = []
    for error in exc.errors():
        detail.append(
            {
                "loc": [item for item in error.get("loc", []) if isinstance(item, (str, int))],
                "msg": _safe_validation_message(error),
                "type": error.get("type", "value_error"),
            }
        )
    return JSONResponse(status_code=422, content={"detail": detail}, headers={"Cache-Control": "no-store"})


@app.get("/health")
def health() -> dict[str, str]:
    """Confirms the API process is running. It does not check the database."""
    return {"status": "ok", "service": "agentshield-api"}


@app.get("/ready")
def ready(db: Session = Depends(get_db)) -> dict[str, str]:
    """Confirms the authorization schema. This is not the liveness check."""
    require_authorization_schema(db)
    return {"status": "ready"}
