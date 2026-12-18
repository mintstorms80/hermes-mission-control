# Offline verification

Executed from repository root:

- `python -B studio/promptor_h3/test_subset.py`: initially failed with missing `PromptBuilder` before extraction (RED); final run **7 tests passed in 0.129s** (GREEN).
- AST parsing of all subset Python files plus extraction script: **9 Python files passed**.
- Extraction returned **20 manifested files**, **8 Composer templates**, **19 tag suggestions**, refine source lines **351–511**.

The checks cover forbidden import absence; every manifested output SHA; matching installed source SHAs; exact sanitation/refine source fragments; ten template files with nine mode builders; task detection; neutral storyboard cleanup with exact expected output; eight refinement role branches and token limits; retry and empty-content behavior; Composer values/counts; rejection of executable JavaScript and template interpolation before VM evaluation.

No credentials/configuration were read, no Comfy or provider modules imported, and no LLM/network requests made. This verifies the pure subset, not the parent server/UI integration. Refine response cleanup following the upstream provider call is intentionally not part of `refine_messages`.

Self-check: accuracy 4/5 (source parity verified, not all upstream behavior paths exercised); completeness 4/5 (requested subset delivered, no coverage percentage measured); clarity 4/5 (API and extraction differences documented in NOTICE); actionability 5/5 (runnable importer/extractor and checks); conciseness 4/5 (repeatable extraction is larger than a one-off copy). Overall 4.2/5. Parent should verify integration calls use the exported classes and the refine chat-kwargs dictionary; no additional subset dependency installation is needed (Node is used only by extraction/checks).
