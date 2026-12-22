# ULPower preliminary scaffold

Research-only declarations. The JSON deliberately uses a separate schema and directory from engines/*.json, because the production host discovers that directory. Every model is disabled, limits are null, and sensor bindings are unresolved. No production import or analysis path consumes these declarations. Synthetic fixtures exercise cardinality and missing data only. Their numbers are arbitrary test data, not operating guidance or examples of recorder output.

Run from the repository root with the existing Python environment: python -m pytest -q experiments/ulpower/test_scaffold.py.

See EIS-Engineering workstreams/ulpower for research, architecture and qualification gates.

UL350i with SkyView Classic is the initial functional qualification target. The other models are catalogue placeholders. The Owner will supply real recordings and configuration later. No actual CSV header or CAN field is represented by these fixtures.
