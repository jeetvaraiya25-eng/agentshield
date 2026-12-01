"""Register agents and read them back.

These routes talk to the database. They do not create tables.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.database.models import Agent
from app.schemas.agents import AgentCreate, AgentRead

router = APIRouter(prefix="/agents", tags=["Agents"])


def _database_unavailable() -> HTTPException:
    """A safe error for the caller. It does not include SQL or connection details."""
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="The database could not complete the request.",
    )


@router.post("", response_model=AgentRead, status_code=status.HTTP_201_CREATED)
def create_agent(payload: AgentCreate, db: Session = Depends(get_db)) -> Agent:
    """Save one agent and return the stored row, including its new id."""
    agent = Agent(name=payload.name, description=payload.description, status=payload.status)
    db.add(agent)
    try:
        db.commit()
        db.refresh(agent)
    except SQLAlchemyError:
        db.rollback()
        raise _database_unavailable()
    return agent


@router.get("", response_model=list[AgentRead])
def list_agents(db: Session = Depends(get_db)) -> list[Agent]:
    """Return every registered agent, newest first."""
    try:
        agents = db.scalars(select(Agent).order_by(Agent.created_at.desc())).all()
    except SQLAlchemyError:
        raise _database_unavailable()
    return list(agents)


@router.get("/{agent_id}", response_model=AgentRead)
def get_agent(agent_id: UUID, db: Session = Depends(get_db)) -> Agent:
    """Return one agent, or 404 when that id is not in the database."""
    try:
        agent = db.get(Agent, agent_id)
    except SQLAlchemyError:
        raise _database_unavailable()
    if agent is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found.")
    return agent
