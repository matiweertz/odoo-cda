/** @odoo-module **/

import { Component, xml } from "@odoo/owl";
import { registry } from "@web/core/registry";

/**
 * Vectorizador embebido: la página estática corre adentro de un iframe, así
 * RRHH no sale del backend. La página habla con Odoo por el RPC estándar, con
 * la misma sesión del navegador.
 */
export class VectorizarRostros extends Component {
    static template = xml`
        <div class="o_cda_vectorizar">
            <iframe
                class="o_cda_vectorizar_frame"
                src="/cda_attendance/static/src/html/vectorizar.html"
                title="Vectorizar rostros"
                loading="eager"
            ></iframe>
        </div>
    `;
}

registry.category("actions").add("cda_attendance.vectorizar", VectorizarRostros);
