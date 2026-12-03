"""Triagem local de uma abertura por voz em português."""

import logging
import re
import unicodedata

from config import settings
from diagnostics import PANEL_LOG

logger = logging.getLogger(__name__)

_LEAD = re.compile(
    r"^(?:(?:ei|oi|ola|bom dia|boa tarde|boa noite|juvenal|juvehnal|por favor|entao|"
    r"agora|e|mas)\b[\s,!.:;?!-]*)+")
_QUESTION = re.compile(
    r"^(?:o que|(?:sao )?que horas?|que dia|que temperatura|qual|quais|cade|"
    r"quanto|quanta|quantos|quantas|como|onde|aonde|quando|quem|por que|porque|pra que|"
    r"para que|sera que|voce (?:sabe|conhece|tem|acha|lembra)|"
    r"tem (?:previsao|chance|como)|(?:a )?previsao (?:do tempo|de chuva|para|pra)|"
    r"(?:(?:hoje|amanha) )?(?:vai|esta|ta) (?:chover|chovendo|ventar|frio|quente))\b")
_REQUEST = re.compile(
    r"^(?:(?:voce )?(?:pode|poderia|consegue|conseguiria)(?: (?:me|nos))?|"
    r"(?:quero|queria|gostaria de|preciso) (?:saber|ouvir|ver|aprender|uma receita|"
    r"ajuda|de ajuda|que)|faz um favor)\b")
_COMMAND = re.compile(
    r"^(?:ajud[ae]|lig[au]e?|ligar|deslig[au]e?|desligar|acend[ae]|acender|"
    r"apag[au]e?|apagar|abr[ae]|abrir|fech[ae]|fechar|toc[ae]|tocar|"
    r"paus[ae]|pausar|continu[ae]|continuar|par[ae]|parar|aument[ae]|aumentar|"
    r"diminu[aei]|diminuir|baix[ae]|baixar|coloc[au]e?|colocar|mud[ae]|mudar|"
    r"troc[au]e?|trocar|ativ[ae]|ativar|desativ[ae]|desativar|ajust[ae]|ajustar|"
    r"dig[ae]|diz|dizer|fal[ae]|falar|mostr[ae]|mostar|mostrar|"
    r"cont[ae]|contar|explic[au]e?|explicar|pesquis[ae]|pesquisar|busc[au]e?|buscar|"
    r"consult[ae]|consultar|resum[ae]|resumir|lei[ae]|ler|calcul[ae]|calcular|"
    r"traduz[a]?|traduzir|escrev[ae]|escrever|cri[ae]|criar|faz|faca|fazer|"
    r"lembra|lembre|lembrar|mand[ae]|mandar|envi[ae]|enviar|program[ae]|programar|"
    r"cancel[ae]|cancelar|execut[ae]|executar)\b")
_REPORTED = re.compile(
    r"^(?:como (?:eu |a gente )?(?:dizia|(?:estava|tava) (?:dizendo|falando))|"
    r"(?:(?:eu|ele|ela|a gente|voce) )?(?:disse|dizia|falei|falou|perguntei|perguntou|estava falando))\b")
_POLITE = re.compile(r"\bpor favor$")
_TARGET = re.compile(r"^(?:a |o |as |os )?(?:luz(?:es)?|lampada|ventilador|ar condicionado|"
                     r"televisao|tv|musica|volume|alarme|temporizador|tomada|cortina)\b")
_REQUEST_LEAD = re.compile(r"^(?:(?:eu )?(?:quero|queria|preciso) (?:que |de )?)?(?:nao )?(?:me |nos )?")
_SHORT_QUERY = re.compile(r"^(?:horario|temperatura|clima|noticias|cotacao) (?:de |do |da |em |para )?\w+")
_FRAGMENT = frozenset({
    "sim", "nao", "aham", "uhum", "ta", "ok", "que", "a", "o", "eu", "entao",
    "obrigado", "obrigada", "valeu", "juve", "juvena",
    "qual e", "o que", "como e", "onde fica", "tem como", "sera que", "me diga", "me diz", "me fale",
    "pode", "poderia", "voce pode", "voce poderia", "consegue", "voce consegue", "conseguiria",
    "liga a", "desliga a", "pode me", "voce pode me", "quero que", "quero saber", "preciso saber", "gostaria de saber",
})


def normalized(text):
    return " ".join("".join(char for char in unicodedata.normalize("NFKD", text.casefold())
                            if not unicodedata.combining(char)).split())


def opening_intent(text):
    phrase = _LEAD.sub("", normalized(text)).strip(" ,!.:;?!-")
    if not phrase or phrase in _FRAGMENT:
        return "wait"
    if _REPORTED.match(phrase):
        return "ignore"
    if _QUESTION.match(phrase):
        return "accept" if len(phrase.split()) >= 2 else "wait"
    if _REQUEST.match(phrase) and not phrase.startswith(("pode ser", "poderia ser")):
        return "accept"
    direct_request = _REQUEST_LEAD.sub("", phrase, count=1)
    if _COMMAND.match(direct_request):
        return "accept" if len(direct_request.split()) >= 2 else "wait"
    if (_TARGET.match(direct_request) and (direct_request != phrase or _POLITE.search(phrase))
            or _SHORT_QUERY.match(phrase)):
        return "accept"
    if text.rstrip().endswith("?") and len(phrase.split()) >= 2:
        return "accept"
    return "ignore"


def voice_opening(text, session):
    if not settings.voice_opening_filter:
        return "accept"
    try:
        result = opening_intent(text)
    except Exception:
        logger.warning("Sessão %s: filtro inicial indisponível; seguindo fluxo normal.",
                       session.session_id, extra=PANEL_LOG)
        return "accept"
    if result != "accept":
        logger.info("Sessão %s: triagem da abertura=%s", session.session_id, result, extra=PANEL_LOG)
    return result
