"""Terminal (logcat) do celular: le, classifica e resume o que importa -- crash, ANR, erro, aviso.

Puro (sem aparelho): recebe texto `logcat -v threadtime`, devolve dados. O aparelho e o
relogio ficam em `ponte.Ponte` / `vigia.Vigia`. O logcat de um Android tem MUITO ruido de
sistema (ex.: `avc: denied`, `libc: Access denied finding property`), entao so entra o que
e do app em primeiro plano (pid do pacote) ou de tags de runtime de app (flutter, chromium...).
"""
from __future__ import annotations

import re
from typing import Any, Callable

_LINHA = re.compile(
    r"^(\d\d-\d\d \d\d:\d\d:\d\d\.\d{3})\s+(\d+)\s+(\d+)\s+([VDIWEF])\s+(.*?)\s*:\s?(.*)$")

NIVEIS = "VDIWEF"
# tags de runtime de app: relevantes mesmo sem saber o pid (o app pode ter morrido e renascido)
TAGS_APP = frozenset({"flutter", "AndroidRuntime", "DartVM", "dart", "System.err", "chromium",
                      "cr_console", "WebView", "ReactNativeJS", "unity", "Unity"})
MSG_MAX = 200


def parse(linha: str) -> dict[str, Any] | None:
    m = _LINHA.match(linha)
    if not m:
        return None                       # "--------- beginning of main", linha em branco
    hora, pid, _tid, nivel, tag, msg = m.groups()
    return {"hora": hora, "pid": int(pid), "nivel": nivel, "tag": tag, "msg": msg}


def parse_texto(texto: str) -> list[dict[str, Any]]:
    return [e for e in map(parse, texto.splitlines()) if e]


def tipo(e: dict[str, Any], pids: frozenset[int] = frozenset()) -> str | None:
    """'crash' | 'anr' | 'erro' | 'aviso' | None (ruido). `pids` = pids do app em foco."""
    msg, tag, nv = e["msg"], e["tag"], e["nivel"]
    if msg.startswith("FATAL EXCEPTION") or "Fatal signal" in msg or "*** *** ***" in msg:
        return "crash"
    if tag == "ActivityManager" and msg.startswith("ANR in"):
        return "anr"
    if nv in "EF" and (e["pid"] in pids or tag in TAGS_APP):
        return "erro"
    if nv == "W" and (e["pid"] in pids or tag in TAGS_APP):
        return "aviso"
    return None


def precisa_pids(eventos: list[dict[str, Any]]) -> bool:
    """So vale perguntar os pids ao aparelho se sobrou E/W de tag desconhecida a decidir."""
    return any(e["nivel"] in "EWF" and e["tag"] not in TAGS_APP for e in eventos)


def resumir(eventos: list[dict[str, Any]], pids: frozenset[int] = frozenset(),
            limite: int = 30) -> dict[str, Any]:
    """{crash, anr, erros, avisos, linhas[, linhas_total]}. Repetidas seguidas viram `x`."""
    sel = [(tipo(e, pids), e) for e in eventos]
    sel = [(t, e) for t, e in sel if t]
    linhas: list[dict[str, Any]] = []
    for t, e in sel:
        msg = e["msg"] if len(e["msg"]) <= MSG_MAX else e["msg"][:MSG_MAX - 1] + "…"
        if linhas and (linhas[-1]["tag"], linhas[-1]["msg"], linhas[-1]["tipo"]) == (e["tag"], msg, t):
            linhas[-1]["x"] = linhas[-1].get("x", 1) + 1
            continue
        linhas.append({"hora": e["hora"], "tipo": t, "tag": e["tag"], "msg": msg})
    r: dict[str, Any] = {
        "crash": any(t == "crash" for t, _ in sel),
        "anr": any(t == "anr" for t, _ in sel),
        "erros": sum(t == "erro" for t, _ in sel),
        "avisos": sum(t == "aviso" for t, _ in sel),
    }
    if linhas:
        r["linhas"] = linhas[:limite]
        if len(linhas) > limite:
            r["linhas_total"] = len(linhas)     # nunca corta em silencio
    return r


def ler(texto: str, pids_de: Callable[[], frozenset[int]] | None = None,
        limite: int = 30) -> dict[str, Any]:
    """Texto do logcat -> resumo; pergunta os pids (pids_de) so se for preciso."""
    ev = parse_texto(texto)
    pids = pids_de() if (pids_de and precisa_pids(ev)) else frozenset()
    return resumir(ev, pids, limite)
