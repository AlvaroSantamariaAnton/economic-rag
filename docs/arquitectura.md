# Arquitectura del sistema

> Recoge las decisiones de diseño, su justificación y las mediciones en las que se apoyan. Las secciones 3.1 a 3.7 siguen el orden en que se tomaron las decisiones, por lo que el número de documentos y de preguntas cambia de una a otra. El resultado final está en la sección 3.9.

## 1. Principio de diseño

El enunciado prioriza la **trazabilidad** (toda afirmación verificable en las fuentes citadas) y la **abstención** («No dispongo de evidencia suficiente para responder»). El componente menos fiable de la cadena es el LLM, por lo que el sistema se diseña para que **el código haga todo lo posible** y el LLM se limite a dos tareas:

1. **Interpretar** la pregunta (tipo de consulta y parámetros).
2. **Redactar** la respuesta a partir de las evidencias que le suministra la aplicación.

La recuperación de documentos, la consulta de cifras, los cálculos, la decisión de abstenerse y la verificación de citas se resuelven mediante código determinista y reproducible. Se utiliza un único LLM en todo el flujo (OpenAI, por API; D11) y no se realizan búsquedas web ni llamadas a APIs para recuperar información: documentos y series se descargan antes, con scripts, y se consultan en local.

## 2. Visión general

### 2.1 Fase offline: ingesta

Se ejecuta una vez (y cada vez que se actualiza el corpus).

```mermaid
flowchart TD
    A[data/raw/documentos<br/>PDF, TXT] --> C[Extracción por página<br/>Limpieza]
    B[data/raw/series<br/>CSV, XLSX descargados] --> D[Normalización a formato largo]
    M[fuentes.csv<br/>inventario de fuentes] -.-> C
    M -.-> D
    C --> E[Fragmentación + metadatos<br/>documento, página, tema, periodo]
    E --> F[Embeddings]
    F --> G[(BD vectorial<br/>Chroma persistente)]
    D --> H[(BD relacional<br/>SQLite)]
```

- **Inventario de fuentes (`fuentes.csv`)**: identificador, título, autor o institución, URL de origen, fecha de descarga, licencia y tipo. Toda evidencia remite a una entrada de este inventario.
- **Documentos**: se extrae el texto por página conservando la ubicación, se limpia y se fragmenta. Cada fragmento guarda documento, página o párrafo y, cuando se puede detectar, la **sección** en la que empieza: el título de sección en los textos de Wikipedia y, en los PDF, el título con el que empieza una página (por ejemplo, el país en las notas por país de la CEPAL; sección 3.5).
- **Series**: se normalizan a formato largo con una observación por fila: indicador, ámbito, año, valor, unidad, tipo de magnitud (nominal/real), año base, fuente, fichero y fila de origen.

### 2.2 Fase online: consulta

```mermaid
flowchart TD
    U[Usuario<br/>interfaz web] --> I[1 Interpretar<br/>LLM → JSON]
    I --> V{Validación contra<br/>el catálogo}
    V -->|Documental| R[2a Búsqueda en Chroma<br/>+ reranker + umbral]
    V -->|Numérica| S[2b Plantillas SQL<br/>+ cálculo en Python]
    V -->|Mixta| R
    V -->|Mixta| S
    R --> P[3 Paquete de evidencias<br/>D1, D2… / N1, N2…]
    S --> P
    P --> Q{¿Hay evidencias?}
    Q -->|No| X[«No dispongo de evidencia<br/>suficiente para responder»<br/>sin llamar al LLM]
    Q -->|Sí| L[4 Redactar<br/>LLM: pregunta + evidencias]
    L --> W[5 Verificar<br/>citas, cifras y países]
    W --> O[6 Mostrar<br/>respuesta, evidencias, cifras, latencia]
    X --> O
    O --> T[7 Registro JSONL]
```

| Etapa | Responsable | Descripción |
|---|---|---|
| 1. Interpretar | LLM | Devuelve un JSON con el tipo de pregunta (cualitativa, cuantitativa, mixta o fuera de alcance), indicadores, ámbitos, periodo y subpreguntas textuales. |
| Validación | Código | Comprueba que indicadores, ámbitos y años existen en el catálogo. Lo que no existe se marca como no disponible. |
| 2a. Ruta documental | Código | Búsqueda por similitud en Chroma (30 candidatos), reordenación con un reranker y como mucho 2 fragmentos por fuente (D7). Los fragmentos con puntuación del reranker por debajo de un umbral se descartan. |
| 2b. Ruta numérica | Código | Consultas mediante plantillas SQL predefinidas y cálculos deterministas en Python (variaciones, acumulados, comparaciones). Si una pregunta de cifras no encuentra ninguna serie, se busca en los documentos (2a). |
| 3. Evidencias | Código | Evidencias numeradas: `[D1]…` para documentos y `[N1]…` para cifras, cada una con su procedencia completa. |
| Abstención | Código | Sin evidencias suficientes se devuelve el mensaje fijo sin invocar al LLM. Si solo hay evidencia parcial, se indica qué parte queda sin respaldo. |
| 4. Redactar | LLM | Recibe solo la pregunta y el paquete de evidencias; responde citando cada afirmación. |
| 5. Verificar | Código | Comprueba que las citas existen, que cada cifra de la respuesta aparece en las evidencias y que cada país nombrado en una frase aparece en las evidencias que cita (sección 3.5). Si el texto está mal escrito (otro alfabeto, sin tildes) o atribuye un país sin respaldo, repite la redacción hasta dos veces; si persiste, la respuesta sale con un aviso. |
| 6. Mostrar | Código | Respuesta con citas, panel de evidencias (texto, documento, página, URL; cifras con su fuente y unidad), gráfico de las series, latencia por etapa y coste. |
| 7. Registro | Código | Fichero JSONL por consulta: pregunta, interpretación, evidencias, prompt exacto enviado al LLM, respuesta y tiempos. |

## 3. Decisiones de diseño

| # | Decisión | Alternativas | Elección | Justificación |
|---|---|---|---|---|
| D1 | Almacenamiento de series | SQLite, DuckDB, CSV con pandas | **SQLite** | Cumple el requisito de base de datos relacional, está incluida en Python y es ampliamente conocida. |
| D2 | Base vectorial | Chroma, FAISS | **Chroma** | Persistente, admite filtros por metadatos y permite trasladar el índice ya calculado a otro equipo. |
| D3 | Consulta de cifras | SQL generado por el LLM; extracción de parámetros + plantillas SQL | **Plantillas SQL** | Un LLM pequeño genera SQL poco fiable. Las plantillas garantizan resultados reproducibles y auditables. |
| D4 | Selección de ruta | Reglas por palabras clave; LLM con salida JSON | **LLM + validación por código** | Las preguntas de la demo son desconocidas y las reglas fijas no generalizan. El código valida lo que el LLM extrae. |
| D5 | Fragmentación | 75 palabras (ejemplo); ~250–400 palabras respetando párrafos | **~250 palabras con 50 de solapamiento, respetando frases** (configurable en `src/config.py`) | Fragmentos muy cortos pierden las explicaciones causales. No se compararon otros tamaños: la recuperación con este ya era buena (secciones 3.1 y 3.2). |
| D6 | Modelo de embeddings | MiniLM multilingüe, multilingual-e5-large-instruct, bge-m3, Qwen3-Embedding-0.6B | **bge-m3** (fp16, máx. 1024 tokens) | Mejor recuperación en las preguntas dev (Hit@5 1,00; MRR 0,92), latencia baja y uso de VRAM asumible. Ver sección 3.1. |
| D7 | Mejoras de recuperación | Búsqueda híbrida (léxica + vectorial), reranker, límite de fragmentos por fuente | **Reranker bge-reranker-v2-m3 sobre 30 candidatos + máximo 2 fragmentos por fuente** | Con 63 documentos, Hit@5 pasa de 0,95 a 1,00 y MRR de 0,93 a 0,96. Sobre todo, la puntuación del reranker separa las preguntas fuera del corpus, cosa que la similitud coseno no lograba. Coste: ~0,3 s por búsqueda. Ver sección 3.2. Además, **una búsqueda por subpregunta** cuando la pregunta pide varias cosas que necesitan documentos distintos (sección 3.2.2). La búsqueda híbrida no se aborda: la evaluación no muestra fallos que la justifiquen. |
| D8 | Agregados geográficos | Calcularlos; usar agregados oficiales de la fuente | **Agregados oficiales** | El agregado oficial documenta los territorios incluidos y el método, como exige el Anexo 2. La respuesta indica qué agregado se ha usado. |
| D9 | Idioma del corpus | Solo español; español + inglés | **Mixto, priorizando español** cuando exista una fuente equivalente de calidad | Muchas fuentes primarias (FMI, Reserva Federal, discursos) solo existen en inglés. Requiere embeddings multilingües; el efecto en la recuperación se mide con las preguntas de validación. Las respuestas siempre se redactan en español. |
| D10 | Datos en el repositorio | Subir todo; subir solo lo redistribuible; no subir datos | **Ni documentos ni bases de datos** (criterio del profesor) | Usar un documento en local con fines docentes no da derecho a redistribuirlo en un repositorio público. `fuentes.csv` guarda la URL, la licencia y el sha256 de cada fuente, y los scripts las descargan y comprueban que son las mismas. |

### 3.1 Evaluación de modelos de embeddings (D6)

Comparativa con `python -m src.evaluacion.recuperacion` sobre las 12 preguntas del conjunto *dev* con fuentes relevantes etiquetadas (2.887 fragmentos de 18 documentos; RTX 3060 Ti, fp16). Resultados en `evaluacion/resultados/recuperacion_resumen_d6_18docs.csv` y detalle por pregunta en `recuperacion_detalle_d6_18docs.csv`.

| Modelo | Hit@5 | Recall@5 | MRR | Búsqueda (mediana) | Indexación | VRAM pico |
|---|---|---|---|---|---|---|
| paraphrase-multilingual-MiniLM-L12-v2 (ejemplo docente) | 0,92 | 0,65 | 0,83 | 13 ms | 2 s | 0,7 GB |
| multilingual-e5-large-instruct | 0,42 | 0,27 | 0,29 | 23 ms | 28 s | 1,5 GB |
| **bge-m3** | **1,00** | **0,79** | **0,92** | 24 ms | 29 s | 2,8 GB |
| Qwen3-Embedding-0.6B | 0,92 | 0,70 | 0,85 | 62 ms | 87 s | 2,2 GB |

Observaciones:

- **Muestra pequeña.** La diferencia entre bge-m3 y Qwen3 es de una sola pregunta; ambos superan con claridad a la línea base. Se elige bge-m3 por resultados y por ser casi tres veces más rápido.
- **Sesgo de idioma de e5.** Con preguntas en español recupera casi solo fragmentos en español (informes del Banco de España) aunque la respuesta esté en un documento en inglés. Se comprobó que no se debe a la media precisión (mismos resultados en fp32). Confirma el riesgo señalado en D9.
- **El umbral de similitud no basta para abstenerse.** En bge-m3, la peor puntuación top-1 de una pregunta respondible (0,435) es inferior a la mejor de una pregunta de abstención (0,487). Por eso el umbral se aplica a la puntuación del reranker (sección 3.2.1), junto con la validación por código.
- **Corpus desequilibrado.** Los informes del Banco de España aportan unas 490.000 de ~700.000 palabras, lo que favorece que aparezcan en el top-5.

### 3.2 Reranker y límite por fuente (D7)

Comparativa con `python -m src.evaluacion.recuperacion --modelos bge-m3 --variantes base limite reranker reranker+limite` sobre las 20 preguntas *dev* con fuentes relevantes etiquetadas (4.117 fragmentos de 63 documentos). Resultados en `evaluacion/resultados/recuperacion_resumen_bge-m3_63docs_reranker.csv` y su detalle.

| Variante | Hit@5 | Recall@5 | MRR | Peor top-1 respondible | Mejor top-1 fuera del corpus | Búsqueda (mediana) |
|---|---|---|---|---|---|---|
| bge-m3 (coseno) | 0,95 | 0,48 | 0,93 | 0,521 | 0,541 | 22 ms |
| + límite 2 por fuente | 1,00 | 0,57 | 0,93 | 0,521 | 0,541 | 24 ms |
| + reranker | 0,95 | 0,40 | 0,95 | 0,365 | 0,064 | 294 ms |
| **+ reranker + límite** | **1,00** | 0,50 | **0,96** | 0,365 | 0,064 | 296 ms |

«Fuera del corpus» son las preguntas de abstención sin fuentes relevantes (fuera de tema o dato inexistente). Las puntuaciones del reranker (0–1) no son comparables con la similitud coseno.

Observaciones:

- **Abstención.** Con similitud coseno, una pregunta fuera de alcance («¿Cuánto cuesta hoy un café en Madrid?», 0,541) puntúa más que una respondible (Tratado de Roma, 0,521): ningún umbral las separa. Con el reranker sí hay separación (ver 3.2.1).
- **El umbral documental no decide la abstención de toda la respuesta.** Preguntas que se responden con series (M03, T03) tienen puntuaciones documentales bajas (0,3–0,4). El umbral solo descarta fragmentos; la respuesta se abstiene cuando no quedan ni documentos ni series aplicables.
- **Límite por fuente.** Evita que un solo documento ocupe los 5 puestos y resuelve el único fallo (M03).
- **Recall con reranker.** Baja porque el reranker prioriza lo que responde a la pregunta, no lo que trata el tema: en C17 («¿Qué es la estanflación…?») puntúa 0,999 la definición y 0,035 un ensayo general sobre la Gran Inflación que estaba etiquetado como relevante.

#### 3.2.1 Umbral del reranker (0,5)

Evaluado con 7 preguntas *dev* de abstención sin fuentes relevantes (`recuperacion_resumen_bge-m3_63docs_abst7.csv`). Puntuación del mejor fragmento:

| Puntuación | Preguntas | ¿Debe usar documentos? |
|---|---|---|
| 0,003 – 0,064 | A08 (café hoy), A09 (paro de Andorra en 1950), A02 (Corea del Norte), A01 (Mundial) | No |
| 0,148 – 0,278 | A10 (Guerra de la Independencia, 1808), A11 (crisis de los tulipanes) | No |
| 0,325 – 0,365 | T03, M03 | No los necesita: se responden con series |
| 0,397 | A12 («¿Qué ha dicho este mes el presidente de la Reserva Federal…?») | No |
| ≥ 0,694 | Todas las preguntas que necesitan documentos (mínimo: M02) | Sí |

Se fija **0,5** en `src/config.py` (`UMBRAL_RERANKER`) porque separa los dos grupos, aunque el margen con A12 es de solo 0,1 y la muestra es pequeña. Se mantuvo al ampliar el corpus a 115 documentos: la puntuación máxima de una pregunta fuera del corpus siguió en 0,40 (sección 3.7).

Cómo se usa:

- El umbral se aplica **a cada fragmento**: los que no lo superan no llegan al LLM. Una pregunta puede quedarse con 2 o 3 fragmentos en vez de 5.
- **No decide por sí solo la abstención.** La respuesta se abstiene cuando no queda ningún fragmento y tampoco hay series aplicables; si queda evidencia para una parte, se responde esa parte y se declara la que falta.
- **Las preguntas de actualidad o fuera del periodo** (A12, A10) se detectan en la interpretación (etapa 1): el tema puede estar en el corpus aunque la pregunta no se pueda responder con él.

#### 3.2.2 Búsqueda por subpreguntas

Problema detectado al revisar las respuestas: en «¿Qué factores contribuyeron a la Gran Depresión y qué políticas se adoptaron para combatirla?» (C03), una sola búsqueda devolvía solo fragmentos sobre las causas, y la respuesta no podía explicar las políticas aunque el artículo del New Deal estaba en el corpus.

Solución: la interpretación (etapa 1) devuelve una lista de búsquedas, una por cada parte de la pregunta que necesita documentos distintos (máximo 3), y puede añadir los nombres con que se conocen los hechos (programas, leyes, acuerdos) para encontrarlos. Con una sola parte se busca con la pregunta original, como antes. Con varias, cada búsqueda trae hasta 8 candidatos, se aplica el umbral y se combinan alternándolas, sin repetidos y con el límite por fuente; al LLM llegan como mucho 8 fragmentos.

Resultados (`recuperacion_resumen_bge-m3_63docs_subpreguntas.csv` y `respuestas_v5`):

| | Una búsqueda | Subpreguntas |
|---|---|---|
| Hit@5 / MRR / Recall@5 | 1,00 / 0,96 / 0,50 | 1,00 / 0,96 / 0,52 |
| Búsqueda (mediana) | 298 ms | 565 ms |
| Respuesta completa (mediana) | 5,5 s | 6,9 s |

Las métricas de recuperación apenas cambian porque solo exigen una fuente relevante; la mejora se ve en las respuestas: C03 explica el New Deal y C17 añade causas de una segunda búsqueda. Costes: la interpretación divide más preguntas de las necesarias (11 de unas 20), lo que añade latencia y algo de ruido (más fragmentos poco relevantes). Se mantiene porque las preguntas con varias partes son probables en la demostración.

### 3.3 Decisiones aclaradas con el profesor (2026-12-02)

| # | Decisión | Alternativas | Elección | Justificación |
|---|---|---|---|---|
| D11 | LLM | Local con Ollama (~7–8B por VRAM), API gratuita, API de pago | **API de pago de OpenAI, modelo de la gama *mini*** | Un modelo local de 7–8B es menos fiable al interpretar la pregunta en JSON y al redactar citando. La API se usa solo para las dos tareas del LLM (interpretar y redactar), nunca para recuperar información. La clave se lee de un fichero `.env` excluido de git. |
| D12 | Interfaz | Streamlit, Gradio, Chainlit, FastAPI + frontend propio | **FastAPI + HTML/CSS/JS propio**, servido en local | Aplicación web local sin despliegue, como pide el profesor (descartó Streamlit). Permite mostrar a la vez respuesta, evidencias, tabla de cifras, gráficos y latencias. |

Los modelos de embeddings y el reranker se ejecutan en local y no cuentan como el único LLM del flujo.

### 3.4 Ampliación del corpus guiada por la evaluación

El corpus se ha ampliado por tandas. Cada tanda responde a huecos detectados con preguntas: las de validación *dev* y preguntas libres escritas sin mirar el corpus. Cuando una respuesta sale pobre o el sistema se abstiene sobre un tema que debería cubrir, se buscan fuentes para ese tema, se comprueban (que respondan, licencia, contenido) y se añaden a `fuentes.csv`.

| Tanda | Documentos | Temas añadidos |
|---|---|---|
| Inicial | 18 | Informes del Banco de España, discursos y documentos históricos (evaluación de embeddings, 3.1) |
| 2 | 63 | Sobre todo artículos de Wikipedia de los grandes episodios de 1914 a 2020, más ensayos de Federal Reserve History, informes de la OMC, del BCE y del BPI y el Informe Delors |
| 3 | 88 | Más fuentes no enciclopédicas: Federal Reserve History, CEPAL, Comisión Europea, Parlamento Europeo, BERD, Banco de España (Plan de Estabilización), RedNIE, FMI |
| 4 | 94 | Edad de Oro del capitalismo; transición postsoviética y terapia de choque (BERD 1999, Econlib) |
| 5 | 115 | Años noventa (crisis asiática, rusa y del SME, Japón, puntocom), España (Pactos de la Moncloa, adhesión a la CEE, 1993), Argentina 2001, México 1994, inflación 2021-2023, crisis de 1979, economía soviética, ajuste estructural |
| 6 | 122 | Crisis energética de 2021-2023 (incluido el Informe Anual 2022 del BCE, en español) y giro neoliberal de 1980-2000 (neoliberalismo, thatcherismo, Reaganomics), dos huecos detectados en el ensayo de la sección 3.8 |
| 7 (posterior al test) | 136 | Cuba y el embargo, hiperinflación de Venezuela, autarquía española, reunificación alemana, financiación y economía de la Segunda Guerra Mundial, Gran Salto Adelante, guerra comercial entre EE. UU. y China, crisis de 1991 y liberalización en la India |

Estado actual: **136 documentos, 10.087 fragmentos y unos 2,27 millones de palabras** (el test de la sección 3.9 se hizo con 122 documentos). El objetivo orientativo de unos 200 documentos se sustituyó por este criterio: añadir fuentes donde la evaluación muestra un hueco.

- **Peso de Wikipedia.** 67 de los 136 documentos son de Wikipedia, pero solo el 16 % de las palabras, porque los informes son mucho más largos. En la evaluación v9, el 58 % de los fragmentos que llegan al LLM son de Wikipedia: es la fuente más directa para preguntas generales. Las tandas 3 a 5 priorizaron fuentes institucionales siempre que se podían descargar. El FMI y el repositorio del Banco de España rechazan las descargas automáticas.
- **Huecos conocidos.** La historia económica de África (solo el ajuste estructural), la URSS antes de 1985 en detalle y la mayoría de países pequeños fuera de los informes multipaís. Para esos países el sistema responde solo con series y lo declara.

### 3.5 Atribución de datos entre países

**Problema.** Los informes multipaís de la tanda 3 (CEPAL 2009, BERD 2009) introdujeron un error grave. A la pregunta «¿Cómo afectó la crisis de 2008 a la República Checa?», la respuesta atribuyó a la República Checa la caída del PIB del 3,6 % y la subida de los tipos de interés del 40,4 % al 43,3 %, que eran de **Brasil**. El fragmento recuperado estaba en mitad de la nota de la CEPAL sobre Brasil, pero no nombraba el país: el título «Brasil» había quedado en el fragmento anterior. La comprobación de cifras no lo detectó, porque los números sí estaban en las evidencias.

Se aplicaron tres medidas, de la más general a la más concreta:

1. **Regla de redacción** (`src/llm/redactar.py`, regla 5): cada dato se atribuye solo al país, región o periodo que la evidencia nombra explícitamente (en su texto, título o sección). Un fragmento que no dice de qué país habla no se atribuye al de la pregunta.
2. **Sección en los fragmentos de los PDF** (`src/ingesta/fragmentacion.py`). La primera línea de una página se toma como título de sección cuando es corta (1 a 4 palabras), empieza en mayúscula, no tiene cifras ni está toda en mayúsculas (eso suelen ser títulos de cuadros) y no acaba a medias («Liberalisation and»). Además:
   - solo **abre** sección si le sigue prosa (al menos 10 palabras y pocas cifras). Así se descartan etiquetas de gráficos («América del Sur» seguida de una lista de países), que habrían marcado 70 páginas como América del Sur;
   - un título que no abre sección **cierra** la anterior;
   - una sección dura **como mucho 15 páginas**: la nota por país más larga ocupa unas 14. Sin ese tope, el título de un recuadro («Pledge law») etiquetaba el 44 % del informe del BERD de 1999.

   Resultado: las 27 notas por país de la CEPAL 2009 quedan etiquetadas, y el fragmento del error lleva ahora la sección «Brasil». Limitación: en el BERD el nombre del país está al final de la primera página, no al principio, y no se detecta. Las etiquetas que no son países («Executive summary») no afectan a la atribución.
3. **Comprobación en código** (`comprobar_atribucion` en `src/consulta/responder.py`). Reconoce los países con una lista de nombres en español e inglés, variantes y gentilicios (`src/consulta/paises.py`). Los nombres que también son palabras corrientes («irán», «chile», «cuba») solo cuentan con mayúscula. En cada frase con cita, todo país nombrado debe aparecer en alguna de las evidencias citadas (título, sección, texto o país de la serie). Si no, se repite la redacción, y si persiste, se avisa. Al **corregir una premisa falsa** («Estados Unidos no adoptó el euro») no se comprueban los países de la pregunta: la frase los nombra para negar la premisa. Limitaciones: no ve el sujeto implícito («su PIB cayó…») ni las regiones, y solo revisa la última frase antes de cada grupo de citas.

**Comprobación.**
- Al repetir la redacción del caso checo con sus evidencias originales y el prompt nuevo, ninguna de 3 respuestas usa los datos de Brasil.
- En 7 preguntas *dev* nuevas sobre países que solo aparecen en informes multipaís (Chile, México, Hungría, Letonia, Perú, Kenia, Portugal; resultados `respuestas_v8_paises`) no hay ningún error de atribución. En M11 (México), el fragmento de Brasil estaba entre las evidencias y no se usó.
- En la evaluación v9, la comprobación dio un falso positivo (A14, la corrección de una premisa), que motivó la excepción descrita, y detectó una cita a una evidencia inexistente en una redacción que luego se repitió.

### 3.6 Preguntas sobre la economía de un país

La interpretación (etapa 1) clasifica como **mixta** (documentos y series) cualquier pregunta sobre un país o región concretos:
- el **efecto de un episodio** («¿cómo afectó la crisis de 2008 a…?»): series de crecimiento, desempleo, inflación y deuda desde un año antes del episodio;
- la **situación o evolución general** de su economía en un año o periodo («¿cómo era la economía de Portugal en los años cincuenta?»), aunque no se nombre ningún episodio.

La segunda regla se añadió porque M16 (Portugal) salía como cualitativa, no encontraba documentos y se abstenía, aunque Maddison tiene su PIB por habitante. La interpretación pide las series aunque crea que no cubren esos años: decidir si un dato existe le toca al código, que consulta la cobertura y declara lo que falta. Con esta regla, M16 responde con las cifras de Maddison y declara que no hay crecimiento, inflación ni desempleo para esos años. En una pregunta libre («¿Cómo era la economía de Malaui respecto al resto del continente?») compara con el agregado de África subsahariana.

### 3.7 Evaluación con el corpus de 115 documentos

**Respuestas** (`respuestas_v9_115docs`, 56 preguntas *dev*):

| | v8 (49 preguntas, 88 documentos) | v9 (56 preguntas, 115 documentos) |
|---|---|---|
| Abstención correcta | 49/49 | **56/56** |
| Respuestas con avisos | 3 | 3 |
| Latencia mediana | 7,6 s | 6,1 s |
| Coste total | 0,24 $ | 0,29 $ (≈ 0,5 céntimos por respuesta) |

Avisos de la v9: dos redacciones repetidas por caracteres de otro alfabeto o por una cita inexistente (la versión final, correcta) y el falso positivo de A14, corregido después (`respuestas_v9_a14`: sin avisos).

**Recuperación** (`recuperacion_resumen_bge-m3_115docs_dev56.csv`, 31 preguntas con fuentes relevantes etiquetadas):

| Configuración | Hit@5 | Recall@5 | MRR | Búsqueda |
|---|---|---|---|---|
| 63 documentos, 49 preguntas (subpreguntas) | 1,00 | 0,63 | 0,90 | — |
| 115 documentos, reranker + límite | 0,935 | 0,53 | 0,86 | 292 ms |
| **115 documentos, subpreguntas (configuración actual)** | 0,935 | 0,58 | 0,83 | 597 ms |

La bajada se debe sobre todo a cómo se mide. Las fuentes relevantes de cada pregunta se etiquetaron antes de añadir 52 documentos, y una fuente nueva igual de relevante cuenta como fallo. Por ejemplo, en M10 (Japón y Alemania en los sesenta) se recuperan «Edad de oro del capitalismo» y «Década perdida (Japón)», que no figuran en sus etiquetas. Además, el conjunto de preguntas no es el mismo. Las respuestas (56/56, sin errores de contenido detectados) indican que la recuperación no ha empeorado en la práctica. La puntuación máxima de una pregunta fuera del corpus sigue en 0,40, por debajo del umbral de 0,5.

### 3.8 Calidad de las respuestas: puntuación, ensayo y variación entre ejecuciones

**Por qué.** El acierto en abstención (56/56) no dice si una respuesta es buena, y las comprobaciones en código solo detectan errores concretos (citas, cifras, países). Por eso cada respuesta se puntúa a mano con un criterio fijo, frente al comportamiento esperado: **cumple**, **cumple con defecto menor**, **parcial** o **no cumple**, con el motivo. Las notas están en `evaluacion/resultados/puntuacion_*.csv`.

**Ensayo de la demostración.** Además de las preguntas *dev*, se escribieron 30 preguntas como las que podría hacer el profesor, sin mirar el corpus (`evaluacion/ensayo.txt`). Se evalúan con `python -m src.evaluacion.respuestas --etiqueta <etiqueta> --fichero evaluacion/ensayo.txt`: se numeran E01-E30 y no se comprueba la abstención, porque no tienen comportamiento esperado. Al ser preguntas que el sistema no había visto, el ensayo es la mejor estimación de cómo irá la demostración. Una vez usadas para corregir fallos, dejan de ser una medida a ciegas: esa función la cumple el conjunto *test*.

| | Cumple | Defecto menor | Parcial | No cumple |
|---|---|---|---|---|
| v9 (56 *dev*) | 45 | 7 | 4 | 0 |
| Ensayo 1 (30) | 20 | 3 | 7 | 0 |
| Ensayo 2 (30), tras los arreglos | 23 | 3 | 4 | 0 |

Ninguna respuesta inventa información ni acepta una premisa falsa. Las cuatro preguntas trampa del ensayo (Keynes y las criptomonedas, el PIB de Andorra en 1903, la inflación mensual de Mongolia, la empresa más rentable de 1937) se abstienen o lo declaran.

**Fallos repetidos y arreglos.** Solo se corrigió lo que aparecía en varias respuestas:
- **Conclusiones sin comprobar sobre las cifras.** «Japón superó a Alemania en todos los años salvo 1965» (falso: la superó todos), «aumento sostenido» (con un año de bajada) o una caída del comercio leída como «mayor apertura». Se añadió a la regla 3 de redacción: no calificar una serie ni comparar cifras salvo que lo cumplan todos los valores citados. Tras el cambio desaparecen los tres casos.
- **Nombres en inglés en las respuestas** («Spain», «Czechia», «Advanced Economies»), copiados del catálogo de series. Se añadió una tabla con el nombre en español de los 224 países y 69 agregados (`src/series/nombres_ambitos.py`), aplicada a las evidencias de cifras y a los datos no disponibles.
- **Falso positivo de la comprobación de atribución** («servía», del verbo *servir*, tomado por Serbia, por la grafía antigua «Servia»). Se quitó ese patrón.

Se dejó sin aplicar una regla para elegir agregados en épocas antiguas: por ejemplo, Maddison para Europa en 1929-1935 en lugar de un agregado del Banco Mundial que empieza en 1960. Afecta a pocas preguntas y cambiaría la interpretación de muchas.

**Variación entre ejecuciones.** Entre el ensayo 1 y el 2, seis respuestas cambiaron de nota sin relación con los arreglos: tres mejoraron y tres empeoraron. Las que empeoraron (comparaciones de 1929 y 2008, del Estado en 1945-1973 y 1980-2000, y de las crisis energéticas de 1973 y 2022) decían que no había información sobre una de las partes. El diagnóstico se hizo en tres pasos:

1. Se repitió la interpretación de esas tres preguntas tres veces. En las 9 ejecuciones dividió la pregunta en una búsqueda por cada parte. Buscar además con la pregunta original **empeora** los resultados: para 1973 frente a 2022 ningún fragmento supera el umbral. Se descartó esa solución.
2. La causa eran **temas apenas cubiertos**: la crisis energética de 2022 solo aparecía de pasada en un artículo, y el giro neoliberal occidental no tenía ningún documento (en el ensayo 1 la respuesta usaba, sin advertirlo, fragmentos del BERD sobre los países del antiguo bloque soviético). Con un único fragmento flojo, cualquier variación de la búsqueda lo dejaba fuera.
3. Se añadieron fuentes para esos temas (tanda 6) y la evaluación pasó a registrar las búsquedas realmente hechas (columna `busquedas`). Repetidas tres veces cada una (`respuestas_estab1` a `estab3`), las tres preguntas salen completas en las 9 ejecuciones.

**Límites conocidos.**
- La puntuación la hace la misma persona que ajusta el sistema.
- La estabilidad solo se ha medido en 3 preguntas. Otros temas poco cubiertos pueden variar igual.
- El sistema es fiel a sus fuentes, también cuando una fuente se equivoca: en el ensayo 1 repitió, citándolo, un tipo de interés del BCE erróneo que da Wikipedia.
- La interpretación escribe a veces una palabra en otro alfabeto dentro de una búsqueda («रूस»). Sin efecto apreciable, porque los embeddings son multilingües.

### 3.9 Evaluación final con el conjunto *test*

**Procedimiento.**
- El sistema se congeló en el commit `025ae2e` antes de lanzar el test. Después solo se añadió la opción `--conjunto` a los scripts de evaluación. El test se pasó **una sola vez** (`python -m src.evaluacion.respuestas --etiqueta test1 --conjunto test`).
- El conjunto *test* tiene 30 preguntas que el sistema no había visto nunca: 17 escritas al comienzo del proyecto y 13 añadidas al final. Las 13 nuevas las redactó otra IA que no conocía ni el sistema ni sus fuentes, a partir solo del enunciado, y las revisó el autor. Quedan 56 preguntas *dev* y 30 *test* (65 % y 35 %).
- Las respuestas se puntuaron con el mismo criterio que en la sección 3.8 (`evaluacion/resultados/puntuacion_test1.csv`). El resultado no se usa para cambiar el sistema evaluado.

**Resultado** (`respuestas_test1`; coste total 0,15 $; latencia mediana 6,6 s):

| Nota | Preguntas | |
|---|---|---|
| Cumple | 17 | 57 % |
| Cumple con defecto menor | 7 | 23 % |
| Parcial | 5 | 17 % |
| No cumple | 1 | 3 % |

- **Respuestas útiles (cumple o defecto menor): 24 de 30, el 80 %.** No se detectó ninguna información inventada ni ninguna premisa falsa aceptada.
- **Abstención.** El script da 25/30, pero solo distingue «se abstiene / responde». Revisadas a mano:
  - A07 (deflación en la zona euro en 2022) y A15 (Canadá en la Unión Europea) corrigen la premisa falsa citando evidencias, que es lo que pedía su comportamiento esperado: son aciertos.
  - N15 (exportaciones de Chile) se abstiene con razón, porque el catálogo no tiene esa serie.
  - N12 y T07 son abstenciones evitables (ver el primer patrón).
- El resultado es peor que en *dev* (80 % de respuestas completas) y que en el segundo ensayo (77 %), como cabe esperar: el sistema se ajustó con esas preguntas y no con estas. **La cifra de referencia del sistema es la del test.**

**Patrones de fallo (limitaciones):**
1. **Sin plan B documental cuando falta la serie.** Una pregunta interpretada como cuantitativa no busca en los documentos. Si la serie no existe, se abstiene aunque el corpus trate el tema. Ejemplos: N12, la inflación argentina de 1989, cuya serie empieza en 1998, cuando hay documentos sobre la hiperinflación; T07, el paro en Europa occidental en los setenta.
2. **Rupturas de las series.** El sistema no sabe que una serie cruza un cambio territorial. Es el único «no cumple»: en T06 (PIB de Alemania entre 1985 y 1995) da la variación sin advertir de la reunificación de 1990. Las trampas de definición (qué es «Europa», nominal frente a real, varias fuentes) sí las resuelve.
3. **Cálculos no pedidos a la interpretación.** En M17, el sistema da la serie anual de crecimiento de Japón, pero no la tasa media que pide la pregunta. El código sabe calcularla (operación de resumen), pero la interpretación no la solicitó.
4. **Temas finos poco cubiertos.** En C29 (el Plan Marshall y la escasez de dólares) y M18 (Nigeria en 1986), las respuestas son correctas pero genéricas.
5. **Menores.** No nombrar en el texto la fuente de una cifra aislada (solo la cita) y una fórmula de chat al final de una respuesta.

**Cambios posteriores al test.** El resultado anterior corresponde al sistema sin estos cambios; medirlos a ciegas exigiría un conjunto *test* nuevo.
- **Interfaz web:** diseño y barra de conversaciones. No interviene en las respuestas.
- **Textos de abstención:** el motivo «fuera de tema» dice ahora que la pregunta queda fuera de lo que cubren las fuentes. Cuando hay evidencias, pero ninguna responde a la pregunta, el mensaje lo dice, en lugar de afirmar que no se ha encontrado nada. No cambia cuándo se abstiene el sistema.
- **PIB por habitante cuando no hay PIB total** (`ALTERNATIVAS` en `src/llm/interpretar.py`). El PIB total empieza en 1960 y no existe para la URSS, así que «¿cuál era el PIB de España en 1935?» acababa en abstención aunque Maddison tiene el PIB por habitante de 162 países antes de 1960. Ahora, si el PIB pedido no tiene datos para ese ámbito y esos años, el código añade el PIB por habitante real con una nota que obliga a aclarar que no es lo mismo, y el dato pedido se sigue declarando como no disponible. Se detectó usando la aplicación, no en el test. Comprobado con seis preguntas: cuatro sin PIB total, que ahora se responden (URSS en 1986 y 1991, España en 1935, Italia entre 1950 y 1959), una con PIB total, que no cambia, y una sin ningún dato (Andorra en 1903), que se sigue absteniendo. Además, cinco preguntas *dev* que tratan del PIB en épocas con datos incompletos se repitieron como control (`respuestas_v11_pib`): las cinco responden, sin avisos y sin errores en las cifras.
- **Búsqueda en los documentos cuando falta la serie** (primer patrón de fallo). Una pregunta de cifras que no encuentra ninguna serie busca ahora en los documentos, con el mismo umbral de 0,5, en lugar de abstenerse. Solo actúa donde antes había abstención. Comprobado con diez preguntas que no son del test (`respuestas_cifras_sin_serie`): las cuatro trampas (Corea del Norte, Andorra, Mongolia) se siguen absteniendo, porque su mejor fragmento puntúa entre 0,01 y 0,12; dos dan el dato citado (paro de EE. UU. en 1933, tipos de interés en 1981); tres declaran que el dato exacto no consta; y una tenía serie.
- **Redacción.** Al repetir una redacción, el mensaje indica qué hay que corregir; si ningún intento sale limpio, se usa el que tiene menos problemas y no el último; y se quitan del final los campos del JSON y los ofrecimientos de chat que el modelo a veces añade.
- **Tanda 7 de fuentes** (sección 3.4), comprobada con diez preguntas (`respuestas_tanda7`).

**Evaluación *dev* con el corpus y el código nuevos** (`respuestas_v11`, 56 preguntas, hecha antes de los cambios de redacción): abstención correcta en 56/56, mediana de 6,5 s, 0,31 $. Puntuación: 49 cumplen, 5 con defecto menor, 2 parciales y ninguna no cumple (45, 7, 4 y 0 en la v9). No sustituye a la cifra del test: son preguntas con las que se ha ajustado el sistema.

**Límites que siguen abiertos.** No advierte de las rupturas de las series. El reranker puntúa más bajo un fragmento en inglés cuando la pregunta está en español: en una de nueve pruebas lo dejó fuera («¿Cómo se financió la participación de Estados Unidos en la Segunda Guerra Mundial?», 0,38 en español y entre 0,6 y 0,9 en inglés). Buscar también en inglés lo resolvería, pero exige cambiar la interpretación y no se ha hecho.

## 4. Decisiones cerradas durante la evaluación

| Decisión | Opciones | Elección |
|---|---|---|
| Modelo concreto de OpenAI | Modelos de la gama *mini* disponibles | **gpt-5.4-mini** (`MODELO_LLM` en `src/config.py`), con razonamiento bajo: unos 0,5 céntimos de dólar y 6 s de mediana por respuesta completa |
| Umbral del reranker | Valor entre la peor pregunta respondible y la mejor fuera del corpus | **0,5** (sección 3.2.1). Con la consulta completa y 115 documentos, la abstención es correcta en las 56 preguntas *dev* (sección 3.7) |
| Enriquecimiento de fragmentos | Sin enriquecer; resumen y entidades por fragmento generados con el LLM | **Sin enriquecer**. Lo sugirió el profesor, pero no se ha probado: los fallos detectados venían de temas poco cubiertos y de la interpretación, y se dio prioridad a ampliar el corpus |

## 5. Despliegue y demostración

- La aplicación se ejecuta en el equipo de desarrollo (GPU NVIDIA) y se accede a la interfaz web desde otro equipo mediante una red privada (Tailscale).
- Arranque de la interfaz: `python -m uvicorn src.web.app:app --port 8000` (en local, http://localhost:8000). Para acceder por Tailscale se añade `--host 0.0.0.0` y se abre `http://<nombre-del-equipo-en-Tailscale>:8000`. El arranque tarda unos 20 s porque carga el modelo de embeddings y el reranker.
- La interfaz es un chat: cada pregunta y su respuesta se añaden a la conversación en pantalla. **Cada pregunta se responde por separado**, sin usar las anteriores, y la página lo indica.
- Una barra lateral guarda las conversaciones para volver a verlas sin repetir la consulta. Están solo en la memoria del servidor y se pierden al cerrarlo; el registro en disco no cambia.
- Cada cita ([D1], [N1]) es un botón que abre un panel con su evidencia: fragmento, documento, ubicación y enlace, o bien fuente, unidad y datos de la serie. Bajo la respuesta aparecen el gráfico de las series, dibujado por código, los avisos del sistema, las fuentes, el tiempo de cada etapa y el coste.
- Cada consulta, desde la web o desde la línea de comandos (`python -m src.consulta "pregunta"`), se registra en `data/registros/consultas_<fecha>.jsonl` (etapa 7).
- **Plan alternativo**: reinstalación en los equipos del aula (GPU AMD), trasladando el índice vectorial y la base SQLite ya calculados. Los embeddings de la pregunta y el reranker se ejecutarían en CPU (más lento); el LLM no cambia porque se usa por API.

## 6. Alcance

- **Hecho**: las etapas 1 a 7 con un corpus real de documentos y series, la comprobación de citas, cifras y países, la interfaz web y la evaluación con un conjunto *test* separado.
- **No abordado**: la búsqueda híbrida (D7), el enriquecimiento de fragmentos (sección 4) y la memoria entre preguntas de una conversación.
- **Mejoras siguientes**, según los fallos del test (sección 3.9): calcular la media cuando la pregunta la pide, advertir de las rupturas de las series y nombrar siempre en el texto la fuente de cada cifra.
