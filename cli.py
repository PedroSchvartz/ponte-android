"""CLI fina sobre a Ponte. Uma acao no celular Android por chamada.

O atalho `ponte` (ponte.cmd) dispensa o `.venv\\Scripts\\python.exe cli.py`. Qualquer
comando aceita `--json` (sai como UM objeto JSON, para scripts e IAs) e, nos que falam
com o aparelho, `--serial S` (quando ha mais de um conectado). Flags vem depois do
comando.

    ponte devices
    ponte screenshot [arquivo.png]        # sem nome -> prints/screenshot_<ts>.png
    ponte tap X Y
    ponte swipe X1 Y1 X2 Y2 [--ms 300]
    ponte key <back|home|enter|...>
    ponte text "texto com acento"
    ponte clipboard                       # le o que esta copiado no celular
    ponte ui [--out tela.xml]
    ponte tap-by "<texto ou resource-id>"
    ponte bench [--n 20]
    ponte tap-by "Login" --wait --json    # age e BLOQUEIA ate a tela assentar (+ o que mudou)
    ponte wait --json                     # so espera a tela mudar e assentar
    ponte watch                           # ao vivo: 1 JSON/linha por mudanca + eventos de log (p/ o Monitor)
    ponte wait --texto "Pronto"           # espera o texto aparecer (ou --sumir); aborta se o app crashar
    ponte log [--crashes|--bruto|--seguir] # terminal (logcat) do celular, classificado
    ponte ui --compacto --json            # elementos enxutos em vez do XML cru
    ponte mirror                          # espelha a tela do celular no PC (scrcpy)

Contrato do --json: sempre um objeto com `ok` (bool) e `cmd` (str); em sucesso, os
campos do comando (+ `ms` = round-trip nos comandos de aparelho); em falha,
`{"ok": false, "cmd": ..., "error": ...}` e codigo de saida 2.
"""
from __future__ import annotations

import argparse
import json
import statistics
import subprocess
import sys
import threading
from datetime import datetime, timedelta
from pathlib import Path
from time import perf_counter

import atalhos
import logcat
import ponte
import vigia


def _timed(fn):
    """Executa fn, devolve (resultado, ms)."""
    t0 = perf_counter()
    r = fn()
    return r, (perf_counter() - t0) * 1000.0


def _aviso_teto(valor, efetivo: float, teto: float, nome: str) -> None:
    if valor is not None and valor > 0 and efetivo < valor:
        print(f"aviso: {nome} {valor:g}s acima do teto; usando {efetivo:g}s", file=sys.stderr)


def _tempo(valor, padrao: float, teto: float = vigia.TETO_S, nome: str = "--timeout") -> float:
    """Todo listener tem tempo maximo (vigia.limitar); avisa em stderr quando reduziu ao teto."""
    efetivo = vigia.limitar(valor, padrao, teto)
    _aviso_teto(valor, efetivo, teto, nome)
    return efetivo


def _ajustes(args) -> tuple[float, float]:
    """(piso, min_gap) de --ignorar/--quieto; fora da faixa -> ErroPonte (mensagem clara)."""
    piso = getattr(args, "ignorar", None)
    gap = getattr(args, "quieto", None)
    piso = vigia.PISO if piso is None else piso
    gap = vigia.MIN_GAP_S if gap is None else gap
    if not 0 < piso < 1:
        raise ponte.ErroPonte(f"--ignorar deve ficar entre 0 e 1 (fracao da tela), recebi {piso}")
    if gap < 0.1:
        raise ponte.ErroPonte(f"--quieto deve ser >= 0.1 s, recebi {gap}")
    return piso, gap


def _vigia(args, p, **kw) -> vigia.Vigia:
    piso, gap = _ajustes(args)
    return vigia.Vigia(p, piso=piso, min_gap=gap, **kw)


def hora_desde(agora: str, segundos: float) -> str:
    """`MM-DD HH:MM:SS.mmm` do aparelho menos N s (p/ `logcat -T`); ano ficticio bissexto."""
    t = datetime.strptime(f"2024-{agora}", "%Y-%m-%d %H:%M:%S.%f") - timedelta(seconds=segundos)
    return t.strftime("%m-%d %H:%M:%S.") + f"{t.microsecond // 1000:03d}"


def _executar(args, p, nome: str, fn, **campos):
    """Roda a acao (e a registra na trilha). Com --wait, bloqueia ate a tela ASSENTAR e
    devolve o relatorio do vigia (o que mudou e onde) -- a IA nao precisa estimar espera."""
    vigia.registrar_acao(nome, **campos)
    if not getattr(args, "wait", False):
        _, ms = _timed(fn)
        return ms, None
    tela, ms = _timed(lambda: _vigia(args, p).agir(fn, timeout=_tempo(args.timeout, vigia.TIMEOUT_S)))
    if not args.json:
        _print_tela(tela)
    return ms, tela


def _print_logs(logs: dict | None, crash: bool = False) -> None:
    if not logs:
        return
    if crash or logs.get("crash"):
        print("  APP CRASHOU")
    if logs.get("anr"):
        print("  ANR (app nao responde)")
    if logs.get("erros") or logs.get("avisos"):
        print(f"  logs: {logs.get('erros', 0)} erro(s), {logs.get('avisos', 0)} aviso(s)")
    for l in logs.get("linhas", [])[:5]:
        x = f" x{l['x']}" if l.get("x") else ""
        print(f"    {l['hora']} {l['tipo']} {l['tag']}: {l['msg']}{x}")


def _print_tela(t: dict) -> None:
    if not t["mudou"]:
        print(f"  tela: nada mudou ({t['espera_ms']} ms)")
    else:
        estado = "assentou" if t["assentou"] else "AINDA MEXENDO (movimento continuo)"
        print(f"  tela: {estado} em {t['espera_ms']} ms  bbox={t.get('bbox_tap')}  print={t.get('print')}")
        for k in ("apareceu", "sumiu"):
            if t.get(k):
                print(f"  {k}: {t[k]}")
    _print_logs(t.get("logs"), bool(t.get("crash")))


def _com_tela(payload: dict, tela) -> dict:
    if tela is not None:
        payload["tela"] = tela
    return payload


def _abrir(args) -> ponte.Ponte:
    return ponte.Ponte(args.serial)


def _stats_dict(ms: list[float]) -> dict:
    return {
        "min": round(min(ms), 1),
        "median": round(statistics.median(ms), 1),
        "max": round(max(ms), 1),
    }


def _print_stats(label: str, ms: list[float]) -> None:
    print(
        f"{label:<38} n={len(ms)}  "
        f"min={min(ms):.0f}  mediana={statistics.median(ms):.0f}  max={max(ms):.0f} ms"
    )


# Cada comando faz o trabalho, imprime a saida humana (exceto no --json) e DEVOLVE o
# payload (dict) que o main serializa quando --json. Uma engine, duas saidas.

def _cmd_devices(args) -> dict:
    ds = ponte.listar_dispositivos()
    if not args.json:
        if not ds:
            print("nenhum aparelho. Ligue a depuracao USB e conecte por USB, ou rode `connect`.")
        for d in ds:
            modelo = f"  {d.modelo}" if d.modelo else ""
            print(f"{d.serial:<26} {d.estado}{modelo}")
    return {
        "ok": True, "cmd": "devices",
        "devices": [{"serial": d.serial, "state": d.estado, "model": d.modelo} for d in ds],
    }


def _cmd_connect(args) -> dict:
    msg = str(ponte.conectar_wireless(args.endereco)).strip()
    if not args.json:
        print(msg)
    return {"ok": True, "cmd": "connect", "address": args.endereco, "message": msg}


def _cmd_screenshot(args) -> dict:
    p = _abrir(args)
    destino = Path(args.arquivo) if args.arquivo else None
    res, ms = _timed(lambda: p.screenshot(destino))
    if not args.json:
        print(f"{res}  ({ms:.0f} ms)")
    return {"ok": True, "cmd": "screenshot", "path": str(res), "ms": round(ms, 1)}


def _cmd_tap(args) -> dict:
    p = _abrir(args)
    ms, tela = _executar(args, p, "tap", lambda: p.tap(args.x, args.y), x=args.x, y=args.y)
    if not args.json:
        print(f"tap {args.x} {args.y}  ({ms:.0f} ms)")
    return _com_tela({"ok": True, "cmd": "tap", "x": args.x, "y": args.y, "ms": round(ms, 1)}, tela)


def _cmd_swipe(args) -> dict:
    p = _abrir(args)
    ms, tela = _executar(args, p, "swipe", lambda: p.swipe(args.x1, args.y1, args.x2, args.y2, args.ms),
                         x1=args.x1, y1=args.y1, x2=args.x2, y2=args.y2)
    if not args.json:
        print(f"swipe {args.x1} {args.y1} -> {args.x2} {args.y2} ({args.ms} ms)  ({ms:.0f} ms)")
    return _com_tela({"ok": True, "cmd": "swipe", "x1": args.x1, "y1": args.y1, "x2": args.x2,
                      "y2": args.y2, "duration_ms": args.ms, "ms": round(ms, 1)}, tela)


def _cmd_key(args) -> dict:
    p = _abrir(args)
    ms, tela = _executar(args, p, "key", lambda: p.key(args.nome), key=args.nome)
    if not args.json:
        print(f"key {args.nome}  ({ms:.0f} ms)")
    return _com_tela({"ok": True, "cmd": "key", "key": args.nome, "ms": round(ms, 1)}, tela)


def _cmd_text(args) -> dict:
    p = _abrir(args)
    ms, tela = _executar(args, p, "text", lambda: p.text(args.conteudo), text=args.conteudo)
    if not args.json:
        print(f"text ok  ({ms:.0f} ms)")
    return _com_tela({"ok": True, "cmd": "text", "text": args.conteudo, "ms": round(ms, 1)}, tela)


def _cmd_clipboard(args) -> dict:
    p = _abrir(args)
    valor, ms = _timed(p.clipboard)
    if not args.json:
        if valor:
            print(valor)
            print(f"  ({ms:.0f} ms)", file=sys.stderr)
        else:
            print(f"(clipboard vazio ou sem acesso)  ({ms:.0f} ms)")
    return {"ok": True, "cmd": "clipboard", "text": valor, "empty": not bool(valor),
            "ms": round(ms, 1)}


def _cmd_ui(args) -> dict:
    p = _abrir(args)
    xml, ms = _timed(p.dump_ui)
    if args.compacto:                       # lista enxuta (texto/id/bounds/clicavel), ~20x menor
        els = vigia.elementos(xml)
        if not args.json:
            for e in els:
                print(e)
        return {"ok": True, "cmd": "ui", "elements": els, "ms": round(ms, 1)}
    payload = {"ok": True, "cmd": "ui", "chars": len(xml), "ms": round(ms, 1)}
    if args.out:
        args.out.write_text(xml, encoding="utf-8")
        payload["path"] = str(args.out)
        if not args.json:
            print(f"{args.out}  ({len(xml)} chars, {ms:.0f} ms)")
    else:
        payload["xml"] = xml
        if not args.json:
            print(xml)
            print(f"  ({len(xml)} chars, {ms:.0f} ms)", file=sys.stderr)
    return payload


def _cmd_tap_by(args) -> dict:
    p = _abrir(args)
    ms, tela = _executar(args, p, "tap-by", lambda: p.tap_by(args.seletor), selector=args.seletor)
    if not args.json:
        print(f"tap-by '{args.seletor}'  ({ms:.0f} ms)")
    return _com_tela({"ok": True, "cmd": "tap-by", "selector": args.seletor, "ms": round(ms, 1)}, tela)


def _cmd_atalho(args) -> dict:
    """Atalhos do celular (volume, brilho, tela, abrir app...): ver atalhos.py."""
    fn, _ajuda, muda_tela, extras = atalhos.REGISTRO[args.cmd]
    com_espera = muda_tela and getattr(args, "wait", False)
    p = _abrir(args) if com_espera else ponte.Shell(args.serial)   # sem --wait: so o adb, sem agente
    opcoes = {k.lstrip("-"): getattr(args, k.lstrip("-")) for k, _ in extras}
    res: dict = {}

    def agir():
        res.update(fn(p.shell, args.valor, serial=p.serial, **opcoes))

    if com_espera:
        ms, tela = _executar(args, p, args.cmd, agir, valor=args.valor)
    else:
        vigia.registrar_acao(args.cmd, valor=args.valor)
        _, ms = _timed(agir)
        tela = None
    payload = {"ok": True, "cmd": args.cmd, **res, "ms": round(ms, 1)}
    if not args.json:
        if not payload["ok"]:
            print(f"erro: {payload.get('error')}", file=sys.stderr)
        else:
            print(f"{args.cmd}  ({ms:.0f} ms)  " + json.dumps(res, ensure_ascii=False))
    return _com_tela(payload, tela)


def _cmd_reset(args) -> dict:
    ponte.reiniciar_agente(args.serial)
    if not args.json:
        print("agente uiautomator2 reiniciado (o proximo comando o sobe de novo)")
    return {"ok": True, "cmd": "reset"}


def _cmd_wait(args) -> dict:
    p = _abrir(args)
    v = _vigia(args, p)
    timeout = _tempo(args.timeout, vigia.TIMEOUT_S)
    if args.texto or args.sumir:
        r = v.esperar_texto(args.texto or args.sumir, sumir=bool(args.sumir), timeout=timeout)
        espera = {k: r.get(k) for k in ("achou", "motivo", "espera_ms", "logs", "crash")}
        espera["crash"] = bool(espera["crash"])
        if not args.json:
            alvo = args.texto or args.sumir
            m = espera["motivo"]
            if m == "crash":
                print(f"APP CRASHOU esperando '{alvo}' ({espera['espera_ms']} ms)")
            elif espera["achou"]:
                verbo = "sumiu" if m == "sumiu" else "achou"
                print(f"{verbo} '{alvo}' em {espera['espera_ms']} ms")
            else:
                print(f"TIMEOUT: '{alvo}' {'nao sumiu' if args.sumir else 'nao apareceu'} em {espera['espera_ms']} ms")
            _print_logs(espera["logs"], bool(espera["crash"]))
        return {"ok": True, "cmd": "wait", "espera": espera}
    tela = v.agir(None, timeout=timeout, inicio=args.start_within)
    if not args.json:
        _print_tela(tela)
    return {"ok": True, "cmd": "wait", "tela": tela}


def _cmd_watch(args) -> dict:
    """Publica UM JSON por linha a cada mudanca de tela assentada e a cada evento de log."""
    p = _abrir(args)
    v = _vigia(args, p, pasta=args.out)
    segundos = _tempo(args.seconds, vigia.WATCH_S, vigia.TETO_WATCH_S, "--seconds")
    trava = threading.Lock()

    def _linha(o: dict) -> None:
        with trava:
            print(json.dumps(o, ensure_ascii=False), flush=True)

    parar = threading.Event()

    def _logs() -> None:
        try:
            for ev in v.observar_logs(segundos, parar=parar):
                _linha(ev)
        except ponte.ErroPonte as e:
            _linha({"ev": "log_erro", "error": str(e)})

    th = threading.Thread(target=_logs, daemon=True)
    _linha({"ev": "inicio", "serial": p.serial, "pasta": str(v.pasta), "seconds": segundos})
    th.start()
    n = 0
    try:
        for ev in v.observar(segundos):
            acoes = vigia.acoes_entre(ev["t_inicio"] - 3.0, ev["t"])
            ev["causa"] = acoes[-1] if acoes else "externa"   # externa = mudou sozinha
            _linha(ev)
            n += 1
    except KeyboardInterrupt:
        pass
    finally:
        parar.set()
        th.join(timeout=5)
    _linha({"ev": "fim", "eventos": n})
    return {"ok": True, "cmd": "watch", "events": n, "_jsonl": True}


def _cmd_log(args) -> dict:
    """Terminal (logcat) do celular. Janela do passado = `logcat -T <hora do aparelho - N s>`
    (o mais simples: o proprio logcat corta; nada de filtrar por hora em Python)."""
    p = _abrir(args)
    if args.seguir:
        segundos = _tempo(args.seconds, vigia.WATCH_S, vigia.TETO_WATCH_S, "--seconds")
        parar = threading.Event()
        try:
            for ev in _vigia(args, p).observar_logs(segundos, parar=parar, nivel=args.nivel):
                print(json.dumps(ev, ensure_ascii=False), flush=True)
        except KeyboardInterrupt:
            parar.set()
        return {"ok": True, "cmd": "log", "_jsonl": True}
    buffers = "crash" if args.crashes else "main,system,crash"

    def _ler() -> str:
        # --crashes/--bruto sem --desde: ultimas linhas do buffer; o resto: ultimos 60 s
        if args.desde is None and (args.crashes or args.bruto):
            return p.logcat(None, args.nivel, buffers, linhas=args.linhas)
        desde = hora_desde(p.hora_aparelho(), 60 if args.desde is None else args.desde)
        return p.logcat(desde, args.nivel, buffers)

    texto, ms = _timed(_ler)
    if args.bruto:
        linhas = texto.splitlines()[-args.linhas:]
        if not args.json:
            print("\n".join(linhas))
        return {"ok": True, "cmd": "log", "lines": linhas, "ms": round(ms, 1)}
    pids_de = (lambda: p.pids(args.pacote)) if args.pacote else None
    logs = logcat.ler(texto, pids_de)
    if not args.json:
        if not (logs["crash"] or logs["anr"] or logs["erros"] or logs["avisos"]):
            print("nenhum crash/erro/aviso relevante")
        _print_logs(logs)
    return {"ok": True, "cmd": "log", "logs": logs, "ms": round(ms, 1)}


def _cmd_mirror(args) -> dict:
    extra = list(args.scrcpy_args or [])
    if extra and extra[0] == "--":          # tolera o separador explicito ' -- '
        extra = extra[1:]
    cmd = ponte.comando_mirror(args.serial, args.bin, extra)
    if not args.json:
        print("espelhando via scrcpy -- feche a janela ou Ctrl-C para encerrar")
    rc = subprocess.run(cmd).returncode
    return {"ok": rc == 0, "cmd": "mirror", "returncode": rc}


def _cmd_bench(args) -> dict:
    p = _abrir(args)
    info_ms, grab_ms = [], []
    for _ in range(args.n):
        _, t = _timed(p.info)
        info_ms.append(t)
    for _ in range(args.n):
        _, t = _timed(p.grab)
        grab_ms.append(t)
    if not args.json:
        print(f"aparelho: {p.serial}")
        _print_stats("info  (piso RPC do agente)", info_ms)
        _print_stats("grab  (screenshot: capturar+transferir)", grab_ms)
    return {"ok": True, "cmd": "bench", "serial": p.serial, "n": args.n,
            "info_ms": _stats_dict(info_ms), "grab_ms": _stats_dict(grab_ms)}


_EPILOG = """\
exemplos:
  ponte devices
  ponte screenshot                 # -> prints/screenshot_<ts>.png
  ponte tap 540 1200
  ponte swipe 540 1600 540 600 --ms 300
  ponte ui --json > tela.json      # hierarquia estruturada p/ uma IA
  ponte clipboard --json
  ponte bench --n 30
  ponte mirror                     # espelha a tela no PC (scrcpy)
  ponte estado                     # tela, app em foco, bateria, volume, brilho, redes
  ponte volume 50 | brilho 30 | tela off | abrir calculadora --wait | url https://exemplo.com

Cada acao no aparelho mostra o round-trip em ms (campo "ms" no JSON). Com mais de um
aparelho, use --serial <serial>. --json faz qualquer comando sair como um objeto JSON.
"""


def main(argv: list[str] | None = None) -> int:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true",
                        help="saida como um objeto JSON (para scripts e IAs)")

    dev = argparse.ArgumentParser(add_help=False)          # comandos que abrem um aparelho
    dev.add_argument("--serial", help="serial do aparelho (default: o unico conectado)")

    p = argparse.ArgumentParser(
        prog="ponte",
        description="ponte_android -- acoes no celular Android pelo PC (via uiautomator2).",
        epilog=_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--version", action="version", version=f"ponte_android {ponte.__version__}")
    aj = argparse.ArgumentParser(add_help=False)           # ajuste fino do detector de assentamento
    aj.add_argument("--ignorar", type=float, default=None, metavar="F",
                    help=f"fracao da tela (0<F<1) que pode mexer sem contar como mudanca (default {vigia.PISO})")
    aj.add_argument("--quieto", type=float, default=None, metavar="S",
                    help=f"segundos de quietude p/ dar por assentado (>=0.1, default {vigia.MIN_GAP_S})")

    sub = p.add_subparsers(dest="cmd", required=True, metavar="<comando>")

    (sub.add_parser("devices", parents=[common], help="lista os aparelhos que o PC enxerga")
        .set_defaults(func=_cmd_devices))

    c = sub.add_parser("connect", parents=[common], help="adb connect ip[:porta] (wireless)")
    c.add_argument("endereco", help="ip ou ip:porta (porta default 5555)")
    c.set_defaults(func=_cmd_connect)

    c = sub.add_parser("screenshot", parents=[common, dev], help="captura a tela (png/jpg)")
    c.add_argument("arquivo", nargs="?", help="destino (default: prints/screenshot_<ts>.png)")
    c.set_defaults(func=_cmd_screenshot)

    c = sub.add_parser("tap", parents=[common, dev, aj], help="toca em x y")
    c.add_argument("x", type=int)
    c.add_argument("y", type=int)
    c.add_argument("--wait", action="store_true",
                   help="bloqueia ate a tela assentar e devolve o que mudou")
    c.add_argument("--timeout", type=float, default=vigia.TIMEOUT_S, help=f"espera maxima do --wait (s; default {vigia.TIMEOUT_S:g}, teto {vigia.TETO_S:g})")
    c.set_defaults(func=_cmd_tap)

    c = sub.add_parser("swipe", parents=[common, dev, aj], help="desliza x1 y1 -> x2 y2")
    for a in ("x1", "y1", "x2", "y2"):
        c.add_argument(a, type=int)
    c.add_argument("--ms", type=int, default=300, help="duracao em ms (default 300)")
    c.add_argument("--wait", action="store_true",
                   help="bloqueia ate a tela assentar e devolve o que mudou")
    c.add_argument("--timeout", type=float, default=vigia.TIMEOUT_S, help=f"espera maxima do --wait (s; default {vigia.TIMEOUT_S:g}, teto {vigia.TETO_S:g})")
    c.set_defaults(func=_cmd_swipe)

    c = sub.add_parser("key", parents=[common, dev, aj], help="tecla (back, home, enter, recent, ...)")
    c.add_argument("nome")
    c.add_argument("--wait", action="store_true",
                   help="bloqueia ate a tela assentar e devolve o que mudou")
    c.add_argument("--timeout", type=float, default=vigia.TIMEOUT_S, help=f"espera maxima do --wait (s; default {vigia.TIMEOUT_S:g}, teto {vigia.TETO_S:g})")
    c.set_defaults(func=_cmd_key)

    c = sub.add_parser("text", parents=[common, dev, aj], help="digita texto unicode no campo em foco")
    c.add_argument("conteudo")
    c.add_argument("--wait", action="store_true",
                   help="bloqueia ate a tela assentar e devolve o que mudou")
    c.add_argument("--timeout", type=float, default=vigia.TIMEOUT_S, help=f"espera maxima do --wait (s; default {vigia.TIMEOUT_S:g}, teto {vigia.TETO_S:g})")
    c.set_defaults(func=_cmd_text)

    (sub.add_parser("clipboard", parents=[common, dev], help="le o texto copiado no celular")
        .set_defaults(func=_cmd_clipboard))

    c = sub.add_parser("ui", parents=[common, dev], help="dump da hierarquia visivel (XML)")
    c.add_argument("--out", type=Path, help="salva o XML neste arquivo (default: imprime)")
    c.add_argument("--compacto", action="store_true", help="so os elementos com texto/id/bounds")
    c.set_defaults(func=_cmd_ui)

    c = sub.add_parser("tap-by", parents=[common, dev, aj], help="toca por texto ou resource-id")
    c.add_argument("seletor")
    c.add_argument("--wait", action="store_true",
                   help="bloqueia ate a tela assentar e devolve o que mudou")
    c.add_argument("--timeout", type=float, default=vigia.TIMEOUT_S, help=f"espera maxima do --wait (s; default {vigia.TIMEOUT_S:g}, teto {vigia.TETO_S:g})")
    c.set_defaults(func=_cmd_tap_by)

    c = sub.add_parser("bench", parents=[common, dev], help="mede a latencia round-trip PC<->celular")
    c.add_argument("--n", type=int, default=20, help="repeticoes (default 20)")
    c.set_defaults(func=_cmd_bench)

    c = sub.add_parser("reset", parents=[common, dev],
                       help="reinicia o agente uiautomator2 do aparelho (se travar)")
    c.set_defaults(func=_cmd_reset)

    c = sub.add_parser("wait", parents=[common, dev, aj],
                       help="espera a tela mudar e ASSENTAR; diz o que mudou (sem acao)")
    c.add_argument("--timeout", type=float, default=vigia.TIMEOUT_S,
                   help=f"espera maxima (s; default {vigia.TIMEOUT_S:g}, teto {vigia.TETO_S:g})")
    g = c.add_mutually_exclusive_group()
    g.add_argument("--texto", help="espera este texto APARECER na tela (aborta se o app crashar)")
    g.add_argument("--sumir", help="espera este texto SUMIR da tela (aborta se o app crashar)")
    c.add_argument("--start-within", type=float, default=vigia.INICIO_S,
                   help="se nada comecar a mudar em N s, devolve 'nada_mudou'")
    c.set_defaults(func=_cmd_wait)

    c = sub.add_parser("watch", parents=[common, dev, aj],
                       help="ao vivo: 1 linha JSON por mudanca assentada (use com Monitor)")
    c.add_argument("--seconds", type=float, default=None,
                   help=f"duracao (default {vigia.WATCH_S:g}, teto {vigia.TETO_WATCH_S:g}; nunca infinito)")
    c.add_argument("--out", type=Path, default=None, help="pasta dos prints (default: prints/)")
    c.set_defaults(func=_cmd_watch)

    c = sub.add_parser("log", parents=[common, dev],
                       help="terminal (logcat) do celular: crash/ANR/erro/aviso classificados")
    c.add_argument("--desde", type=float, default=None, metavar="SEG",
                   help="so os ultimos SEG segundos (default 60; com --crashes/--bruto: ultimas linhas)")
    c.add_argument("--nivel", default="W", choices=list(logcat.NIVEIS), help="nivel minimo (default W)")
    c.add_argument("--pacote", help="inclui os erros/avisos deste app (usa o pid dele)")
    c.add_argument("--crashes", action="store_true",
                   help="so o buffer `crash` (guarda crashes por mais tempo que o resto)")
    c.add_argument("--bruto", action="store_true", help="linhas cruas, sem classificar")
    c.add_argument("--linhas", type=int, default=200, help="com --bruto/--crashes: quantas linhas (default 200)")
    c.add_argument("--seguir", action="store_true", help="ao vivo, 1 JSON por evento, ate --seconds")
    c.add_argument("--seconds", type=float, default=None,
                   help=f"duracao do --seguir (default {vigia.WATCH_S:g}, teto {vigia.TETO_WATCH_S:g})")
    c.set_defaults(func=_cmd_log)

    for nome, (_fn, ajuda, muda_tela, extras) in atalhos.REGISTRO.items():
        c = sub.add_parser(nome, parents=[common, dev] + ([aj] if muda_tela else []), help=ajuda,
                           description=ajuda)
        c.add_argument("valor", nargs="*", help="argumentos (ver a ajuda do comando)")
        for flag, kw in extras:
            c.add_argument(flag, **kw)
        if muda_tela:
            c.add_argument("--wait", action="store_true",
                           help="bloqueia ate a tela assentar e devolve o que mudou")
            c.add_argument("--timeout", type=float, default=vigia.TIMEOUT_S,
                           help=f"espera maxima do --wait (s; default {vigia.TIMEOUT_S:g}, teto {vigia.TETO_S:g})")
        c.set_defaults(func=_cmd_atalho)

    c = sub.add_parser("mirror", parents=[common, dev],
                       help="espelha a tela do celular no PC (via scrcpy)")
    c.add_argument("--bin", help="caminho do scrcpy, se nao estiver no PATH")
    c.add_argument("scrcpy_args", nargs=argparse.REMAINDER,
                   help="args extras p/ o scrcpy apos ' -- ' (ex.: -- --max-size 1024)")
    c.set_defaults(func=_cmd_mirror)

    args = p.parse_args(argv)
    for f in (sys.stdout, sys.stderr):      # texto de tela tem acento/espacos unicode; cp1252 quebra
        f.reconfigure(encoding="utf-8")
    usar_json = getattr(args, "json", False)
    try:
        if hasattr(args, "ignorar"):
            _ajustes(args)                  # valida antes de tocar no aparelho
        payload = args.func(args)
    except ponte.ErroPonte as e:
        if usar_json:
            print(json.dumps({"ok": False, "cmd": args.cmd, "error": str(e)}))
        else:
            print(f"erro: {e}", file=sys.stderr)
        return 2
    if usar_json and not payload.get("_jsonl"):
        print(json.dumps(payload))
    return 0 if payload.get("ok", True) else 2


if __name__ == "__main__":
    raise SystemExit(main())
