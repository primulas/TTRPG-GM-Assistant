-- Active Tenant Database Schema (PostgreSQL)
-- Scaffolds campaign data tables with uuid-ossp tenant isolation

CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- campaigns (Master tenant ID isolation)
CREATE TABLE IF NOT EXISTS campaigns (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    name VARCHAR(255) NOT NULL UNIQUE,
    party_level VARCHAR(50) NOT NULL,
    active_ruleset VARCHAR(100) NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- players (character_name, class_level, gold, inventory JSONB)
CREATE TABLE IF NOT EXISTS players (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    campaign_id UUID NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
    character_name VARCHAR(255) NOT NULL,
    class_level VARCHAR(255) NOT NULL,
    gold NUMERIC(12, 2) DEFAULT 0.00,
    inventory JSONB DEFAULT '[]'::jsonb,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- entities (NPCs, villains, factions, status, stat_block JSONB, hidden_secrets)
CREATE TABLE IF NOT EXISTS entities (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    campaign_id UUID NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
    name VARCHAR(255) NOT NULL,
    status VARCHAR(100) NOT NULL, -- e.g., 'Cornered', 'Alive', 'Hostile', 'Armed'
    stat_block JSONB DEFAULT '{}'::jsonb,
    hidden_secrets TEXT,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- story_nodes (region, description, active_threats JSONB)
CREATE TABLE IF NOT EXISTS story_nodes (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    campaign_id UUID NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
    name VARCHAR(255) NOT NULL,
    region VARCHAR(255),
    status VARCHAR(100),
    description TEXT,
    active_threats JSONB DEFAULT '[]'::jsonb,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- session_logs (session_number, generated_recap, detected_intent JSONB)
CREATE TABLE IF NOT EXISTS session_logs (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    campaign_id UUID NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
    session_number VARCHAR(100) NOT NULL,
    generated_recap TEXT NOT NULL,
    detected_intent JSONB DEFAULT '{}'::jsonb,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- cr_scaling_baselines (The Smith CR Look-up)
CREATE TABLE IF NOT EXISTS cr_scaling_baselines (
    cr VARCHAR(50) PRIMARY KEY,
    hp_min INTEGER NOT NULL,
    hp_max INTEGER NOT NULL,
    ac INTEGER NOT NULL,
    attack_bonus INTEGER NOT NULL,
    prof_bonus INTEGER NOT NULL,
    save_dc INTEGER NOT NULL,
    dpr_min INTEGER NOT NULL,
    dpr_max INTEGER NOT NULL
);

-- agent_directives (Dynamic system prompts for campaigns)
CREATE TABLE IF NOT EXISTS agent_directives (
    campaign_id UUID NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
    agent_name VARCHAR(50) NOT NULL,
    system_prompt TEXT NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (campaign_id, agent_name)
);

-- chat_messages (Chat logs per campaign and agent)
CREATE TABLE IF NOT EXISTS chat_messages (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    campaign_id UUID NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
    agent_name VARCHAR(50) NOT NULL,
    sender VARCHAR(50) NOT NULL,
    content TEXT NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- Indexes for performance and tenant isolation
CREATE INDEX IF NOT EXISTS idx_players_campaign_id ON players(campaign_id);
CREATE INDEX IF NOT EXISTS idx_entities_campaign_id ON entities(campaign_id);
CREATE INDEX IF NOT EXISTS idx_story_nodes_campaign_id ON story_nodes(campaign_id);
CREATE INDEX IF NOT EXISTS idx_session_logs_campaign_id ON session_logs(campaign_id);
CREATE INDEX IF NOT EXISTS idx_agent_directives_campaign_id ON agent_directives(campaign_id);
CREATE INDEX IF NOT EXISTS idx_chat_messages_campaign_agent ON chat_messages(campaign_id, agent_name);

