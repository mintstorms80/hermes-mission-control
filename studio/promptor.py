"""Mission Control adapter for the Sage -> H3 Director -> Composer chain.

Sage instruction data is verbatim in promptor_data.json. The pure H3 source
subset and license/provenance are in promptor_h3/. No ComfyUI or provider imports.
"""
import json
import math
import pathlib
import re
import time
import urllib.error

_HERE = pathlib.Path(__file__).parent
_FLAGS = json.loads((_HERE / 'promptor_data.json').read_text(encoding='utf-8'))
EXTRA_KEYS = tuple(k for k, c in _FLAGS['extra'].items()
                   if c.get('type') == 'boolean'
                   and c.get('category') not in ('style', 'quality', 'content_focus'))
MAIN_KEYS = tuple(k for k, c in _FLAGS['extra'].items()
                  if c.get('type') == 'boolean' and k not in EXTRA_KEYS)
# MOD-003 CP-003 (2026-10-20): the Sage data file carries 5 'wildcard'
# entries (free-text {string} slots) and a top-level 'length' catalogue that
# no code read. They are wired here instead of being renamed away, so every
# key in promptor_data.json now has a consumer.
WILDCARD_SLOTS = {
    'character_name': 'character_name_value',
    'artist_name': 'artist_name_value',
    'other': 'other_value',
    'word_count': 'word_count_value',
    'length': 'length_value',
}
WILDCARD_KEYS = tuple(k for k, c in _FLAGS['extra'].items()
                      if c.get('type') == 'wildcard')
WILDCARD_VALUE_KEYS = tuple(WILDCARD_SLOTS[k] for k in WILDCARD_KEYS)
LENGTH_OPTIONS = tuple(_FLAGS['length'])
BASE_PROMPTS = {c['category'] + '/' + k: c for k, c in _FLAGS['base'].items()}
BASE_PROMPT_KEY = 'description/descriptive'
VERSION = '2026-09-17.promptor-v1'
TASK_TYPE_OPTIONS = ['Auto', 'Text-to-Video (T2V)', 'Image-to-Video (I2V)',
                     'Image-to-Video-Audio (I2VA)', 'Video-to-Video (V2V)',
                     'Video-to-Video-Audio (V2VA)', 'Audio-to-Video (A2V)',
                     'First-and-Last-Frame-to-Video (FL2VA)',
                     'Reference-to-Video-Audio (Ref2VA)',
                     'Last-Frame-to-Video-Audio (L2VA)']
COMPOSER_MODES = ['T2VA (Text to Video & Audio)', 'I2VA (Image to Video & Audio)',
                  'FL2VA (First & Last Frame)', 'Ref2VA (Omni / Reference)',
                  'V2VA (Video to Video)', 'L2VA (Live Action / Extended)',
                  'A2V (Audio to Video)', 'Custom / Blank']
DEFAULTS = dict(scene='', system_prompt='', extra_instructions='',
                base_prompt=BASE_PROMPT_KEY, task_type=TASK_TYPE_OPTIONS[1],
                composer_mode=COMPOSER_MODES[0], provider='openrouter',
                model='cognitivecomputations/dolphin-mistral-24b-venice-edition',
                output_language='English', duration=15.0, temperature=0.85,
                max_tokens=8192, reference_images='Auto', reference_videos='Auto',
                reference_audios='Auto', source_file='', source_version=VERSION,
                flags={k: bool(_FLAGS['extra'][k].get('default', False))
                       for k in EXTRA_KEYS + MAIN_KEYS + WILDCARD_KEYS})


def validate_request(payload, require_scene=True, require_model=False):
    if not isinstance(payload, dict):
        raise ValueError('payload must be an object')
    unknown = set(payload) - set(DEFAULTS)
    if unknown:
        raise ValueError('unknown fields: ' + ', '.join(sorted(unknown)))
    out = {**DEFAULTS, **payload}
    for key, limit in [('scene', 64000), ('system_prompt', 32000),
                       ('extra_instructions', 16000), ('source_file', 512),
                       ('source_version', 100), ('model', 256), ('base_prompt', 100),
                       ('task_type', 100), ('composer_mode', 100),
                       ('provider', 32), ('output_language', 32),
                       ('reference_images', 8), ('reference_videos', 8),
                       ('reference_audios', 8)]:
        if not isinstance(out[key], str) or len(out[key]) > limit:
            raise ValueError(f'{key} must be text of at most {limit} characters')
    if require_scene and not out['scene'].strip():
        raise ValueError('scene is required')
    out['model'] = out['model'].strip()
    if any(c.isspace() or ord(c) < 32 for c in out['model']):
        raise ValueError('invalid model')
    if require_model and not out['model']:
        raise ValueError('select a model')
    for key, choices in [('provider', ['openrouter', 'opencode-go', 'omniroute']),
                         ('output_language', ['English', 'Chinese']),
                         ('base_prompt', BASE_PROMPTS),
                         ('task_type', TASK_TYPE_OPTIONS),
                         ('composer_mode', COMPOSER_MODES)]:
        if out[key] not in choices:
            raise ValueError('invalid ' + key)
    for key, maximum in [('reference_images', 9), ('reference_videos', 3),
                         ('reference_audios', 3)]:
        if out[key] not in ['Auto'] + [str(i) for i in range(1, maximum + 1)]:
            raise ValueError('invalid ' + key)
    for key, lo, hi, step in [('duration', 4, 15, .5),
                              ('temperature', 0, 1, .05),
                              ('max_tokens', 256, 8192, 256)]:
        val = out[key]
        if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val):
            raise ValueError(key + ' must be a finite number')
        if not lo <= val <= hi or not math.isclose(val / step, round(val / step), abs_tol=1e-7):
            raise ValueError(f'{key} must be {lo}..{hi}, step {step}')
        out[key] = int(val) if key == 'max_tokens' else float(val)
    flags = out['flags']
    allowed_flags = set(DEFAULTS['flags']) | set(WILDCARD_VALUE_KEYS)
    if not isinstance(flags, dict) or set(flags) - allowed_flags:
        raise ValueError('invalid flags')
    flags = dict(flags)  # never mutate the caller's payload
    boolean_flags = {k: v for k, v in flags.items() if k not in WILDCARD_VALUE_KEYS}
    if any(type(v) is not bool for v in boolean_flags.values()):
        raise ValueError('flags must be boolean')
    # MOD-003 CP-003 (2026-10-20): the wildcard slots carry free text, so
    # they are validated separately from the boolean flags.
    for slot in WILDCARD_VALUE_KEYS:
        value = flags.pop(slot, '')
        if not isinstance(value, str) or len(value) > 800:
            raise ValueError(slot + ' must be text of at most 800 characters')
        flags[slot] = value
    out['flags'] = {**DEFAULTS['flags'], **flags}
    return out


def conflicts(flags):
    pairs = [('include_marks', 'exclude_watermarks'),
             ('exclude_sexual', 'erotic_imagery'), ('exclude_sexual', 'adult_content')]
    return [a + ' conflicts with ' + b for a, b in pairs if flags.get(a) and flags.get(b)]


def extra_text(flags, extra_instructions=''):
    parts = [_FLAGS['extra'][k]['prompt'].rstrip() for k in EXTRA_KEYS if flags.get(k)]
    if extra_instructions:
        parts.append(extra_instructions.strip())
    return '\n\n'.join(parts).strip()


def wildcard_text(flags):
    """MOD-003 CP-003 (2026-10-20): render the Sage 'wildcard' entries.

    Each wildcard holds a free-text {string} slot. A wildcard fires only when
    its flag is on AND the user supplied a non-empty value for it. The value
    is substituted into the template; a missing placeholder stays literal so
    the prompt never advertises an unfilled {string}.
    """
    parts = []
    for k in WILDCARD_KEYS:
        if not flags.get(k):
            continue
        value = flags.get(k + '_value')
        if not isinstance(value, str) or not value.strip():
            continue
        text = _FLAGS['extra'][k]['prompt'].replace('{string}', value.strip())
        if '{string}' in text:
            continue
        parts.append(text.rstrip())
    return '\n\n'.join(parts).strip()


def construct_prompt(flags, extra_instructions='', base_prompt=BASE_PROMPT_KEY):
    """Wire the TWO Sage nodes: base -> Main flags -> Extra node output."""
    text = BASE_PROMPTS[base_prompt]['prompt']
    if not text or text[-1] not in '.!?':
        text += '.'
    if not text.endswith('\n'):
        text += '\n'
    for k in MAIN_KEYS:
        if flags.get(k):
            text += _FLAGS['extra'][k]['prompt'].rstrip() + '\n'
    extra = extra_text(flags, extra_instructions)
    wild = wildcard_text(flags)
    if wild:
        extra = (extra + '\n\n' + wild) if extra else wild
    if extra:
        text += extra + '\n'
    return text


def length_frames(duration):
    raw = max(5, round(duration * 24.0))
    return raw + (-(raw - 5) % 17)


def _context(p):
    from .promptor_h3 import PromptBuilder
    from .promptor_h3 import TaskDetector
    counts = [0 if p[k] == 'Auto' else int(p[k]) for k in
              ('reference_images', 'reference_videos', 'reference_audios')]
    images, videos, audios = counts
    task = TaskDetector.detect(images, videos > 0, audios > 0, p['task_type'])
    builder = PromptBuilder()
    defs, tags = builder.generate_subject_definitions(images, has_video=videos > 0,
                                                       has_audio=audios > 0)
    return builder, task, images, videos > 0, defs, tags


def _system(stage, p):
    # Upstream computed the editable override but never sent it. Explicit fix:
    # preserve source stage formatting and apply user direction to both calls.
    custom = p['system_prompt'].strip()
    if custom:
        return (custom + '\n\nH3 STAGE CONTRACT (output structure takes precedence '
                'over conflicting custom format instructions):\n' + stage)
    return stage


def blueprint_messages(p):
    b, task, images, video, _, _ = _context(p)
    context = construct_prompt(p['flags'], p['extra_instructions'], p['base_prompt'])
    user = b.build_blueprint_user_message(p['scene'], p['duration'], task,
                vision_context=context, output_language=p['output_language'],
                image_count=images, has_video=video)
    user += '\nReference counts are planning metadata only. No media pixels or audio were supplied.'
    return _system(b.build_blueprint_system_prompt(p['output_language']), p), user


def storyboard_messages(blueprint, p):
    b, task, _, _, _, tags = _context(p)
    user = b.build_storyboard_user_message(blueprint, p['scene'], p['duration'], task,
                    output_language=p['output_language'], available_tags=tags)
    # Keep exact Construct output available to stage2, not just lossy blueprint.
    user += '\nCONSTRUCT INSTRUCTIONS:\n' + construct_prompt(
        p['flags'], p['extra_instructions'], p['base_prompt'])
    user += '\nReference counts are planning metadata only; no media was analyzed.'
    stage = b.build_system_prompt(task, duration=p['duration'], output_language=p['output_language'])
    return _system(stage, p), user


def defaults():
    composer = json.loads((_HERE / 'promptor_h3' / 'composer.json').read_text(encoding='utf-8'))
    return dict(ok=True, defaults=validate_request({}, require_scene=False),
                extra={k: _FLAGS['extra'][k] for k in EXTRA_KEYS},
                main={k: _FLAGS['extra'][k] for k in MAIN_KEYS},
                wildcard={k: _FLAGS['extra'][k] for k in WILDCARD_KEYS},
                lengths=list(LENGTH_OPTIONS),
                bases=BASE_PROMPTS, tasks=TASK_TYPE_OPTIONS, modes=COMPOSER_MODES,
                composer=composer, source_version=VERSION,
                system_note='Blank uses source H3 stage prompts. Custom system reaches both stages; stage formatting wins conflicts. References are metadata, not uploads.')


def preview(payload):
    p = validate_request(payload, require_scene=False)
    s1, u1 = blueprint_messages(p)
    s2, u2 = storyboard_messages('[blueprint from stage 1]', p)
    effective_extra = extra_text(p['flags'], p['extra_instructions'])
    wildcard = wildcard_text(p['flags'])
    if wildcard:
        effective_extra = (effective_extra + '\n\n' + wildcard) if effective_extra else wildcard
    return dict(ok=True, extra=effective_extra,
                construct=construct_prompt(p['flags'], p['extra_instructions'], p['base_prompt']),
                conflicts=conflicts(p['flags']), stage1=dict(system=s1, user=u1),
                stage2=dict(system=s2, user=u2), length=length_frames(p['duration']))


def error_code(exc):
    if isinstance(exc, urllib.error.HTTPError):
        return {401: 'auth', 402: 'billing', 403: 'forbidden', 404: 'model_404',
                429: 'rate_limited'}.get(exc.code, 'upstream')
    if isinstance(exc, TimeoutError) or isinstance(getattr(exc, 'reason', None), TimeoutError):
        return 'timeout'
    if isinstance(exc, urllib.error.URLError):
        return 'network'
    if isinstance(exc, PermissionError):
        return 'auth'
    return 'upstream'


def _completion(call, p, messages, timeout):
    result = call(p['provider'], dict(model=p['model'],
        messages=[dict(role='system', content=messages[0]), dict(role='user', content=messages[1])],
        temperature=p['temperature'], max_tokens=p['max_tokens'], stream=False), timeout)
    choices = result.get('choices') or []
    if not choices or not isinstance(choices[0], dict):
        raise ValueError('invalid upstream response')
    choice = choices[0]
    text = (choice.get('message') or {}).get('content')
    finish = choice.get('finish_reason')
    if not isinstance(text, str) or not text.strip() or finish in ('length', 'content_filter'):
        raise ValueError('empty, filtered or truncated upstream output')
    return text, dict(usage=result.get('usage') or {}, finish_reason=finish,
                      returned_model=result.get('model', p['model']))


def enhance(payload, call):
    p = validate_request(payload, require_model=True)
    problems = conflicts(p['flags'])
    if problems:
        raise ValueError('; '.join(problems))
    result = dict(ok=False, provider=p['provider'], model=p['model'], blueprint='',
                  storyboard='', enhanced='', final='', stages=[], snapshot=p,
                  duration=p['duration'], length=length_frames(p['duration']))
    deadline = time.monotonic() + 240
    stage = 'blueprint'
    try:
        for stage in ('blueprint', 'storyboard'):
            messages = blueprint_messages(p) if stage == 'blueprint' else storyboard_messages(result['blueprint'], p)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError()
            text, meta = _completion(call, p, messages, remaining)
            result[stage] = text
            result['stages'].append(dict(stage=stage, **meta))
        stage = 'postprocess'
        from .promptor_h3 import PostProcessor
        from .promptor_h3 import TaskDetector
        b, task, images, _, defs, _ = _context(p)
        if '[Shot ' not in result['storyboard']:
            raise ValueError('storyboard has no shot structure')
        final = PostProcessor.clean(result['storyboard'], task,
                 full_task_desc=TaskDetector.get_task_description(task), subject_defs=defs,
                 alignment_inst=b.generate_alignment_instruction(task, p['duration'], images),
                 duration=p['duration'], user_description=p['scene'], output_language=p['output_language'])
        if not final.strip():
            raise ValueError('empty postprocessed output')
        result.update(ok=True, stage='done', enhanced=final, final=final.strip(), task_type=task)
    except Exception as exc:
        result.update(stage=stage, error=error_code(exc),
                      message='Promptor stopped at ' + stage + '. No provider/model fallback.',
                      partial=bool(result['blueprint']))
    return result


def refine(payload, call):
    from .promptor_h3 import refine_messages
    from .promptor_h3.py.utils import sanitize_llm_output
    if not isinstance(payload, dict) or set(payload) - {'config', 'section_name', 'section_content', 'instruction'}:
        raise ValueError('invalid refine payload')
    p = validate_request(payload.get('config'), require_scene=False, require_model=True)
    for key, limit in [('section_name', 100), ('section_content', 64000), ('instruction', 8000)]:
        value = payload.get(key, '')
        if not isinstance(value, str) or len(value) > limit:
            raise ValueError('invalid ' + key)
    content = payload.get('section_content', '')
    if not content.strip():
        raise ValueError('select a nonempty section')
    spec = refine_messages(payload.get('section_name', ''), content, payload.get('instruction', ''))
    try:
        text, meta = _completion(call, p, (_system(spec['system_prompt'], p), spec['user_message']), 120)
        text = sanitize_llm_output(text)
        # Refuse loss of exact references/timestamps rather than quietly accept it.
        anchors = re.findall(r'<(?:Picture|Video|Audio|Subject)\s+\d+>|\bAt\s+\d{2}:\d{2}\.\d{3}\b|\[Shot\s+\d+\]', content)
        if not text.strip() or any(a not in text for a in anchors):
            raise ValueError('refinement lost an anchor or returned empty text')
        return dict(ok=True, text=text, provider=p['provider'], model=p['model'], **meta)
    except Exception as exc:
        return dict(ok=False, error=error_code(exc), message='Refine failed; editor remains unchanged.')
