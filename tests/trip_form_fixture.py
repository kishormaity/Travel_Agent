"""Complete synthetic inputs for tests exercising successful trip submissions."""
from datetime import date, timedelta


def trip_form(destination="Jaipur", **overrides):
    fields = dict(destination=destination, origin="Mumbai", travelers=1, adults=1, children=0, infants=0,
                  start_date=(date.today()+timedelta(days=60)).isoformat(), trip_type="oneway",
                  cabin_class="ECONOMY", max_stops="ANY", budget=90000, days=3)
    return {**fields, **overrides}
