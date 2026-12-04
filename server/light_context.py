"""Referências transitórias a luzes confirmadas pelo Home Assistant."""

from dataclasses import dataclass

from action_memory import ConfirmedAction

REFERENCE_SECONDS = 15 * 60
MAX_REFERENCES = 5


@dataclass(frozen=True)
class LightReference:
    confirmed: ConfirmedAction
    expires: float


class RecentLights:
    def __init__(self):
        self.entities = {}
        self.uncertain_until = 0.0

    def record(self, confirmed, now):
        self.entities.pop(confirmed.entity_id, None)
        self.entities[confirmed.entity_id] = LightReference(confirmed, now + REFERENCE_SECONDS)
        if len(self.entities) > MAX_REFERENCES:
            del self.entities[next(iter(self.entities))]
        self.uncertain_until = 0.0

    def candidates(self, now):
        for key, reference in tuple(self.entities.items()):
            if reference.expires <= now:
                del self.entities[key]
        return tuple(self.entities.values()) if now >= self.uncertain_until else ()
