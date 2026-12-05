# Arquitectura del sistema

> Documento vivo. Recoge las decisiones de diseño y su justificación. Las decisiones marcadas como **pendientes** se cerrarán y documentarán más adelante.

## 1. Principio de diseño

El enunciado prioriza la **trazabilidad** (toda afirmación verificable en las fuentes citadas) y la **abstención** («No dispongo de evidencia suficiente para responder»). El componente menos fiable de la cadena es el LLM, por lo que el sistema se diseña para que **el código haga todo lo posible** y el LLM se limite a dos tareas:

1. **Interpretar** la pregunta (tipo de consulta y parámetros).
2. **Redactar** la respuesta a partir de las evidencias que le suministra la aplicación.

La recuperación de documentos, la consulta de cifras, los cálculos, la decisión de abstenerse y la verificación de citas se resuelven mediante código determinista y reproducible. Se utiliza un único LLM en todo el flujo y no se realizan búsquedas web ni llamadas a APIs para recuperar información.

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
- **Documentos**: se extrae el texto por página conservando la ubicación, se limpia y se fragmenta. Cada fragmento guarda documento, página y, cuando sea posible, tema y periodo.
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
    L --> W[5 Verificar<br/>citas y cifras]
    W --> O[6 Mostrar<br/>respuesta, evidencias, cifras, latencia]
    X --> O
    O --> T[7 Registro JSONL]
```

| Etapa | Responsable | Descripción |
|---|---|---|
| 1. Interpretar | LLM | Devuelve un JSON con el tipo de pregunta (cualitativa, cuantitativa, mixta o fuera de alcance), indicadores, ámbitos, periodo y subpreguntas textuales. |
| Validación | Código | Comprueba que indicadores, ámbitos y años existen en el catálogo. Lo que no existe se marca como no disponible. |
| 2a. Ruta documental | Código | Búsqueda por similitud en Chroma (30 candidatos), reordenación con un reranker y como mucho 2 fragmentos por fuente (D7). Los fragmentos con puntuación del reranker por debajo de un umbral se descartan. |
| 2b. Ruta numérica | Código | Consultas mediante plantillas SQL predefinidas y cálculos deterministas en Python (variaciones, acumulados, comparaciones). |
| 3. Evidencias | Código | Evidencias numeradas: `[D1]…` para documentos y `[N1]…` para cifras, cada una con su procedencia completa. |
| Abstención | Código | Sin evidencias suficientes se devuelve el mensaje fijo sin invocar al LLM. Si solo hay evidencia parcial, se indica qué parte queda sin respaldo. |
| 4. Redactar | LLM | Recibe solo la pregunta y el paquete de evidencias; responde citando cada afirmación. |
| 5. Verificar | Código | Comprueba que las citas existen y que cada cifra de la respuesta aparece en las evidencias. |
| 6. Mostrar | Código | Respuesta, panel de evidencias (texto, documento, página, URL), tabla de cifras y latencia por etapa. |
| 7. Registro | Código | Fichero JSONL por consulta: pregunta, interpretación, evidencias, prompt exacto enviado al LLM, respuesta y tiempos. |

## 3. Decisiones de diseño

| # | Decisión | Alternativas | Elección | Justificación |
|---|---|---|---|---|
| D1 | Almacenamiento de series | SQLite, DuckDB, CSV con pandas | **SQLite** | Cumple el requisito de base de datos relacional, está incluida en Python y es ampliamente conocida. |
| D2 | Base vectorial | Chroma, FAISS | **Chroma** | Persistente, admite filtros por metadatos y permite trasladar el índice ya calculado a otro equipo. |
| D3 | Consulta de cifras | SQL generado por el LLM; extracción de parámetros + plantillas SQL | **Plantillas SQL** | Un LLM pequeño genera SQL poco fiable. Las plantillas garantizan resultados reproducibles y auditables. |
| D4 | Selección de ruta | Reglas por palabras clave; LLM con salida JSON | **LLM + validación por código** | Las preguntas de la demo son desconocidas y las reglas fijas no generalizan. El código valida lo que el LLM extrae. |
| D5 | Fragmentación | 75 palabras (ejemplo); ~250–400 palabras respetando párrafos | **~250 palabras con 50 de solapamiento, respetando frases** (inicial, configurable en `src/config.py`) | Fragmentos muy cortos pierden las explicaciones causales. El tamaño final se ajustará mediante evaluación. |
| D6 | Modelo de embeddings | MiniLM multilingüe, multilingual-e5-large-instruct, bge-m3, Qwen3-Embedding-0.6B | **bge-m3** (fp16, máx. 1024 tokens) | Mejor recuperación en las preguntas dev (Hit@5 1,00; MRR 0,92), latencia baja y uso de VRAM asumible. Ver sección 3.1. |
| D7 | Mejoras de recuperación | Búsqueda híbrida (léxica + vectorial), reranker, límite de fragmentos por fuente | **Reranker bge-reranker-v2-m3 sobre 30 candidatos + máximo 2 fragmentos por fuente** | Con 63 documentos, Hit@5 pasa de 0,95 a 1,00 y MRR de 0,93 a 0,96. Sobre todo, la puntuación del reranker separa las preguntas fuera del corpus, cosa que la similitud coseno no lograba. Coste: ~0,3 s por búsqueda. Ver sección 3.2. La búsqueda híbrida no se aborda: la evaluación no muestra fallos que la justifiquen. |
| D8 | Agregados geográficos | Calcularlos; usar agregados oficiales de la fuente | **Agregados oficiales** | El agregado oficial documenta los territorios incluidos y el método, como exige el Anexo 2. La respuesta indica qué agregado se ha usado. |
| D9 | Idioma del corpus | Solo español; español + inglés | **Mixto, priorizando español** cuando exista una fuente equivalente de calidad | Muchas fuentes primarias (FMI, Reserva Federal, discursos) solo existen en inglés. Requiere embeddings multilingües; el efecto en la recuperación se mide con las preguntas de validación. Las respuestas siempre se redactan en español. |
| D10 | Fuentes en el repositorio | Subir todo; subir solo lo redistribuible | **Solo fuentes con licencia que permita redistribuir** (CC BY, dominio público, reutilización citando la fuente) | Usar un documento localmente con fines docentes no equivale a redistribuirlo en un repositorio público. Las fuentes sin permiso de redistribución, si se usan, se excluyen de git y se documentan en `fuentes.csv` con su URL para reproducir la descarga. Se priorizan las fuentes abiertas. |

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
- **El umbral de similitud no basta para abstenerse.** En bge-m3, la peor puntuación top-1 de una pregunta respondible (0,435) es inferior a la mejor de una pregunta de abstención (0,487). La abstención combinará un umbral bajo para los casos evidentes con la validación por código y la comprobación del LLM sobre las evidencias.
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

- **Abstención.** Con similitud coseno, una pregunta fuera de alcance («¿Cuánto cuesta hoy un café en Madrid?», 0,541) puntúa más que una respondible (Tratado de Roma, 0,521): ningún umbral las separa. Con el reranker, las preguntas fuera del corpus quedan por debajo de 0,07 y casi todas las respondibles por encima de 0,9. El umbral se fijará cuando haya más preguntas de abstención en *dev* (de momento solo hay 3).
- **El umbral documental no decide la abstención de toda la respuesta.** Preguntas que se responden con series (M03, T03) tienen puntuaciones documentales bajas (0,3–0,4). El umbral solo descarta fragmentos; la respuesta se abstiene cuando no quedan ni documentos ni series aplicables.
- **Límite por fuente.** Evita que un solo documento ocupe los 5 puestos y resuelve el único fallo (M03).
- **Recall con reranker.** Baja porque el reranker prioriza lo que responde a la pregunta, no lo que trata el tema: en C17 («¿Qué es la estanflación…?») puntúa 0,999 la definición y 0,035 un ensayo general sobre la Gran Inflación que estaba etiquetado como relevante.

## 4. Decisiones pendientes

| Decisión | Opciones | Estado |
|---|---|---|
| LLM | Local con Ollama (modelo de ~7–8B por VRAM) o API gratuita | Pendiente de consulta con el profesor |
| Interfaz | Aplicación web local: Streamlit, Gradio, Chainlit, FastAPI + frontend propio u otras | Pendiente de confirmar requisitos de interfaz y elegir tecnología |

## 5. Despliegue y demostración

- La aplicación se ejecuta en el equipo de desarrollo (GPU NVIDIA) y se accede a la interfaz web desde otro equipo mediante una red privada (Tailscale).
- **Plan alternativo**: reinstalación en los equipos del aula (GPU AMD). El LLM se ejecutaría con Ollama y los embeddings en CPU, trasladando el índice vectorial ya calculado.

## 6. Alcance

- **Mínimo**: etapas 1 a 7 en versión simple, con corpus real de documentos y series.
- **Ampliaciones** (si hay tiempo): búsqueda híbrida y verificación más exhaustiva de la respuesta.
