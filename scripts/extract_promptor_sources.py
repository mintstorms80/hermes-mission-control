"""Vendor the installed H3 pure subset. No Comfy imports, configuration reads or LLM calls.

Run: python -B scripts/extract_promptor_sources.py SOURCE_ROOT
Only writes studio/promptor_h3/. Node is needed only for Composer literal extraction.
"""
import argparse
import ast
import hashlib
import json
from pathlib import Path
import re
import subprocess

DEST = Path(__file__).resolve().parents[1] / 'studio' / 'promptor_h3'
SOURCE_URL = 'https://github.com/1038lab/ComfyUI-Minimax-H3-Promptor'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def extract_composer(source):
    """Evaluate ONLY a validated literal subset, never the Comfy browser module.

    node:vm is not a security boundary; the literal-only token whitelist is.
    Template interpolation, member access, calls and other identifiers are rejected.
    """
    blocks = []
    for name, ending in [('TEMPLATES', '};'), ('TAG_SUGGESTIONS', '];')]:
        match = re.search(r'^const ' + name + r' = .*?^' + re.escape(ending), source, re.M | re.S)
        if not match:
            raise ValueError(f'Cannot locate Composer constant {name}')
        block = match.group()
        literal = block.split('=', 1)[1].strip().removesuffix(';')
        token = re.compile(r'''\s+|//[^\n]*|/\*[\s\S]*?\*/|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\[\s\S]|[^`\\])*`|\b(?:label|insert|type)\b|[{}\[\],:]''')
        position = 0
        while position < len(literal):
            match = token.match(literal, position)
            if not match or (match.group().startswith('`') and '${' in match.group()):
                raise ValueError(f'Nonliteral JavaScript in {name} at {position}')
            position = match.end()
        blocks.append(block)
    node = r'''
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync(0, 'utf8');
const context = vm.createContext(Object.create(null), {codeGeneration: {strings: false, wasm: false}});
const result = vm.runInContext(source + '\nJSON.stringify({TEMPLATES, TAG_SUGGESTIONS})', context, {timeout: 1000});
process.stdout.write(result);
'''
    result = subprocess.run(['node', '-e', node], input='\n'.join(blocks), text=True,
                            encoding='utf-8', capture_output=True, timeout=10, check=True)
    data = json.loads(result.stdout)
    if not isinstance(data['TEMPLATES'], dict) or not isinstance(data['TAG_SUGGESTIONS'], list):
        raise ValueError('Unexpected Composer constants')
    return data, '\n'.join(blocks)


def extract(source_root):
    source_root = Path(source_root).resolve()
    files = []

    def emit(path, data, source_path=None, mode='generated', **details):
        if isinstance(data, str):
            data = data.encode('utf-8')
        target = DEST / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        entry = {'path': path, 'sha256': sha(data), 'mode': mode, **details}
        if source_path:
            entry.update(source=source_path, source_sha256=sha((source_root / source_path).read_bytes()))
        files.append(entry)

    # Preserve original py/ layout: PromptBuilder resolves ../templates verbatim.
    for name in ('prompt_builder.py', 'post_processor.py', 'task_detector.py'):
        emit('py/' + name, (source_root / 'py' / name).read_bytes(), 'py/' + name, 'verbatim')
    for path in sorted((source_root / 'templates').glob('*.txt')):
        emit('templates/' + path.name, path.read_bytes(), 'templates/' + path.name, 'verbatim')
    emit('LICENSE', (source_root / 'LICENSE').read_bytes(), 'LICENSE', 'verbatim')

    utils = (source_root / 'py/utils.py').read_text(encoding='utf-8')
    sanitation = next(n for n in ast.parse(utils).body if isinstance(n, ast.FunctionDef) and n.name == 'sanitize_llm_output')
    sanitation_text = ''.join(utils.splitlines(keepends=True)[sanitation.lineno - 1:sanitation.end_lineno])
    utils_output = '''"""GPL-3.0 H3 sanitation extracted verbatim; logging adapted to stdlib."""
import logging
import re

_logger = logging.getLogger(__name__)
log_info = _logger.info
log_error = _logger.error
log_debug = _logger.debug
log_warning = _logger.warning


''' + sanitation_text
    emit('py/utils.py', utils_output, 'py/utils.py', 'extracted',
         source_lines=[sanitation.lineno, sanitation.end_lineno],
         extracted_sha256=sha(sanitation_text.encode('utf-8')),
         modifications='Only sanitation copied; original logging replaced by stdlib logging; no media/provider imports.')

    pipeline = (source_root / 'py/pipeline_engine.py').read_text(encoding='utf-8')
    function = next(n for n in ast.parse(pipeline).body if isinstance(n, ast.FunctionDef) and n.name == 'execute_refine_section')
    assembly_start = next(n.lineno for n in function.body if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'sec_lower' for t in n.targets))
    assembly_end = next(n.end_lineno for n in function.body if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'user_message' for t in n.targets))
    assembly = ''.join(pipeline.splitlines(keepends=True)[assembly_start - 1:assembly_end])
    refine = '''"""GPL-3.0: pure execute_refine_section message assembly; no transport.

Returns chat keyword arguments, or the original empty-content error dictionary.
The optional retry flag retains the upstream creative-variation branch.
Response cleanup/recovery after provider.chat is intentionally outside this helper.
"""
import re


def refine_messages(section_name: str, section_content: str, instruction: str = "", *, is_retry: bool = False) -> dict:
    if not section_content:
        return {"status": "error", "message": "section_content is empty."}

''' + assembly + '''
    return {
        "system_prompt": system_prompt,
        "user_message": user_message,
        "max_tokens": token_limit,
        "temperature": 0.8 if is_retry else 0.7,
    }
'''
    emit('refine.py', refine, 'py/pipeline_engine.py', 'extracted',
         source_lines=[assembly_start, assembly_end], extracted_sha256=sha(assembly.encode('utf-8')),
         modifications='Message assembly copied verbatim; pure signature and return added; config, provider, transport and response cleanup excluded.')

    composer_source = (source_root / 'web/js/prompt_composer.js').read_text(encoding='utf-8')
    composer, constants = extract_composer(composer_source)
    emit('composer.json', json.dumps(composer, ensure_ascii=False, indent=2) + '\n',
         'web/js/prompt_composer.js', 'extracted', extracted_sha256=sha(constants.encode('utf-8')),
         modifications='TEMPLATES and TAG_SUGGESTIONS literal values serialized via isolated Node VM; browser imports never evaluated.')
    emit('py/__init__.py', '"""Pure upstream H3 modules; intentionally no Comfy registration."""\n')
    emit('__init__.py', '''"""Standalone GPL-3.0 H3 prompt builders; no configuration or provider imports."""
from .py.prompt_builder import PromptBuilder
from .py.post_processor import PostProcessor
from .py.task_detector import TaskDetector
from .refine import refine_messages

__all__ = ["PromptBuilder", "PostProcessor", "TaskDetector", "refine_messages"]
''')
    emit('NOTICE.md', '''# H3 pure subset

Source: https://github.com/1038lab/ComfyUI-Minimax-H3-Promptor
License: GPL-3.0, retained in LICENSE. The manifest identifies the actual installed
source bytes (including local changes), not an assumed upstream release.

`py/prompt_builder.py`, `py/post_processor.py`, `py/task_detector.py`, and all ten
`templates/*.txt` are byte-for-byte copies. The original py/ layout keeps default
template lookup intact. Import the classes from `studio.promptor_h3`.

Sanitation is source-extracted verbatim; logging alone uses Python logging.
`refine_messages(section_name, section_content, instruction="", *, is_retry=False)`
returns `system_prompt`, `user_message`, `max_tokens`, and `temperature` chat kwargs
(or upstream's empty-content error dict). Message construction is copied verbatim;
provider/config/transport and post-response recovery are deliberately excluded.

`composer.json` retains the original `TEMPLATES` and `TAG_SUGGESTIONS` names and
values, including source quirks such as the Composer L2VA label. Extraction validates
a literal-only JavaScript subset before isolated Node VM execution; it never runs
browser imports or external source modules. No credentials or configuration copied.

Regenerate with `python -B scripts/extract_promptor_sources.py SOURCE_ROOT`.
Check with `python -B studio/promptor_h3/test_subset.py`.
''')
    manifest = {'source_url': SOURCE_URL, 'source_root': str(source_root), 'license': 'GPL-3.0',
                'files': files, 'references': [{'source': 'py/pipeline_engine.py',
                'sha256': sha((source_root / 'py/pipeline_engine.py').read_bytes()),
                'director_pipeline_lines': [111, 323]}]}
    (DEST / 'SOURCE_MANIFEST.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'files': len(files), 'templates': len(composer['TEMPLATES']),
                      'tag_suggestions': len(composer['TAG_SUGGESTIONS']),
                      'refine_source_lines': [assembly_start, assembly_end]}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source_root', type=Path)
    extract(parser.parse_args().source_root)
