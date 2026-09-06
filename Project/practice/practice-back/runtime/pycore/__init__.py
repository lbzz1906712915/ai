"""Internal Python package for the practice backend (runtime/).

Split the historical single-file practice_backend.py into focused modules:
- config:   paths & listen address
- util:     shared helpers + with_db() connection scope + row->DTO mappers
- schema:   idempotent runtime migrations (ensure_schema)
- mixins:   domain endpoint handlers, one mixin per responsibility
- handler:  DispatchMixin + composed PracticeHandler used as the HTTP handler

Behavior/API semantics are unchanged; practice_backend.py stays the entry point.
"""
