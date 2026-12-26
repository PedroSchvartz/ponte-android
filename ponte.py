"""Nucleo do ponte_android: acoes no celular Android a partir do PC.

Camada fina sobre uiautomator2 (openatx, MIT) -- NAO reimplementa adb. A lib ja
entrega tap/swipe/screenshot/dump-de-UI/keys/tap-by e input unicode (clipboard +
IME, resolve o acento do PT-BR que quebra no `adb input text` cru).

Agnostico de interface: retorna dados, levanta `ErroPonte`, nunca imprime nem
encerra o processo. A CLI (`cli.py`, incl. --json) e uma casca fina sobre isto.
Ver CLAUDE.md e planning/plano.md.
"""
from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from time import strftime
from typing import Any

__version__ = "0.2.0"


class ErroPonte(Exception):
    """Falha esperada (sem aparelho, conexao recusada, elemento nao achado)."""


_SETUP = "rode o setup do README no seu terminal (uiautomator2 nao parece instalado)"

_DIR_PRINTS = Path("prints")   # onde as capturas sem nome explicito se acumulam


def _adb():
    try:
        import adbutils
    except ImportError as e:                       # adbutils vem junto do uiautomator2
        raise ErroPonte(_SETUP) from e
    return adbutils.adb


def _u2():
    try:
        import uiautomator2 as u2
    except ImportError as e:
        raise ErroPonte(_SETUP) from e
    return u2


@dataclass
class Dispositivo:
    serial: str
    estado: str                # "device", "offline", "unauthorized", ...
    modelo: str | None = None


def listar_dispositivos() -> list[Dispositivo]:
    """`adb devices`: o que o PC enxerga (USB ou wireless ja pareado)."""
    adb = _adb()
    out: list[Dispositivo] = []
    for it in adb.list():                          # AdbDeviceInfo(serial, state)
        modelo = None
        if it.state == "device":                   # so da pra ler prop de quem esta online
            try:
                modelo = adb.device(it.serial).prop.model
            except Exception:
                pass
        out.append(Dispositivo(serial=it.serial, estado=it.state, modelo=modelo))
    return out


def conectar_wireless(endereco: str) -> str:
    """`adb connect ip[:porta]` (porta default 5555). Retorna a msg do adb."""
    if ":" not in endereco:
        endereco = f"{endereco}:5555"
    try:
        return _adb().connect(endereco, timeout=5.0)
    except Exception as e:
        raise ErroPonte(f"falha ao conectar em {endereco}: {e}") from e


def reiniciar_agente(serial: str | None = None) -> None:
    """Derruba o agente uiautomator2 do aparelho (destrava o 'UiAutomationService already
    registered'); o proximo comando o sobe de novo sozinho."""
    try:
        d = _adb().device(serial) if serial else _adb().device()
        for pkg in ("com.github.uiautomator", "com.github.uiautomator.test"):
            d.shell(f"am force-stop {pkg}")
        d.shell("pkill -f uiautomator")
    except Exception as e:
        raise ErroPonte(f"nao consegui reiniciar o agente: {e}") from e


_SCRCPY_SETUP = (
    "scrcpy nao encontrado. Instale no seu terminal (ex.: `winget install "
    "Genymobile.scrcpy` ou `scoop install scrcpy`), com o `scrcpy` no PATH -- ou passe "
    "--bin CAMINHO."
)


def caminho_scrcpy(hint: str | None = None) -> str:
    """Acha o executavel do scrcpy: --bin, env PONTE_SCRCPY, ou PATH. Senao, ErroPonte."""
    for cand in (hint, os.environ.get("PONTE_SCRCPY")):
        if cand and Path(cand).exists():
            return str(cand)
    achado = shutil.which("scrcpy")
    if achado:
        return achado
    raise ErroPonte(_SCRCPY_SETUP)


def comando_mirror(serial: str | None = None, hint: str | None = None,
                   extra: list[str] | None = None) -> list[str]:
    """Monta o comando do scrcpy (espelho ao vivo).

    scrcpy fala adb direto (nao usa o uiautomator2) e entrega a tela em baixa latencia,
    com controle por mouse/teclado. Aqui so montamos o argv; a CLI e que dispara.
    """
    cmd = [caminho_scrcpy(hint)]
    if serial:
        cmd += ["-s", serial]
    if extra:
        cmd += list(extra)
    return cmd


class Shell:
    """So o shell do aparelho (adb), SEM subir o agente uiautomator2: ~1 s mais rapido e nao
    depende do agente estar saudavel. E o que os atalhos (volume, brilho, estado...) usam."""

    def __init__(self, serial: str | None = None) -> None:
        try:
            self._dev = _adb().device(serial) if serial else _adb().device()
        except Exception as e:
            raise ErroPonte(f"nenhum aparelho adb encontrado ({e}); veja `ponte devices`") from e
        self.serial = self._dev.serial

    def shell(self, cmd: str) -> str:
        return self._dev.shell(cmd)


class Ponte:
    """Conexao com UM aparelho via uiautomator2. Reusavel (mantem 1 agente RPC vivo)."""

    # nomes amigaveis aceitos por d.press(); membership valida a entrada do usuario
    _TECLAS = frozenset({
        "back", "home", "menu", "recent", "enter", "delete", "search",
        "up", "down", "left", "right", "center",
        "volume_up", "volume_down", "volume_mute", "power", "camera",
    })

    def __init__(self, serial: str | None = None) -> None:
        u2 = _u2()
        try:
            self.d = u2.connect(serial) if serial else u2.connect()
        except Exception as e:
            alvo = f" {serial}" if serial else ""
            raise ErroPonte(
                f"nao consegui falar com o agente uiautomator2 no aparelho{alvo}: {e}. "
                f"O aparelho aparece como 'device' em `ponte devices` e o setup foi rodado?"
            ) from e

    @property
    def serial(self) -> str:
        return self.d.serial

    def info(self) -> dict[str, Any]:
        """Round-trip leve ao agente (serve de ping/piso de benchmark)."""
        return dict(self.d.info)

    def clipboard(self) -> str | None:
        """Le o texto copiado no aparelho.

        Android 10+ so deixa o teclado ATIVO ler a area de transferencia, entao isto
        depende do IME do uiautomator2 estar ativo; se vier vazio com algo copiado,
        e provavelmente isso (mesmo IME do input unicode -- proximo passo do setup).
        """
        return self.d.clipboard

    def grab(self):
        """Captura a tela e devolve a imagem PIL (sem salvar) -- base do screenshot/bench."""
        return self.d.screenshot()

    def screenshot(self, destino: Path | None = None) -> Path:
        """Captura a tela. Salva em `destino` ou em prints/screenshot_<ts>.png."""
        if destino is None:
            destino = _DIR_PRINTS / f"screenshot_{strftime('%Y%m%d_%H%M%S')}.png"
        destino = Path(destino)
        img = self.grab()
        if destino.suffix.lower() in (".jpg", ".jpeg") and img.mode != "RGB":
            img = img.convert("RGB")               # jpg nao aceita alfa
        destino.parent.mkdir(parents=True, exist_ok=True)
        img.save(destino)
        return destino

    def tap(self, x: int, y: int) -> None:
        self.d.click(x, y)

    def swipe(self, x1: int, y1: int, x2: int, y2: int, ms: int = 300) -> None:
        self.d.swipe(x1, y1, x2, y2, duration=ms / 1000.0)   # u2 usa segundos

    def key(self, nome: str) -> None:
        nome = nome.lower()
        if nome not in self._TECLAS:
            conhecidas = ", ".join(sorted(self._TECLAS))
            raise ErroPonte(f"tecla '{nome}' desconhecida. Conhecidas: {conhecidas}")
        self.d.press(nome)

    def text(self, conteudo: str) -> None:
        """Digita texto unicode no campo em foco.

        `send_keys` usa o IME do uiautomator2 (clipboard) para unicode. Se o acento
        sair errado no aparelho, falta habilitar esse IME -- proximo passo do setup.
        """
        self.d.send_keys(conteudo)

    def shell(self, cmd: str) -> str:
        """Roda um comando no shell do aparelho e devolve o texto (usado pelos atalhos)."""
        return self.d.adb_device.shell(cmd)

    def hora_aparelho(self) -> str:
        """Relogio do aparelho no formato do logcat (`MM-DD HH:MM:SS.mmm`)."""
        return self.d.adb_device.shell("date +'%m-%d %H:%M:%S.000'").strip()

    def logcat(self, desde: str | None = None, nivel: str = "W", buffers: str = "main,system,crash",
               linhas: int | None = None) -> str:
        """Texto cru do logcat (`-d`, threadtime) a partir de `desde` (hora do aparelho)."""
        if nivel not in "VDIWEF" or len(nivel) != 1:
            raise ErroPonte(f"nivel de log invalido: {nivel!r} (use V D I W E F)")
        corte = f"-T '{desde}'" if desde else (f"-t {int(linhas)}" if linhas else "-t 2000")
        return self.d.adb_device.shell(f"logcat -d -v threadtime -b {buffers} {corte} *:{nivel}")

    def pids(self, pacote: str) -> frozenset[int]:
        if not pacote or not all(c.isalnum() or c in "._" for c in pacote):
            return frozenset()              # entra num shell: so nome de pacote valido
        out = self.d.adb_device.shell(f"pidof {pacote}").split()
        return frozenset(int(x) for x in out if x.isdigit())

    def dump_ui(self) -> str:
        """XML da hierarquia visivel (texto/id/bounds) -- base do tap-by."""
        return self.d.dump_hierarchy()

    def tap_by(self, seletor: str) -> None:
        """Toca por texto, descricao (content-desc), resource-id ou, por ultimo, trecho que contenha
        o seletor. Casa o PRIMEIRO elemento da ordem; seja especifico se houver varios.

        A descricao entra porque muitos botoes (ex.: calculadora) so a tem, e e o que o
        `ui --compacto` mostra como `d`.
        """
        for alvo in (self.d(text=seletor), self.d(description=seletor),
                     self.d(resourceId=seletor),
                     # por ultimo, "contem": rotulos vem com espaco/pontuacao ("  Pesquisar apps")
                     self.d(textContains=seletor), self.d(descriptionContains=seletor)):
            if alvo.exists:
                break
        else:
            raise ErroPonte(f"nenhum elemento com texto/descricao/id '{seletor}' na tela")
        alvo.click()
