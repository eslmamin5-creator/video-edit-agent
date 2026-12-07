"""Product layer: what a normal user sees when they operate the agent by conversation alone.

Thin, additive helpers over the existing subsystems (scoped edits, the direct-Remotion creative path, chat review).
Nothing here re-implements editing: it discovers the project, reports one concise status, checks what a request
needs before expensive work, validates the final export and turns failures into plain next steps.
"""
