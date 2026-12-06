from pydantic import BaseModel, Field
from typing import List, Dict, Any, Optional

class TranscriptRequest(BaseModel):
    transcript: str = Field(..., description="Raw text or transcript payload from the session.")
    session_number: Optional[str] = Field("1", description="The session index number.")
    campaign_id: Optional[str] = Field(None, description="The UUID of the campaign. Defaults to the active campaign if omitted.")

class CampaignSchema(BaseModel):
    name: str
    party_level: str
    active_ruleset: str

class AssetSchema(BaseModel):
    asset_type: str
    target_subject: str
    image_prompt: str
    s3_path_code_block: str

class SmithValidationSchema(BaseModel):
    valid: bool
    errors: List[str]
    warnings: List[str]
    player_variance_table: str

class TranscriptResponse(BaseModel):
    success: bool
    message: str
    campaign: CampaignSchema
    loremaster_recap: str
    smith_validation: SmithValidationSchema
    artist_assets: List[AssetSchema]


class PlayerImportEntry(BaseModel):
    character_name: str = Field(..., min_length=1, max_length=255)
    race: Optional[str] = ""
    class_level: str = Field("Level 1", max_length=255)
    subclasses: Optional[str] = ""
    discord_handle: Optional[str] = ""
    gold: float = 0.0
    inventory: List[str] = Field(default_factory=list)
    dossier_notes: Optional[str] = ""


class PlayerImportBatchRequest(BaseModel):
    players: List[PlayerImportEntry] = Field(..., min_length=1)
    update_existing: bool = True
