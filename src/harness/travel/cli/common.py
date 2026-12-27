"""What every `hn travel` verb module shares: the console and the service constructor."""

from __future__ import annotations

from harness.console_out import VerbConsole
from harness.travel.service import TravelService

console = VerbConsole()


def travel_service(provider: str) -> TravelService:
    return TravelService(flight_provider_name=provider)
