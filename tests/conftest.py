"""Hypothesis profiles for tests/property and tests/formal.

``default`` keeps the property suite to about a minute in CI. ``thorough`` runs 500 examples per test (about 8x) and
checks the proofs and models at larger bounds:

    HYPOTHESIS_PROFILE=thorough python -m pytest tests/property tests/formal
"""

import os

THOROUGH = os.environ.get("HYPOTHESIS_PROFILE") == "thorough"

try:
    from hypothesis import HealthCheck, settings
except ImportError:  # hypothesis is optional: the property tests skip without it
    pass
else:
    _common = dict(deadline=None, suppress_health_check=list(HealthCheck))
    settings.register_profile("default", max_examples=60, **_common)
    settings.register_profile("thorough", max_examples=500, **_common)
    settings.load_profile("thorough" if THOROUGH else "default")
