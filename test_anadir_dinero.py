"""Comprueba que añadir dinero no reinicia el bot ni falsea las ganancias.  python -m unittest"""
import unittest
from unittest import mock

import bot_en_vivo as vivo
import nube
import panel


class AnadirDinero(unittest.TestCase):
    def setUp(self):
        self.est = vivo.estado_inicial(600)          # 100 por activo
        for a in self.est["activos"].values():
            a["precio_actual"] = 10.0
        vivo.comprar(self.est, "BTC-USD", 10.0)
        self.est["curva"] = [["01/12/2026 10:00", 600.0]]

    def total(self):
        return sum(vivo.valor_activo(a) for a in self.est["activos"].values())

    def test_conserva_todo_y_no_cuenta_como_ganancia(self):
        antes = self.total() - self.est["capital_inicial"]
        unidades = self.est["activos"]["BTC-USD"]["unidades"]
        self.assertTrue(vivo.anadir_dinero(self.est, 300))
        self.assertAlmostEqual(self.total() - self.est["capital_inicial"], antes)
        self.assertEqual(self.est["activos"]["BTC-USD"]["unidades"], unidades)
        self.assertEqual(len(self.est["operaciones"]), 1)
        self.assertEqual(self.est["curva"], [["01/12/2026 10:00", 600.0, 600]])
        d = panel.datos_bot(self.est)
        self.assertEqual((d["capital_inicial"], d["anadido"]), (900, 300))
        self.assertEqual(d["activos"][1]["resultado_pct"], 0)

    def test_al_vender_no_se_pierde_lo_anadido(self):
        vivo.anadir_dinero(self.est, 300)
        antes = self.total()
        vivo.vender(self.est, "BTC-USD", 10.0, "prueba")
        a = self.est["activos"]["BTC-USD"]
        self.assertAlmostEqual(self.total(), antes, delta=0.2)      # solo comisión y spread
        self.assertLess(self.est["operaciones"][-1]["beneficio"], 0)  # lo añadido no es beneficio
        efectivo = a["efectivo"]
        vivo.comprar(self.est, "BTC-USD", 10.0)
        self.assertEqual(a["coste_entrada"], efectivo)               # la siguiente compra lo usa

    def test_repetir_la_misma_ejecucion_no_suma_dos_veces(self):
        self.assertTrue(vivo.anadir_dinero(self.est, 300, "1"))
        self.assertFalse(vivo.anadir_dinero(self.est, 300, "1"))
        self.assertTrue(vivo.anadir_dinero(self.est, 300, "2"))
        self.assertEqual(self.est["capital_inicial"], 1200)

    def test_curva_un_punto_cada_4_horas(self):
        self.est["curva"] = []
        for hora, valor in (("00:05", 1), ("04:00", 2), ("04:15", 3), ("07:59", 4), ("08:00", 5)):
            with mock.patch.object(vivo, "ahora_txt", return_value="02/12/2026 " + hora):
                vivo.anotar_curva(self.est, valor)
        self.assertEqual([p[1] for p in self.est["curva"]], [1, 4, 5])
        with mock.patch.object(vivo, "ahora_txt", return_value="02/12/2026 08:15"):
            vivo.anadir_dinero(self.est, 300)
            vivo.anotar_curva(self.est, 305)       # al añadir dinero se ve el salto
        self.assertEqual([p[1:] for p in self.est["curva"][-2:]], [[5, 600], [305, 900]])

    def test_cantidades(self):
        for texto, valor in {"": None, " 500 ": 500, "99,50": 99.5, "99.5": 99.5, "1.000": 1000,
                             "1.000,50": 1000.5}.items():
            self.assertEqual(nube.leer_cantidad(texto), valor)
        for malo in ("0", "-5", "nan", "inf", "100 €"):
            with self.assertRaises(SystemExit):
                nube.leer_cantidad(malo)


if __name__ == "__main__":
    unittest.main()
