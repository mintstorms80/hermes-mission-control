# H3 pure subset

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
