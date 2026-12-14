"""ViolinSense Model Gateway — local GPU models (Qwen2.5-Omni, ACE-Step 1.5) & server-side BYOK."""
from .gateway import ModelGateway, ProviderStatus, get_model_gateway
from .qwen_omni import QwenOmniAdapter
from .ace_step import AceStepAdapter

__all__ = [
    "AceStepAdapter",
    "ModelGateway",
    "ProviderStatus",
    "QwenOmniAdapter",
    "get_model_gateway",
]
