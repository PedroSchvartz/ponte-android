"""Atalhos do celular: os controles que uma IA (ou voce) mais usa, sem decorar comando de adb.

volume, brilho, tela (ligar/apagar/desbloquear), abrir/fechar app, apps, url, wifi/dados/
bluetooth/aviao, girar, painel, naoperturbe e `estado` (retrato do aparelho numa chamada).

Cada atalho recebe `sh` (executa um comando no shell do aparelho e devolve o texto), os
argumentos posicionais e as opcoes, e devolve um dict com o ANTES/DEPOIS real (le o valor de
volta: o aparelho pode limitar o pedido). Sem aparelho nos testes: `sh` e falso.
Entrada que vai para o shell do aparelho e sempre validada ou escapada.
"""
from __future__ import annotations

import re
import shlex
import time
from typing import Any, Callable

from ponte import ErroPonte

Sh = Callable[[str], str]
_dormir = time.sleep                      # trocado nos testes

_PKG = re.compile(r"^[A-Za-z][\w]*(\.[A-Za-z][\w]*)+$")
STREAMS = {"musica": 3, "toque": 2, "alarme": 4, "notificacao": 5, "chamada": 0}
# apps por CATEGORIA/ACAO do Android: funcionam em qualquer aparelho, sem saber o pacote
ALIASES: dict[str, list[str]] = {
    "calculadora": ["-a", "android.intent.action.MAIN", "-c", "android.intent.category.APP_CALCULATOR"],
    "calendario": ["-a", "android.intent.action.MAIN", "-c", "android.intent.category.APP_CALENDAR"],
    "contatos": ["-a", "android.intent.action.MAIN", "-c", "android.intent.category.APP_CONTACTS"],
    "galeria": ["-a", "android.intent.action.MAIN", "-c", "android.intent.category.APP_GALLERY"],
    "mapas": ["-a", "android.intent.action.MAIN", "-c", "android.intent.category.APP_MAPS"],
    "email": ["-a", "android.intent.action.MAIN", "-c", "android.intent.category.APP_EMAIL"],
    "musica": ["-a", "android.intent.action.MAIN", "-c", "android.intent.category.APP_MUSIC"],
    "mensagens": ["-a", "android.intent.action.MAIN", "-c", "android.intent.category.APP_MESSAGING"],
    "navegador": ["-a", "android.intent.action.MAIN", "-c", "android.intent.category.APP_BROWSER"],
    "camera": ["-a", "android.media.action.STILL_IMAGE_CAMERA"],
    "configuracoes": ["-a", "android.settings.SETTINGS"],
    "telefone": ["-a", "android.intent.action.DIAL"],
}


# ---------- helpers -------------------------------------------------------------

def _int(v: str, nome: str, lo: int, hi: int) -> int:
    try:
        n = int(float(v.rstrip("%")))
    except ValueError:
        raise ErroPonte(f"{nome}: esperava um numero, recebi {v!r}") from None
    if not lo <= n <= hi:
        raise ErroPonte(f"{nome}: {n} fora de {lo}..{hi}")
    return n


def _um(args: list[str], uso: str) -> str:
    if len(args) != 1:
        raise ErroPonte(f"uso: {uso}")
    return args[0].strip().lower()


def _onoff(args: list[str], uso: str) -> bool:
    v = _um(args, uso)
    if v in ("on", "ligar", "1", "true"):
        return True
    if v in ("off", "desligar", "0", "false"):
        return False
    raise ErroPonte(f"uso: {uso}")


def _pacote_valido(p: str) -> str:
    if not _PKG.match(p):
        raise ErroPonte(f"nome de pacote invalido: {p!r}")
    return p


# ---------- volume / brilho -----------------------------------------------------

def _ler_volume(sh: Sh, stream: int) -> tuple[int, int]:
    m = re.search(r"volume is (\d+) in range \[\d+\.\.(\d+)\]",
                  sh(f"cmd media_session volume --stream {stream} --get"))
    if not m:
        raise ErroPonte("nao consegui ler o volume (Android 11+ necessario)")
    return int(m.group(1)), int(m.group(2))


def volume(sh: Sh, args: list[str], *, stream: str = "musica", **_) -> dict[str, Any]:
    """volume [up|down|mudo|0-100]  -- sem argumento so le. Numero = percentual da escala."""
    if stream not in STREAMS:
        raise ErroPonte(f"--stream: {sorted(STREAMS)}")
    n = STREAMS[stream]
    antes, maximo = _ler_volume(sh, n)
    if args:
        a = _um(args, "volume [up|down|mudo|0-100]")
        if a in ("up", "mais", "+"):
            alvo = min(antes + 1, maximo)
        elif a in ("down", "menos", "-"):
            alvo = max(antes - 1, 0)
        elif a in ("mudo", "mute"):
            alvo = 0
        else:
            alvo = round(_int(a, "volume", 0, 100) * maximo / 100)
        # `cmd audio set-volume` aplica (Android 12+); `media_session --set` aceita e IGNORA em
        # alguns aparelhos (visto num Moto G84, Android 15) -- por isso le de volta e so entao tenta o outro.
        sh(f"cmd audio set-volume {n} {alvo}")
        if _ler_volume(sh, n)[0] != alvo:
            sh(f"cmd media_session volume --stream {n} --set {alvo}")
    depois, _m = _ler_volume(sh, n)
    return {"stream": stream, "de": antes, "para": depois, "max": maximo,
            "pct": round(depois * 100 / maximo)}


def _ler_brilho(sh: Sh) -> tuple[int, bool]:
    b, modo = (sh("settings get system screen_brightness; settings get system screen_brightness_mode")
               .split() + ["0", "0"])[:2]
    return int(b) if b.isdigit() else 0, modo == "1"


def brilho(sh: Sh, args: list[str], **_) -> dict[str, Any]:
    """brilho [up|down|auto|0-100]  -- numero = percentual (0 vira o minimo, nunca tela preta)."""
    antes, auto_antes = _ler_brilho(sh)
    if args:
        a = _um(args, "brilho [up|down|auto|0-100]")
        if a == "auto":
            sh("settings put system screen_brightness_mode 1")
        else:
            if a in ("up", "mais", "+"):
                pct = min(round(antes * 100 / 255) + 10, 100)
            elif a in ("down", "menos", "-"):
                pct = max(round(antes * 100 / 255) - 10, 0)
            else:
                pct = _int(a, "brilho", 0, 100)
            val = max(1, round(pct * 255 / 100))
            sh(f"settings put system screen_brightness_mode 0; settings put system screen_brightness {val}")
    depois, auto = _ler_brilho(sh)
    return {"de": antes, "para": depois, "max": 255, "pct": round(depois * 100 / 255), "auto": auto,
            "auto_antes": auto_antes}


# ---------- tela ----------------------------------------------------------------

def _acordada(sh: Sh) -> bool:
    return "Awake" in sh("dumpsys power | grep mWakefulness=")


def _bloqueada(sh: Sh) -> bool:
    return "showing=true" in sh("dumpsys window policy | grep 'showing='")


def tela(sh: Sh, args: list[str], **_) -> dict[str, Any]:
    """tela on|off|desbloquear|timeout <seg>|manter on|off"""
    if not args:
        raise ErroPonte("uso: tela on|off|desbloquear|timeout <seg>|manter on|off")
    a, resto = args[0].lower(), args[1:]
    if a == "on":
        sh("input keyevent 224")
    elif a == "off":
        sh("input keyevent 223")
    elif a == "desbloquear":
        sh("input keyevent 224; wm dismiss-keyguard")
        _dormir(0.4)
        if _bloqueada(sh):
            return {"ok": False, "acordada": _acordada(sh), "bloqueada": True,
                    "error": "a tela tem senha/PIN/biometria: desbloqueie manualmente "
                             "(a ponte nao digita credenciais)"}
    elif a == "timeout":
        seg = _int(_um(resto, "tela timeout <seg>"), "timeout", 5, 36000)
        sh(f"settings put system screen_off_timeout {seg * 1000}")
        return {"timeout_s": seg}
    elif a == "manter":
        on = _onoff(resto, "tela manter on|off")
        sh(f"svc power stayon {'true' if on else 'false'}")
        return {"manter_acordada_no_usb": on}
    else:
        raise ErroPonte("uso: tela on|off|desbloquear|timeout <seg>|manter on|off")
    _dormir(0.4)
    return {"acordada": _acordada(sh), "bloqueada": _bloqueada(sh)}


# ---------- apps ----------------------------------------------------------------

def _lanchaveis(sh: Sh) -> list[str]:
    out = sh("cmd package query-activities --brief -a android.intent.action.MAIN "
             "-c android.intent.category.LAUNCHER")
    return sorted(set(re.findall(r"^\s+([A-Za-z][\w.]*)/[\w.$]+\s*$", out, re.M)))


def apps(sh: Sh, args: list[str], **_) -> dict[str, Any]:
    """apps [filtro]  -- pacotes com icone no launcher (use o nome daqui em `abrir`)."""
    filtro = " ".join(args).lower()
    lista = [p for p in _lanchaveis(sh) if filtro in p.lower()]
    return {"apps": lista, "total": len(lista)}


def _resolver(sh: Sh, nome: str) -> str:
    """Nome de pacote exato, ou trecho que case com UM unico app do launcher."""
    if _PKG.match(nome):
        return nome
    todos = _lanchaveis(sh)
    achados = [p for p in todos if nome.lower() in p.lower()]
    exato = [p for p in achados if p.lower().endswith("." + nome.lower())]
    if len(achados) == 1:
        return achados[0]
    if len(exato) == 1:
        return exato[0]
    if not achados:
        raise ErroPonte(f"nenhum app casa com {nome!r}; veja `ponte apps`")
    raise ErroPonte(f"{nome!r} casa com varios apps, seja especifico: {', '.join(achados[:8])}")


def abrir(sh: Sh, args: list[str], **_) -> dict[str, Any]:
    """abrir <app>  -- apelido (calculadora, camera, configuracoes...), pacote, ou trecho do pacote."""
    if not args:
        raise ErroPonte("uso: abrir <app>   (apelidos: " + ", ".join(sorted(ALIASES)) + ")")
    nome = " ".join(args).strip()
    if nome.lower() in ALIASES:
        out = sh("am start " + " ".join(ALIASES[nome.lower()]))
        if "Error" in out:
            raise ErroPonte(f"o aparelho nao tem app para {nome!r}: {out.strip()[-120:]}")
        return {"app": nome.lower()}
    pkg = _resolver(sh, nome)
    out = sh(f"monkey -p {pkg} -c android.intent.category.LAUNCHER 1")
    if "No activities found" in out or "aborted" in out:
        raise ErroPonte(f"{pkg} nao tem tela inicial para abrir (instalado? tem icone?)")
    return {"app": pkg}


def fechar(sh: Sh, args: list[str], **_) -> dict[str, Any]:
    """fechar <app>  -- encerra o app (force-stop). Nao apaga dados."""
    if not args:
        raise ErroPonte("uso: fechar <app>")
    pkg = _resolver(sh, " ".join(args).strip())
    sh(f"am force-stop {pkg}")
    return {"app": pkg}


def url(sh: Sh, args: list[str], **_) -> dict[str, Any]:
    """url <http(s)://...>  -- abre no navegador padrao."""
    if len(args) != 1 or not re.match(r"^https?://\S+$", args[0]):
        raise ErroPonte("uso: url http(s)://endereco")
    sh(f"am start -a android.intent.action.VIEW -d {shlex.quote(args[0])}")
    return {"url": args[0]}


# ---------- rede / rotacao / paineis / dnd --------------------------------------

def _rede(nome: str, cmd_on: str, cmd_off: str, derruba_adb_sem_fio: str | None):
    def f(sh: Sh, args: list[str], *, serial: str = "", forcar: bool = False, **_):
        on = _onoff(args, f"{nome} on|off")
        sem_fio = ":" in serial or "adb-tls" in serial
        if sem_fio and not forcar and derruba_adb_sem_fio == ("on" if on else "off"):
            raise ErroPonte(f"{nome} {'on' if on else 'off'} derruba a conexao adb sem fio "
                            f"({serial}) e voce perde o controle; use --forcar se tem certeza")
        sh(cmd_on if on else cmd_off)
        return {"pedido": "on" if on else "off"}
    f.__doc__ = f"{nome} on|off"
    return f


wifi = _rede("wifi", "svc wifi enable", "svc wifi disable", "off")
dados = _rede("dados", "svc data enable", "svc data disable", None)
bluetooth = _rede("bluetooth", "svc bluetooth enable", "svc bluetooth disable", None)
aviao = _rede("aviao", "cmd connectivity airplane-mode enable",
              "cmd connectivity airplane-mode disable", "on")


def girar(sh: Sh, args: list[str], **_) -> dict[str, Any]:
    """girar auto|retrato|paisagem"""
    a = _um(args, "girar auto|retrato|paisagem")
    if a == "auto":
        sh("settings put system accelerometer_rotation 1")
    elif a in ("retrato", "paisagem"):
        sh("settings put system accelerometer_rotation 0; "
           f"settings put system user_rotation {0 if a == 'retrato' else 1}")
    else:
        raise ErroPonte("uso: girar auto|retrato|paisagem")
    return {"rotacao": a}


def painel(sh: Sh, args: list[str], **_) -> dict[str, Any]:
    """painel notificacoes|rapido|fechar"""
    a = _um(args, "painel notificacoes|rapido|fechar")
    cmd = {"notificacoes": "expand-notifications", "rapido": "expand-settings", "fechar": "collapse"}.get(a)
    if not cmd:
        raise ErroPonte("uso: painel notificacoes|rapido|fechar")
    sh(f"cmd statusbar {cmd}")
    return {"painel": a}


def naoperturbe(sh: Sh, args: list[str], **_) -> dict[str, Any]:
    """naoperturbe on|off"""
    on = _onoff(args, "naoperturbe on|off")
    sh(f"cmd notification set_dnd {'on' if on else 'off'}")
    return {"ativo": sh("settings get global zen_mode").strip() not in ("", "0")}


# ---------- estado --------------------------------------------------------------

_ESTADO_CMD = (
    "echo @@vol; cmd media_session volume --stream 3 --get | tail -1; "
    "echo @@bri; settings get system screen_brightness; settings get system screen_brightness_mode; "
    "echo @@pow; dumpsys power | grep mWakefulness=; dumpsys window policy | grep 'showing='; "
    "echo @@foco; dumpsys window | grep mCurrentFocus; "
    "echo @@bat; dumpsys battery | grep -E 'level:|powered:|status:'; "
    "echo @@cfg; settings get global wifi_on; settings get global airplane_mode_on; "
    "settings get global mobile_data; settings get global bluetooth_on; "
    "settings get system accelerometer_rotation; settings get system user_rotation; "
    "settings get global zen_mode; settings get system screen_off_timeout; "
    "echo @@dev; getprop ro.product.model; getprop ro.build.version.release; wm size"
)


def parse_estado(txt: str) -> dict[str, Any]:
    sec: dict[str, list[str]] = {}
    atual = ""
    for ln in txt.splitlines():
        if ln.startswith("@@"):
            atual = ln[2:].strip()
            sec[atual] = []
        elif atual:
            sec[atual].append(ln.strip())
    e: dict[str, Any] = {}
    m = re.search(r"volume is (\d+) in range \[\d+\.\.(\d+)\]", " ".join(sec.get("vol", [])))
    if m:
        e["volume_pct"] = round(int(m.group(1)) * 100 / int(m.group(2)))
    b = sec.get("bri", [])
    if len(b) >= 2 and b[0].isdigit():
        e["brilho_pct"] = round(int(b[0]) * 100 / 255)
        e["brilho_auto"] = b[1] == "1"
    pw = " ".join(sec.get("pow", []))
    e["tela_acordada"] = "mWakefulness=Awake" in pw
    e["bloqueada"] = "showing=true" in pw
    f = re.search(r"mCurrentFocus=Window\{\S+ \S+ ([\w.]+)/", " ".join(sec.get("foco", [])))
    e["app_em_foco"] = f.group(1) if f else None
    bat = " ".join(sec.get("bat", []))
    nivel = re.search(r"level: (\d+)", bat)
    if nivel:
        e["bateria_pct"] = int(nivel.group(1))
    e["carregando"] = "powered: true" in bat
    c = sec.get("cfg", []) + [""] * 8
    e.update(wifi=c[0] == "1", aviao=c[1] == "1", dados_moveis=c[2] == "1", bluetooth=c[3] == "1",
             rotacao_auto=c[4] == "1", nao_perturbe=c[6] not in ("", "0", "null"),
             tela_timeout_s=int(c[7]) // 1000 if c[7].isdigit() else None)
    d = sec.get("dev", []) + [""] * 3
    e.update(modelo=d[0], android=d[1], tela_px=d[2].replace("Physical size:", "").strip())
    return e


def estado(sh: Sh, args: list[str], **_) -> dict[str, Any]:
    """estado  -- retrato do aparelho (tela, app em foco, bateria, volume, brilho, redes) numa chamada."""
    return parse_estado(sh(_ESTADO_CMD))


# nome -> (funcao, ajuda curta, muda a tela?, opcoes extras da CLI)
REGISTRO: dict[str, tuple[Callable[..., dict[str, Any]], str, bool, tuple]] = {
    "estado": (estado, "retrato do aparelho: tela, app em foco, bateria, volume, brilho, redes", False, ()),
    "volume": (volume, "volume [up|down|mudo|0-100]  (sem argumento: le)", False,
               (("--stream", {"default": "musica", "choices": sorted(STREAMS),
                              "help": "qual volume (default musica)"}),)),
    "brilho": (brilho, "brilho [up|down|auto|0-100]  (sem argumento: le)", False, ()),
    "tela": (tela, "tela on|off|desbloquear|timeout <seg>|manter on|off", True, ()),
    "abrir": (abrir, "abrir <app>: apelido, pacote ou trecho do pacote", True, ()),
    "fechar": (fechar, "fechar <app>: encerra o app (nao apaga dados)", True, ()),
    "apps": (apps, "apps [filtro]: pacotes com icone no launcher", False, ()),
    "url": (url, "url <http(s)://...>: abre no navegador padrao", True, ()),
    "wifi": (wifi, "wifi on|off", False, (("--forcar", {"action": "store_true",
             "help": "aceita derrubar o adb sem fio"}),)),
    "dados": (dados, "dados on|off (dados moveis)", False, ()),
    "bluetooth": (bluetooth, "bluetooth on|off", False, ()),
    "aviao": (aviao, "aviao on|off (modo aviao)", False, (("--forcar", {"action": "store_true",
              "help": "aceita derrubar o adb sem fio"}),)),
    "girar": (girar, "girar auto|retrato|paisagem", True, ()),
    "painel": (painel, "painel notificacoes|rapido|fechar", True, ()),
    "naoperturbe": (naoperturbe, "naoperturbe on|off", False, ()),
}
