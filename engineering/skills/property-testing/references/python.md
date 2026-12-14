# Python (`pytest` + `Hypothesis`)

## Profiles in `conftest.py`

Register all three profiles once in the repo's `conftest.py` with `pr` as the default when unset (`derandomize=True` keeps PR CI flake-free):

```python
from hypothesis import HealthCheck, Verbosity, settings

settings.register_profile(
    "pr",
    max_examples=75,
    derandomize=True,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow],
)
settings.register_profile(
    "verify",
    max_examples=250,
    derandomize=False,
    deadline=None,
    print_blob=True,
)
settings.register_profile(
    "nightly",
    max_examples=1000,
    derandomize=False,
    deadline=None,
    print_blob=True,
    verbosity=Verbosity.normal,
)
settings.load_profile("pr")
```

Select profiles via pytest flags (avoiding ad-hoc environment reads):
- PR / local default: `pytest` (loads `pr`)
- Verifier fresh-seed probe (PR property files only): `pytest --hypothesis-profile=verify <pbt_files>`
- Nightly deep run: `pytest --hypothesis-profile=nightly`

## Replay and permanent regressions

- Replay any failing run with the printed seed: `pytest --hypothesis-seed=<seed> <test_file>::<test_name>`.
- Pin every shrunk counterexample as a permanent `@example(...)` right above `@given(...)` so it executes on every future PR regardless of seed:

```python
@example(raw="")
@given(st.text())
def test_roundtrip(raw: str) -> None:
    assert decode(encode(raw)) == raw
```

## Heavy stateful tests

Mark `RuleBasedStateMachine` or slow model-based properties with `@pytest.mark.slow` (with a short reason) so fast PR runs skip them and nightly runs exercise them.
