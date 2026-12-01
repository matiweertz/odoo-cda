# cda_attendance — Asistencias con reconocimiento facial

Módulo Odoo 19 para el control de asistencia de Caminos del Aconcagua. Suma a la ficha
del empleado las solapas **Asistencia**, **Rostro** y **Cuadrillas**, y expone la API que
consume la tablet (`front_asistencias`).

Los vectores faciales **se calculan en el navegador del kiosco** (face-api + TensorFlow).
Odoo sólo guarda el descriptor, decide entrada o salida y aplica las reglas de jornada.

## Requisitos

- Odoo 19 con `hr` y `hr_attendance`.
- `cda_api` instalado (se reusa su autenticación Bearer para el backoffice).

## Instalación

```bash
odoo-bin -c odoo.conf -d <db> -i cda_attendance --stop-after-init
```

## Puesta en marcha

1. **RRHH → Empleados**: cargar el DNI (8 dígitos) y las fotos en la solapa **Rostro**.
   Sin vector, el empleado no puede marcar (`ERR_SIN_REFERENCIAS`).
2. **Asistencia → Cuadrillas**: código corto (`CV-204`), vehículo, destino e integrantes.
3. **Asistencia → Terminales**: código (`TAB-01`), cuadrilla y PIN de 6 dígitos.
   El botón **Generar token** lo muestra una sola vez: va en la configuración del kiosco.
4. En la tablet: token de equipo + PIN del operador. La sesión dura 8 h.

## API

Todo bajo `/api/v1/attendance`. El kiosco se autentica con su token de equipo y una
sesión (`X-Session-Token`); el backoffice, con el Bearer de `cda_api`.

| Método | Ruta | Auth | Qué hace |
|---|---|---|---|
| `POST` | `/session` | token de equipo | `{device_token, pin}` → `session_token` (8 h) |
| `DELETE` | `/session` | sesión | Cierra la sesión |
| `GET` | `/lookup?dni=` | sesión | Empleado, sus vectores y su cuadrilla |
| `POST` | `/mark` | sesión | Registra entrada o salida |
| `GET` | `/faces/sync?since=` | sesión | Vectores nuevos o modificados |
| `GET` | `/day` | sesión | Marcaciones del día de la cuadrilla (pantalla del kiosco) |
| `GET` | `/health` | sesión | Estado, versión del modelo y umbral |
| `POST` | `/enroll/<employee_id>` | Bearer | Carga fotos + vectores desde la web |
| `GET` | `/report?from=&to=` | Bearer | Marcaciones del rango |

### Notas de contrato

- `/lookup` devuelve los vectores y una **miniatura en base64** de cada foto
  (`data:image/jpeg;base64,...`). La tablet no tiene sesión de Odoo, así que
  `/web/image` le responde 403: la foto viaja en el payload.
- La distancia se mide en la tablet; Odoo sólo guarda el `score` que informa la terminal.

### Ejemplo

```bash
# 1. abrir sesión
curl -X POST http://localhost:8069/api/v1/attendance/session \
  -H "Content-Type: application/json" \
  -d '{"device_token": "TAB-01-…", "pin": "123456"}'

# 2. buscar el empleado
curl -H "X-Session-Token: $TOKEN" \
  "http://localhost:8069/api/v1/attendance/lookup?dni=30111222"

# 3. marcar
curl -X POST http://localhost:8069/api/v1/attendance/mark \
  -H "X-Session-Token: $TOKEN" -H "Content-Type: application/json" \
  -d '{"employee_id": 42, "score": 0.21, "method": "face"}'
```

### Códigos de error

`device_token_invalido`, `sesion_invalida`, `pin_invalido`, `pin_bloqueado`,
`dni_invalido`, `empleado_no_encontrado`, `duplicado`, `sin_fotos`, `vector_invalido`.

Los dos que importan al kiosco son `duplicado` (409, ya marcó hace menos de 2 minutos) y
`empleado_no_encontrado` (404, DNI que no existe).

## Reglas

| Regla | Cómo |
|---|---|
| Entrada o salida | Si hay una marcación abierta se cierra; si no, se abre una nueva |
| Anti-duplicado | 120 s desde la última marcación → `duplicado` |
| Fuera de cuadrilla | Si el empleado no está en la cuadrilla de la terminal → `out_of_front` |
| Cierre automático | Cron cada 15 min: abiertas hace más de 8 h + 15 min se cierran en `check_in + 8 h` con `auto_closed` |
| Zona horaria | Las horas del empleado se calculan en la zona del usuario (`America/Argentina/Buenos_Aires` por defecto) |
| PIN | 5 intentos fallidos → bloqueo de 30 s (por terminal) |

Parámetros: `cda_attendance.auto_close_hours` (8) y `cda_attendance.auto_close_grace` (15).

## Seguridad

| Grupo | Permisos |
|---|---|
| Operador | Ver marcaciones, terminales y cuadrillas |
| Supervisor | Además, editar marcaciones y el rostro del empleado |
| Manager | Configurar terminales, PIN, tokens y cuadrillas |

Las terminales **no** son usuarios de Odoo: no tienen ACL ni sesión de ORM. Todo pasa por
`cda.attendance.api`, que opera con `sudo` acotado.

## Vectorizado de las fotos

El descriptor facial lo calcula **el navegador** (face-api + TensorFlow); Odoo no tiene
esos modelos. Por eso una foto cargada a mano en la ficha queda sin vector y el empleado
no puede marcar hasta que se procese.

**Asistencia → Configuración → Vectorizar rostros** (grupo Manager) abre una página que:

1. lista las fotos sin vector (o con una versión de modelo vieja),
2. calcula el descriptor de cada una en el navegador, con el mismo modelo que la terminal,
3. guarda los vectores y la calidad.

La página es un **HTML estático** (`static/src/html/vectorizar.html`) y habla con Odoo por el
RPC estándar (`/web/dataset/call_kw`), no por un controlador propio. Ventaja concreta: los
archivos estáticos y las rutas del core se sirven al instante, así que la herramienta
funciona **sin reiniciar el servicio** (los controladores nuevos, en cambio, exigen
reinicio porque se registran al arrancar el proceso).

La librería y los modelos viven en `static/` (8 MB: 1,3 de face-api y 6,7 de modelos), así
que funciona sin internet y no depende de un CDN. El cálculo es local: la imagen no sale
del navegador hacia ningún servicio externo.

**Cron semanal**: `Asistencias: fotos sin vector (revisión semanal)` no puede vectorizar
solo —el modelo no corre en el servidor—, así que detecta las fotos pendientes y deja una
actividad *"Vectorizar rostros"* al responsable del empleado (o a quien cargó la foto),
con el link a la página. No duplica la actividad si la anterior sigue abierta.

## Cierre nocturno de jornadas

Cron `Asistencias: cierre nocturno sin salida`: corre **una vez por día a las 23:00 UTC**
(20:00 en Argentina). A cada marcación que quedó abierta le pone como salida la entrada
**+ 8 h** (quien entró a las 9 sale a las 17) y la marca como cierre automático con su
motivo, para que no se confunda con una salida real.

Si la hora de cierre todavía no llegó —alguien que entró hace un rato— se cierra con lo
trabajado hasta ese momento, para no dejar una salida en el futuro.

La jornada se cambia sin tocar código en Ajustes → Técnico → Parámetros del sistema:

| Parámetro | Por defecto | Qué hace |
| --- | --- | --- |
| `cda_attendance.auto_close_hours` | `8` | Horas que se asumen por jornada |

Nota: las **horas trabajadas** que muestra Odoo las calcula con el calendario laboral del
empleado, así que descuentan el almuerzo si el calendario lo tiene definido (un tramo de
9 a 17 puede verse como 7 h).

## Notas de implementación

- El PIN y los tokens se guardan con PBKDF2-SHA256 (120 000 iteraciones) y sal propia.
- `hr.attendance` se extiende con `method`, `score`, `device_id`, `front_id`,
  `out_of_front`, `auto_closed`, `auto_close_reason` y `face_id`.
- La lista de **Marcaciones** es propia del módulo (`views/hr_attendance_views.xml`) para
  no depender del id de la vista nativa de `hr_attendance`, que cambia entre versiones.
  Si preferís integrarla a la nativa, alcanza con heredar esa vista y borrar la propia.
- El campo `vector` es `Text` con JSON, no `Json`, para que sobreviva a XML-RPC sin
  conversiones raras.
- Si cambia el modelo facial, la acción **Invalidar vectores** deja las fotos y obliga a
  re-enrolar desde la terminal.

### Ajustes de interfaz que aplica el módulo

- **Solapas ocultas en la ficha del empleado**: `payroll_information` (Nómina) y
  `hr_settings` (Ajustes) se ocultan con `invisible="1"` desde
  `views/hr_employee_hide_views.xml`. No se borran: sacando ese archivo del manifest
  vuelven. Ojo: en Ajustes vive la **zona horaria** del empleado, que es la que se usa
  para calcular las horas del día.
- **Menú nativo archivado**: `hr_attendance` trae su propio menú raíz ("Asistencias").
  Se archiva desde `views/menus.xml` para que quede un solo menú **Asistencia**. Se
  puede reactivar desde Ajustes → Técnico → Interfaz de usuario → Elementos de menú.

## Pruebas

```bash
odoo-bin -c odoo.conf -d <db> -i cda_attendance --test-enable --stop-after-init
```

Cubren: sesión con PIN, PIN y token inválidos, lookup por DNI, entrada/salida,
duplicado y marcación fuera de cuadrilla.
