from typing import Optional
from pydantic import BaseModel, Field


class DriveFolderRequest(BaseModel):
    folder_url: str = Field(..., min_length=8, max_length=2048)
    auto_upload: bool = False


class DriveStatusResponse(BaseModel):
    configured: bool
    auth_mode: str  # "service_account" | "oauth_ready" | "oauth_needs_login" | "unconfigured"
    ready_to_upload: bool
    folder_id: Optional[str] = None
    folder_url: Optional[str] = None
    auto_upload: bool = False
    service_account_email: Optional[str] = None
    message: str


class DriveAuthUrlResponse(BaseModel):
    auth_url: str
