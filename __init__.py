"""comfyui-minimaxh3-play-chain

MiniMax H3 prompt + reference media for a three-clip chain:
stage 1 introduction, stage 2 main act, stage 3 finish (15s each).
"""
from .nodes import (
    H3PlayAudioRef,
    H3PlayChain,
    H3PlayChainExtension,
    H3PlayCharacterRef,
    H3PlayFrameRef,
    comfy_entrypoint,
)

NODE_CLASS_MAPPINGS = {
    "H3PlayCharacterRef": H3PlayCharacterRef,
    "H3PlayFrameRef": H3PlayFrameRef,
    "H3PlayAudioRef": H3PlayAudioRef,
    "H3PlayChain": H3PlayChain,
}
NODE_DISPLAY_NAME_MAPPINGS = {
    "H3PlayCharacterRef": "H3 Play Character Ref",
    "H3PlayFrameRef": "H3 Play Frame Ref",
    "H3PlayAudioRef": "H3 Play Audio Ref",
    "H3PlayChain": "H3 Play Chain (15s x 3 stages)",
}

__all__ = ["comfy_entrypoint", "H3PlayChainExtension",
           "NODE_CLASS_MAPPINGS", "NODE_DISPLAY_NAME_MAPPINGS"]
