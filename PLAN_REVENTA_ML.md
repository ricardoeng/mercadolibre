# Plan: reventa en Mercado Libre Chile con menos de 200.000 CLP

Restricciones de partida:
- Capital menor a 200.000 CLP.
- 8 a 15 h/semana.
- Inicio de actividades en 1ra categoría ya hecho.
- Herramienta: `ml_oportunidades.py`, sin cambios de código.

## Conectores MCP y pasos previos

1. No necesitas ningún conector MCP para esta vía. El script llama a la API de Mercado Libre (ML) directamente.
2. El script corre en tu equipo (Ubuntu) y necesita salida a `api.mercadolibre.com`.
3. Vercel y Supabase no se usan en esta vía.

## Supuestos (validar)

- S1: vives en Santiago o cerca, con acceso a mayoristas como Meiggs o Estación Central. Si no, el abastecimiento pasa a AliExpress o Alibaba, con un ciclo de 15 a 30 días más.
- S2: tu cuenta ML tiene habilitado Mercado Envíos con despacho en punto de entrega o colecta. Lo confirmas en el panel de vendedor.
- S3: el endpoint `/sites/MLC/search` responde a tu app. No sé si hoy está habilitado para apps nuevas. Si `tendencias` falla con 403, usas `masvendidos` más revisión manual.
- S4: las cifras de utilidad de este plan son estimaciones para dimensionar, no promesas.

## Plan paso a paso

### Fase 0: preparación (semana 0, ~3 h)

1. SII: verifica en sii.cl que tu giro incluya venta al por menor por internet. El código de referencia es 479100; verifica la glosa exacta. Si no lo tiene, agrégalo con una modificación de giro en línea.
2. Boletas: emite boleta electrónica por cada venta. Si cobras con Mercado Pago, configura "Siempre emito Boleta de Ventas y Servicios Electrónica"; con otra configuración, los vouchers que informa Mercado Pago no cuentan como boleta.
3. Cuenta ML de vendedor: carga RUT, datos tributarios y Mercado Pago vinculado a tu cuenta bancaria.
4. Crea la app en developers.mercadolibre.cl, con PKCE desactivado.
5. Exporta las credenciales en tu terminal:
   ```bash
   export ML_CLIENT_ID="..."; export ML_CLIENT_SECRET="..."; export ML_REDIRECT_URI="https://www.google.com"
   ```
6. Autoriza el script:
   ```bash
   python3 ml_oportunidades.py auth
   ```
7. Embalaje: bolsas courier de 2 tamaños, cinta y etiquetas en PDF impresas en A4. Presupuesto ~15.000 CLP.

### Fase 1: selección de productos con el script (semana 1, ~10 h)

1. Ver las categorías raíz y anotar sus IDs reales:
   ```bash
   python3 ml_oportunidades.py categorias
   ```
2. Tendencias acotadas a un ticket bajo, adecuado a tu capital:
   ```bash
   python3 ml_oportunidades.py tendencias --max 50 --precio-min 8000 --precio-max 30000 --salida ~/ml_datos
   ```
3. Más vendidos por subcategoría en 3 o 4 categorías. Sugeridas: Hogar, Mascotas, Deportes y Fitness, Accesorios para Vehículos. Reemplaza `MLCxxxx` por el ID que obtuviste en el paso 1.
   ```bash
   python3 ml_oportunidades.py masvendidos --categoria MLCxxxx --subcategorias --max 20 --salida ~/ml_datos
   ```
4. Filtro en LibreOffice sobre los CSV:
   - `en_rango = Si` y `alertas` vacío.
   - `pct_full < 60` y `pct_catalogo < 60`: un vendedor nuevo no gana el buy box ni compite contra Full.
   - En `masvendidos`, menos de 15 `competidores` en productos de catálogo.
5. Criterios duros de descarte:
   - Productos eléctricos con enchufe o batería, que requieren certificación SEC.
   - Cosméticos y suplementos (ISP), alimentos y juguetes para menores.
   - Productos de marca (riesgo de denuncia), frágiles, voluminosos o con muchas variantes de talla.
6. Lista corta de 10 candidatos. Por cada uno, revisa a mano los 5 primeros avisos y lee sus opiniones negativas. Pega las opiniones en Claude con el prompt P1 del anexo para detectar defectos que tu oferta pueda evitar.

### Fase 2: costo y margen real (semana 2, ~8 h)

1. Cotiza los 10 candidatos con un mayorista local (S1) y en AliExpress o Alibaba, con envío incluido. Pide factura a tu RUT: el script asume que el IVA de los costos es recuperable.
2. Obtén el costo de envío que pagas tú desde el simulador de costos del panel de vendedor, con peso y medidas del producto embalado.
3. Calcula el margen con la comisión real de ML:
   ```bash
   python3 ml_oportunidades.py margen --precio 14990 --costo 4500 --envio 2500 --otros 300 --titulo "organizador maletero auto"
   ```
4. Avanzan solo los candidatos con margen neto ≥ 25% del precio (evaluación "OK" del script) y ROI ≥ 60%.
5. Compra muestras de 1 o 2 unidades de los 3 mejores (~15.000 CLP). Revisa calidad, peso real y fotografía.

### Fase 3: compra y publicación (semana 3, ~10 h)

1. Distribución del capital (~200.000 CLP):

   | Ítem | Monto (CLP) |
   |---|---|
   | Muestras | 15.000 |
   | Lote inicial: 3 productos × 10 a 15 unidades | 135.000 |
   | Embalaje | 15.000 |
   | Reserva para devoluciones y prueba de publicidad | 35.000 |

2. Fotos: celular, luz natural y fondo blanco en la foto principal; revisa la guía de fotos de la categoría. Agrega 4 a 6 fotos de uso y medidas.
3. Título y ficha técnica con el prompt P2. Completa todos los atributos de la ficha, porque influyen en la búsqueda. No uses palabras promocionales en el título.
4. Tipo de publicación: Clásica o Premium según la tabla que imprime `margen`. Elige la que mantenga el margen ≥ 25%.
5. Precio de entrada: entre el p25 y la mediana de la competencia (columnas del CSV de `tendencias`). No entres en guerra de precios.
6. Tiempo de despacho realista según tu horario laboral, por ejemplo 1 día hábil, con entrega en punto de despacho antes del trabajo. No uses Flex: exige entregar el mismo día.

### Fase 4: operación (semanas 4 a 8, ~8 a 10 h/semana)

1. Rutina diaria de 30 a 45 min en la noche:
   - Responder preguntas (prompt P3).
   - Imprimir etiquetas y embalar.
   - Despachar a la mañana siguiente.
2. Revisión semanal de 1 h, el domingo:
   - Datos: visitas, ventas, conversión (ventas / visitas), margen real y stock.
   - Más de 300 visitas y conversión bajo 1% en 14 días: revisa precio y fotos.
   - Menos de 100 visitas en 14 días: revisa título, categoría y atributos.
   - 0 ventas en 21 días: liquida a costo y reemplaza por el siguiente candidato de la lista corta.
3. Reputación: cero cancelaciones y despacho en plazo. Las primeras 10 ventas definen el termómetro.
4. Publicidad (Product Ads): solo en productos con 5 o más ventas orgánicas. Prueba con 1.000 a 2.000 CLP/día y córtala si el costo publicitario por venta supera la mitad de tu margen.
5. Reinvierte el 100% de la utilidad durante los primeros 3 meses.

### Fase 5: escalar (meses 3 a 6)

1. Duplica las unidades de los productos ganadores y elimina los perdedores. Corre `tendencias` cada 2 semanas y agrega 1 candidato nuevo de la lista corta.
2. Con más de 500.000 CLP en capital, importa los ganadores desde Alibaba para mejorar el margen.
3. Evalúa Full para los productos con rotación estable: mejora la visibilidad, pero tiene costo de almacenamiento.
4. Tributario:
   - F29 mensual (IVA), aunque tengas pocas ventas.
   - F22 anual en abril.
   - Consulta con un contador por el régimen Pro Pyme y el IVA de compras en plataformas extranjeras. No sé el tratamiento exacto para tu caso.

## Estimación de ingresos (S4)

- Fórmula: utilidad mensual ≈ capital en inventario × ROI × rotaciones al mes.
- Ejemplo: 135.000 × 70% × 1,5 ≈ 141.750 CLP al mes, si los 3 productos venden.
- Rango esperable:

  | Periodo | Utilidad mensual (CLP) |
  |---|---|
  | Mes 1 | 0 a 50.000 (aprendizaje) |
  | Meses 2 y 3 | 50.000 a 150.000 |
  | Mes 6, reinvirtiendo y con 2 o 3 productos ganadores | 200.000 a 400.000 |

- El cuello de botella es el capital: el ingreso crece al reinvertir, no con más horas.

## Anexo: prompts de IA

- P1 (opiniones de la competencia): "Estas son opiniones negativas de compradores de [producto] en Mercado Libre Chile. Agrúpalas por tipo de defecto, ordénalas por frecuencia y dime qué debe cumplir mi producto o mi publicación para evitarlas."
- P2 (publicación): "Genera 5 títulos de máximo 60 caracteres para Mercado Libre Chile: producto + marca o modelo + 2 atributos clave, sin palabras promocionales. Luego, una descripción en texto plano con beneficios, medidas, material, contenido de la caja y preguntas frecuentes. Datos: [ficha]."
- P3 (respuestas): "Responde esta pregunta de un comprador de forma breve y cordial, sin datos de contacto externos (ML los prohíbe): [pregunta] [ficha del producto]."

## Fuentes

- [SII: exigencia de inicio de actividades desde enero 2026](https://www.sii.cl/noticias/2025/311225noti01pcr.htm)
- [24horas: inicio de actividades para vender en marketplaces](https://www.24horas.cl/te-sirve/sii/como-iniciar-actividades-vender-marketplace)
- [Mercado Pago: servicio de boletas electrónicas](https://www.mercadopago.cl/mp/boletas-electronicas)
- [FEN U. de Chile: comisiones ML entre 9% y 15%](https://fen.uchile.cl/wp-content/uploads/2026/04/LUN-Eduardo-San-Martin.pdf)
