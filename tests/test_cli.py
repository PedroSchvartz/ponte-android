"""cli: validacao de flags, teto dos listeners, hora do log (sem aparelho)."""
import argparse
import io
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import cli  # noqa: E402
import ponte  # noqa: E402
import vigia  # noqa: E402


def _a(**kw):
    return argparse.Namespace(**kw)


class TestAjustes(unittest.TestCase):
    def test_defaults_sao_os_do_vigia(self):
        self.assertEqual(cli._ajustes(_a()), (vigia.PISO, vigia.MIN_GAP_S))

    def test_valores_validos(self):
        self.assertEqual(cli._ajustes(_a(ignorar=0.1, quieto=0.1)), (0.1, 0.1))

    def test_fora_da_faixa_erra(self):
        for kw in ({"ignorar": 0}, {"ignorar": 1}, {"ignorar": -0.5}, {"quieto": 0.05}):
            with self.subTest(kw=kw), self.assertRaises(ponte.ErroPonte):
                cli._ajustes(_a(**kw))

    def test_main_valida_antes_de_tocar_no_aparelho(self):
        buf = io.BytesIO()                  # main() faz reconfigure(): precisa de um wrapper real
        err = io.TextIOWrapper(buf, encoding="utf-8")
        with redirect_stderr(err), redirect_stdout(io.TextIOWrapper(io.BytesIO())):
            rc = cli.main(["key", "home", "--ignorar", "2"])
            err.flush()
        self.assertEqual(rc, 2)
        self.assertIn("--ignorar", buf.getvalue().decode())


class TestTeto(unittest.TestCase):
    def test_clamp_e_aviso(self):
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertEqual(cli._tempo(9999, 8.0), vigia.TETO_S)
        self.assertIn("teto", err.getvalue())

    def test_dentro_do_teto_sem_aviso(self):
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertEqual(cli._tempo(30, 8.0), 30)
        self.assertEqual(err.getvalue(), "")

    def test_ausente_ou_invalido_usa_padrao(self):
        self.assertEqual(cli._tempo(None, vigia.WATCH_S, vigia.TETO_WATCH_S), vigia.WATCH_S)
        self.assertEqual(cli._tempo(0, 8.0), 8.0)

    def test_watch_nunca_infinito(self):
        self.assertEqual(cli._tempo(1e9, vigia.WATCH_S, vigia.TETO_WATCH_S), vigia.TETO_WATCH_S)


class TestHoraDesde(unittest.TestCase):
    def test_subtrai_segundos(self):
        self.assertEqual(cli.hora_desde("12-26 01:00:30.000", 60), "12-26 00:59:30.000")

    def test_vira_o_dia_e_o_ano(self):
        self.assertEqual(cli.hora_desde("01-01 00:00:10.000", 20), "12-31 23:59:50.000")


class TestParser(unittest.TestCase):
    def test_wait_texto_e_sumir_exclusivos(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            cli.main(["wait", "--texto", "a", "--sumir", "b"])


if __name__ == "__main__":
    unittest.main()
