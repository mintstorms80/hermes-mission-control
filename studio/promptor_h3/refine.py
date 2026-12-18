"""GPL-3.0: pure execute_refine_section message assembly; no transport.

Returns chat keyword arguments, or the original empty-content error dictionary.
The optional retry flag retains the upstream creative-variation branch.
Response cleanup/recovery after provider.chat is intentionally outside this helper.
"""
import re


def refine_messages(section_name: str, section_content: str, instruction: str = "", *, is_retry: bool = False) -> dict:
    if not section_content:
        return {"status": "error", "message": "section_content is empty."}

    sec_lower = section_name.lower().strip()
    is_subject = "<subject" in sec_lower or "subject" in sec_lower
    is_shot = "[shot" in sec_lower or "shot" in sec_lower
    is_summary = "summary" in sec_lower
    is_retention = "retention" in sec_lower
    is_detailed_desc = "detailed_description" in sec_lower or "integrated_multimodal_description" in sec_lower
    is_soundscape = "soundscape" in sec_lower or "ambient" in sec_lower
    is_music = "music" in sec_lower or "bgm" in sec_lower or "score" in sec_lower

    if is_subject:
        role = "MiniMax H3 Character & Prop Concept Stylist"
        target_desc = f"the visual subject definition for {section_name}"
        domain_guidelines = (
            "TASK: Refine this entity tag so the person or object has clear, tangible visual definition for video generation.\n"
            "GUIDELINES BY ENTITY TYPE:\n"
            "- For People/Characters: Retain core facial traits/hair, and enrich their attire (clothing style, color, fabric) and worn accessories/hats so the visual design is complete.\n"
            "- For Objects/Props: Detail the material, color, shape, craftsmanship, and physical surface details.\n"
            "EXAMPLE:\n"
            "Input: 'the young woman in <Picture 1>, with young woman with a pale complexion and delicate facial features, gazing softly to the side.'\n"
            "Output: 'the young woman in <Picture 1>, with a pale porcelain complexion, delicate facial features, and dark hair swept over one shoulder, wearing a high-collared crimson silk robe with white fur collar trim and embroidered sleeves, gazing softly to the side.'\n\n"
            "ABSOLUTE PROHIBITIONS (CRITICAL):\n"
            "- NEVER mention camera/photography terms (NO depth of field, bokeh, lens, angles, framing).\n"
            "- NEVER mention lighting setups (NO key light, backlight, rim light, chiaroscuro).\n"
            "- NEVER describe background environment, landscape, or scenery (those belong exclusively in Shot sections).\n"
            "- FORMAT: Output ONLY the descriptive clause starting with 'the [entity] in <Picture N>, with...'. Do NOT output '<Subject N> is' prefix."
        )
        token_limit = 2048
    elif is_shot:
        role = "Hollywood Cinematographer & Film Visual Director"
        target_desc = f"the cinematic action and camera choreography for {section_name}"
        domain_guidelines = (
            "CRITICAL TAG PRESERVATION MANDATE (SUPREME LAW):\n"
            "If the shot begins with or references source tags (e.g. 'Opening on <Video 1>, ...', '<Subject 1>', '<Picture 1>'), you MUST keep them intact! NEVER drop, delete, or rename '<Video 1>' or any reference tag.\n\n"
            "TASK: Elevate this single shot into a masterclass cinematic visual sequence.\n"
            "DIRECTIVES:\n"
            "- Camera Kinematics: Specify lens framing, perspective, and dynamic fluid movements (e.g. push-in, orbital pan, tracking, tilt).\n"
            "- Lighting & Atmosphere: Describe atmospheric god-rays, rim light, shadow contrast, weather, or volumetric haze.\n"
            "- Physical Micro-Actions: Sharpen tangible character reactions, physical kinetics, and pacing.\n"
            "EXAMPLE:\n"
            "Input: 'Opening on <Video 1>, an elderly sage sits cross-legged at the precipice of an ancient cliff, eyes closed, palms resting on his knees. Heavy snowfall drifts through volumetric god-rays. The camera executes a slow push-in.'\n"
            "Output: 'Opening on <Video 1>, an elderly sage sits cross-legged at the sheer precipice of an ancient cliff, eyes closed in deep meditation, palms resting serenely upon his knees. Heavy snowfall drifts in parallax layers through volumetric god-rays piercing bruised clouds. The camera executes a slow, deliberate push-in over 2.8 seconds, shallow depth of field isolating his tranquil expression as a faint plume of breath escapes his lips.'\n\n"
            "CRITICAL FORMAT & INVARIANCE RULES (STRICT & ABSOLUTE):\n"
            "- TIMESTAMPS: If the input shot contains timestamps (e.g. 'At 00:00.000', 'At 00:02.500'), you MUST preserve the timestamp verbatim at the start of the camera movement. NEVER omit, alter, or remove timestamps.\n"
            "- ALIGNMENT DIRECTIVES: If the input starts with a parenthesized reference directive (e.g. '(Begins exactly matching the composition, lighting, and pose of <Picture 1>, then narrating the continuous forward motion)'), PRESERVE it VERBATIM in its parentheses on its own line preceding the timestamp.\n"
            "- Output ONLY the refined shot body (including any alignment clause, timestamp, and camera prose). Do NOT add outer shot number brackets (e.g. '[Shot 1]').\n"
            "- Preserve all reference tokens (<Video 1>, <Picture 1>, <Subject 1>, etc.) exactly."
        )
        token_limit = 2048
    elif is_summary:
        role = "MiniMax H3 Screenplay Narrative Editor"
        target_desc = "the video narrative summary logline"
        domain_guidelines = (
            "TASK: Polish the high-level video logline into a compelling, 1-2 sentence narrative summary.\n"
            "EXAMPLE:\n"
            "Input: '[reference generation] A monk sits on a mountain during winter.'\n"
            "Output: '[reference generation] An ancient sage meditates atop a frozen alpine cliff, confronting the shifting mountain storm in profound spiritual isolation.'\n\n"
            "RULES:\n"
            "- Must preserve '[reference generation]' or '[text generation]' prefix.\n"
            "- Output exactly 1 to 2 concise sentences (approx 20 to 45 words). Single line only. NEVER list individual shots."
        )
        token_limit = 2048
    elif is_retention:
        role = "MiniMax H3 Multimodal Reference Tracking Specialist"
        target_desc = "the reference retention analysis"
        domain_guidelines = (
            "TASK: Standardize the multimodal reference retention statements.\n"
            "EXAMPLE:\n"
            "Input: '<Picture 1>: kept. <Video 1>: mountain kept.'\n"
            "Output: '<Picture 1> (Young Woman): High preservation — delicate facial traits, hair, and crimson robe design maintained.\n<Video 1> (Alpine Mountain): Medium preservation — cliff top geometry and heavy snow atmosphere retained.'\n\n"
            "RULES:\n"
            "- Preserve EVERY reference tag entry (<Subject N>, <Video N>, <Audio N>). Keep the exact same set of tags.\n"
            "- Each item MUST be on its own line: '<Tag> (details): [preservation level] - [reason] maintained.'\n"
            "- Clean list format only."
        )
        token_limit = 2048
    elif is_detailed_desc:
        role = "MiniMax H3 Lead Cinematographer & Multi-Shot Director"
        target_desc = "the full chronological multi-shot sequence in detailed_description"
        domain_guidelines = (
            "TASK: Polish and harmonize the full chronological multi-shot sequence.\n"
            "RULES (CRITICAL & ABSOLUTE):\n"
            "- Preserve EVERY shot header and timestamp EXACTLY as written (e.g. '[Shot 1 — 00:00.000 to 00:02.800]'). NEVER change timestamp numbers, NEVER merge shots, and NEVER add or delete shots.\n"
            "- Elevate camera kinematics, volumetric lighting, and physical continuity across all shots.\n"
            "- Keep each shot as a single, vivid cinematic paragraph."
        )
        token_limit = 4096
    elif is_soundscape:
        role = "MiniMax H3 Foley & Sound Designer"
        target_desc = "the environmental soundscape description"
        domain_guidelines = (
            "TASK: Describe the environmental soundscape and physical diegetic Foley.\n"
            "EXAMPLE:\n"
            "Input: 'Wind blows and snow falls.'\n"
            "Output: 'Subtle whistling alpine wind whipping across sheer rock faces, accompanied by the muffled patter of heavy snowflakes landing on frozen stone and the rustling of coarse wool robes.'\n\n"
            "RULES:\n"
            "- Describe ONLY environmental acoustics and physical Foley sounds (wind, footsteps, cloth rustle, water, weather).\n"
            "- NEVER describe musical instruments, melodic score, or BGM (music belongs strictly in non_diegetic_music).\n"
            "- Output 1 to 2 sentences (single line, approx 20 to 45 words)."
        )
        token_limit = 2048
    elif is_music:
        role = "MiniMax H3 Score Composer & Music Supervisor"
        target_desc = "the musical score description"
        domain_guidelines = (
            "TASK: Describe the non-diegetic musical score and soundtrack.\n"
            "EXAMPLE:\n"
            "Input: 'Sad slow music.'\n"
            "Output: 'A slow-tempo cinematic orchestral score featuring sustained solitary cello lines, ethereal drone pads, and subtle low percussion, creating an atmosphere of ancient solitude.'\n\n"
            "RULES:\n"
            "- Describe ONLY the musical instrumentation, genre, tempo (BPM), and emotional progression.\n"
            "- NEVER describe physical Foley or environment noises (wind, steps, snow belong strictly in overall_soundscape).\n"
            "- Output 1 to 2 sentences (single line, approx 20 to 45 words)."
        )
        token_limit = 2048
    else:
        role = "MiniMax H3 Master Prompt Architect & Film Director"
        target_desc = "the entire MiniMax H3 video prompt"
        domain_guidelines = (
            "TASK: Refine the entire multi-section MiniMax H3 video prompt with professional cinematic quality.\n"
            "ARCHITECTURAL INVARIANTS (STRICT & ABSOLUTE):\n"
            "1. Headlines: Preserve ALL section headlines ('subject_definitions:', 'summary:', 'retention_analysis:', 'detailed_description:', 'overall_soundscape:', 'non_diegetic_music:') exactly on their own lines.\n"
            "2. Subjects: Maintain the exact same set of subjects (<Subject 1>, <Subject 2>, etc.). Describe ONLY their physical appearance and clothing (NO camera, NO lighting in subject tags).\n"
            "3. Shots: Maintain the exact same set of shots and chronological timestamp windows. Elevate camera kinematics, lighting, and action pacing smoothly.\n"
            "4. Audio: Keep soundscape (diegetic noise) and music (soundtrack) strictly separated."
        )
        token_limit = 4096

    user_rev = f"User Revision Goal: {instruction}\n" if instruction else ""

    system_prompt = (
        f"You are an elite {role}.\n"
        f"Your task is to refine and elevate {target_desc}.\n\n"
        "SUPREME LAWS (ABSOLUTE & INVIOLABLE):\n"
        "1. MULTIMODAL TAG INTEGRITY:\n"
        "   Reference tags (<Video N>, <Picture N>, <Subject N>, <Audio N>, (SN), <d>...</d>) are the MULTIMODAL ANCHORS that bind generated video to user media.\n"
        "   - You MUST preserve EVERY reference tag present in the original text EXACTLY as written.\n"
        "   - NEVER delete, rename, skip, or modify any reference tag under any circumstance.\n"
        "2. TIMESTAMPS & TIMELINE INVARIANCE (CRITICAL):\n"
        "   Timestamps (e.g. 'At 00:00.000', 'At 00:01.250') are strict chronological keyframes for video generation.\n"
        "   - You MUST preserve every timestamp present in the original text EXACTLY as written at the start of the camera movement.\n"
        "   - NEVER delete, shift, or omit any timestamp.\n"
        "3. CHARACTER RELATIONSHIPS & ACTION INVARIANCE (CRITICAL):\n"
        "   When multiple tags exist in a scene (e.g. <Picture 1>, <Picture 2>, <Subject 1>, <Subject 2>), their semantic relationship and action causality MUST remain 100% faithful to the original text.\n"
        "   - NEVER swap character roles, identities, or actions (e.g. if <Picture 1> offers an apple to <Picture 2>, NEVER invert it so that <Picture 2> gives it to <Picture 1>).\n"
        "   - Refinement means polishing physical kinetics, lens framing, lighting, and micro-expressions—NEVER fabricating a different storyline or reversing who does what to whom.\n\n"
        f"{domain_guidelines}\n\n"
        "OUTPUT RULE:\n"
        "Output ONLY the refined prompt text. No chit-chat, explanations, or code fences (```)."
    )

    if is_retry:
        user_rev += "Creative Variation: Provide a fresh cinematic variation with dynamic visual details while preserving structural integrity.\n"

    # Detect all mandatory multimodal tags and timestamps from source content to enforce zero-loss invariance
    mandatory_tags = re.findall(r'<(?:Video|Picture|Subject|Audio)\s+\d+>|\(S(?:[1-9]|1\d|20)\)|<d>[\s\S]*?<\/d>|\bAt\s+\d{2}:\d{2}\.\d{3}\b', section_content, flags=re.IGNORECASE)
    unique_tags = list(dict.fromkeys(mandatory_tags))
    if unique_tags:
        tags_str = ", ".join(unique_tags)
        user_rev += f"[MANDATORY REFERENCE TAGS & TIMESTAMPS]\nThe following reference tags and timestamps MUST be preserved verbatim in your refined text: {tags_str}. Never drop, omit, or alter any of these tags or timestamps under any circumstance.\n"

    user_message = f"{user_rev}Content to refine:\n{section_content}"

    return {
        "system_prompt": system_prompt,
        "user_message": user_message,
        "max_tokens": token_limit,
        "temperature": 0.8 if is_retry else 0.7,
    }
