"""Testes do vigia: relogio e aparelho falsos (sem celular, sem sleep real)."""
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import vigia  # noqa: E402

W, H = 90, 200


def tela(cor=(255, 255, 255), caixa=None, topo_cor=None):
    im = Image.new("RGB", (W, H), cor)
    d = ImageDraw.Draw(im)
    if caixa:
        d.rectangle(caixa, fill=(0, 0, 0))
    if topo_cor:
        d.rectangle((0, 0, W, 6), fill=topo_cor)   # barra de status (4% de 200 = 8px)
    return im


RUIDO_LIB = '12-26 10:00:01.000  1810  2471 W libc    : Access denied finding property "x"\n'

XML = ('<hierarchy><node package="com.app" text="{}" content-desc="" resource-id="" '
       'clickable="false" bounds="[0,0][10,10]"/>'
       '<node package="com.android.systemui" text="12:{}" content-desc="" resource-id="" '
       'clickable="false" bounds="[0,0][10,10]"/></hierarchy>')


class Falso:
    """Aparelho: `roteiro` = [(t_ate, imagem)]; xml muda conforme o tempo."""

    def __init__(self, roteiro, xmls=None):
        self.t = 0.0
        self.roteiro, self.xmls = roteiro, xmls or {}
        self.d = self

    def window_size(self):
        return (W * 2, H * 2)               # tela real = 2x o screenshot

    def grab(self):
        for ate, im in self.roteiro:
            if self.t < ate:
                return im
        return self.roteiro[-1][1]

    logs_texto = ""            # o que o "logcat" do aparelho falso devolve
    logs_apos = 0.0            # ...so a partir deste instante do relogio falso

    def hora_aparelho(self):
        return "12-26 10:00:00.000"

    def logcat(self, desde=None, nivel="W", **kw):
        return self.logs_texto if self.t >= self.logs_apos else ""

    def pids(self, pacote):
        return frozenset()

    def dump_ui(self):
        k = max([x for x in self.xmls if x <= self.t], default=None)
        return self.xmls[k] if k is not None else XML.format("a", "00")


class Sinc:
    """Executor sincrono: o teste com relogio falso nao pode correr contra uma thread real."""

    def submit(self, fn, *a):
        from concurrent.futures import Future
        f = Future()
        f.set_result(fn(*a))
        return f


def vig(ap, tmp, **kw):
    return vigia.Vigia(ap, executor=Sinc(), agora=lambda: ap.t,
                       dormir=lambda s: setattr(ap, "t", ap.t + max(s, 0.001)),
                       pasta=Path(tmp), **kw)


class TestVigia(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_nada_muda(self):
        ap = Falso([(99, tela())])
        r = vig(ap, self.tmp.name).agir(timeout=5, inicio=1.0)
        self.assertFalse(r["mudou"])
        self.assertEqual(r["motivo"], "nada_mudou")
        self.assertNotIn("print", r)

    def test_muda_e_assenta_com_bbox_em_coords_de_toque(self):
        # a 1.0s aparece uma caixa em (20,50)-(60,90) do screenshot
        ap = Falso([(1.0, tela()), (99, tela(caixa=(20, 50, 60, 90)))],
                   xmls={0: XML.format("a", "00"), 1.0: XML.format("b", "01")})
        r = vig(ap, self.tmp.name).agir(timeout=5, inicio=3.0)
        self.assertTrue(r["mudou"] and r["assentou"])
        self.assertEqual(r["motivo"], "assentou")
        x0, y0, x1, y1 = r["bbox_tap"]
        self.assertLess(abs(x0 - 40), 12)       # ~20 * 2 (escala de toque), tol. da reducao
        self.assertLess(abs(y1 - 180), 12)      # ~90 * 2
        # mesmo elemento (posicao) a -> b: e `alterou`, nao apareceu+sumiu (decisao 2026-12-26)
        self.assertEqual(r["alterou"], [{"de": "a", "para": "b", "so_digitos": False}])
        self.assertEqual((r["apareceu"], r["sumiu"]), ([], []))   # relogio do systemui fora do diff
        self.assertEqual(r["pacote"], "com.app")
        self.assertTrue(Path(r["print"]).exists())
        self.assertGreaterEqual(r["espera_ms"], 1000)

    def test_mudanca_pequena_so_na_ui(self):
        ap = Falso([(99, tela())], xmls={0: XML.format("a", "00"), 0.3: XML.format("b", "00")})
        r = vig(ap, self.tmp.name).agir(timeout=3, inicio=1.0)
        self.assertTrue(r["mudou"])
        self.assertEqual(r["motivo"], "mudanca_pequena")

    def test_sem_arvore_de_ui_marca_indisponivel_e_segue_visual(self):
        class SemUI(Falso):
            def dump_ui(self):
                raise RuntimeError("sem acessibilidade")
        ap = SemUI([(1.0, tela()), (99, tela(caixa=(20, 50, 60, 90)))])
        r = vig(ap, self.tmp.name).agir(timeout=5, inicio=3.0)
        self.assertTrue(r["mudou"] and r["assentou"])
        self.assertTrue(r["ui_indisponivel"])
        self.assertNotIn("apareceu", r)         # ausencia NAO pode ser lida como "igual"
        self.assertIsNotNone(r["bbox_tap"])

    def test_barra_de_status_e_ignorada(self):
        ap = Falso([(1.0, tela(topo_cor=(255, 0, 0))), (99, tela(topo_cor=(0, 0, 255)))])
        r = vig(ap, self.tmp.name).agir(timeout=5, inicio=2.0)
        self.assertFalse(r["mudou"])

    def test_movimento_continuo_estoura_timeout(self):
        class Pisca(Falso):
            n = 0

            def grab(self):
                self.n += 1
                return tela(caixa=(0, 50, 90, 150)) if self.n % 2 else tela()
        r = vig(Pisca([(0, tela())]), self.tmp.name).agir(timeout=2.0, inicio=1.0)
        self.assertFalse(r["assentou"])
        self.assertEqual(r["motivo"], "movimento_continuo")

    def test_acao_roda_depois_do_baseline(self):
        ap = Falso([(99, tela())])
        ordem = []
        orig = ap.grab
        ap.grab = lambda: (ordem.append("grab"), orig())[1]
        vig(ap, self.tmp.name).agir(lambda: ordem.append("acao"), timeout=2, inicio=0.5)
        self.assertEqual(ordem[0], "grab")
        self.assertEqual(ordem[1], "acao")

    def test_dump_final_aproveita_o_do_quadro_quieto(self):
        # Otimizacao medida 2026-12-26: 1 dump de baseline + 1 final (iniciado no 1o quadro
        # quieto, em paralelo com o min_gap). Voltar a ser 3+ dumps = regressao de latencia.
        class Conta(Falso):
            n = 0

            def dump_ui(self):
                Conta.n += 1
                return super().dump_ui()
        ap = Conta([(1.0, tela()), (99, tela(caixa=(10, 40, 80, 150)))])
        r = vig(ap, self.tmp.name).agir(timeout=8, inicio=2.0)
        self.assertEqual(r["motivo"], "assentou")
        self.assertEqual(Conta.n, 2)

    def test_crash_no_logcat_aparece_no_relatorio_da_acao(self):
        ap = Falso([(1.0, tela()), (99, tela(caixa=(10, 40, 80, 150)))])
        ap.logs_texto = "12-26 10:00:01.000  42  42 E AndroidRuntime: FATAL EXCEPTION: main\n"
        r = vig(ap, self.tmp.name).agir(timeout=8, inicio=2.0)
        self.assertTrue(r["crash"])
        self.assertTrue(r["logs"]["crash"])

    def test_sem_crash_logs_vem_zerados_e_sem_flag(self):
        ap = Falso([(99, tela())])
        r = vig(ap, self.tmp.name).agir(timeout=5, inicio=1.0)
        self.assertNotIn("crash", r)
        self.assertEqual((r["logs"]["erros"], r["logs"]["crash"]), (0, False))

    def test_logcat_fora_do_ar_marca_indisponivel(self):
        class Mudo(Falso):
            def logcat(self, *a, **k):
                raise RuntimeError("adb caiu")
        r = vig(Mudo([(99, tela())]), self.tmp.name).agir(timeout=5, inicio=1.0)
        self.assertTrue(r["logs_indisponivel"])

    def test_esperar_texto_acha(self):
        xmls = {0.0: XML.format("a", "00"), 1.0: XML.format("Pronto", "00")}
        r = vig(Falso([(99, tela())], xmls), self.tmp.name).esperar_texto("pronto", timeout=10)
        self.assertEqual((r["achou"], r["motivo"]), (True, "achou"))

    def test_esperar_texto_tem_teto_de_tempo(self):
        ap = Falso([(999, tela())])
        r = vig(ap, self.tmp.name).esperar_texto("nunca", timeout=2)
        self.assertEqual((r["achou"], r["motivo"]), (False, "timeout"))
        self.assertLess(ap.t, 3.0)                       # parou no teto, nao ficou esperando
        r = vig(ap, self.tmp.name).esperar_texto("nunca", timeout=99999)   # acima do teto -> teto
        self.assertEqual(r["motivo"], "timeout")
        self.assertLess(ap.t, 3.0 + vigia.TETO_S + 5)

    def test_esperar_texto_sai_quando_o_app_crasha(self):
        ap = Falso([(999, tela())])
        ap.logs_apos = 3.0
        ap.logs_texto = "12-26 10:00:03.000  42  42 E AndroidRuntime: FATAL EXCEPTION: main\n"
        r = vig(ap, self.tmp.name).esperar_texto("nunca", timeout=60)
        self.assertEqual((r["achou"], r["motivo"], r["crash"]), (False, "crash", True))
        self.assertLess(r["espera_ms"], 6000)            # nao esperou os 60 s

    def test_esperar_sumir(self):
        xmls = {0.0: XML.format("Carregando", "00"), 1.0: XML.format("Pronto", "00")}
        r = vig(Falso([(99, tela())], xmls), self.tmp.name).esperar_texto("carregando", sumir=True, timeout=10)
        self.assertEqual(r["motivo"], "sumiu")

    def test_limitar(self):
        self.assertEqual(vigia.limitar(None, 8), 8)
        self.assertEqual(vigia.limitar(0, 8), 8)
        self.assertEqual(vigia.limitar(30, 8), 30)
        self.assertEqual(vigia.limitar(1e9, 8), vigia.TETO_S)

    def test_observar_logs_emite_so_o_relevante_e_para_no_prazo(self):
        ap = Falso([(999, tela())])
        ap.logs_texto = (RUIDO_LIB + "12-26 10:00:02.000  42  42 E flutter : boom\n")
        v = vig(ap, self.tmp.name)
        evs = list(v.observar_logs(5, intervalo=1.0))
        self.assertEqual([e["msg"] for e in evs], ["boom"])        # sem repetir a cada poll
        self.assertLess(ap.t, 7.0)

    def test_observar_emite_um_evento_por_mudanca(self):
        ap = Falso([(2.0, tela()), (6.0, tela(caixa=(10, 40, 80, 120))), (99, tela())])
        eventos = list(vig(ap, self.tmp.name).observar(segundos=10))
        self.assertEqual([e["ev"] for e in eventos], ["assentou", "assentou"])

    def test_elementos_e_diff(self):
        els = vigia.elementos(XML.format("oi", "00"))
        self.assertEqual([e["t"] for e in els], ["oi"])          # systemui fora
        novo = [{"t": "x", "b": [0, 50, 9, 60]}]
        self.assertEqual(vigia.diff_ui(els, novo), {"apareceu": ["x"], "sumiu": ["oi"], "alterou": []})


class TestDiff(unittest.TestCase):
    def test_ordem_por_posicao_e_total_sem_corte_silencioso(self):
        novos = [{"t": f"n{i:02d}", "b": [0, 1000 - i, 5, 1010]} for i in range(5)]
        d = vigia.diff_ui([], novos, limite=3)
        self.assertEqual(d["apareceu"], ["n04", "n03", "n02"])   # y crescente, nao alfabetico
        self.assertEqual(d["apareceu_total"], 5)
        self.assertNotIn("sumiu_total", d)

    def test_campo_alterado_mesmo_com_rotulo_ja_existente(self):
        # digitar "7" no visor quando ja existe um botao "7": o CONJUNTO de rotulos nao muda
        botao = {"t": "7", "b": [0, 500, 100, 600], "id": "dig_7"}
        antes = [botao, {"d": "Nenhuma formula", "b": [0, 0, 100, 100], "id": "formula"}]
        depois = [botao, {"d": "7", "b": [0, 0, 100, 100], "id": "formula"}]
        d = vigia.diff_ui(antes, depois)
        self.assertEqual(d["apareceu"], [])
        self.assertEqual(d["sumiu"], [])
        self.assertEqual(d["alterou"], [{"de": "Nenhuma formula", "para": "7", "so_digitos": False}])

    def test_relogio_vira_alterou_so_digitos_e_nao_apareceu_sumiu(self):
        a = [{"t": "sab., 12:57", "b": [0, 0, 9, 9], "id": "clock"}]
        b = [{"t": "sab., 12:58", "b": [0, 0, 9, 9], "id": "clock"}]
        d = vigia.diff_ui(a, b)
        self.assertEqual((d["apareceu"], d["sumiu"]), ([], []))
        self.assertTrue(d["alterou"][0]["so_digitos"])

    def test_elemento_que_se_moveu_e_apareceu_e_sumiu(self):   # lista rolada
        a = [{"t": "x", "b": [0, 0, 9, 9], "id": "i"}]
        b = [{"t": "x", "b": [0, 50, 9, 59], "id": "i"}]
        d = vigia.diff_ui(a, b)
        self.assertEqual((d["apareceu"], d["sumiu"], d["alterou"]), ([], [], []))  # mesmo rotulo: igual


class TestTrilha(unittest.TestCase):
    def test_acoes_entre(self):
        with tempfile.TemporaryDirectory() as d:
            arq = Path(d) / "a.jsonl"
            arq.write_text('{"t": 10, "cmd": "tap"}\n{"t": 50, "cmd": "key"}\nlixo\n', encoding="utf-8")
            self.assertEqual([a["cmd"] for a in vigia.acoes_entre(5, 20, arq)], ["tap"])
            self.assertEqual(vigia.acoes_entre(0, 1, Path(d) / "nao_existe"), [])


if __name__ == "__main__":
    unittest.main()
