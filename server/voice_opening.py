"""Instruções do modelo e descarte de artefatos na abertura por voz."""

import logging
import unicodedata

from diagnostics import PANEL_LOG

logger = logging.getLogger(__name__)

_OPENING_ARTIFACTS = {"juvenal", "juvehnal", "[ruido]", "[musica]", "[silencio]", "[inaudivel]"}
BACKGROUND_SPEECH = "[[FALA_AMBIENTE]]"
END_LISTENING = "[[ENCERRAR_ESCUTA]]"
VOICE_CONTROL_RESPONSES = {BACKGROUND_SPEECH, END_LISTENING}

VOICE_INSTRUCTIONS = (
    "Interprete a fala pelo sentido, pela provável pronúncia e pelo contexto da "
    "conversa. Aceite perguntas, pedidos, comandos, comentários e respostas curtas "
    "mesmo com transcrição imperfeita. Quando a pronúncia e o contexto apontarem "
    "para uma interpretação clara, corrija a fala mentalmente e responda ou use "
    "a ferramenta no mesmo turno. Peça um único detalhe se ainda houver uma "
    "dúvida que possa mudar a resposta ou a ação. "
    "Quando estiver claro que a pessoa quer que você encerre a escuta, devolva "
    f"somente {END_LISTENING}. Se ela pedir para parar uma atividade ou dispositivo, "
    "trate isso como um pedido sobre aquela atividade ou aquele dispositivo. "
    "Para diálogo claramente dirigido a terceiros ou ruído transcrito sem relação "
    f"com a conversa, devolva somente {BACKGROUND_SPEECH}. "
    "Use esses dois sinais sem chamar ferramentas. Na dúvida sobre a quem a fala "
    "se dirige, acolha uma fala plausível como parte da conversa."
)


def discard_opening_transcript(text, session):
    phrase = "".join(char for char in unicodedata.normalize("NFKD", text.casefold())
                     if not unicodedata.combining(char)).strip(" ,.!:;?-…\"'“”‘’")
    if phrase and phrase not in _OPENING_ARTIFACTS:
        return False
    logger.info("Sessão %s: transcrição sem fala útil na abertura; retomando escuta.",
                session.session_id, extra=PANEL_LOG)
    return True
