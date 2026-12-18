"""Hermes Mission Control — Studio package.

`studio` used to be an implicit NAMESPACE package because this file was
missing, so `from studio import ...` depended on sys.path ordering and on
unittest's import caching. With this file present the package is regular and
`studio.__path__` is a real directory path.

MOD-003 / CP-001 (2026-10-20): deliberately minimal. This module MUST NOT
import any submodule — importing `studio` has to stay side-effect free, and
`from studio import promptor` / `from studio.promptor_h3 import PromptBuilder`
must keep working for every consumer (server.py, studio/promptor_api.py,
tests/).
"""
