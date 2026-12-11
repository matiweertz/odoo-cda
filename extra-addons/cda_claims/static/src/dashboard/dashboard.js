/** @odoo-module **/
import { registry } from "@web/core/registry";
import { Component, onWillStart, useState } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";

class ClaimsDashboard extends Component {
    static template = "cda_claims.Dashboard";
    setup() {
        this.orm = useService("orm");
        this.state = useState({ listo: false, meses: [], tipos: [], etapas: [], estaciones: [], total: 0, siniestros: 0, lesionados: 0, abiertos: 0 });
        onWillStart(() => this.cargar());
    }
    async cargar() {
        const M = "cda.claim";
        const filas = await this.orm.searchRead(
            M, [], ["claim_date", "claim_type_id", "stage_id", "entry_code_id"], { limit: 5000 },
        );
        const agrupar = (campo) => {
            const cuenta = new Map();
            for (const f of filas) {
                const v = f[campo];
                const k = Array.isArray(v) ? v[1] : (v || "(sin dato)");
                cuenta.set(k, (cuenta.get(k) || 0) + 1);
            }
            return [...cuenta.entries()].map(([etiqueta, valor]) => ({ etiqueta, valor })).sort((a, b) => b.valor - a.valor);
        };
        const meses = new Map();
        for (const f of filas) {
            const k = (f.claim_date || "").slice(0, 7);
            if (k) {
                meses.set(k, (meses.get(k) || 0) + 1);
            }
        }
        this.state.meses = [...meses.entries()].sort().map(([etiqueta, valor]) => ({ etiqueta, valor }));
        this.state.tipos = agrupar("claim_type_id");
        this.state.etapas = agrupar("stage_id");
        this.state.estaciones = agrupar("entry_code_id").slice(0, 8);
        this.state.total = filas.length;
        this.state.siniestros = filas.filter((f) => (f.claim_type_id || [])[1] === "Siniestros").length;
        this.state.abiertos = filas.filter((f) => (f.stage_id || [])[1] !== "Cerrado").length;
        this.state.listo = true;
    }
    get max() {
        return Math.max(1, ...this.state.meses.map((m) => m.valor));
    }
    get maxTipo() {
        return Math.max(1, ...this.state.tipos.map((t) => t.valor));
    }
    get maxEstacion() {
        return Math.max(1, ...this.state.estaciones.map((t) => t.valor));
    }
    pct(valor, max) { return Math.round((valor / (max || 1)) * 100) + "%"; }
}
registry.category("actions").add("cda_claims.dashboard", ClaimsDashboard);
