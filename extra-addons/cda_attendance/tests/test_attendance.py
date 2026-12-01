from odoo.tests.common import TransactionCase

from ..models.cda_attendance_device import _hash
from ..models.attendance_api import AttendanceApiError

TOKEN = "TAB-900-token-de-prueba"
SAL = "sal-de-prueba"


class TestAsistencia(TransactionCase):
    """Ciclo completo del kiosco, sin pasar por HTTP."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Api = cls.env["cda.attendance.api"]

        cls.empleado = cls.env["hr.employee"].create(
            {"name": "Empleado de Prueba", "identification_id": "30111222"}
        )
        cls.frente = cls.env["cda.work.front"].create(
            {
                "name": "Frente de Prueba",
                "code": "CV-900",
                "employee_ids": [(6, 0, cls.empleado.ids)],
            }
        )
        cls.terminal = cls.env["cda.attendance.device"].create(
            {"name": "Terminal de Prueba", "code": "TAB-900", "front_id": cls.frente.id}
        )
        cls.terminal.write(
            {
                "token_hash": _hash(TOKEN, SAL),
                "token_salt": SAL,
                "token_last4": TOKEN[-4:],
            }
        )
        cls.terminal._definir_pin("123456")

    def test_sesion_pin(self):
        """El PIN abre sesión y el token de sesión sirve para el resto."""
        sesion = self.Api.abrir_sesion(TOKEN, "123456")
        self.assertTrue(sesion["session_token"])
        self.assertEqual(sesion["device"]["code"], "TAB-900")

        device = self.env["cda.attendance.device"]._por_sesion(sesion["session_token"])
        self.assertEqual(device, self.terminal)

    def test_pin_incorrecto(self):
        with self.assertRaises(AttendanceApiError) as error:
            self.Api.abrir_sesion(TOKEN, "000000")
        self.assertEqual(error.exception.code, "pin_invalido")

    def test_token_invalido(self):
        with self.assertRaises(AttendanceApiError) as error:
            self.Api.abrir_sesion("token-que-no-existe", "123456")
        self.assertEqual(error.exception.code, "device_token_invalido")

    def test_lookup_por_dni(self):
        datos = self.Api.buscar("30111222")
        self.assertEqual(datos["id"], self.empleado.id)
        self.assertEqual(datos["dni"], "30111222")

    def test_lookup_dni_inexistente(self):
        with self.assertRaises(AttendanceApiError) as error:
            self.Api.buscar("99999999")
        self.assertEqual(error.exception.code, "empleado_no_encontrado")

    def test_entrada_y_salida(self):
        """Primera marcación abre la jornada; la segunda la cierra."""
        entrada = self.Api.marcar(
            self.terminal, {"employee_id": self.empleado.id, "score": 0.21}
        )
        self.assertEqual(entrada["type"], "entrada")
        self.assertEqual(entrada["code"], "OK_MARCADO")

        # Se fuerza el paso del anti-duplicado moviendo la entrada al pasado.
        self.env["hr.attendance"].browse(entrada["attendance"]["id"]).write(
            {"check_in": "2026-01-01 09:00:00"}
        )

        salida = self.Api.marcar(
            self.terminal, {"employee_id": self.empleado.id, "score": 0.19}
        )
        self.assertEqual(salida["type"], "salida")
        self.assertEqual(salida["attendance"]["id"], entrada["attendance"]["id"])

    def test_duplicado(self):
        self.Api.marcar(self.terminal, {"employee_id": self.empleado.id, "score": 0.2})
        with self.assertRaises(AttendanceApiError) as error:
            self.Api.marcar(
                self.terminal, {"employee_id": self.empleado.id, "score": 0.2}
            )
        self.assertEqual(error.exception.code, "duplicado")

    def test_fuera_de_cuadrilla(self):
        """Marcar en una cuadrilla que no es la del empleado queda señalado."""
        otro = self.env["hr.employee"].create(
            {"name": "Empleado Ajeno", "identification_id": "30999888"}
        )
        resultado = self.Api.marcar(self.terminal, {"employee_id": otro.id, "score": 0.2})
        self.assertTrue(resultado["attendance"]["out_of_front"])
