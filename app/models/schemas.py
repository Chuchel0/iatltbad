from pydantic import BaseModel, Field
from typing import List, Optional, Dict

class DeckRequest(BaseModel):
    prompt: Optional[str] = ""
    colors: List[str] = Field(default_factory=list)
    include_colorless: bool = True
    format: str = "modern"
    generate_sideboard: bool = False
    custom_rules: Optional[Dict] = None
    commander_name: Optional[str] = None
    oathbreaker_name: Optional[str] = None
    signature_spell_name: Optional[str] = None

class StatusResponse(BaseModel):
    message: str
    new_cards_added: int
