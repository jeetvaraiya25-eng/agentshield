-- Initial AgentShield schema for PostgreSQL.
-- Run this before 0002_auth_hardening.sql on a database that does not yet
-- have these tables. FastAPI does not apply this file.
--
-- This script stops before ownership. It does not create
-- agents.owner_user_id or approvals.reviewer_user_id.
--
-- Primary keys, timestamps, and the other column defaults are assigned by
-- the application. The SQLAlchemy models declare no server defaults, so this
-- script does not add any. updated_at is refreshed by the application on
-- update. Status, effect, and decision values are strings, not PostgreSQL enums.
-- JSON columns use PostgreSQL JSON, which is the type SQLAlchemy's JSON maps to.

CREATE TABLE users (
    id UUID NOT NULL,
    email VARCHAR(254) NOT NULL,
    name VARCHAR(120) NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    status VARCHAR(32) NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (id),
    UNIQUE (email)
);

CREATE TABLE agents (
    id UUID NOT NULL,
    name VARCHAR(120) NOT NULL,
    description TEXT NOT NULL,
    status VARCHAR(32) NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (id)
);

CREATE TABLE policies (
    id UUID NOT NULL,
    agent_id UUID NOT NULL,
    name VARCHAR(120) NOT NULL,
    description TEXT NOT NULL,
    tool VARCHAR(80),
    action VARCHAR(80),
    effect VARCHAR(32) NOT NULL,
    priority INTEGER NOT NULL,
    enabled BOOLEAN NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY (agent_id) REFERENCES agents (id)
);

CREATE TABLE action_requests (
    id UUID NOT NULL,
    agent_id UUID NOT NULL,
    tool VARCHAR(80) NOT NULL,
    action VARCHAR(80) NOT NULL,
    resource TEXT,
    arguments JSON NOT NULL,
    decision VARCHAR(32),
    status VARCHAR(32) NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY (agent_id) REFERENCES agents (id)
);

CREATE TABLE approvals (
    id UUID NOT NULL,
    action_request_id UUID NOT NULL,
    status VARCHAR(32) NOT NULL,
    reviewer VARCHAR(120),
    comment TEXT,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    decided_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id),
    UNIQUE (action_request_id),
    FOREIGN KEY (action_request_id) REFERENCES action_requests (id)
);

CREATE TABLE audit_logs (
    id UUID NOT NULL,
    agent_id UUID,
    action_request_id UUID,
    event_type VARCHAR(80) NOT NULL,
    decision VARCHAR(32),
    detail JSON NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY (agent_id) REFERENCES agents (id),
    FOREIGN KEY (action_request_id) REFERENCES action_requests (id)
);

CREATE TABLE agent_credentials (
    id UUID NOT NULL,
    agent_id UUID NOT NULL,
    key_id VARCHAR(32) NOT NULL,
    secret_hash VARCHAR(64) NOT NULL,
    key_hint VARCHAR(8) NOT NULL,
    status VARCHAR(32) NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    revoked_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id),
    FOREIGN KEY (agent_id) REFERENCES agents (id),
    UNIQUE (key_id)
);

CREATE INDEX ix_agent_credentials_agent_id ON agent_credentials (agent_id);

CREATE TABLE user_sessions (
    id UUID NOT NULL,
    user_id UUID NOT NULL,
    secret_hash VARCHAR(64) NOT NULL,
    csrf_hash VARCHAR(64) NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
    revoked_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id),
    FOREIGN KEY (user_id) REFERENCES users (id)
);

CREATE INDEX ix_user_sessions_user_id ON user_sessions (user_id);

CREATE TABLE benchmark_results (
    id UUID NOT NULL,
    scenario_id VARCHAR(80) NOT NULL,
    scenario_description TEXT NOT NULL,
    expected_decision VARCHAR(32) NOT NULL,
    actual_decision VARCHAR(32) NOT NULL,
    matched BOOLEAN NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (id)
);
