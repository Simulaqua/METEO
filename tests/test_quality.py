import unittest

from meteo import quality


class TestPlausibilita(unittest.TestCase):
    def test_checker_lascia_passare_i_vuoti(self):
        ok = quality.checker('TEMP')
        self.assertTrue(ok(None))
        self.assertTrue(ok(''))

    def test_checker_scarta_il_non_plausibile(self):
        ok = quality.checker('TEMP')
        for v in ('x', -999, float('nan'), 80.0, 20.0 + 1000):
            self.assertFalse(ok(v), v)
        self.assertTrue(ok(21.5))
        self.assertTrue(ok('21.5'))

    def test_checker_senza_limiti_scarta_solo_le_sentinelle(self):
        ok = quality.checker('SCONOSCIUTA')
        self.assertFalse(ok(-999))
        self.assertFalse(ok(99999))
        self.assertTrue(ok(5000))

    def test_valid_e_checker_danno_gli_stessi_risultati(self):
        for var in ('TEMP', 'UMID', 'PREC', 'SCONOSCIUTA'):
            ok = quality.checker(var)
            for v in (-999, -60, -61, 0.0, 55.0, 56.0, 105.0, 1000.0, 1001.0, 99999, float('nan')):
                self.assertEqual(ok(v), quality.valid(var, v), (var, v))

    def test_checker_con_valori_ripetuti(self):
        # lo stesso valore torna migliaia di volte: anche al secondo giro e con tipi diversi, come valid()
        values = ['21.5', 21.5, 1, True, 1.0, '1', -0.0, 0, ' 20 ', '>>', 'x', -999, '-999', float('nan'),
                  [21.5], {'v': 1}, 80.0]
        for var in ('TEMP', 'SCONOSCIUTA'):
            ok = quality.checker(var)
            self.assertEqual([ok(v) for v in values * 2], [quality.valid(var, v) for v in values * 2], var)

    def test_valid_rifiuta_il_vuoto(self):
        self.assertFalse(quality.valid('TEMP', None))

    def test_umidita_a_zero(self):
        # la regola del datalogger azzerato, la stessa per il sito e per lo Storico
        self.assertEqual([quality.zero_glitch('UMID', v) for v in (0, '0', 0.0, 0.5, None, 'x')],
                         [True, True, True, False, False, False])
        self.assertFalse(quality.zero_glitch('TEMP', 0.0))
        per_var = {'UMID': {'1': '0', '2': 0.0, '3': 40}, 'TEMP': {'1': 0.0, '2': 5.0, '3': 0.0}}
        self.assertEqual(quality.drop_zero_glitches(per_var), 2)
        self.assertEqual(per_var, {'UMID': {'3': 40}, 'TEMP': {'2': 5.0, '3': 0.0}})

    def test_nuvolosita_zero_non_disponibile(self):
        # scala OSMER e degli aeroporti: da 1 sereno a 5 coperto, 0 = dato che manca. PREC_TYPE 0 e' vero
        ok = quality.checker('CLOUDINESS')
        self.assertEqual([ok(v) for v in ('0', 0, 0.0, '1', 3, '5')], [False, False, False, True, True, True])
        self.assertFalse(quality.valid('CLOUDINESS', '0'))
        self.assertTrue(quality.valid('PREC_TYPE', 0))

    def test_marea_fuori_dal_mare(self):
        # la foce del Tagliamento salta fra -2.8 e +11.7 m in dieci minuti; l'acqua alta del 1966 fu 1.94 m
        ok = quality.checker('MAREA')
        self.assertEqual([ok(v) for v in (-2.46, 11.74, 2.76, 0.84, 1.94, -1.2)],
                         [False, False, False, True, True, True])


if __name__ == '__main__':
    unittest.main()
