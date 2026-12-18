from datetime import date, datetime

from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestClaimDate(TransactionCase):
    def test_fecha_por_defecto_no_usa_utc(self):
        """Sin tz en el usuario, la fecha por defecto es la de Argentina.

        2026-12-16 01:00 UTC es 2026-12-15 22:00 en Argentina (UTC-3): un
        reclamo de la noche no debe quedar con la fecha del día siguiente.
        """
        claim = self.env["cda.claim"]
        self.env.user.tz = False
        self.env.company.partner_id.tz = False
        self.assertEqual(claim._zona_horaria_reclamo(), "America/Argentina/Buenos_Aires")
        self.assertEqual(
            claim._fecha_hoy_local(datetime(2026, 12, 16, 1, 0, 0)),
            date(2026, 12, 15),
        )

    def test_fecha_por_defecto_al_crear(self):
        Claim = self.env["cda.claim"]
        self.env.user.tz = False
        self.env.company.partner_id.tz = False
        entry = self.env["cda.claim.entry.code"].search([], limit=1)
        claim = Claim.create(
            {
                "description": "Prueba de fecha por defecto",
                "entry_code_id": entry.id,
                "claim_type_id": self.env.ref("cda_claims.claim_type_reclamos").id,
                "subtype_id": self.env.ref("cda_claims.subtype_telepase").id,
            }
        )
        self.assertEqual(claim.claim_date, claim._fecha_hoy_local())
