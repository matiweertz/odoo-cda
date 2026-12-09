# Legajo y recibos de sueldo

Complementa la ficha del empleado con la solapa **Legajo** y agrega el módulo de
**recibos de sueldo**, con importación de los PDF de la liquidación.

## Legajo

En la ficha del empleado, solapa **Legajo**:

- **Licencias y vacaciones** (sobre `hr_holidays`): días disponibles, tomados en el
  año y licencias pendientes, con acceso al listado completo.
- **Recibos**: cantidad, neto del año y último período, con el listado de los últimos.

## Recibos de sueldo

**Sueldos → Recibos de sueldo**. Cada recibo guarda:

| Bloque | Campos |
| --- | --- |
| Período | mes, año, fecha del recibo |
| Empleado | CUIL, legajo, categoría, banco, fecha de ingreso y antigüedad |
| Importes | bruto, remunerativo, no remunerativo, descuentos, neto, contribuciones y costo total |
| Conceptos | tipo (haber, no remunerativo, descuento, contribución), importe, cantidad, alícuota |
| Trazabilidad | PDF adjunto, lote de importación, origen |

El PDF queda adjunto: el botón **Ver PDF** lo abre desde el recibo.

## Importar los PDF

**Sueldos → Importar recibos**:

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

## Instalación

Depende de `hr_holidays` (Community). Con eso:

```bash
odoo -d <base> -i cda_payroll --stop-after-init
```