/* Vectorizado de rostros desde el backend de Odoo.
 *
 * Odoo no tiene TensorFlow: la página sólo orquesta. El modelo corre en este
 * navegador (face-api) y los descriptores se guardan con el RPC estándar de
 * Odoo (`/web/dataset/call_kw`), así no hace falta un controlador propio ni
 * reiniciar el servidor para que aparezca.
 */
(function () {
    "use strict";

    var MODELOS = "/cda_attendance/static/model";
    var VERSION = "1.0";
    var OPCIONES = { inputSize: 416, scoreThreshold: 0.42 };

    var filas = document.getElementById("filas");
    var contador = document.getElementById("contador");
    var boton = document.getElementById("vectorizar");
    var recargar = document.getElementById("recargar");
    var progreso = document.getElementById("progreso");
    var barra = document.getElementById("progreso-barra");

    var pendientes = [];
    var modeloListo = false;

    function rpc(modelo, metodo, args, kwargs) {
        return fetch("/web/dataset/call_kw/" + modelo + "/" + metodo, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                jsonrpc: "2.0",
                method: "call",
                params: {
                    model: modelo,
                    method: metodo,
                    args: args || [],
                    kwargs: kwargs || {},
                },
            }),
        })
            .then(function (respuesta) {
                return respuesta.json();
            })
            .then(function (datos) {
                if (datos.error) {
                    var detalle = datos.error.data || {};
                    throw new Error(detalle.message || datos.error.message || "Error de Odoo");
                }
                return datos.result;
            });
    }

    function escapar(texto) {
        return String(texto === undefined || texto === null ? "" : texto).replace(
            /[&<>"']/g,
            function (caracter) {
                var mapa = {
                    "&": "&amp;",
                    "<": "&lt;",
                    ">": "&gt;",
                    '"': "&quot;",
                    "'": "&#39;",
                };
                return mapa[caracter];
            },
        );
    }

    function pintarFilas() {
        if (!pendientes.length) {
            filas.innerHTML =
                '<tr><td colspan="4" class="vacio">No hay fotos pendientes: todas tienen su vector.</td></tr>';
            contador.textContent = "Sin pendientes";
            boton.disabled = true;
            boton.textContent = "Vectorizar";
            return;
        }

        var html = "";
        for (var i = 0; i < pendientes.length; i += 1) {
            var item = pendientes[i];
            html +=
                '<tr data-id="' + item.id + '">' +
                '<td><img src="' + item.image_url + '" alt="" /></td>' +
                "<td>" + escapar(item.employee) + "</td>" +
                "<td>" + escapar(item.model_version || "—") + "</td>" +
                '<td class="estado" data-estado>Pendiente</td>' +
                "</tr>";
        }
        filas.innerHTML = html;

        var empleados = {};
        pendientes.forEach(function (item) {
            empleados[item.employee_id] = true;
        });

        contador.innerHTML =
            "<strong>" + pendientes.length + "</strong> foto(s) de <strong>" +
            Object.keys(empleados).length + "</strong> empleado(s) sin vector";
        boton.disabled = !modeloListo;
        boton.textContent = "Vectorizar " + pendientes.length;
    }

    function marcarEstado(id, texto, clase) {
        var celda = filas.querySelector('tr[data-id="' + id + '"] [data-estado]');
        if (!celda) {
            return;
        }
        celda.textContent = texto;
        celda.className = "estado " + (clase || "");
    }

    function cargarLista() {
        return rpc(
            "cda.employee.face",
            "search_read",
            [[["vector", "=", false]]],
            { fields: ["id", "employee_id", "sequence", "model_version"], limit: 300 },
        ).then(function (caras) {
            pendientes = caras.map(function (cara) {
                var empleado = Array.isArray(cara.employee_id) ? cara.employee_id : [0, ""];
                return {
                    id: cara.id,
                    employee_id: empleado[0],
                    employee: empleado[1] || "",
                    model_version: cara.model_version || "",
                    image_url: "/web/image/cda.employee.face/" + cara.id + "/image",
                };
            });
            pintarFilas();
        });
    }

    function cargarModelo() {
        return faceapi.tf
            .setBackend("webgl")
            .catch(function () {
                return faceapi.tf.setBackend("cpu");
            })
            .then(function () {
                return faceapi.tf.ready();
            })
            .then(function () {
                return faceapi.nets.tinyFaceDetector.loadFromUri(MODELOS);
            })
            .then(function () {
                return faceapi.nets.faceLandmark68Net.loadFromUri(MODELOS);
            })
            .then(function () {
                return faceapi.nets.faceRecognitionNet.loadFromUri(MODELOS);
            })
            .then(function () {
                modeloListo = true;
            });
    }

    function analizar(item) {
        var imagen = new Image();
        imagen.src = item.image_url;

        return imagen
            .decode()
            .then(function () {
                return faceapi
                    .detectSingleFace(imagen, new faceapi.TinyFaceDetectorOptions(OPCIONES))
                    .withFaceLandmarks()
                    .withFaceDescriptor();
            })
            .then(function (deteccion) {
                if (!deteccion) {
                    return { error: "sin_cara" };
                }

                var ancho = deteccion.detection.box.width / imagen.naturalWidth;
                var calidad = Math.max(
                    0,
                    Math.min(1, deteccion.detection.score * (ancho < 0.12 ? 0.5 : 1)),
                );

                return {
                    face_id: item.id,
                    employee_id: item.employee_id,
                    vector: JSON.stringify(Array.from(deteccion.descriptor)),
                    quality: Math.round(calidad * 100) / 100,
                    note: "cara al " + Math.round(ancho * 100) + "% del ancho",
                    calidad: Math.round(calidad * 100),
                };
            });
    }

    function guardar(item) {
        return rpc("cda.employee.face", "write", [
            [item.face_id],
            {
                vector: item.vector,
                quality: item.quality,
                quality_note: item.note,
                model_version: VERSION,
            },
        ]);
    }

    function vectorizarTodo() {
        boton.disabled = true;
        recargar.disabled = true;
        progreso.classList.add("visible");
        barra.style.width = "0%";

        var indice = 0;
        var guardadas = 0;

        function siguiente() {
            if (indice >= pendientes.length) {
                return terminar();
            }

            var item = pendientes[indice];
            marcarEstado(item.id, "Procesando…", "proceso");

            return analizar(item)
                .then(function (resultado) {
                    if (resultado.error) {
                        marcarEstado(item.id, "Sin cara detectada", "error");
                        return null;
                    }
                    return guardar(resultado).then(function () {
                        guardadas += 1;
                        marcarEstado(item.id, "Listo · " + resultado.calidad + "%", "ok");
                    });
                })
                .catch(function (error) {
                    marcarEstado(item.id, String(error.message || error), "error");
                })
                .then(function () {
                    indice += 1;
                    barra.style.width = Math.round((indice / pendientes.length) * 100) + "%";
                    return new Promise(function (listo) {
                        setTimeout(listo, 0);
                    }).then(siguiente);
                });
        }

        function terminar() {
            boton.disabled = false;
            recargar.disabled = false;
            // El empleado deja de estar marcado para re-enrolar.
            var empleados = {};
            pendientes.forEach(function (item) {
                if (guardadas) {
                    empleados[item.employee_id] = true;
                }
            });
            var promesas = Object.keys(empleados).map(function (id) {
                return rpc("hr.employee", "write", [[Number(id)], { face_recompute: false }]).catch(
                    function () {
                        return null;
                    },
                );
            });
            return Promise.all(promesas).then(cargarLista);
        }

        siguiente();
    }

    recargar.addEventListener("click", function () {
        cargarLista();
    });
    boton.addEventListener("click", vectorizarTodo);

    cargarLista()
        .then(cargarModelo)
        .then(function () {
            boton.disabled = !pendientes.length;
        })
        .catch(function (error) {
            contador.innerHTML =
                "No se pudo leer la lista: " + escapar(error.message || error) +
                ' — ¿iniciaste sesión en <a href="/web/login">Odoo</a>?';
        });
})();
