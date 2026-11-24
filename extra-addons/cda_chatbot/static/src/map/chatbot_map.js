/** @odoo-module **/

import {
    Component,
    onMounted,
    onWillRender,
    onWillStart,
    onWillUnmount,
    useRef,
    useState,
} from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";

const MODEL = "cda.chatbot.node";

const KINDS = [
    { key: "menu", label: "Menú" },
    { key: "message", label: "Mensaje" },
    { key: "link", label: "Link" },
    { key: "phone", label: "Teléfono" },
    { key: "whatsapp", label: "WhatsApp" },
    { key: "claim", label: "Reclamo" },
];

const KIND_LABELS = Object.fromEntries(
    KINDS.map((kind) => [kind.key, kind.label])
);

const READ_FIELDS = [
    "name",
    "code",
    "parent_id",
    "kind",
    "active",
    "sequence",
    "path_label",
    "message",
    "url",
    "phone",
    "allow_back",
];

// Geometría del dibujo. El árbol crece hacia la derecha: la raíz queda a la
// izquierda y cada nivel es una columna, que es lo que se lee como mapa.
const NODE_W = 250;
const NODE_H = 48;
const GAP_X = 84;
const GAP_Y = 14;
const MIN_ZOOM = 0.2;
const MAX_ZOOM = 2.4;

/** Corta un texto largo sin partir palabras a la mitad. */
function clip(text, chars) {
    const value = text || "";
    if (value.length <= chars) {
        return value;
    }
    return value.slice(0, chars - 1).trimEnd() + "…";
}

/** Curva del padre a su hijo: sale por la derecha y entra por la izquierda. */
function edgePath(parent, child) {
    const x1 = parent.x + parent.w;
    const y1 = parent.y + parent.h / 2;
    const x2 = child.x;
    const y2 = child.y + child.h / 2;
    const bend = Math.max(32, (x2 - x1) * 0.45);
    return `M ${x1} ${y1} C ${x1 + bend} ${y1}, ${x2 - bend} ${y2}, ${x2} ${y2}`;
}

export class ChatbotMap extends Component {
    static template = "cda_chatbot.ChatbotMap";
    static props = ["*"];

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.canvasRef = useRef("canvas");

        this.state = useState({
            loading: true,
            error: "",
            nodes: [],
            query: "",
            showInactive: false,
            // Los ids plegados se guardan como objeto para que la vista
            // reaccione al plegar/desplegar sin tocar el layout a mano.
            collapsed: {},
            selectedId: false,
            view: { k: 1, tx: 0, ty: 0 },
            panning: false,
        });

        this.geom = { nodes: [], edges: [], width: 0, height: 0 };
        this.drag = null;

        onWillStart(() => this.load());
        onWillRender(() => {
            this.geom = this.computeLayout();
        });
        onMounted(() => {
            this.bindEvents();
            this.fit();
        });
        onWillUnmount(() => this.unbindEvents());
    }

    // -------------------------------------------------------------- datos
    async load() {
        this.state.loading = true;
        try {
            const rows = await this.orm.searchRead(MODEL, [], READ_FIELDS, {
                order: "sequence, id",
            });
            this.state.nodes = rows.map((row) => ({
                id: row.id,
                name: row.name || "",
                code: row.code || "",
                kind: row.kind || "message",
                active: row.active,
                sequence: row.sequence,
                parentId: row.parent_id ? row.parent_id[0] : false,
                pathLabel: row.path_label || "",
                message: row.message || "",
                url: row.url || "",
                phone: row.phone || "",
                allowBack: row.allow_back,
            }));
            this.state.error = "";
        } catch (error) {
            this.state.error =
                error.message || _t("No se pudo leer el árbol del chatbot.");
        } finally {
            this.state.loading = false;
        }
        const exists = this.state.nodes.some(
            (node) => node.id === this.state.selectedId
        );
        if (!exists) {
            this.state.selectedId = false;
        }
    }

    // ------------------------------------------------------------ layout
    /**
     * Calcula posiciones. Es un árbol "tidy" horizontal: las hojas se apilan
     * en vertical y cada padre se centra contra sus hijos, así no se cruzan
     * las líneas y se lee como un mapa conceptual.
     */
    computeLayout() {
        const { nodes, collapsed, showInactive, query } = this.state;
        const byId = new Map(nodes.map((node) => [node.id, node]));
        const children = new Map(nodes.map((node) => [node.id, []]));
        const roots = [];

        for (const node of nodes) {
            const parent = node.parentId ? byId.get(node.parentId) : null;
            if (parent) {
                children.get(parent.id).push(node);
            } else {
                roots.push(node);
            }
        }
        for (const list of children.values()) {
            list.sort(
                (a, b) => a.sequence - b.sequence || a.name.localeCompare(b.name)
            );
        }

        const needle = query.trim().toLowerCase();
        const matches = (node) =>
            !needle ||
            node.name.toLowerCase().includes(needle) ||
            node.code.toLowerCase().includes(needle);

        const out = [];
        const edges = [];
        const placed = new Map();
        let cursor = 0;
        let maxDepth = 0;

        const place = (node, depth) => {
            const kids = (children.get(node.id) || []).filter(
                (kid) => showInactive || kid.active
            );
            const isCollapsed = Boolean(collapsed[node.id]);
            const shown = isCollapsed ? [] : kids;

            let y;
            if (!shown.length) {
                y = cursor;
                cursor += NODE_H + GAP_Y;
            } else {
                const childYs = shown.map((kid) => place(kid, depth + 1));
                y = (childYs[0] + childYs[childYs.length - 1]) / 2;
            }

            maxDepth = Math.max(maxDepth, depth);
            const view = {
                id: node.id,
                x: depth * (NODE_W + GAP_X),
                y,
                w: NODE_W,
                h: NODE_H,
                label: clip(node.name, 30),
                meta: clip(node.code, 30),
                kind: node.kind,
                kindLabel: KIND_LABELS[node.kind] || node.kind,
                root: !node.parentId,
                inactive: !node.active,
                dim: !matches(node),
                selected: node.id === this.state.selectedId,
                collapsed: isCollapsed,
                kids: kids.length,
                foldLabel: isCollapsed ? String(kids.length) : "−",
                title: `${node.name} (${node.code})`,
            };
            out.push(view);
            placed.set(node.id, view);

            for (const kid of shown) {
                const childView = placed.get(kid.id);
                if (!childView) {
                    continue;
                }
                edges.push({
                    id: `${node.id}-${kid.id}`,
                    d: edgePath(view, childView),
                    dim: view.dim && childView.dim,
                });
            }
            return y;
        };

        for (const root of roots.filter(
            (node) => showInactive || node.active
        )) {
            place(root, 0);
        }

        return {
            nodes: out,
            edges,
            width: Math.max((maxDepth + 1) * (NODE_W + GAP_X) - GAP_X, NODE_W),
            height: Math.max(cursor - GAP_Y, NODE_H),
        };
    }

    // ------------------------------------------------------- zoom y paneo
    get transform() {
        const { k, tx, ty } = this.state.view;
        return `translate(${tx} ${ty}) scale(${k})`;
    }

    get zoomLabel() {
        return `${Math.round(this.state.view.k * 100)}%`;
    }

    get countLabel() {
        const total = this.state.nodes.length;
        const shown = this.geom.nodes.length;
        if (shown === total) {
            return total === 1 ? _t("1 nodo") : _t("%s nodos", total);
        }
        return _t("%s de %s nodos", shown, total);
    }

    get kinds() {
        return KINDS;
    }

    kindLabel(kind) {
        return KIND_LABELS[kind] || kind;
    }

    nodeClass(node) {
        const classes = ["o_cgm_node", `o_cgm_kind_${node.kind}`];
        if (node.root) {
            classes.push("o_cgm_root");
        }
        if (node.collapsed) {
            classes.push("o_cgm_collapsed");
        }
        if (node.selected) {
            classes.push("o_cgm_selected");
        }
        if (node.inactive) {
            classes.push("o_cgm_inactive");
        }
        if (node.dim) {
            classes.push("o_cgm_dim");
        }
        return classes.join(" ");
    }

    zoomAround(factor, px, py) {
        const { k, tx, ty } = this.state.view;
        const next = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, k * factor));
        if (next === k) {
            return;
        }
        this.state.view = {
            k: next,
            tx: px - ((px - tx) * next) / k,
            ty: py - ((py - ty) * next) / k,
        };
    }

    zoom(factor) {
        const el = this.canvasRef.el;
        if (!el) {
            return;
        }
        const rect = el.getBoundingClientRect();
        this.zoomAround(factor, rect.width / 2, rect.height / 2);
    }

    /**
     * Encaja el árbol completo en la ventana. Es la vista con la que abre el
     * mapa: con 27 nodos y cuatro niveles entra a ~62%, que es donde se lee
     * la estructura de un vistazo. Después se acerca con la rueda.
     */
    fit() {
        const el = this.canvasRef.el;
        if (!el) {
            return;
        }
        this.geom = this.computeLayout();
        const rect = el.getBoundingClientRect();
        if (!rect.width || !rect.height || !this.geom.nodes.length) {
            return;
        }
        const margin = 48;
        const k = Math.max(
            0.35,
            Math.min(
                1.1,
                (rect.width - margin * 2) / this.geom.width,
                (rect.height - margin * 2) / this.geom.height
            )
        );
        this.state.view = {
            k,
            tx: Math.max(margin / 2, (rect.width - this.geom.width * k) / 2),
            ty: Math.max(margin / 2, (rect.height - this.geom.height * k) / 2),
        };
    }

    onWheel(ev) {
        ev.preventDefault();
        const el = this.canvasRef.el;
        if (!el) {
            return;
        }
        const rect = el.getBoundingClientRect();
        const factor = Math.exp(-ev.deltaY * 0.0018);
        this.zoomAround(factor, ev.clientX - rect.left, ev.clientY - rect.top);
    }

    onPointerDown(ev) {
        if (ev.button !== 0) {
            return;
        }
        if (ev.target.closest && ev.target.closest(".o_cgm_node")) {
            // El nodo maneja su propio click: no se arrastra el lienzo.
            return;
        }
        this.state.selectedId = false;
        this.drag = {
            x: ev.clientX,
            y: ev.clientY,
            tx: this.state.view.tx,
            ty: this.state.view.ty,
        };
        this.state.panning = true;
        if (ev.currentTarget.setPointerCapture) {
            ev.currentTarget.setPointerCapture(ev.pointerId);
        }
    }

    onPointerMove(ev) {
        if (!this.drag) {
            return;
        }
        this.state.view = {
            ...this.state.view,
            tx: this.drag.tx + ev.clientX - this.drag.x,
            ty: this.drag.ty + ev.clientY - this.drag.y,
        };
    }

    onPointerUp(ev) {
        this.drag = null;
        this.state.panning = false;
        try {
            if (ev.currentTarget.releasePointerCapture) {
                ev.currentTarget.releasePointerCapture(ev.pointerId);
            }
        } catch {
            // El puntero ya se había liberado.
        }
    }

    bindEvents() {
        this.onWheelBound = (ev) => this.onWheel(ev);
        this.canvasRef.el?.addEventListener("wheel", this.onWheelBound, {
            passive: false,
        });
        this.onKeyDownBound = (ev) => {
            if (ev.key === "Escape") {
                this.state.selectedId = false;
            }
        };
        window.addEventListener("keydown", this.onKeyDownBound);
    }

    unbindEvents() {
        this.canvasRef.el?.removeEventListener("wheel", this.onWheelBound);
        window.removeEventListener("keydown", this.onKeyDownBound);
    }

    // --------------------------------------------------------- interacción
    get selected() {
        return (
            this.state.nodes.find(
                (node) => node.id === this.state.selectedId
            ) || null
        );
    }

    selectNode(id) {
        this.state.selectedId = id;
    }

    toggleCollapse(id) {
        const collapsed = { ...this.state.collapsed };
        if (collapsed[id]) {
            delete collapsed[id];
        } else {
            collapsed[id] = true;
        }
        this.state.collapsed = collapsed;
    }

    expandAll() {
        this.state.collapsed = {};
    }

    collapseAll() {
        const parents = new Set(
            this.state.nodes
                .filter((node) => node.parentId)
                .map((node) => node.parentId)
        );
        const collapsed = {};
        for (const id of parents) {
            collapsed[id] = true;
        }
        // La raíz nunca se pliega: si no, el mapa queda en un solo nodo.
        const root = this.state.nodes.find((node) => !node.parentId);
        if (root) {
            delete collapsed[root.id];
        }
        this.state.collapsed = collapsed;
    }

    toggleInactive() {
        this.state.showInactive = !this.state.showInactive;
    }

    openNode(id) {
        this.action.doAction({
            type: "ir.actions.act_window",
            name: _t("Nodo del árbol"),
            res_model: MODEL,
            res_id: id,
            views: [[false, "form"]],
            target: "current",
        });
    }

    openList() {
        this.action.doAction("cda_chatbot.chatbot_node_action");
    }

    openPublish() {
        this.action.doAction("cda_chatbot.chatbot_publish_action");
    }
}

registry.category("actions").add("cda_chatbot.map", ChatbotMap);
