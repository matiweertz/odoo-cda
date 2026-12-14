# Legajo y recibos de sueldo

Complementa la ficha del empleado con la solapa **Legajo** y agrega el módulo de
**recibos de sueldo**, con importación de los PDF de la liquidación y el circuito
de firma del empleado.

## Legajo

En la ficha del empleado, solapa **Legajo**:

- **Licencias y vacaciones** (sobre `hr_holidays`): días disponibles, tomados en el
  año y licencias pendientes, con acceso al listado completo.
- **Recibos**: cantidad, neto del año y último período, con el listado de los últimos.

## Recibos de sueldo

**RRHH → Recibos → Recibos de sueldo**. Cada recibo guarda:

| Bloque | Campos |
| --- | --- |
| Período | mes, año, fecha del recibo |
| Empleado | CUIL, legajo, categoría, banco, fecha de ingreso y antigüedad |
| Importes | bruto, remunerativo, no remunerativo, descuentos, neto, contribuciones y costo total |
| Conceptos | tipo (haber, no remunerativo, descuento, contribución), importe, cantidad, alícuota |
| Trazabilidad | PDF adjunto, lote de importación, origen |

El PDF queda adjunto: el botón **Ver PDF** lo abre desde el recibo.

## Importar los PDF

**RRHH → Recibos → Importar recibos**:

1. Subir **uno o varios** PDF a la vez.
2. **Leer PDF**: el sistema extrae período, CUIL, legajo, importes y conceptos, y
   busca al empleado **por DNI** (el número del medio del CUIL).
3. Revisar la vista previa: muestra una fila por PDF con el estado (`ok` o el motivo).
4. **Importar recibos**: crea los que faltan y saltea los que ya existen (mismo
   empleado y período).

### Cómo se lee el PDF

El recibo es texto (no escaneado), así que se extrae con `PyPDF2`:

- Encabezado: `Mes Año Apellido y Nombre CUIL Legajo`.
- `Período: MM/AAAA`, `Fecha:`, `Banco:`, `Categoría Laboral:`, fechas de ingreso y
  antigüedad.
- Totales: `SUELDO BRUTO`, `Remunerativo`, `No Remunerativo`, `Descuentos`,
  `SUELDO NETO DEL TRABAJADOR`, `CONTRIBUCIONES A CARGO DEL EMPLEADOR` y
  `COSTO TOTAL DEL EMPLEADOR`.
- Conceptos: cada línea con dos o tres números. El **importe es el segundo** cuando
  hay tres (los otros son valor unitario/alícuota); el último cuando hay uno o dos.
  Se corta en "Resumen de Componentes del Costo Laboral", que repite números sin
  concepto.

Verificado contra un recibo real: los haberes suman el bruto, los descuentos el
total de descuentos, las contribuciones su total y el neto cierra con
`bruto + descuentos`.

### Si un PDF no se lee

La vista previa dice el motivo por fila. Los casos habituales:

| Estado | Qué significa |
| --- | --- |
| `no pude leer el período` | el PDF no tiene texto (escaneado) o cambió el formato |
| `no hay empleado con CUIL …` | falta cargar el DNI en la ficha del empleado |
| `no pude leer los conceptos` | formato distinto: avisar para ajustar el lector |

## Firma del bono desde el portal

Una vez importado el bono (con su PDF), el empleado lo recibe por mail, lo firma
en el sitio y se descarga la copia firmada.

### El circuito

1. **Acción planificada de la noche** (`RRHH: enviar bonos de sueldo`, todos los
   días a las 22:00). Toma los bonos **cargados y no enviados**, les da un link
   único y encola un mail por empleado. Es idempotente: un bono enviado no se
   vuelve a mandar. Los que fallan se reintentan hasta tres noches.
2. El mail sale con la plantilla **Bono de sueldo — link de firma** y un botón a
   `https://www.caminosdelaconcagua.com.ar/bono/<token>`.
3. En el portal el empleado ingresa **los últimos 4 dígitos de su DNI** (el link
   solo no alcanza si el mail se reenvía), ve el **PDF original** y firma en el
   recuadro con el dedo o el mouse.
4. Puede firmar **en conformidad** o **hacer un reclamo**: en ese caso la nota va
   escrita en el mismo documento y la firma queda **con reserva**.
5. Se arma el **PDF firmado**: el original tal cual, con una **hoja de constancia
   atrás** (firma, fecha y hora, IP, navegador, SHA-256 del original y la nota si
   hubo reclamo). El original no se modifica.
6. El empleado **descarga** el PDF firmado. En Odoo quedan los dos adjuntos y el
   estado del bono.

### Estados

`pendiente` → `enviado` → `visto` → `firmado` (o `firmado con reclamo`).
`error` queda para los que no se pudieron enviar tras tres intentos.

### Envío manual y reenvío

En la ficha del bono:

| Botón | Qué hace |
| --- | --- |
| **Enviar ahora** | Encola el mail sin esperar a la noche. |
| **Abrir link** | Abre el portal con el link del empleado (para probar). |
| **Regenerar link** | Invalida el link anterior y genera uno nuevo. |
| **Ver PDF firmado** | Abre el PDF con la constancia. |

Si al empleado le falta el email, el bono queda en `pendiente` con la observación
correspondiente y no se manda: el filtro **Sin email** del listado los agrupa.

### Bonos cargados antes del portal

Al instalar el circuito en una base que ya tiene recibos, la primera noche
mandaría todos los períodos históricos. Para evitarlo, los bonos de **meses
anteriores al actual** quedan con **Enviar automáticamente** destildado (el mes
en curso sigue saliendo solo). Esos se mandan a mano con **Enviar ahora**, o se
destildan/tildan desde la ficha. El filtro **Sin envío automático** los agrupa.

### El portal

El sitio (`web/Watson`) tiene la ruta `/bono/<token>` y proxea contra
`/api/v1/bono/...` de Odoo con la API key del servidor; el navegador nunca habla
con Odoo. El contrato es:

| Método | Ruta | Qué hace |
| --- | --- | --- |
| `GET` | `/api/v1/bono/<token>` | Estado del bono (período, nombre, si ya está firmado). |
| `POST` | `/api/v1/bono/<token>/verificar` | Valida los últimos 4 del DNI y devuelve un ticket de 45 minutos. |
| `GET` | `/api/v1/bono/<token>/pdf?tipo=original\|firmado` | Devuelve el PDF. Exige el ticket en `X-Bono-Ticket`. |
| `POST` | `/api/v1/bono/<token>/firmar` | Registra la firma (PNG en dataURL) y arma el PDF firmado. |

Cinco intentos fallidos de DNI bloquean el link 15 minutos.

### Parámetros del sistema

| Parámetro | Por defecto | Para qué |
| --- | --- | --- |
| `cda_payroll.web_bono_base` | `https://www.caminosdelaconcagua.com.ar` | Dominio que va en el link del mail. |
| `cda_payroll.email_from` | vacío | Remitente de los avisos (si está vacío usa el de Odoo). |
| `cda_payroll.hora_envio` | `22` | Hora del envío nocturno (zona del país). |
| `cda_payroll.envio_automatico` | `1` | En `0`, el cron no manda nada y queda sólo el botón. |
| `cda_payroll.dias_vigencia` | `30` | Días que dura el link. |
| `cda_payroll.ticket_minutos` | `45` | Duración del ticket después de validar el DNI. |

### Lo que hay que tener en cuenta

- La firma es **electrónica** (trazo + auditoría), no una firma digital con
  certificado de la Ley 25.506. El SHA-256 del original impreso en la constancia
  permite verificar que el recibo no se alteró.
- El PDF firmado se arma con `wkhtmltopdf` (la hoja de constancia) y se une al
  original con `PyPDF2`. Si `wkhtmltopdf` falla, la firma igual queda registrada
  y el bono muestra la observación: RRHH puede regenerar la constancia.
- El link del mail es personal y vence. No se indexa y no se cachea.

## Instalación

Depende de `hr`, `hr_holidays`, `cda_attendance` y `cda_api`. Con eso:

```bash
odoo -d <base> -i cda_payroll --stop-after-init
```
