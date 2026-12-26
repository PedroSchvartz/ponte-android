"""logcat: parse, classificacao (ruido x relevante) e resumo."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import logcat  # noqa: E402

RUIDO = ('12-26 01:46:11.047  1810  2471 W libc    : Access denied finding property "persist.mot.x"\n'
         '12-26 01:46:11.043  1810  1810 W HwBinder:1810_3: type=1400 audit(0.0:1): avc: denied\n')
CRASH = ('12-26 01:50:00.100  4242  4242 E AndroidRuntime: FATAL EXCEPTION: main\n'
         '12-26 01:50:00.101  4242  4242 E AndroidRuntime: Process: com.app, PID: 4242\n'
         '12-26 01:50:00.102  4242  4242 E AndroidRuntime: java.lang.NullPointerException\n')


class TestLogcat(unittest.TestCase):
    def test_parse(self):
        e = logcat.parse("12-26 01:46:16.177  1810  2471 W libc    : Access denied finding")
        self.assertEqual((e["pid"], e["nivel"], e["tag"], e["msg"]), (1810, "W", "libc", "Access denied finding"))
        self.assertIsNone(logcat.parse("--------- beginning of main"))

    def test_ruido_de_sistema_e_ignorado(self):
        r = logcat.ler(RUIDO)
        self.assertEqual((r["crash"], r["erros"], r["avisos"]), (False, 0, 0))
        self.assertNotIn("linhas", r)

    def test_crash_e_detectado_e_contado(self):
        r = logcat.ler(CRASH)
        self.assertTrue(r["crash"])
        self.assertEqual(r["linhas"][0]["tipo"], "crash")

    def test_erro_flutter_vale_sem_pid(self):
        r = logcat.ler("12-26 01:47:16.766  9692  9692 E flutter : Unhandled Exception: x\n")
        self.assertEqual((r["erros"], r["crash"]), (1, False))

    def test_tag_desconhecida_so_vale_com_pid_do_app(self):
        txt = "12-26 01:47:16.766  777  777 W MeuApp : cuidado\n"
        self.assertEqual(logcat.ler(txt)["avisos"], 0)
        self.assertEqual(logcat.ler(txt, lambda: frozenset({777}))["avisos"], 1)

    def test_pids_so_sao_pedidos_se_preciso(self):
        chamou = []
        logcat.ler(RUIDO.splitlines()[0].replace("libc", "flutter") + "\n",
                   lambda: chamou.append(1) or frozenset())
        self.assertEqual(chamou, [])                      # tag conhecida: nao pergunta
        logcat.ler(RUIDO, lambda: chamou.append(1) or frozenset())
        self.assertEqual(chamou, [1])

    def test_anr(self):
        r = logcat.ler("12-26 01:50:00.100  900  950 E ActivityManager: ANR in com.app (x)\n")
        self.assertTrue(r["anr"])

    def test_repetidas_viram_x_e_limite_nao_corta_em_silencio(self):
        rep = "12-26 01:47:16.766  9692  9692 E flutter : mesmo erro\n" * 5
        r = logcat.ler(rep)
        self.assertEqual((r["erros"], len(r["linhas"]), r["linhas"][0]["x"]), (5, 1, 5))
        muitos = "".join(f"12-26 01:47:16.766  9692  9692 E flutter : erro {i}\n" for i in range(40))
        r = logcat.ler(muitos, limite=30)
        self.assertEqual((len(r["linhas"]), r["linhas_total"], r["erros"]), (30, 40, 40))


if __name__ == "__main__":
    unittest.main()
