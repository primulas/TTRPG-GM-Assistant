import uuid
from sqlalchemy import Column, String, ForeignKey, Numeric, Integer, Text, DateTime, JSON, Boolean, func
from sqlalchemy.orm import relationship
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.types import TypeDecorator, CHAR

from db.database import Base

class GUID(TypeDecorator):
    """Platform-independent GUID type.
    Uses PostgreSQL's UUID type, otherwise uses CHAR(36), storing as string.
    """
    impl = CHAR
    cache_ok = True

    def load_dialect_impl(self, dialect):
        if dialect.name == 'postgresql':
            return dialect.type_descriptor(PG_UUID(as_uuid=True))
        else:
            return dialect.type_descriptor(CHAR(36))

    def process_bind_param(self, value, dialect):
        if value is None:
            return value
        if dialect.name == 'postgresql':
            return value
        return str(value)

    def process_result_value(self, value, dialect):
        if value is None:
            return value
        if dialect.name == 'postgresql':
            return value
        return uuid.UUID(value) if isinstance(value, str) else value

class Campaign(Base):
    __tablename__ = "campaigns"

    id = Column(GUID, primary_key=True, default=uuid.uuid4)
    name = Column(String(255), nullable=False, unique=True)
    party_level = Column(String(50), nullable=False)
    active_ruleset = Column(String(100), nullable=False)
    forge_state = Column(Text, nullable=True)
    brainstorm_state = Column(Text, nullable=True)
    world_map_url = Column(String(500), nullable=True)
    extracted_map_data = Column(Text, nullable=True)
    discord_speaker_mappings = Column(JSON, default=dict)
    gemini_api_key = Column(String(500), nullable=True)
    llm_provider = Column(String(50), default="gemini")
    discord_bot_token = Column(String(500), nullable=True)
    cloud_storage_config = Column(JSON, default=dict)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    players = relationship("Player", back_populates="campaign", cascade="all, delete-orphan")
    companions = relationship("Companion", back_populates="campaign", cascade="all, delete-orphan")
    entities = relationship("Entity", back_populates="campaign", cascade="all, delete-orphan")
    story_nodes = relationship("StoryNode", back_populates="campaign", cascade="all, delete-orphan")
    session_logs = relationship("SessionLog", back_populates="campaign", cascade="all, delete-orphan")
    directives = relationship("AgentDirective", back_populates="campaign", cascade="all, delete-orphan")
    chat_messages = relationship("ChatMessage", back_populates="campaign", cascade="all, delete-orphan")
    major_info_nodes = relationship("MajorCampaignInfo", back_populates="campaign", cascade="all, delete-orphan")
    pending_memory_proposals = relationship("PendingMemoryProposal", back_populates="campaign", cascade="all, delete-orphan")
    directive_badges = relationship("DirectiveBadge", back_populates="campaign", cascade="all, delete-orphan")
    rulebooks = relationship("CampaignRulebook", back_populates="campaign", cascade="all, delete-orphan")
    rulebook_sections = relationship("RulebookSection", back_populates="campaign", cascade="all, delete-orphan", order_by="RulebookSection.order_index")
    rulebook_assets = relationship("RulebookAsset", back_populates="campaign", cascade="all, delete-orphan")
    prep_boards = relationship("SessionPrepBoard", back_populates="campaign", cascade="all, delete-orphan", order_by="desc(SessionPrepBoard.created_at)")
    vtt_assets = relationship("VttAsset", back_populates="campaign", cascade="all, delete-orphan", order_by="desc(VttAsset.created_at)")
    battle_maps = relationship("BattleMap", back_populates="campaign", cascade="all, delete-orphan", order_by="desc(BattleMap.created_at)")

class Companion(Base):
    __tablename__ = "companions"

    id = Column(GUID, primary_key=True, default=uuid.uuid4)
    campaign_id = Column(GUID, ForeignKey("campaigns.id", ondelete="CASCADE"), nullable=False)
    name = Column(String(255), nullable=False)
    stat_sheet = Column(Text, nullable=True)
    is_major = Column(Boolean, default=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    campaign = relationship("Campaign", back_populates="companions")

class Player(Base):
    __tablename__ = "players"

    id = Column(GUID, primary_key=True, default=uuid.uuid4)
    campaign_id = Column(GUID, ForeignKey("campaigns.id", ondelete="CASCADE"), nullable=False)
    character_name = Column(String(255), nullable=False)
    race = Column(String(100), nullable=True)
    class_level = Column(String(255), nullable=False)
    subclasses = Column(String(255), nullable=True)
    discord_handle = Column(String(255), nullable=True)
    gold = Column(Numeric(12, 2), default=0.00)
    inventory = Column(JSON, default=list)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    campaign = relationship("Campaign", back_populates="players")

class Entity(Base):
    __tablename__ = "entities"

    id = Column(GUID, primary_key=True, default=uuid.uuid4)
    campaign_id = Column(GUID, ForeignKey("campaigns.id", ondelete="CASCADE"), nullable=False)
    name = Column(String(255), nullable=False)
    status = Column(String(100), nullable=False)
    stat_block = Column(JSON, default=dict)
    description = Column(Text, nullable=True)
    hidden_secrets = Column(Text, nullable=True)
    is_major = Column(Boolean, default=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    campaign = relationship("Campaign", back_populates="entities")

class StoryNode(Base):
    __tablename__ = "story_nodes"

    id = Column(GUID, primary_key=True, default=uuid.uuid4)
    campaign_id = Column(GUID, ForeignKey("campaigns.id", ondelete="CASCADE"), nullable=False)
    name = Column(String(255), nullable=False)
    region = Column(String(255), nullable=True)
    status = Column(String(100), nullable=True)
    description = Column(Text, nullable=True)
    active_threats = Column(JSON, default=list)
    is_major = Column(Boolean, default=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    campaign = relationship("Campaign", back_populates="story_nodes")

class MajorCampaignInfo(Base):
    __tablename__ = "major_campaign_info"

    id = Column(GUID, primary_key=True, default=uuid.uuid4)
    campaign_id = Column(GUID, ForeignKey("campaigns.id", ondelete="CASCADE"), nullable=False)
    title = Column(String(255), nullable=False)
    category = Column(String(100), default="Setting") # Setting, Global Arc, Faction, Key Lore
    content = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    campaign = relationship("Campaign", back_populates="major_info_nodes")

class SessionLog(Base):
    __tablename__ = "session_logs"

    id = Column(GUID, primary_key=True, default=uuid.uuid4)
    campaign_id = Column(GUID, ForeignKey("campaigns.id", ondelete="CASCADE"), nullable=False)
    session_number = Column(String(100), nullable=False)
    generated_recap = Column(Text, nullable=False)
    detected_intent = Column(JSON, default=dict)
    is_draft = Column(Boolean, default=False)
    audio_file_path = Column(String(500), nullable=True)
    transcription_status = Column(String(50), default="completed")
    transcription_progress = Column(Integer, default=100)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    campaign = relationship("Campaign", back_populates="session_logs")

class CrScalingBaseline(Base):
    __tablename__ = "cr_scaling_baselines"

    cr = Column(String(50), primary_key=True)
    hp_min = Column(Integer, nullable=False)
    hp_max = Column(Integer, nullable=False)
    ac = Column(Integer, nullable=False)
    attack_bonus = Column(Integer, nullable=False)
    prof_bonus = Column(Integer, nullable=False)
    save_dc = Column(Integer, nullable=False)
    dpr_min = Column(Integer, nullable=False)
    dpr_max = Column(Integer, nullable=False)

class AgentDirective(Base):
    __tablename__ = "agent_directives"

    campaign_id = Column(GUID, ForeignKey("campaigns.id", ondelete="CASCADE"), primary_key=True)
    agent_name = Column(String(50), primary_key=True) # coordinator, loremaster, the_smith, the_artist
    system_prompt = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    campaign = relationship("Campaign", back_populates="directives")

class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id = Column(GUID, primary_key=True, default=uuid.uuid4)
    campaign_id = Column(GUID, ForeignKey("campaigns.id", ondelete="CASCADE"), nullable=False)
    agent_name = Column(String(50), nullable=False) # loremaster, the_smith, the_artist
    sender = Column(String(50), nullable=False) # user, agent
    content = Column(Text, nullable=False)
    error_details = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    campaign = relationship("Campaign", back_populates="chat_messages")
    pending_memory_proposals = relationship("PendingMemoryProposal", back_populates="chat_message", cascade="all, delete-orphan")

class PresetDirective(Base):
    __tablename__ = "preset_directives"

    id = Column(GUID, primary_key=True, default=uuid.uuid4)
    campaign_id = Column(GUID, ForeignKey("campaigns.id", ondelete="CASCADE"), nullable=True)
    agent_name = Column(String(50), nullable=False)
    title = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    content = Column(Text, nullable=False)
    system_tag = Column(String(100), default="Any")
    created_at = Column(DateTime(timezone=True), server_default=func.now())

class PendingMemoryProposal(Base):
    __tablename__ = "pending_memory_proposals"

    id = Column(GUID, primary_key=True, default=uuid.uuid4)
    campaign_id = Column(GUID, ForeignKey("campaigns.id", ondelete="CASCADE"), nullable=False)
    chat_message_id = Column(GUID, ForeignKey("chat_messages.id", ondelete="CASCADE"), nullable=True)
    target_section = Column(String(100), nullable=False) # "Major Campaign Information", "NPCs & Monsters", "Campaign Locations", "Party Assets", "Session Recaps"
    target_id = Column(String(100), nullable=True)
    target_name = Column(String(200), nullable=False)
    action = Column(String(50), nullable=False) # "create", "update", "status_change", "delete"
    proposed_content = Column(Text, nullable=False)
    summary = Column(Text, nullable=True)
    status = Column(String(50), default="pending") # "pending", "approved", "rejected"
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    campaign = relationship("Campaign", back_populates="pending_memory_proposals")
    chat_message = relationship("ChatMessage", back_populates="pending_memory_proposals")

class DirectiveBadge(Base):
    __tablename__ = "directive_badges"

    id = Column(GUID, primary_key=True, default=uuid.uuid4)
    campaign_id = Column(GUID, ForeignKey("campaigns.id", ondelete="CASCADE"), nullable=True)
    agent_name = Column(String(50), nullable=False) # "loremaster", "the_smith", "the_artist"
    category = Column(String(50), nullable=False)   # "core", "ruleset_preset", "custom"
    title = Column(String(255), nullable=False)
    system_tag = Column(String(100), default="Universal")
    conflict_group = Column(String(100), nullable=True) # e.g. "loot_policy", "ruleset_engine", "art_style"
    content = Column(Text, nullable=False)
    default_content = Column(Text, nullable=True)
    is_active = Column(Boolean, default=False)
    sort_order = Column(Integer, default=0)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    campaign = relationship("Campaign", back_populates="directive_badges")
 
class CampaignRulebook(Base):
    __tablename__ = "campaign_rulebooks"

    id = Column(GUID, primary_key=True, default=uuid.uuid4)
    campaign_id = Column(GUID, ForeignKey("campaigns.id", ondelete="CASCADE"), nullable=False)
    title = Column(String(255), nullable=False)
    system = Column(String(100), default="Universal")
    content = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    campaign = relationship("Campaign", back_populates="rulebooks")

class RulebookSection(Base):
    __tablename__ = "rulebook_sections"

    id = Column(GUID, primary_key=True, default=uuid.uuid4)
    campaign_id = Column(GUID, ForeignKey("campaigns.id", ondelete="CASCADE"), nullable=False, index=True)
    rulebook_title = Column(String(255), nullable=False, index=True)
    system = Column(String(100), default="D&D 5.5e")
    chapter_title = Column(String(255), nullable=False)
    section_title = Column(String(255), nullable=False)
    content = Column(Text, nullable=False)
    content_html = Column(Text, nullable=True)
    order_index = Column(Integer, default=0)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    campaign = relationship("Campaign", back_populates="rulebook_sections")

class RulebookAsset(Base):
    __tablename__ = "rulebook_assets"

    id = Column(GUID, primary_key=True, default=uuid.uuid4)
    campaign_id = Column(GUID, ForeignKey("campaigns.id", ondelete="CASCADE"), nullable=False, index=True)
    rulebook_title = Column(String(255), nullable=False, index=True)
    asset_hash = Column(String(64), nullable=False, index=True)
    source_url = Column(Text, nullable=True)
    local_path = Column(Text, nullable=False)
    role = Column(String(50), default="spot")
    width = Column(Integer, default=0)
    height = Column(Integer, default=0)
    file_size_bytes = Column(Integer, default=0)
    caption = Column(Text, nullable=True)
    artist_credit = Column(String(255), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    campaign = relationship("Campaign", back_populates="rulebook_assets")

class SessionPrepBoard(Base):
    __tablename__ = "prep_boards"

    id = Column(GUID, primary_key=True, default=uuid.uuid4)
    campaign_id = Column(GUID, ForeignKey("campaigns.id", ondelete="CASCADE"), nullable=False, index=True)
    title = Column(String(255), nullable=False)
    notes = Column(Text, nullable=True)
    cards = Column(JSON, default=list)
    compiled_one_pager = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    campaign = relationship("Campaign", back_populates="prep_boards")

class VttAsset(Base):
    __tablename__ = "vtt_assets"

    id = Column(GUID, primary_key=True, default=uuid.uuid4)
    campaign_id = Column(GUID, ForeignKey("campaigns.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(255), nullable=False)
    asset_type = Column(String(50), nullable=False, default="map_object") # "map_object", "trap", "loot_item", "aoe_marker"
    description = Column(Text, nullable=True)
    image_url = Column(Text, nullable=True)
    token_url = Column(Text, nullable=True)
    local_image_url = Column(Text, nullable=True)
    local_token_url = Column(Text, nullable=True)
    cloud_image_url = Column(Text, nullable=True)
    cloud_token_url = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    campaign = relationship("Campaign", back_populates="vtt_assets")

class BattleMap(Base):
    __tablename__ = "battle_maps"

    id = Column(GUID, primary_key=True, default=uuid.uuid4)
    campaign_id = Column(GUID, ForeignKey("campaigns.id", ondelete="CASCADE"), nullable=False, index=True)
    prep_card_id = Column(String(100), nullable=True) # Linked prep card ID or name
    name = Column(String(255), nullable=False)
    grid_width = Column(Integer, nullable=False, default=32)
    grid_height = Column(Integer, nullable=False, default=32)
    grid_cell_size = Column(Integer, nullable=False, default=70) # Target VTT pixel pitch per 5ft cell
    art_style = Column(String(50), nullable=False, default="inked_watercolor") # inked_watercolor, cell_shaded, architectural_floorplan, gritty_dark_fantasy
    scene_prompt = Column(Text, nullable=True)
    read_aloud_text = Column(Text, nullable=True)
    palette_tags = Column(JSON, default=dict) # {"slot_1": {"hex": "#8B8589", "label": "Stone Floor"}, ...}
    stamps_data = Column(JSON, default=list) # [{"type": "door", "x": 10, "y": 5, "size": 1}, ...]
    layers_json = Column(JSON, default=dict) # Vector wall segments, doors, light positions for UVTT
    sketch_data_url = Column(Text, nullable=True) # Base64 clean blueprint with black contours
    image_url = Column(Text, nullable=True) # Selected final WebP image URL
    thumbnail_url = Column(Text, nullable=True) # 256px thumbnail
    batch_job_id = Column(String(255), nullable=True)
    batch_status = Column(String(50), default="none") # none, queued, completed, failed
    candidate_images = Column(JSON, default=list) # List of candidate image URLs from 2x2 generation
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    campaign = relationship("Campaign", back_populates="battle_maps")
