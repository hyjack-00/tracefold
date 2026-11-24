# Agent Trace Skill

Use this skill to analyze a trace in three passes.

1. Preserve the received files under `.trace/TRACE_<name>/raw/`. Create normalized and aggregated files beside them. Never overwrite or discard the source.
2. Normalize one harness at a time through the adapter interface. A harness that is not built in can be mapped to the generic JSONL adapter. Keep original fields in `raw_meta` and `extensions`. Atomic command rows are derived children of their parent span, so the parent remains the source of truth.
3. Group adjacent spans by intent. Use at least three levels when the trace supports it, with limits of 10, 100, 1000 and then 10000 nodes. Keep direct children readable, usually no more than 20. Titles should describe where and what in about 7–15 Chinese characters, with a hard limit of 20.

For historical fault reproduction, preserve the path from symptom to hypothesis, root cause, fix, and regression. For performance work, preserve baseline, bottleneck, experiment, comparison, and measured result. Let the Agent classify intent as a hint, and retain uncertainty in the node detail.

Render the semantic stream and raw trace together when reviewing a large session. A split tool span is shown as tightly grouped child rows under its parent. An unreadable source or failed conversion is a visible trace error with the file and parser message.
