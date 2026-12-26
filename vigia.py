"""Vigia: a tela do celular avisa quando mudou e quando assentou (sem a IA estimar espera).

Dois usos sobre o mesmo motor:
  - `Vigia.agir(fn)`  -- baseline -> executa a acao -> bloqueia ate a tela ASSENTAR e
    devolve o que mudou (onde, quais textos apareceram/sumiram). Substitui o "sleep 2 e
    tira print" da IA. Tambem serve de `ponte wait` (sem acao).
  - `Vigia.observar()` -- gerador AO VIVO de eventos "assentou" (a tela mudou sozinha ou
    por acao), para a CLI `watch` publicar em JSONL e a IA ser acordada pelo Monitor.

Reaproveita do video_transcriber/stream_selector o DESENHO (nao o codigo, que traz
numpy/imagehash e dedup de frames que aqui nao servem): mudanca = fracao de pixels
"sujos" entre quadros, piso absoluto, e histerese -- so declara "assentou" apos
`min_gap` de quietude. Aqui so Pillow (a venv do ponte_android nao tem numpy).

Agnostico de interface: retorna dicts, nunca imprime. Relogios injetaveis (testes).
"""
from __future__ import annotations

import json
import re
import time
import xml.etree.ElementTree as ET
import logcat
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import strftime
from typing import Any, Callable, Iterator

from PIL import Image, ImageChops

# Defaults (valores do perfil TELA do video_transcriber: piso 0.02; min_gap menor que
# os 0.8 de la porque aqui a IA espera bloqueada e cada 100 ms conta).
FPS = 6.0              # ~ limite do grab do u2 (~140 ms/frame)
MIN_GAP_S = 0.5        # quietude que fecha a mudanca
PISO = 0.02            # fracao da tela que precisa mudar para contar
T_COR = 24             # diferenca de cor (0-255, em cinza) para o pixel contar
TOPO = 0.04            # ignora a barra de status (relogio/bateria mudam sozinhos)
LADO = 90              # largura do frame reduzido p/ comparar
TIMEOUT_S = 8.0        # espera maxima por assentar
TETO_S = 120.0          # nenhum listener espera mais que isso (um app que crasha nao pode prende-lo)
TETO_WATCH_S = 3600.0   # idem para `watch`/`log --seguir`, que sao longos por natureza
WATCH_S = 300.0         # duracao default do `watch`


def limitar(valor: float | None, padrao: float, teto: float = TETO_S) -> float:
    """Todo listener tem tempo maximo: None/<=0 -> padrao; acima do teto -> teto."""
    if valor is None or valor <= 0:
        return padrao
    return min(valor, teto)

INICIO_S = 2.0         # espera maxima pela mudanca COMECAR (acao que nao muda a tela)
PACOTE_RUIDO = "com.android.systemui"   # barra de status/relogio: fora do diff e do `ver`

_DIR_PRINTS = Path("prints")
ARQ_ACOES = _DIR_PRINTS / "acoes.jsonl"  # trilha das acoes feitas pela CLI (causa dos eventos)


# --- UI (uiautomator) -----------------------------------------------------

def _bounds(s: str) -> list[int] | None:
    try:                                    # "[x0,y0][x1,y1]"
        a, b = s.strip("[]").split("][")
        x0, y0 = a.split(",")
        x1, y1 = b.split(",")
        return [int(x0), int(y0), int(x1), int(y1)]
    except Exception:
        return None


def elementos(xml: str) -> list[dict[str, Any]]:
    """Elementos visiveis com texto/descricao (ou clicaveis com id), sem o ruido do systemui."""
    out: list[dict[str, Any]] = []
    for n in ET.fromstring(xml).iter("node"):
        if n.get("package") == PACOTE_RUIDO:
            continue
        t, d = n.get("text", ""), n.get("content-desc", "")
        rid = n.get("resource-id", "")
        clic = n.get("clickable") == "true"
        if not (t or d or (clic and rid)):
            continue
        e: dict[str, Any] = {"b": _bounds(n.get("bounds", ""))}
        if t:
            e["t"] = t
        if d:
            e["d"] = d
        if rid:
            e["id"] = rid.split("/")[-1]
        if clic:
            e["c"] = 1
        out.append(e)
    return out


def _pacote(xml: str) -> str | None:
    for n in ET.fromstring(xml).iter("node"):
        if n.get("package") and n.get("package") != PACOTE_RUIDO:
            return n.get("package")
    return None


def _rotulos(els: list[dict[str, Any]]) -> dict[str, tuple[int, int]]:
    """rotulo -> (y, x) do primeiro elemento que o tem (ordena o diff por posicao na tela)."""
    out: dict[str, tuple[int, int]] = {}
    for e in els:
        r = e.get("t") or e.get("d")
        if r and r not in out:
            b = e.get("b") or [0, 0, 0, 0]
            out[r] = (b[1], b[0])
    return out


def _curto(s: str, n: int = 80) -> str:
    return s if len(s) <= n else s[:n - 1] + "…"


def _chave(e: dict) -> tuple:
    return (e.get("id", ""), tuple(e.get("b") or ()))


def _so_digitos(a: str, b: str) -> bool:
    """Mudou so em numeros (relogio, data, temperatura, contador): provavel ruido."""
    return a != b and re.sub(r"\d", "", a) == re.sub(r"\d", "", b)


def diff_ui(antes: list[dict], depois: list[dict], limite: int = 60) -> dict[str, Any]:
    """O que mudou na UI, em tres listas (de cima para baixo, textos longos truncados):

    - `alterou`: o MESMO elemento (id + posicao) trocou de texto -- um campo digitado, um
      contador, um relogio. `so_digitos` marca quando so numeros mudaram (ruido provavel).
      Pegar isso pelo par posicional evita o ponto cego do diff por conjunto (digitar "7"
      quando ja existe um botao "7" nao muda o conjunto de rotulos).
    - `apareceu`/`sumiu`: rotulos que ficaram sem par (tela nova, lista rolada, dialogo).

    Nunca corta em silencio: acima de `limite`, o total real vem em `<lista>_total`.
    """
    da = {_chave(e): e for e in antes if (e.get("t") or e.get("d")) and e.get("b")}
    db = {_chave(e): e for e in depois if (e.get("t") or e.get("d")) and e.get("b")}
    alterou, pares_a, pares_b = [], set(), set()
    for k in da.keys() & db.keys():
        ra, rb = da[k].get("t") or da[k].get("d"), db[k].get("t") or db[k].get("d")
        if ra != rb:
            pares_a.add(k)
            pares_b.add(k)
            alterou.append((k[1][1], k[1][0], ra, rb))
    ra_set = {e.get("t") or e.get("d") for k, e in da.items() if k not in pares_a}
    rb_set = {e.get("t") or e.get("d") for k, e in db.items() if k not in pares_b}
    out: dict[str, Any] = {}
    for nome, dic, pares, ks in (("apareceu", db, pares_b, rb_set - ra_set),
                                 ("sumiu", da, pares_a, ra_set - rb_set)):
        pos = {}
        for k, e in dic.items():
            r = e.get("t") or e.get("d")
            if k not in pares and r in ks and r not in pos:
                pos[r] = (k[1][1], k[1][0])
        ordem = sorted(pos, key=lambda r: pos[r])
        out[nome] = [_curto(r) for r in ordem[:limite]]
        if len(ordem) > limite:
            out[nome + "_total"] = len(ordem)
    alterou.sort()
    out["alterou"] = [{"de": _curto(de), "para": _curto(para), "so_digitos": _so_digitos(de, para)}
                      for _, _, de, para in alterou[:limite]]
    if len(alterou) > limite:
        out["alterou_total"] = len(alterou)
    return out


# --- Imagem ---------------------------------------------------------------

def _reduzir(img: Image.Image) -> Image.Image:
    w, h = img.size
    return img.convert("RGB").resize((LADO, max(1, round(h * LADO / w))))


def _dif(a: Image.Image, b: Image.Image, t_cor: int, topo: float):
    """(fracao suja, bbox suja em coords do frame reduzido | None), sem a barra de status."""
    y0 = int(a.size[1] * topo)
    a, b = a.crop((0, y0, *a.size)), b.crop((0, y0, *b.size))
    m = ImageChops.difference(a, b).convert("L").point(lambda v: 255 if v > t_cor else 0)
    n = m.size[0] * m.size[1]
    frac = m.histogram()[255] / n if n else 0.0
    bb = m.getbbox()
    return frac, (None if bb is None else (bb[0], bb[1] + y0, bb[2], bb[3] + y0))


class Vigia:
    def __init__(self, ponte, *, fps: float = FPS, min_gap: float = MIN_GAP_S,
                 piso: float = PISO, t_cor: int = T_COR, topo: float = TOPO,
                 agora: Callable[[], float] = time.monotonic,
                 dormir: Callable[[float], None] = time.sleep,
                 pasta: Path | None = None, executor=None) -> None:
        # `executor` p/ rodar o dump da UI EM PARALELO com a captura (o agente atende os dois
        # em paralelo: grab+dump caem de ~370 para ~150 ms). Testes injetam um sincrono.
        self._exec = executor or ThreadPoolExecutor(max_workers=3)
        self.p, self.fps, self.min_gap = ponte, fps, min_gap
        self.piso, self.t_cor, self.topo = piso, t_cor, topo
        self.agora, self.dormir = agora, dormir
        self.pasta = Path(pasta) if pasta else _DIR_PRINTS
        self._n = 0
        self.ultima_ui = None
        self._logs_args: tuple | None = None     # (desde, pacote) p/ ler o logcat da acao
        self._fut_logs = None
        self._escala: tuple[float, float] | None = None

    # -- primitivos ---------------------------------------------------------
    def _ui(self) -> tuple[list[dict], str | None] | None:
        for _ in range(2):      # o dump falha de vez em quando durante animacao: 1 retentativa
            try:
                xml = self.p.dump_ui()
                return elementos(xml), _pacote(xml)
            except Exception:
                self.dormir(0.2)
        return None             # tela sem acessibilidade (jogo, Flutter cru): fica so o visual

    def _ler_logs(self, desde: str | None, pacote: str | None) -> dict[str, Any] | None:
        """Resumo do logcat desde `desde` (hora do aparelho); None se o aparelho nao respondeu."""
        try:
            txt = self.p.logcat(desde)
            return logcat.ler(txt, (lambda: self.p.pids(pacote)) if pacote else None)
        except Exception:
            return None

    def _hora(self) -> str | None:
        try:
            return self.p.hora_aparelho()
        except Exception:
            return None

    def _bbox_tap(self, bb, img: Image.Image) -> list[int] | None:
        """bbox reduzida -> coords de TOQUE (a tela real pode ser maior que o screenshot)."""
        if bb is None:
            return None
        if self._escala is None:
            try:
                sw, sh = self.p.d.window_size()
            except Exception:
                sw, sh = img.size
            self._escala = (sw / img.size[0], sh / img.size[1])
        k = img.size[0] / LADO
        ex, ey = self._escala
        return [round(bb[0] * k * ex), round(bb[1] * k * ey),
                round(bb[2] * k * ex), round(bb[3] * k * ey)]

    def _salvar(self, img: Image.Image) -> str:
        self._n += 1
        self.pasta.mkdir(parents=True, exist_ok=True)
        f = self.pasta / f"vigia_{strftime('%Y%m%d_%H%M%S')}_{self._n:03d}.jpg"
        img.convert("RGB").save(f, quality=85)
        return str(f)

    def _assentar(self, base_r: Image.Image, timeout: float | None, inicio: float | None):
        """Amostra ate a tela comecar a mudar e ASSENTAR (min_gap sem movimento).

        Devolve (estado, img_final, t_inicio_mudanca, t_assentou, fut_ui) com estado em
        "assentou" | "nada" (nada mudou em `inicio` s) | "movimento" (estourou o timeout
        ainda mexendo: video/animacao continua). `fut_ui` = dump da UI JA em andamento
        (iniciado no 1o quadro quieto, escondido atras do `min_gap`), ou None.
        """
        t0 = self.agora()
        prev_r, img = base_r, None
        mudou_em = ultimo = fut_ui = None
        periodo = 1.0 / self.fps
        while True:
            img = self.p.grab()
            t = self.agora()
            r = _reduzir(img)
            frac, _ = _dif(prev_r, r, self.t_cor, self.topo)
            prev_r = r
            if frac > self.piso:
                ultimo, fut_ui = t, None          # voltou a mexer: o dump em curso ficou velho
                if mudou_em is None:
                    mudou_em = t
            elif mudou_em is not None:
                if fut_ui is None:
                    fut_ui = self._exec.submit(self._ui)   # 1o quadro quieto: dump em paralelo
                    if self._logs_args and self._fut_logs is None:
                        self._fut_logs = self._exec.submit(self._ler_logs, *self._logs_args)
                if t - ultimo >= self.min_gap:
                    return "assentou", img, mudou_em, t, fut_ui
            if mudou_em is None and inicio is not None and t - t0 >= inicio:
                return "nada", img, None, t, None
            if timeout is not None and t - t0 >= timeout:
                return ("movimento" if mudou_em is not None else "nada"), img, mudou_em, t, None
            self.dormir(max(0.0, periodo - (self.agora() - t)))

    def _relatorio(self, estado, img_final, base_r, base_ui, t_ini, t_fim,
                   fut_ui=None) -> dict[str, Any]:
        r = _reduzir(img_final)
        frac, bb = _dif(base_r, r, self.t_cor, self.topo)
        # sempre dump: mudanca pequena (um digito) fica abaixo do piso visual
        ui = fut_ui.result() if fut_ui is not None else self._ui()
        self.ultima_ui = ui
        d = diff_ui(base_ui[0], ui[0]) if (ui is not None and base_ui is not None) else None
        mudou = frac > self.piso or bool(d and (d["apareceu"] or d["sumiu"] or d["alterou"]))
        rel: dict[str, Any] = {
            "mudou": mudou,
            "assentou": estado == "assentou",
            "motivo": {"assentou": "assentou", "nada": "nada_mudou",
                       "movimento": "movimento_continuo"}[estado],
            "espera_ms": round((t_fim - t_ini) * 1000),
            "dirty": round(frac, 3),
            "bbox_tap": self._bbox_tap(bb, img_final) if frac > self.piso else None,
        }
        if estado == "nada" and mudou:      # abaixo do piso visual; so a arvore de UI notou
            rel["motivo"] = "mudanca_pequena"
        if ui is None or base_ui is None:
            rel["ui_indisponivel"] = True   # sem apareceu/sumiu: a ausencia NAO significa "igual"
        if ui is not None and ui[1]:
            rel["pacote"] = ui[1]
        if d:
            rel.update(d)
        if self._logs_args:
            lg = self._fut_logs.result() if self._fut_logs is not None else self._ler_logs(*self._logs_args)
            if lg is None:
                rel["logs_indisponivel"] = True
            else:
                rel["logs"] = lg
                if lg["crash"] or lg["anr"]:
                    rel["crash"] = True
        self._logs_args = self._fut_logs = None
        if mudou:
            rel["print"] = self._salvar(img_final)
        return rel

    # -- API ---------------------------------------------------------------
    def agir(self, fn: Callable[[], Any] | None = None, *, timeout: float = TIMEOUT_S,
             inicio: float = INICIO_S) -> dict[str, Any]:
        """Baseline -> `fn()` (a acao; None = so esperar) -> espera assentar -> relatorio."""
        timeout = limitar(timeout, TIMEOUT_S)       # todo listener tem teto
        fut_ui = self._exec.submit(self._ui)        # dump em paralelo com o grab
        fut_h = self._exec.submit(self._hora)
        base_img = self.p.grab()
        base_r = _reduzir(base_img)
        base_ui = fut_ui.result()
        desde = fut_h.result()
        self._logs_args = (desde, base_ui[1] if base_ui else None) if desde else None
        self._fut_logs = None
        t0 = self.agora()
        if fn is not None:
            fn()
        estado, img, _, t_fim, fut_ui = self._assentar(base_r, timeout, inicio)
        return self._relatorio(estado, img, base_r, base_ui, t0, t_fim, fut_ui)

    def observar(self, segundos: float | None = None,
                 movimento_s: float = 10.0) -> Iterator[dict[str, Any]]:
        """Eventos AO VIVO: um por vez que a tela mudou e assentou (ate `segundos`).

        Cada evento compara com a ULTIMA tela assentada. Movimento continuo por mais de
        `movimento_s` vira um evento "movimento_continuo" (e a tela atual vira baseline).
        Os campos de tempo (`t`) sao do relogio de parede, p/ casar com a trilha de acoes.
        """
        fim = self.agora() + limitar(segundos, WATCH_S, TETO_WATCH_S)
        fut_ui = self._exec.submit(self._ui)
        base_img = self.p.grab()
        base_r, base_ui = _reduzir(base_img), fut_ui.result()
        while fim is None or self.agora() < fim:
            restante = None if fim is None else fim - self.agora()
            tmo = movimento_s if restante is None else min(movimento_s, restante)
            t_ini_pc = self.agora()
            estado, img, mudou_em, t_fim, fut_ui = self._assentar(base_r, tmo, None)
            if estado == "nada":
                if fim is not None and self.agora() >= fim:
                    return
                continue
            rel = self._relatorio(estado, img, base_r, base_ui, mudou_em or t_ini_pc, t_fim, fut_ui)
            rel["ev"] = "assentou" if estado == "assentou" else "movimento_continuo"
            rel["t"] = round(time.time() - (self.agora() - t_fim), 3)
            rel["t_inicio"] = round(time.time() - (self.agora() - (mudou_em or t_fim)), 3)
            if rel["mudou"] or estado == "movimento":
                yield rel
            base_r = _reduzir(img)
            if estado == "assentou":
                base_ui = self.ultima_ui        # o dump do relatorio ja e o da tela assentada


    def esperar_texto(self, texto: str, *, sumir: bool = False, timeout: float | None = None,
                      intervalo: float = 0.3, cada_logs: float = 1.0) -> dict[str, Any]:
        """Listener de TEXTO: espera `texto` aparecer (ou SUMIR) na UI, com tempo maximo.

        Sai por: "achou" | "sumiu" | "timeout" | "crash" (o logcat mostrou crash/ANR: nao
        adianta esperar um texto de um app que morreu). Sempre limitado por `limitar`.
        """
        timeout = limitar(timeout, TIMEOUT_S)
        alvo = texto.casefold()
        t0 = self.agora()
        desde = self._hora()
        pacote = None
        motivo, ultimo_log = "timeout", t0

        def presente() -> bool | None:
            nonlocal pacote
            ui = self._ui()
            if ui is None:
                return None
            pacote = ui[1] or pacote
            return any(alvo in (e.get("t") or "").casefold() or alvo in (e.get("d") or "").casefold()
                       for e in ui[0])

        while True:
            ach = presente()
            if ach is not None and ach != sumir:
                motivo = "sumiu" if sumir else "achou"
                break
            agora = self.agora()
            if agora - t0 >= timeout:
                break
            if desde and agora - ultimo_log >= cada_logs:
                ultimo_log = agora
                lg = self._ler_logs(desde, pacote)
                if lg and (lg["crash"] or lg["anr"]):
                    motivo = "crash"
                    break
            self.dormir(intervalo)
        rel: dict[str, Any] = {"achou": motivo in ("achou", "sumiu"), "motivo": motivo,
                               "texto": texto, "espera_ms": round((self.agora() - t0) * 1000)}
        if pacote:
            rel["pacote"] = pacote
        lg = self._ler_logs(desde, pacote) if desde else None
        if lg is None:
            rel["logs_indisponivel"] = True
        else:
            rel["logs"] = lg
            if lg["crash"] or lg["anr"]:
                rel["crash"] = True
        return rel

    def observar_logs(self, segundos: float | None = None, parar=None, intervalo: float = 1.5,
                      nivel: str = "W") -> Iterator[dict[str, Any]]:
        """Eventos AO VIVO do terminal do celular: crash, ANR, erro e aviso RELEVANTES (nao o
        ruido de sistema). Roda ate `segundos` (limitado) ou ate `parar` (threading.Event) ser
        marcado -- um app que crasha nao pode deixar o listener preso."""
        fim = self.agora() + limitar(segundos, WATCH_S, TETO_WATCH_S)
        desde = self._hora()
        if desde is None:
            yield {"ev": "log_indisponivel"}
            return
        vistos: set[tuple] = set()
        falhas = 0
        while self.agora() < fim and not (parar is not None and parar.is_set()):
            try:
                eventos = logcat.parse_texto(self.p.logcat(desde, nivel))
                pacote = self.ultima_ui[1] if self.ultima_ui else None
                pids = self.p.pids(pacote) if (pacote and logcat.precisa_pids(eventos)) else frozenset()
                falhas = 0
            except Exception as e:
                falhas += 1
                if falhas >= 3:
                    yield {"ev": "log_indisponivel", "erro": str(e)[:120]}
                    return
                eventos, pids = [], frozenset()
            novos = []
            for e in eventos:
                chave = (e["hora"], e["pid"], e["tag"], e["msg"])
                if chave in vistos:
                    continue
                vistos.add(chave)
                tp = logcat.tipo(e, pids)
                if tp:
                    novos.append((tp, e))
            if eventos:
                desde = eventos[-1]["hora"]
                vistos = {c for c in vistos if c[0] >= desde}
            for tp, e in novos:
                msg = e["msg"] if len(e["msg"]) <= logcat.MSG_MAX else e["msg"][:logcat.MSG_MAX - 1] + "…"
                yield {"ev": "log", "t": round(time.time(), 3), "hora": e["hora"],
                       "tipo": tp, "tag": e["tag"], "msg": msg}
            if parar is not None:
                parar.wait(intervalo)
            else:
                self.dormir(intervalo)


# --- trilha de acoes (causa dos eventos) ----------------------------------

def registrar_acao(cmd: str, **campos: Any) -> None:
    """Anexa uma linha em prints/acoes.jsonl; o `watch` usa p/ dizer 'causado por <acao>'."""
    try:
        ARQ_ACOES.parent.mkdir(parents=True, exist_ok=True)
        with ARQ_ACOES.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"t": round(time.time(), 3), "cmd": cmd, **campos}) + "\n")
    except OSError:
        pass                                # a trilha e conveniencia: nunca derruba a acao


def acoes_entre(t0: float, t1: float, arq: Path = ARQ_ACOES) -> list[dict]:
    """Acoes registradas em [t0, t1] (relogio de parede)."""
    if not arq.exists():
        return []
    out = []
    for ln in arq.read_text(encoding="utf-8").splitlines()[-200:]:
        try:
            a = json.loads(ln)
        except ValueError:
            continue
        if t0 <= a.get("t", 0) <= t1:
            out.append(a)
    return out
