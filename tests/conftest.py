import pytest

from paycheck import main
from paycheck.limits import Limits


@pytest.fixture(autouse=True)
def fresh_limits(monkeypatch):
    """Rate limits count per process; every test starts from zero, as if a minute had passed."""
    monkeypatch.setattr(main, "limits", Limits())
    monkeypatch.setattr(main, "api_limits", main.ApiLimits())
