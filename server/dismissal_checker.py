"""Reconhece pedidos explícitos para encerrar a escuta."""

import re

from voice_opening import normalized

_DISMISSAL = re.compile(
    r"(?:tchau|ate (?:mais|logo|a proxima)|por hoje e so|e so isso|so isso|nada mais|"
    r"pode (?:ir|sair|descansar)|chega|para ai|pare ai|"
    r"(?:pode )?(?:pare|para|parar)(?: de (?:me )?(?:ouvir|escutar|conversar|falar)(?: comigo)?)?"
    r"(?: por aqui)?|"
    r"(?:pode |vamos )?(?:encerre|encerra|encerrar|finalize|finalizar|termine|terminar) "
    r"(?:(?:a|essa|esta|nossa) )?(?:conversa|escuta|sessao)(?: por aqui)?)")


def is_dismissal(text):
    phrase = normalized(text).strip(" ,.!?")
    phrase = re.sub(r"^(?:(?:juvenal|juvehnal|por favor|obrigad[oa]|valeu)\b[\s,!.-]*)+", "", phrase)
    phrase = re.sub(r"(?:(?:[ ,]+)(?:juvenal|juvehnal|por favor))+$", "", phrase)
    return bool(_DISMISSAL.fullmatch(phrase))
