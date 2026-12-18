import re
import json

BANNED_SAFETY_PATTERNS = [
    r"\bfire\b", r"\bexplode\b", r"\bshatter\b", r"\bblood\b", r"\bcrack\b",
    r"\bbreak\b", r"\bdanger\b", r"\btoxic\b", r"\bsmoke\b", r"\bpressure\b",
    r"\bогън\b", r"\bвзрив\b", r"\bкръв\b", r"\bчупене\b", r"\bопасност\b"
]

def evaluate_layer_1(md_content: str) -> dict:
    blocking_issues = []

    # 1. Извличане на SUBJECT_ID_EXACT
    subj_match = re.search(r'SUBJECT_ID_EXACT\s*=\s*"([^"]+)"', md_content)
    if not subj_match:
        blocking_issues.append("Липсва SUBJECT_ID_EXACT дефиниция в метаданните.")
        subject_id = None
    else:
        subject_id = subj_match.group(1).strip()
        word_count = len(subject_id.split())
        if not (25 <= word_count <= 40):
            blocking_issues.append(f"SUBJECT_ID_EXACT съдържа {word_count} думи. Изисква се дължина между 25 и 40 думи.")

    # 2. Проверка на PROMPT-овете за 3-те кадъра (Byte-Exact Sync)
    # (регексът търпи ** bold маркери около КАДЪР заглавията —
    # писателят ги добавя, макар шаблонът да не ги предвижда)
    prompts = re.findall(r'▸\s*\*{0,2}КАДЪР \d.*?\nPROMPT:\s*(.*?)\nТЕКСТ:', md_content, re.DOTALL)

    subject_persistence_pass = True
    if len(prompts) != 3:
        blocking_issues.append(f"Намерени са {len(prompts)} кадъра вместо задължителните 3.")
        subject_persistence_pass = False
    elif not subject_id:
        # без дефиниран SUBJECT_ID_EXACT перзистентността
        # не може да се верифицира (не е vacuous true)
        subject_persistence_pass = False
    elif subject_id:
        for idx, p in enumerate(prompts, 1):
            # Премахване на стандартизирания кинематографичен хедър
            clean_p = re.sub(r'^Cinematic,\s*35mm lens,\s*f/2\.8,\s*', '', p.strip())
            if not clean_p.startswith(subject_id):
                blocking_issues.append(f"Кадър {idx}: PROMPT не започва с буквалния SUBJECT_ID_EXACT низ.")
                subject_persistence_pass = False

    # 3. Safety Lexicon Scan (Vertex AI Guard)
    found_banned = []
    for pattern in BANNED_SAFETY_PATTERNS:
        if re.search(pattern, md_content, re.IGNORECASE):
            clean_token = pattern.replace(r'\b', '')
            found_banned.append(clean_token)
    if found_banned:
        blocking_issues.append(f"Засечени забранени думи за Vertex AI: {found_banned}")

    # 4. SFX Anchors Check
    sfx_0 = bool(re.search(r'SFX ANCHOR\s*\[t=0\.0s\]', md_content))
    sfx_3 = bool(re.search(r'SFX ANCHOR\s*\[t=3\.0s\]', md_content))
    sfx_6 = bool(re.search(r'SFX ANCHOR\s*\[t=6\.5s\]', md_content))
    if not (sfx_0 and sfx_3 and sfx_6):
        blocking_issues.append("Липсват SFX таймстампи [t=0.0s], [t=3.0s] или [t=6.5s].")

    is_ready = len(blocking_issues) == 0

    return {
        "layer_1_verdict": {
            "ready_for_llm_judge": is_ready,
            "subject_persistence": subject_persistence_pass,
            "safety_clean": len(found_banned) == 0,
            "sfx_anchors_present": (sfx_0 and sfx_3 and sfx_6),
            "blocking_issues": blocking_issues
        }
    }
