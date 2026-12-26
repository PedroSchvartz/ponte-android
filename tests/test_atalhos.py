"""Atalhos: shell falso que grava os comandos e devolve saidas reais de um Moto G84 (Android 15)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import atalhos  # noqa: E402
from ponte import ErroPonte  # noqa: E402


class Sh:
    """Grava comandos; `respostas` = [(trecho_do_comando, saida)] (a primeira que casar)."""

    def __init__(self, respostas=()):
        self.cmds, self.respostas = [], list(respostas)

    def __call__(self, cmd):
        self.cmds.append(cmd)
        for trecho, saida in self.respostas:
            if trecho in cmd:
                return saida(cmd) if callable(saida) else saida
        return ""

    def algum(self, trecho):
        return any(trecho in c for c in self.cmds)


def vol(n):
    return f"[V] will get volume\n[V] volume is {n} in range [0..15]"


class TestAtalhos(unittest.TestCase):
    def setUp(self):
        atalhos._dormir = lambda s: None
        self.addCleanup(setattr, atalhos, "_dormir", __import__("time").sleep)

    def test_volume_percentual_up_down_mudo_e_leitura(self):
        estado = {"v": 4}
        sh = Sh([("--get", lambda c: vol(estado["v"])),
                 ("--set", lambda c: estado.update(v=int(c.rsplit(" ", 1)[1])) or "")])
        r = atalhos.volume(sh, ["50"])
        self.assertEqual((r["de"], r["para"], r["max"]), (4, 8, 15))      # 50% de 15 = 7,5 -> 8
        self.assertEqual(atalhos.volume(sh, ["up"])["para"], 9)
        self.assertEqual(atalhos.volume(sh, ["down"])["para"], 8)
        self.assertEqual(atalhos.volume(sh, ["mudo"])["para"], 0)
        n = len(sh.cmds)
        atalhos.volume(sh, [])                                            # so le: nada de --set
        self.assertFalse(any("--set" in c for c in sh.cmds[n:]))

    def test_volume_nao_passa_dos_limites_e_valida_entrada(self):
        sh = Sh([("--get", vol(15))])
        self.assertEqual(atalhos.volume(sh, ["up"])["para"], 15)
        for ruim in (["150"], ["abc"], ["1", "2"]):
            with self.assertRaises(ErroPonte):
                atalhos.volume(Sh([("--get", vol(4))]), ruim)
        with self.assertRaises(ErroPonte):
            atalhos.volume(sh, [], stream="x; reboot")

    def test_volume_reporta_o_que_o_aparelho_aceitou_nao_o_pedido(self):
        sh = Sh([("--get", vol(4))])                                      # aparelho ignora o --set
        self.assertEqual(atalhos.volume(sh, ["100"])["para"], 4)

    def test_brilho_manual_percentual_e_minimo(self):
        sh = Sh([("settings get", "137\n1")])
        atalhos.brilho(sh, ["50"])
        self.assertTrue(sh.algum("screen_brightness_mode 0; settings put system screen_brightness 128"))
        sh = Sh([("settings get", "137\n1")])
        atalhos.brilho(sh, ["0"])
        self.assertTrue(sh.algum("screen_brightness 1"))                  # 0 nunca apaga a tela
        sh = Sh([("settings get", "137\n1")])
        atalhos.brilho(sh, ["auto"])
        self.assertTrue(sh.algum("screen_brightness_mode 1"))
        with self.assertRaises(ErroPonte):
            atalhos.brilho(sh, ["101"])

    def test_tela_on_off_e_desbloquear_com_senha_nao_finge(self):
        sh = Sh([("mWakefulness", "mWakefulness=Asleep"), ("showing=", "showing=false")])
        self.assertEqual(atalhos.tela(sh, ["off"])["acordada"], False)
        self.assertTrue(sh.algum("keyevent 223"))
        sh = Sh([("mWakefulness", "mWakefulness=Awake"), ("showing=", "showing=true")])
        r = atalhos.tela(sh, ["desbloquear"])
        self.assertFalse(r["ok"])
        self.assertIn("senha", r["error"])
        sh = Sh([("mWakefulness", "mWakefulness=Awake"), ("showing=", "showing=false")])
        self.assertNotIn("ok", atalhos.tela(sh, ["desbloquear"]))         # sem erro: desbloqueou
        self.assertEqual(atalhos.tela(sh, ["timeout", "120"])["timeout_s"], 120)
        self.assertTrue(sh.algum("screen_off_timeout 120000"))

    def test_abrir_apelido_pacote_trecho_e_ambiguidade(self):
        lista = ("  Activity #0:\n    com.android.chrome/com.google.android.apps.chrome.Main\n"
                 "    com.google.android.calculator/com.android.calculator2.Calculator\n"
                 "    com.whatsapp/.Main\n    com.google.android.apps.photos/.Home\n"
                 "    com.google.android.apps.docs/.Home\n")
        sh = Sh([("query-activities", lista), ("monkey", "Events injected: 1")])
        self.assertEqual(atalhos.abrir(sh, ["calculadora"])["app"], "calculadora")
        self.assertTrue(sh.algum("APP_CALCULATOR"))
        self.assertEqual(atalhos.abrir(sh, ["whatsapp"])["app"], "com.whatsapp")
        self.assertEqual(atalhos.abrir(sh, ["com.exemplo.app"])["app"], "com.exemplo.app")
        with self.assertRaises(ErroPonte) as e:
            atalhos.abrir(sh, ["google"])                                 # varios casam
        self.assertIn("varios", str(e.exception))
        with self.assertRaises(ErroPonte):
            atalhos.abrir(sh, ["naoexiste"])
        with self.assertRaises(ErroPonte):
            atalhos.abrir(Sh([("monkey", "** No activities found to run, monkey aborted.")]),
                          ["com.sem.icone"])

    def test_entrada_nunca_vira_comando_de_shell(self):
        sh = Sh([("query-activities", "")])
        for ruim in (["a; rm -rf /"], ["com.x;reboot"], ["$(id)"]):
            with self.assertRaises(ErroPonte):
                atalhos.abrir(sh, ruim)
        self.assertFalse(sh.algum("rm -rf"))
        with self.assertRaises(ErroPonte):
            atalhos.url(sh, ["javascript:alert(1)"])
        atalhos.url(sh, ["https://x.com/a?b=1&c=$(id)"])
        self.assertTrue(sh.algum("'https://x.com/a?b=1&c=$(id)'"))        # aspas: nada executa

    def test_fechar_usa_force_stop_e_nao_apaga_dados(self):
        sh = Sh()
        atalhos.fechar(sh, ["com.exemplo.app"])
        self.assertTrue(sh.algum("am force-stop com.exemplo.app"))
        self.assertFalse(sh.algum("pm clear"))

    def test_wifi_off_e_aviao_on_travam_no_adb_sem_fio_sem_forcar(self):
        sh = Sh()
        with self.assertRaises(ErroPonte):
            atalhos.wifi(sh, ["off"], serial="192.168.0.42:5555")
        with self.assertRaises(ErroPonte):
            atalhos.aviao(sh, ["on"], serial="adb-XYZ-abc._adb-tls-connect._tcp")
        self.assertEqual(sh.cmds, [])                                     # nem tentou
        atalhos.wifi(sh, ["off"], serial="192.168.0.42:5555", forcar=True)
        atalhos.wifi(sh, ["off"], serial="ZF524SCN7K")                    # USB: livre
        atalhos.wifi(sh, ["on"], serial="192.168.0.42:5555")              # ligar nunca derruba
        self.assertEqual(sh.cmds.count("svc wifi disable"), 2)

    def test_girar_painel_dnd(self):
        sh = Sh([("zen_mode", "1")])
        atalhos.girar(sh, ["paisagem"])
        self.assertTrue(sh.algum("accelerometer_rotation 0; settings put system user_rotation 1"))
        atalhos.painel(sh, ["rapido"])
        self.assertTrue(sh.algum("cmd statusbar expand-settings"))
        self.assertTrue(atalhos.naoperturbe(sh, ["on"])["ativo"])
        with self.assertRaises(ErroPonte):
            atalhos.girar(sh, ["diagonal"])

    def test_parse_estado_com_saida_real(self):
        txt = ("@@vol\n[V] volume is 4 in range [0..15]\n@@bri\n137\n1\n@@pow\nmWakefulness=Awake\nshowing=false\n"
               "@@foco\n  mCurrentFocus=Window{18634b1 u0 com.motorola.launcher3/com.android.launcher3.X}\n"
               "@@bat\n  AC powered: false\n  USB powered: true\n  status: 2\n  level: 95\n"
               "@@cfg\n1\n0\n1\n0\n0\n0\n0\n1800000\n@@dev\nmoto g84 5G\n15\nPhysical size: 1080x2400\n")
        e = atalhos.parse_estado(txt)
        self.assertEqual((e["volume_pct"], e["brilho_pct"], e["brilho_auto"]), (27, 54, True))
        self.assertEqual((e["tela_acordada"], e["bloqueada"], e["app_em_foco"]),
                         (True, False, "com.motorola.launcher3"))
        self.assertEqual((e["bateria_pct"], e["carregando"], e["wifi"], e["aviao"]), (95, True, True, False))
        self.assertEqual((e["tela_timeout_s"], e["modelo"], e["tela_px"]), (1800, "moto g84 5G", "1080x2400"))

    def test_registro_tem_so_funcoes_chamaveis_e_ajuda(self):
        for nome, (fn, ajuda, _tela, extras) in atalhos.REGISTRO.items():
            self.assertTrue(callable(fn) and ajuda, nome)


if __name__ == "__main__":
    unittest.main()
