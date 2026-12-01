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
    V -->|Documental| R[2a Búsqueda en Chroma<br/>+ umbral de similitud]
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
| 2a. Ruta documental | Código | Búsqueda por similitud en Chroma. Los fragmentos por debajo de un umbral de similitud se descartan. |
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
| D5 | Fragmentación | 75 palabras (ejemplo); ~250–400 palabras respetando párrafos | **~300 palabras con solapamiento** (inicial) | Fragmentos muy cortos pierden las explicaciones causales. El tamaño final se ajustará mediante evaluación. |
| D6 | Modelo de embeddings | MiniLM multilingüe, multilingual-e5, bge-m3 | **Pendiente** | Se decidirá comparando la recuperación con las preguntas de validación. |
| D7 | Mejoras de recuperación | Búsqueda híbrida (léxica + vectorial), reranker | **Fase 2, si la evaluación lo justifica** | Prioridad: un sistema completo de extremo a extremo antes de optimizar. |
| D8 | Agregados geográficos | Calcularlos; usar agregados oficiales de la fuente | **Agregados oficiales** | El agregado oficial documenta los territorios incluidos y el método, como exige el Anexo 2. La respuesta indica qué agregado se ha usado. |
| D9 | Idioma del corpus | Solo español; español + inglés | **Mixto, priorizando español** cuando exista una fuente equivalente de calidad | Muchas fuentes primarias (FMI, Reserva Federal, discursos) solo existen en inglés. Requiere embeddings multilingües; el efecto en la recuperación se mide con las preguntas de validación. Las respuestas siempre se redactan en español. |
| D10 | Fuentes en el repositorio | Subir todo; subir solo lo redistribuible | **Solo fuentes con licencia que permita redistribuir** (CC BY, dominio público, reutilización citando la fuente) | Usar un documento localmente con fines docentes no equivale a redistribuirlo en un repositorio público. Las fuentes sin permiso de redistribución, si se usan, se excluyen de git y se documentan en `fuentes.csv` con su URL para reproducir la descarga. Se priorizan las fuentes abiertas. |

## 4. Decisiones pendientes

| Decisión | Opciones | Estado |
|---|---|---|
| LLM | Local con Ollama (modelo de ~7–8B por VRAM) o API gratuita | Pendiente de consulta con el profesor |
| Interfaz | Aplicación web local: Streamlit, Gradio, Chainlit, FastAPI + frontend propio u otras | Pendiente de confirmar requisitos de interfaz y elegir tecnología |
| Modelo de embeddings | Ver D6 | Pendiente de evaluación |

## 5. Despliegue y demostración

- La aplicación se ejecuta en el equipo de desarrollo (GPU NVIDIA) y se accede a la interfaz web desde otro equipo mediante una red privada (Tailscale).
- **Plan alternativo**: reinstalación en los equipos del aula (GPU AMD). El LLM se ejecutaría con Ollama y los embeddings en CPU, trasladando el índice vectorial ya calculado.

## 6. Alcance

- **Mínimo**: etapas 1 a 7 en versión simple, con corpus real de documentos y series.
- **Ampliaciones** (si hay tiempo): mejoras de recuperación (D7) y verificación más exhaustiva de la respuesta.
