# Margdarshak — Stage 1 Rules
1. Never scan ALL_CODE.md or untouched files. Read ONLY files named in the current prompt.
2. Never fabricate numbers. Every numeric constant in data/reference/*.json needs `source`, `source_date`, `verified` (true/false). Unknown values stay `null` or existing with `verified: false`.
3. Units live in names (`_nm`, `_m`, `_t`, `_kn`, `_usd`, `_usd_per_day`, `_usd_per_t`, `_pct`). Never infer units from magnitude (`if rate < 1000`).
4. Tests first. Never weaken assertions or tolerances to make tests pass.
5. Never touch legacy root scripts (`test_api.py`, `test_integration.py`, `test_risk_expansion.py`).
6. Pre-approved dev deps only: `pytest` and `searoute` (in `requirements-dev.txt`, never runtime `requirements.txt`).
7. Keep responses short. Stop immediately after the current micro-step.
