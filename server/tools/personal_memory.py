"""Ferramentas conversacionais de fatos e lembretes."""

import asyncio
import math
import time
from dataclasses import dataclass
from datetime import date

from config import settings
from conversation_profile import ProfileError, folded, terms
from providers import tool_calling_capability
from reminders import ReminderError
from tools.registry import ToolDefinition, ToolResult

SAVE_FACT = "guardar_fato"
REMINDERS = "gerenciar_lembrete"
POLICY = {
    SAVE_FACT: " Use guardar_fato só a pedido explícito de guardar um fato duradouro.",
    REMINDERS: (
        " Use gerenciar_lembrete para programar avisos. Se o texto do aviso descrever uma ação, "
        "agende o aviso sem executar a ação. Use delay_seconds para prazos relativos e when no fuso "
        "informado para horários absolutos. Pergunte quando faltar data ou hora. "
        "Solicitar exclusão pede confirmação ao usuário."
    ),
}
ANSWERS = {
    "sim": True, "sim pode excluir": True, "sim pode apagar": True, "confirmo": True,
    "sim confirmo": True, "pode excluir": True, "pode apagar": True, "pode deletar": True,
    "sim pode deletar": True, "sim exclua": True, "sim apague": True,
    "sim por favor": True, "confirmo a exclusao": True,
    "sim pode excluir o lembrete": True, "sim pode apagar o lembrete": True,
    "sim pode deletar o lembrete": True, "pode excluir o lembrete": True,
    "nao": False, "nao exclua": False, "nao apague": False, "cancela": False,
    "cancele": False, "cancelar": False, "deixa": False, "deixa como esta": False,
}
ERRORS = {
    "profile_duplicate_key": "Já existe um fato com esse nome. Ele foi mantido.",
    "profile_fact_limit": "O cadastro de fatos atingiu o limite.",
    "profile_revision_conflict": "O cadastro foi editado ao mesmo tempo. Pode pedir para guardar de novo?",
    "reminder_text_invalid": "Qual texto você quer no lembrete?",
    "reminder_date_invalid": "Qual é a data e o horário do lembrete?",
    "reminder_date_ambiguous": "Esse horário tem uma mudança de fuso. Qual outro horário você prefere?",
    "reminder_due_out_of_range": "Informe um horário futuro nos próximos dez anos.",
    "reminder_conflict": "O lembrete mudou ou está em entrega. Confira o cadastro e peça novamente.",
    "reminder_limit": "O cadastro atingiu o limite. Exclua um lembrete antigo para agendar outro.",
    "reminder_storage_unavailable": "O armazenamento dos lembretes está indisponível.",
}


def _string(max_length, description):
    return {"type": "string", "minLength": 1, "maxLength": max_length, "description": description}


def _object(properties, required):
    return {"type": "object", "properties": properties, "required": required, "additionalProperties": False}


@dataclass
class ReminderDeletion:
    reminder_id: str
    revision: str
    status: str
    turn_id: str
    runtime_scope: str
    expires: float = 0


@dataclass
class ReminderConfirmation:
    pending: ReminderDeletion | None = None


def _similar_word(word, candidate):
    prefix = max(4, max(len(word), len(candidate)) - 3)
    return min(len(word), len(candidate)) > prefix and word[:prefix] == candidate[:prefix]


def _matches_subject(query, requested_terms, text):
    subject = folded(text)
    if f" {query} " in f" {subject} ":
        return True
    saved_terms = terms(subject)
    # Exigir ao menos um termo exato antes de aceitar variações nas terminações.
    return bool(requested_terms & saved_terms) and all(
        any(_similar_word(word, candidate) for candidate in saved_terms)
        for word in requested_terms - saved_terms
    )


class PersonalMemoryTools:
    def __init__(self, profiles, reminders, provider, trusted_identity):
        self.profiles, self.reminders, self.provider = profiles, reminders, provider
        self.trusted_identity = trusted_identity

    def permitted(self, session):
        return (self.trusted_identity(session) and tool_calling_capability(self.provider)[0]
                and not session.internet_evidence)

    def register(self, registry):
        registry.register(ToolDefinition(SAVE_FACT, "Guarda um fato a pedido explícito.",
            _object({"key": _string(80, "Nome curto"), "detail": _string(400, "Fato informado"),
                     "tags": {"type": "array", "maxItems": 6, "items": _string(32, "Termo de busca")}},
                    ["key", "detail"]),
            self.save_fact, lambda session: self.permitted(session) and not self.profiles.warning))
        registry.register(ToolDefinition(REMINDERS, "Cria, lista ou propõe excluir um lembrete.",
            _object({"operation": {"type": "string", "enum": ["criar", "listar", "solicitar_exclusao"]},
                     "text": _string(240, "Texto do aviso ao criar ou apenas o assunto ao buscar"),
                     "when": _string(32, "Data e hora ISO 8601, com T"),
                     "day": _string(10, "Data YYYY-MM-DD para filtrar"),
                     "delay_seconds": {"type": "integer", "minimum": 1, "maximum": 315360000}},
                    ["operation"]),
            self.manage_reminder, lambda session: self.permitted(session) and self.reminders.ready))

    async def save_fact(self, call, session):
        try:
            saved = await asyncio.to_thread(self.profiles.remember,
                {**call.arguments, "tags": call.arguments.get("tags", []), "enabled": True})
        except (OSError, ProfileError) as error:
            return ToolResult("failed", "fact_not_saved", ERRORS.get(str(error), "Não consegui guardar esse fato."))
        return ToolResult("success", "fact_saved", "Guardei essa informação." if saved else "Essa informação já está guardada.")

    def describe(self, item):
        due = self.reminders.local_date(item["due_at"])
        return f'{item["text"]}, {due:%d/%m/%Y} às {due:%H:%M}'

    async def manage_reminder(self, call, session):
        args = call.arguments
        try:
            if args["operation"] == "criar":
                if ("when" in args) == ("delay_seconds" in args):
                    raise ReminderError("reminder_date_invalid")
                due_at = (self.reminders.when(args["when"]) if "when" in args
                          else math.ceil(time.time()) + args["delay_seconds"])
                item = await self.reminders.save(args.get("text"), due_at)
                return ToolResult("success", "reminder_saved", f"Agendei: {self.describe(item)}.")
            return await self.select(args, session)
        except ReminderError as error:
            return ToolResult("failed", str(error), ERRORS.get(str(error), "Não consegui acessar os lembretes."))

    async def select(self, args, session):
        listing = args["operation"] == "listar"
        query = folded(args.get("text", ""))
        requested_terms = terms(query)
        try:
            day = date.fromisoformat(args["day"]) if "day" in args else None
        except ValueError:
            raise ReminderError("reminder_date_invalid") from None
        when = self.reminders.when(args["when"]) // 60 if "when" in args else None
        if not listing and not query and day is None and when is None:
            return ToolResult("denied", "reminder_target_missing", "Qual lembrete você quer excluir?")
        candidates = [item for item in await self.reminders.list()
                      if (not listing or item["status"] in {"scheduled", "sending"})
                      and (day is None or self.reminders.local_date(item["due_at"]).date() == day)
                      and (when is None or item["due_at"] // 60 == when)
                      and (not query or _matches_subject(query, requested_terms, item["text"]))]
        if not candidates:
            return ToolResult("success", "reminder_not_found", "Não encontrei um lembrete com essa descrição.")
        descriptions = []
        for item in candidates[:3]:
            description = self.describe(item)
            if len(". ".join([*descriptions, description]).encode("utf-8")) > settings.text_bytes - 48:
                break
            descriptions.append(description)
        summary = ". ".join(descriptions)
        if len(candidates) > len(descriptions):
            summary += f". E mais {len(candidates) - len(descriptions)}"
        if listing:
            return ToolResult("success", "reminder_listed", summary + ".")
        if len(candidates) > 1:
            return ToolResult("denied", "reminder_ambiguous", "Qual você quer excluir? " + summary + ".")
        item = candidates[0]
        if item["status"] == "sending":
            return ToolResult("denied", "reminder_sending", "Esse lembrete está em entrega. Aguarde o resultado para excluir.")
        session.reminder_confirmation.pending = ReminderDeletion(
            item["id"], item["revision"], item["status"], session.turn_id, session.runtime.scope)
        return ToolResult("needs_confirmation", "reminder_confirmation_required",
                          f"Você confirma a exclusão do lembrete {self.describe(item)}?")

    def confirmation_delivered(self, session):
        pending = session.reminder_confirmation.pending
        if pending and pending.turn_id == session.turn_id:
            pending.expires = time.monotonic() + 60

    async def confirm(self, text, session):
        pending = session.reminder_confirmation.pending
        if pending is None:
            return None
        answer = ANSWERS.get(folded(text))
        if answer is None:
            return None
        session.reminder_confirmation.pending = None
        if (time.monotonic() >= pending.expires or pending.runtime_scope != session.runtime.scope
                or not self.permitted(session)):
            return "A confirmação expirou. Peça para excluir o lembrete novamente."
        if not answer:
            return "Tudo bem. Mantive o lembrete."
        try:
            await self.reminders.delete(pending.reminder_id, pending.revision, pending.status)
        except ReminderError as error:
            return ERRORS.get(str(error), "Não consegui excluir o lembrete.")
        return "Lembrete excluído."
