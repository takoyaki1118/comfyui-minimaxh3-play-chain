"""MiniMax H3 Play Chain prompt compiler (ComfyUI-independent).

Design
------
One generation = one 15-second clip. A complete scene is a chain of three
clips generated one at a time:

    Stage 1  introduction / undressing / before insertion
    Stage 2  the main act
    Stage 3  finish / climax / afterglow

The last frame of a finished clip is fed back in as the Frame Ref of the
next stage. This module only builds the prompt text and the reference
numbering; extracting frames and joining clips are outside its scope.

Reference model (kept deliberately small, based on the old "simple" set):
    Character Ref  up to 2 images, becomes <Subject 1>
    Frame Ref      1 image, the opening frame of this clip
                   (for stage 2/3: the last frame of the previous clip)
    Audio Ref      1 clip, voice-timbre reference for <Subject 1> (S1)

With no references at all the compiler emits the base T2VA three-field
format. With any reference it emits the Ref2VA six-section format.
Prompt body is English; Japanese appears only inside <d>[Japanese] ...</d>.
"""
from __future__ import annotations

import hashlib
import json
import random
import re
from dataclasses import dataclass, field
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
LIBRARY_PATH = PACKAGE_DIR / "play_library.json"

MAX_CHAR_IMAGES = 2
STAGES = (1, 2, 3)
STAGE_NAMES = {
    1: "Stage 1 - Introduction",
    2: "Stage 2 - Main Act",
    3: "Stage 3 - Finish",
}
DEFAULT_DURATION = 15.0

# Adult partner descriptors. "from_frame" keeps whatever the frame shows.
PARTNER_TYPES = {
    "from_frame": "the adult man",
    "average": "the average-looking adult man in his early thirties",
    "muscular": "the muscular adult man in his early thirties",
    "slender": "the slender adult man in his late twenties",
    "mature": "the mature adult man in his forties with short graying hair",
    "bearded": "the bearded adult man in his mid-thirties",
}

AUDIO_ROLES = ["reference", "fully_copy", "partially_copy", "weak_reference"]
_AUDIO_DEF = {
    "reference": "{a} is the voice-timbre reference for <Subject 1> (S1)",
    "fully_copy": "{a} is the audio track reused as the voice of <Subject 1> (S1)",
    "partially_copy": "{a} is the audio track partly reused for <Subject 1> (S1)",
    "weak_reference": "{a} is a loose voice reference for <Subject 1> (S1)",
}
_AUDIO_RET = {
    "fully_copy": "{a} is reused 1:1 as the target video's complete final audio track.",
    "partially_copy": "only part of {a} is copied, and other sounds may be added, removed, or replaced after copying.",
    "reference": "the target speaker follows {a}'s voice timbre and measured delivery without copying the original signal.",
    "weak_reference": "only a broad similarity in the vocal category or atmosphere of {a} is retained.",
}

FRAME_ROLES = ["start_frame", "pose_composition", "loose_reference"]
CHAR_RETENTIONS = ["fully_preserved", "partially_preserved", "weak_reference"]


# --------------------------------------------------------------------- refs
@dataclass
class CharRef:
    images: list = field(default_factory=list)
    desc: str = ""
    retention: str = "fully_preserved"
    include_clothing: bool = True
    enabled: bool = True


@dataclass
class FrameRef:
    images: list = field(default_factory=list)
    desc: str = ""
    role: str = "start_frame"  # start_frame | pose_composition | loose_reference
    enabled: bool = True


@dataclass
class AudioRef:
    audios: list = field(default_factory=list)
    desc: str = ""
    role: str = "reference"
    lipsync: bool = True
    enabled: bool = True


@dataclass
class Bundle:
    char: CharRef | None = None
    frame: FrameRef | None = None
    audio: AudioRef | None = None
    errors: list = field(default_factory=list)
    warnings: list = field(default_factory=list)

    @property
    def char_pics(self) -> list[int]:
        if not self.char:
            return []
        return list(range(1, len(self.char.images[:MAX_CHAR_IMAGES]) + 1))

    @property
    def frame_pic(self) -> int:
        return len(self.char_pics) + 1 if self.frame and self.frame.images else 0

    @property
    def has_refs(self) -> bool:
        return bool(self.char or self.frame or self.audio)

    def pins(self) -> dict:
        """pin name -> (media, label). Order = <Picture N> numbering order."""
        out = {}
        for n in self.char_pics:
            out[f"character_{n}"] = (self.char.images[n - 1], f"<Picture {n}>")
        if self.frame_pic:
            out["frame"] = (self.frame.images[0], f"<Picture {self.frame_pic}>")
        if self.audio and self.audio.audios:
            out["audio"] = (self.audio.audios[0], "<Audio 1>")
        return out

    def status(self) -> str:
        refs = ", ".join(f"{k}->{v[1]}" for k, v in self.pins().items()) or "no refs (T2VA)"
        if self.errors:
            return "ERROR: " + " / ".join(self.errors) + " | " + refs
        if self.warnings:
            return "WARN: " + " / ".join(self.warnings) + " | " + refs
        return "OK " + refs


def make_bundle(char=None, frame=None, audio=None, stage=1) -> Bundle:
    char, frame, audio = [r if r is not None and r.enabled else None
                          for r in (char, frame, audio)]
    b = Bundle(char, frame, audio)
    if char and not char.images:
        b.errors.append("character: 画像がありません")
    if char and len(char.images) > MAX_CHAR_IMAGES:
        b.errors.append(f"character: 画像は{MAX_CHAR_IMAGES}枚までです")
    if char and char.retention not in CHAR_RETENTIONS:
        b.errors.append(f"不明な character retention: {char.retention}")
    if frame and not frame.images:
        b.errors.append("frame: 画像がありません")
    if frame and frame.role not in FRAME_ROLES:
        b.errors.append(f"不明な frame role: {frame.role}")
    if frame and len(frame.images) > 1:
        b.warnings.append("frame は先頭の1枚だけ使います")
    if audio and not audio.audios:
        b.errors.append("audio: 音声がありません")
    if audio and audio.role not in AUDIO_ROLES:
        b.errors.append(f"不明な audio role: {audio.role}")
    if audio and not (char or frame):
        b.errors.append("audio には character か frame が必要です")
    if stage in (2, 3) and not frame:
        b.warnings.append(
            f"Stage {stage} に frame 参照がありません。"
            "前クリップの最終フレームを Frame Ref に渡すと連続性が保てます")
    return b


# ------------------------------------------------------------------ library
_LIBRARY_CACHE: dict | None = None


def load_library(path: Path | None = None) -> dict:
    global _LIBRARY_CACHE
    if path is None and _LIBRARY_CACHE is not None:
        return _LIBRARY_CACHE
    data = json.loads((path or LIBRARY_PATH).read_text(encoding="utf-8"))
    validate_library(data)
    if path is None:
        _LIBRARY_CACHE = data
    return data


def validate_library(data: dict) -> None:
    plays = data.get("plays")
    if not isinstance(plays, list) or not plays:
        raise ValueError("play_library.json: plays が空です")
    seen = set()
    for play in plays:
        pid = play.get("id")
        if not pid or pid in seen:
            raise ValueError(f"play_library.json: play id が無いか重複しています: {pid!r}")
        seen.add(pid)
        stages = play.get("stages")
        if not isinstance(stages, list) or len(stages) != 3:
            raise ValueError(f"{pid}: stages は3件必要です")
        for i, st in enumerate(stages, 1):
            for key in ("action", "camera", "soundscape"):
                if not str(st.get(key, "")).strip():
                    raise ValueError(f"{pid} stage{i}: {key} が空です")
            if not st.get("dialogue"):
                raise ValueError(f"{pid} stage{i}: dialogue が空です")


def play_choices(library: dict) -> list[str]:
    return [f"{p['id']} | {p.get('name_ja', p['id'])}" for p in library["plays"]]


def _find_play(library: dict, choice: str) -> dict:
    pid = (choice or "").split("|")[0].strip()
    for play in library["plays"]:
        if play["id"] == pid or play.get("name_ja") == choice:
            return play
    return library["plays"][0]


# ------------------------------------------------------------------ random
def _rng(seed: int, purpose: str) -> random.Random:
    """Independent RNG stream per purpose, so editing one field does not
    reshuffle the others. Same seed + same purpose = same result."""
    digest = hashlib.sha256(f"{seed}:{purpose}".encode()).hexdigest()
    return random.Random(int(digest[:16], 16))


def _split_top_level(text: str) -> list[str]:
    parts, current, depth = [], [], 0
    for c in text:
        if c == "{":
            depth += 1
            current.append(c)
        elif c == "}":
            depth -= 1
            current.append(c)
        elif c == "|" and depth == 0:
            parts.append("".join(current).strip())
            current = []
        else:
            current.append(c)
    if current or parts:
        parts.append("".join(current).strip())
    return parts


def resolve_wildcards(text: str, rng: random.Random) -> str:
    """Resolve {A|B|C} syntax (nested, multiple blocks). Empty options are
    kept, so {a|} can resolve to nothing."""
    if not text:
        return ""

    def parse(s: str) -> str:
        result, i, n = [], 0, len(s)
        while i < n:
            if s[i] == "{":
                depth, j = 1, i + 1
                while j < n and depth > 0:
                    if s[j] == "{":
                        depth += 1
                    elif s[j] == "}":
                        depth -= 1
                    j += 1
                if depth != 0:
                    result.append(s[i])
                    i += 1
                    continue
                options = _split_top_level(s[i + 1:j - 1])
                result.append(parse(rng.choice(options) if options else ""))
                i = j
            else:
                result.append(s[i])
                i += 1
        return "".join(result)

    return parse(text)


# ------------------------------------------------------------------ helpers
def _sentence(text: str) -> str:
    t = (text or "").strip()
    if t and t[-1] not in ".!?。！？":
        t += "."
    return f" {t}" if t else ""


def _clean_dialogue(text: str) -> str:
    text = (text or "").strip()
    m = re.search(r"<d>(.*?)</d>", text, re.S | re.I)
    if m:
        text = m.group(1)
    text = re.sub(r"^\s*\[\s*Japanese\s*\]\s*", "", text, flags=re.I)
    text = re.sub(r"[<>♡♥]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def _dialogue_budget_warning(line: str, duration: float) -> str | None:
    # Practical heuristic: breathy erotic delivery ~3-4.5 morae/sec.
    morae = len(re.sub(r"[\s、。…！？!?]", "", line))
    budget = duration * 4.5
    if morae > budget:
        return (f"セリフが尺に対して長めです（約{morae}モーラ / 目安{budget:.0f}モーラ）。"
                "早口や口パクずれの原因になります")
    return None


_STAGE_CONTINUITY = {
    1: ("This is the first clip of a three-clip sequence. It ends before the main act, "
        "in a clear held pose that the next clip can continue from. Nobody climaxes in this clip."),
    2: ("This is the second clip of a three-clip sequence and continues directly from the "
        "previous clip's final moment. The act is already under way; it builds toward the peak "
        "but nobody climaxes yet. It ends at the point of highest tension, in a clear held pose."),
    3: ("This is the final clip of a three-clip sequence and continues directly from the "
        "previous clip's final moment. The climax happens inside this clip, followed by several "
        "seconds of relaxed afterglow. It ends on a calm, settled composition."),
}

_CONSTRAINTS = (
    "Keep exactly the same two adults, faces, hairstyles, body proportions, room, bedding, "
    "and lighting throughout the clip. No additional people enter the frame. "
    "No subtitles, no on-screen text, no watermark."
)


def _render_ref_sections(b: Bundle, subject_type: str):
    """(defs, rets, summary, style_subject) for the Ref2VA format."""
    c, f, a = b.char, b.frame, b.audio
    cp = ", ".join(f"<Picture {n}>" for n in b.char_pics)
    fp = f"<Picture {b.frame_pic}>" if b.frame_pic else ""
    defs, rets, extra = [], [], []
    tasks = []

    if c:
        tasks.append("reference generation")
        lock = "face, hair, " + ("clothing, " if c.include_clothing else "") + \
               "skin tone, and body proportions"
        rule = {
            "fully_preserved": f"Maintain the exact {lock} of the reference.",
            "partially_preserved": ("Keep the face, hair, skin tone, and body proportions of the "
                                    "reference; clothing and minor details may change as described."),
            "weak_reference": ("The reference suggests only the broad character type and art style; "
                               "facial features, hair, and clothing may differ."),
        }[c.retention]
        img = "image" if len(b.char_pics) == 1 else "images"
        defs.append(f"<Subject 1> is the adult {subject_type} depicted in the character "
                    f"reference {img} ({cp}).{_sentence(c.desc)} {rule}")
        rets.append(f"<Subject 1> (appears in [Shot 1]): {c.retention} - the identity from {cp} "
                    "remains consistent; only expression, pose, clothing state, and movement "
                    "change as described.")
        extra.append(f"The appearance of <Subject 1> is locked to the character reference ({cp}).")
    elif f:
        defs.append(f"<Subject 1> is the adult {subject_type} in {fp}, with the exact face, "
                    f"hair, skin tone, and body proportions of {fp}.{_sentence(f.desc)}")
        rets.append(f"<Subject 1> (appears in [Shot 1]): fully_preserved - her face, hair, "
                    f"skin tone, and body from {fp} remain constant.")

    if f:
        if f.role == "start_frame":
            tasks.append("keyframe completion")
            defs.append(f"{fp} is the first frame of [Shot 1], showing <Subject 1> in the exact "
                        f"pose, framing, composition, and lighting of the image.{_sentence(f.desc) if c else ''}")
            excl = " (excluding subject identity mapping)" if c else ""
            rets.append(f"{fp} ([Shot 1] first frame): fully_preserved - the video opens on the "
                        f"exact composition, pose, framing, and lighting of {fp}{excl}, then "
                        "develops forward continuously from that moment.")
            extra.append(f"The clip opens exactly on {fp} and continues forward from it.")
        elif f.role == "pose_composition":
            if "reference generation" not in tasks:
                tasks.append("reference generation")
            defs.append(f"{fp} is a storyboard reference for [Shot 1], defining its viewpoint, "
                        f"camera angle, framing, subject placement, and pose; the person shown "
                        f"in {fp} is <Subject 1>.{_sentence(f.desc) if c else ''}")
            rets.append(f"{fp} (storyboard reference for [Shot 1]): partially_preserved - only "
                        "the composition, camera angle, pose, and subject placement are followed; "
                        "it is not a first or last frame.")
            extra.append(f"The composition and pose follow {fp}.")
        else:  # loose_reference
            if "reference generation" not in tasks:
                tasks.append("reference generation")
            defs.append(f"{fp} is a loose visual reference for [Shot 1]; it is not a first or "
                        f"last frame.{_sentence(f.desc) if c else ''}")
            rets.append(f"{fp} (loose visual reference for [Shot 1]): weak_reference - only "
                        "broad similarity in style, composition, and atmosphere is retained.")
            extra.append(f"{fp} serves only as a loose guide for style and atmosphere.")

    if a:
        tasks.append("audio reuse" if a.role.endswith("_copy") else "audio reference")
        lip = " The lip movements of <Subject 1> are synchronized to it." if a.lipsync else ""
        defs.append(f"{_AUDIO_DEF[a.role].format(a='<Audio 1>')}.{lip}{_sentence(a.desc)}")
        rets.append(f"<Audio 1>: {a.role} - {_AUDIO_RET[a.role].format(a='<Audio 1>')}")
        extra.append("The voice of <Subject 1> follows <Audio 1>.")

    summary = " ".join([f"[{' + '.join(tasks)}]",
                        "The target video is one continuous shot of <Subject 1> and her adult "
                        "partner in a private bedroom scene."] + extra)
    return "\n".join(defs), "\n".join(rets), summary


# ------------------------------------------------------------------ generate
@dataclass
class PlayRequest:
    stage: int = 1
    play_mode: str = "select"          # select | random
    play_choice: str = ""
    category: str = "all"              # random filter
    partner_mode: str = "select"       # select | random
    partner_type: str = "from_frame"
    dialogue_mode: str = "auto"        # auto | none | custom
    custom_dialogue: str = ""
    custom_action: str = ""
    camera_override: str = ""
    soundscape_override: str = ""
    extra_text: str = ""               # wildcard-capable extra direction
    enable_music: bool = False
    music_text: str = ""
    seed: int = 0
    duration: float = DEFAULT_DURATION
    subject_type: str = "woman"
    style: str = "Live-action, cinematic, soft warm practical lighting, shallow depth of field"


def generate(b: Bundle, req: PlayRequest, library: dict | None = None):
    """Return (prompt, dialogue, status, play_id, stage_name)."""
    if b.errors:
        raise ValueError("H3 Play Chain ERROR: " + " / ".join(b.errors))
    if req.stage not in STAGES:
        raise ValueError(f"stage は1〜3です: {req.stage}")
    library = library or load_library()
    warns = list(b.warnings)

    # --- play selection. Random uses a stage-independent stream so the same
    # seed picks the same play for stage 1/2/3 of one chain.
    if req.play_mode == "random":
        pool = [p for p in library["plays"]
                if req.category == "all" or p.get("category") == req.category]
        if not pool:
            pool = library["plays"]
            warns.append(f"カテゴリ {req.category} にプレイが無いため全件から抽選")
        play = _rng(req.seed, "play").choice(pool)
    else:
        play = _find_play(library, req.play_choice)
    stage_data = play["stages"][req.stage - 1]

    # --- partner
    if req.partner_mode == "random":
        partner_key = _rng(req.seed, "partner").choice(list(PARTNER_TYPES))
    else:
        partner_key = req.partner_type if req.partner_type in PARTNER_TYPES else "from_frame"
    partner = PARTNER_TYPES[partner_key]

    subject = "<Subject 1>" if b.has_refs else f"the adult {req.subject_type} in her late twenties"

    def fill(text: str) -> str:
        return (text.replace("{subject}", subject)
                    .replace("{partner}", partner)
                    .replace("{Subject}", subject))

    # --- action / camera / soundscape (custom overrides win)
    action = fill(req.custom_action.strip() or stage_data["action"])
    action = resolve_wildcards(action, _rng(req.seed, f"action:{play['id']}:{req.stage}"))
    camera = (req.camera_override.strip() or stage_data["camera"]).rstrip(".")
    soundscape = req.soundscape_override.strip() or stage_data["soundscape"]
    extra = resolve_wildcards(req.extra_text.strip(), _rng(req.seed, "extra"))

    # --- dialogue
    dialogue = ""
    partner_dialogue = ""
    if req.dialogue_mode == "custom":
        dialogue = _clean_dialogue(resolve_wildcards(
            req.custom_dialogue, _rng(req.seed, "dialogue-custom")))
    elif req.dialogue_mode == "auto":
        variants = stage_data["dialogue"]
        dialogue = _clean_dialogue(_rng(
            req.seed, f"dialogue:{play['id']}:{req.stage}").choice(variants))
        p_variants = stage_data.get("partner_dialogue") or []
        if p_variants:
            partner_dialogue = _clean_dialogue(_rng(
                req.seed, f"partner-dialogue:{play['id']}:{req.stage}").choice(p_variants))
    for line in (dialogue, partner_dialogue):
        if line:
            w = _dialogue_budget_warning(line, req.duration)
            if w:
                warns.append(w)

    delivery = stage_data.get("delivery", "breathy and trembling")
    shot_body = f"[Shot 1] {action}"
    if dialogue:
        shot_body += (f"\n  {subject} (S1), {delivery}, says: "
                      f"<d>[Japanese] {dialogue}</d>")
    if partner_dialogue:
        shot_body += (f"\n  {partner.capitalize()} (S2), in a low breathless voice, says: "
                      f"<d>[Japanese] {partner_dialogue}</d>")
    shot_body += f"\n  {_STAGE_CONTINUITY[req.stage]}"
    if extra:
        shot_body += f"\n  {extra.rstrip('.')}."
    shot_body += f"\n  {_CONSTRAINTS}"

    music = req.music_text.strip() if (req.enable_music and req.music_text.strip()) else "N/A"
    style_line = f"The target video is in a {req.style} style, filmed as one continuous shot. " \
                 f"{camera}."

    if b.has_refs:
        defs, rets, summary = _render_ref_sections(b, req.subject_type)
        prompt = f"""subject_definitions:
{defs}

summary: {summary}

retention_analysis:
{rets}

detailed_description:
{style_line}
{shot_body}

overall_soundscape: {soundscape}
non_diegetic_music: {music}"""
    else:
        prompt = f"""integrated_multimodal_description: {style_line}
{shot_body}

overall_soundscape: {soundscape}
non_diegetic_music: {music}"""

    prompt = re.sub(r"\n{3,}", "\n\n", prompt).strip()
    dialogue_out = "\n".join(
        x for x in (f"[Japanese] {dialogue}" if dialogue else "",
                    f"[Japanese] {partner_dialogue}" if partner_dialogue else "") if x)
    refs = ", ".join(f"{k}->{v[1]}" for k, v in b.pins().items()) or "no refs (T2VA)"
    head = (f"[play] {play['id']} | {STAGE_NAMES[req.stage]} | {req.duration:.0f}s | "
            f"partner={partner_key} | {refs}")
    status = f"WARN {head} | " + " / ".join(warns) if warns else f"OK {head}"
    return prompt, dialogue_out, status, play["id"], STAGE_NAMES[req.stage]
