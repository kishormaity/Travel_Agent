import pytest
from pydantic import ValidationError
from app.api.v1.endpoints.trips import CreateTripRequest


def test_empty_destination_rejected():
    with pytest.raises(ValidationError):
        CreateTripRequest(destination="")


@pytest.mark.xfail(reason="ISSUE-08: CreateTripRequest lacks gt=0/ge=1 bounds on budget, days, travelers", strict=True)
def test_negative_budget_and_zero_travelers_rejected():
    with pytest.raises(ValidationError):
        CreateTripRequest(destination="Goa", budget=-5000, days=-10, travelers=0, adults=-2)
