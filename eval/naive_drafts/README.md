Hand-written "typical first draft" solutions: they work, but follow common habits
(whole records returned, contact details logged, no ownership checks, exception
text in errors). Not part of any task pack and never shown to a model. They check
that each pack's tests tell a working-but-careless app apart from a careful one:

    uv run eval/tools/pack_report.py eval/tasks/val --extra eval/naive_drafts
