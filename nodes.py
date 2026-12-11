"""H3 Play Chain - ComfyUI nodes (V3 schema).

Four nodes, deliberately small:
  H3PlayCharacterRef  character reference (preset folder or wired images)
  H3PlayFrameRef      opening frame of this clip
                      (stage 2/3: last frame of the previous clip)
  H3PlayAudioRef      voice-timbre reference
  H3PlayChain         play + stage selection -> prompt + media pins

One generation is one ~15s clip. A scene is three clips chained by hand:
stage 1 introduction, stage 2 main act, stage 3 finish. Extracting the
last frame and joining clips are outside this package.
"""
from __future__ import annotations

import numpy as np
import torch
from PIL import Image, ImageOps
from typing_extensions import override

from comfy_api.latest import ComfyExtension, io

from . import compiler as C
from . import refstore

CharType = io.Custom("H3PC_CHAR_REF")
FrameType = io.Custom("H3PC_FRAME_REF")
AudioType = io.Custom("H3PC_AUDIO_REF")

CATEGORY = "prompt/minimax_h3_play_chain"


def _load_image_tensor(path) -> torch.Tensor:
    img = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
    arr = np.array(img).astype(np.float32) / 255.0
    return torch.from_numpy(arr)[None,]


class H3PlayCharacterRef(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="H3PlayCharacterRef",
            display_name="H3 Play Character Ref",
            category=CATEGORY,
            description="キャラクター参照。refs/characters/<名前>/ のプリセットか、直接つないだ画像を使う。",
            inputs=[
                io.Combo.Input("preset", options=refstore.character_presets(),
                               default=refstore.NONE,
                               tooltip="refs/characters/ 内のプリセットフォルダ"),
                io.Image.Input("image_1", optional=True,
                               tooltip="直接つなぐ場合の1枚目（プリセットより優先）"),
                io.Image.Input("image_2", optional=True,
                               tooltip="2枚目（別アングル等、任意）"),
                io.String.Input("desc", multiline=True, default="",
                                tooltip="外見の補足説明（英語）。空ならプリセットの ref.json を使用"),
                io.Combo.Input("retention", options=C.CHAR_RETENTIONS,
                               default="fully_preserved"),
                io.Boolean.Input("include_clothing", default=True,
                                 tooltip="衣装も固定するか。脱衣工程がある場合はオフ推奨"),
                io.Boolean.Input("enabled", default=True),
            ],
            outputs=[CharType.Output("character_ref")],
        )

    @classmethod
    def execute(cls, preset, image_1=None, image_2=None, desc="",
                retention="fully_preserved", include_clothing=True, enabled=True):
        images = [im for im in (image_1, image_2) if im is not None]
        meta = {}
        if not images:
            paths, meta = refstore.load_character_preset(preset)
            images = [_load_image_tensor(p) for p in paths]
        ref = C.CharRef(
            images=images,
            desc=desc.strip() or str(meta.get("desc", "")),
            retention=retention,
            include_clothing=include_clothing,
            enabled=enabled,
        )
        return io.NodeOutput(ref)


class H3PlayFrameRef(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="H3PlayFrameRef",
            display_name="H3 Play Frame Ref",
            category=CATEGORY,
            description="このクリップの開始フレーム。Stage 2/3 では前クリップの最終フレームを渡す。",
            inputs=[
                io.Image.Input("image",
                               tooltip="開始フレーム画像（Stage 2/3 は前クリップの最終フレーム）"),
                io.Combo.Input("role", options=C.FRAME_ROLES, default="start_frame",
                               tooltip="start_frame=冒頭フレームそのもの / pose_composition=構図・ポーズ参照 / loose_reference=雰囲気のみ"),
                io.String.Input("desc", multiline=True, default="",
                                tooltip="フレーム内容の補足（英語、任意）"),
                io.Boolean.Input("enabled", default=True),
            ],
            outputs=[FrameType.Output("frame_ref")],
        )

    @classmethod
    def execute(cls, image, role="start_frame", desc="", enabled=True):
        return io.NodeOutput(C.FrameRef(images=[image], desc=desc,
                                        role=role, enabled=enabled))


class H3PlayAudioRef(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="H3PlayAudioRef",
            display_name="H3 Play Audio Ref",
            category=CATEGORY,
            description="声質参照。character か frame のどちらかと併用する。",
            inputs=[
                io.Audio.Input("audio", tooltip="声質の参照音声"),
                io.Combo.Input("role", options=C.AUDIO_ROLES, default="reference"),
                io.Boolean.Input("lipsync", default=True),
                io.String.Input("desc", multiline=True, default="",
                                tooltip="声の補足説明（英語、任意）"),
                io.Boolean.Input("enabled", default=True),
            ],
            outputs=[AudioType.Output("audio_ref")],
        )

    @classmethod
    def execute(cls, audio, role="reference", lipsync=True, desc="", enabled=True):
        return io.NodeOutput(C.AudioRef(audios=[audio], desc=desc, role=role,
                                        lipsync=lipsync, enabled=enabled))


class H3PlayChain(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        library = C.load_library()
        categories = ["all"] + sorted({p.get("category", "") for p in library["plays"]} - {""})
        return io.Schema(
            node_id="H3PlayChain",
            display_name="H3 Play Chain (15s x 3 stages)",
            category=CATEGORY,
            description=("MiniMax H3用プロンプトと参照メディアを出力する。"
                         "1生成=約15秒・1ショット、Stage 1導入/2行為中/3フィニッシュを"
                         "最終フレーム受け渡しでつなぐ。参照なしならT2VA形式。"),
            inputs=[
                CharType.Input("character_ref", optional=True),
                FrameType.Input("frame_ref", optional=True),
                AudioType.Input("audio_ref", optional=True),
                io.Combo.Input("stage", options=[C.STAGE_NAMES[s] for s in C.STAGES],
                               default=C.STAGE_NAMES[1],
                               tooltip="1=導入・脱衣・挿入前 / 2=行為中 / 3=フィニッシュ"),
                io.Combo.Input("play_mode", options=["select", "random"], default="select"),
                io.Combo.Input("play", options=C.play_choices(library),
                               tooltip="play_mode=select のときに使う"),
                io.Combo.Input("category", options=categories, default="all",
                               tooltip="play_mode=random のときの抽選カテゴリ"),
                io.Combo.Input("partner_mode", options=["select", "random"], default="select"),
                io.Combo.Input("partner_type", options=list(C.PARTNER_TYPES),
                               default="from_frame",
                               tooltip="from_frame=フレームの男性そのまま／指定なし"),
                io.Combo.Input("dialogue_mode", options=["auto", "none", "custom"],
                               default="auto"),
                io.String.Input("custom_dialogue", multiline=True, default="",
                                dynamic_prompts=False,
                                tooltip="dialogue_mode=custom の日本語セリフ。{A|B} 可"),
                io.String.Input("custom_action", multiline=True, default="",
                                dynamic_prompts=False,
                                tooltip="空でなければプレイの action を置き換える（英語、{subject}/{partner}/{A|B} 可）"),
                io.String.Input("camera_override", default="", dynamic_prompts=False,
                                tooltip="空でなければカメラ指定を置き換える（英語の文）"),
                io.String.Input("soundscape_override", multiline=True, default="",
                                dynamic_prompts=False),
                io.String.Input("extra_text", multiline=True, default="",
                                dynamic_prompts=False,
                                tooltip="追加の演出指示（英語、{A|B|C} ワイルドカード可）"),
                io.Boolean.Input("enable_music", default=False),
                io.String.Input("music_text", default="", dynamic_prompts=False),
                io.Float.Input("duration", default=C.DEFAULT_DURATION, min=4.0, max=15.0,
                               step=1.0, tooltip="このクリップの尺（秒）。基本15"),
                io.Int.Input("seed", default=0, min=0, max=0xFFFFFFFFFFFFFFFF,
                             tooltip="同じseedなら同じプレイ抽選・セリフ・ワイルドカードを再現"),
                io.String.Input("subject_type", default="woman",
                                tooltip="参照なし時の主人公表現（adult woman 等）"),
                io.String.Input("style", multiline=True,
                                default="Live-action, cinematic, soft warm practical lighting, shallow depth of field"),
            ],
            outputs=[
                io.String.Output("prompt", tooltip="MiniMax H3へ渡す完成プロンプト"),
                io.String.Output("dialogue", tooltip="このクリップのセリフ（確認用）"),
                io.String.Output("status", tooltip="プレイ/Stage/参照対応と警告"),
                io.String.Output("play_id"),
                io.String.Output("stage_name"),
                io.Image.Output("character_1", tooltip="<Picture 1>（キャラ参照1枚目）"),
                io.Image.Output("character_2", tooltip="<Picture 2>（キャラ参照2枚目、あれば）"),
                io.Image.Output("frame_image", tooltip="フレーム参照（採番は status 参照）"),
                io.Audio.Output("audio", tooltip="<Audio 1>（あれば）"),
            ],
        )

    @classmethod
    def execute(cls, character_ref=None, frame_ref=None, audio_ref=None,
                stage=C.STAGE_NAMES[1], play_mode="select", play="",
                category="all", partner_mode="select", partner_type="from_frame",
                dialogue_mode="auto", custom_dialogue="", custom_action="",
                camera_override="", soundscape_override="", extra_text="",
                enable_music=False, music_text="", duration=C.DEFAULT_DURATION,
                seed=0, subject_type="woman",
                style="Live-action, cinematic, soft warm practical lighting, shallow depth of field"):
        stage_no = int(str(stage).split()[1]) if str(stage).startswith("Stage") else 1
        bundle = C.make_bundle(character_ref, frame_ref, audio_ref, stage=stage_no)
        req = C.PlayRequest(
            stage=stage_no, play_mode=play_mode, play_choice=play, category=category,
            partner_mode=partner_mode, partner_type=partner_type,
            dialogue_mode=dialogue_mode, custom_dialogue=custom_dialogue,
            custom_action=custom_action, camera_override=camera_override,
            soundscape_override=soundscape_override, extra_text=extra_text,
            enable_music=enable_music, music_text=music_text,
            duration=float(duration), seed=int(seed),
            subject_type=subject_type.strip() or "woman", style=style.strip(),
        )
        prompt, dialogue, status, play_id, stage_name = C.generate(bundle, req)
        pins = bundle.pins()
        return io.NodeOutput(
            prompt, dialogue, status, play_id, stage_name,
            pins.get("character_1", (None,))[0],
            pins.get("character_2", (None,))[0],
            pins.get("frame", (None,))[0],
            pins.get("audio", (None,))[0],
        )


class H3PlayChainExtension(ComfyExtension):
    @override
    async def get_node_list(self) -> list[type[io.ComfyNode]]:
        return [H3PlayCharacterRef, H3PlayFrameRef, H3PlayAudioRef, H3PlayChain]


async def comfy_entrypoint() -> H3PlayChainExtension:
    return H3PlayChainExtension()
