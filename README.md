# La memoria económica

Asistente RAG que responde preguntas sobre la historia económica desde 1900 hasta hoy. Cada afirmación de la respuesta cita un documento o una serie estadística que se puede abrir y comprobar. Si no hay evidencia suficiente, el sistema lo dice y no responde.

Proyecto para el caso «La memoria económica» de la asignatura de Machine Learning (UAX, 2026-27).

## Cómo funciona

```mermaid
flowchart LR
    U[Pregunta] --> I[Interpretar<br/>LLM]
    I --> R[Documentos<br/>Chroma + reranker]
    I --> S[Series<br/>SQLite]
    R --> E{¿Hay<br/>evidencias?}
    S --> E
    E -->|Sí| L[Redactar con citas<br/>LLM]
    E -->|No| X[Abstención]
    L --> V[Comprobar citas,<br/>cifras y países]
    V --> O[Respuesta]
```

El LLM solo interpreta la pregunta y redacta la respuesta. La búsqueda, las cifras, los cálculos, la abstención y las comprobaciones los hace el código. No se busca nada en internet al responder: los documentos y las series se descargan antes.

| Componente | Tecnología |
|---|---|
| LLM | gpt-5.4-mini (API de OpenAI) |
| Embeddings | bge-m3, en local |
| Reranker | bge-reranker-v2-m3, en local |
| Documentos | Chroma |
| Series | SQLite, con consultas SQL predefinidas |
| Interfaz | FastAPI con HTML, CSS y JavaScript |

El diseño completo, con las alternativas descartadas y las mediciones, está en [docs/arquitectura.md](docs/arquitectura.md).

## Fuentes

- **136 documentos** (10.087 fragmentos): informes y artículos de instituciones como el Banco de España, la Reserva Federal, la CEPAL, el BCE o el BERD, discursos y documentos históricos, y artículos de Wikipedia.
- **16 indicadores** para 224 países y 69 agregados: PIB, inflación, desempleo, deuda pública, comercio y población, del Banco Mundial, el FMI (WEO, octubre de 2026) y Maddison Project Database 2023.

Los datos no están en el repositorio. [data/fuentes.csv](data/fuentes.csv) registra la URL, la fecha de descarga, la licencia y la huella sha256 de cada fuente, y los scripts los descargan y comprueban que son los mismos.

## Instalación

Requisitos: Python 3.12 o 3.13, [Poetry](https://python-poetry.org/), una clave de la API de OpenAI y unos 15 GB libres para dependencias, modelos y datos. Se ha desarrollado en Windows 11 con una GPU NVIDIA de 8 GB.

1. Instalar las dependencias:

   ```
   poetry install
   ```

2. Crear un fichero `.env` en la raíz con la clave:

   ```
   OPENAI_API_KEY=tu_clave
   ```

3. Descargar las fuentes y construir las bases de datos:

   ```
   poetry run python scripts/descargar_documentos.py
   poetry run python scripts/descargar_series.py
   poetry run python -m src.ingesta
   poetry run python -m src.indice.indexar --modelo bge-m3
   poetry run python -m src.series
   ```

   Si una web ha cambiado o retirado un documento, el script avisa.

## Uso

Interfaz web, en http://localhost:8000 (tarda unos 20 segundos en arrancar):

```
poetry run python -m uvicorn src.web.app:app --port 8000
```

Línea de comandos:

```
poetry run python -m src.consulta "¿Qué provocó la hiperinflación alemana de 1923?"
```

Cada pregunta cuesta alrededor de medio céntimo de dólar y tarda unos 6 segundos.

## Evaluación

El sistema se ajustó con 56 preguntas de desarrollo y se midió una sola vez, al final, con 30 preguntas de test que no había visto. Las respuestas se puntuaron a mano:

| Resultado en test | Preguntas | |
|---|---|---|
| Cumple | 17 | 57 % |
| Cumple con defecto menor | 7 | 23 % |
| Parcial | 5 | 17 % |
| No cumple | 1 | 3 % |

No se detectó ninguna información inventada. Después del test se ampliaron las fuentes (de 122 a 136 documentos) y se corrigieron algunos fallos, así que esta cifra es la del sistema anterior a esos cambios. Las limitaciones principales que siguen abiertas:

- No advierte de las rupturas de una serie, como la reunificación alemana de 1990.
- A veces da la serie anual cuando se le pide una media.

El procedimiento y el análisis de los fallos están en las secciones 3.8 y 3.9 de [docs/arquitectura.md](docs/arquitectura.md); las preguntas, las respuestas y las notas, en [evaluacion/](evaluacion/).

## Estructura

```
data/         inventario de fuentes; aquí se guardan los datos descargados
docs/         arquitectura y decisiones de diseño
evaluacion/   preguntas, respuestas y puntuaciones
scripts/      descarga de documentos y series
src/
  ingesta/    lectura, limpieza y fragmentación de los documentos
  indice/     embeddings, índice vectorial y reranker
  series/     base de datos de series y cálculos
  llm/        interpretación de la pregunta y redacción
  consulta/   consulta completa y comprobaciones
  evaluacion/ scripts de evaluación
  web/        servidor e interfaz
tests/        pruebas automáticas del código
```

Para ejecutar las pruebas:

```
poetry run python -m pytest
```
