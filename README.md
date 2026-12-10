<p align="center">
  <img src="docs/assets/banner.png" alt="L1Scan" width="760" />
</p>

# L1Scan

Plataforma local de scouting, análisis espacial y reportes de partido para la Liga 1 de Perú.

[![License: MIT](https://img.shields.io/badge/License-MIT-slate)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)

![Vista general de L1Scan](docs/assets/overview.png)

---

## Instalación

### Requisitos previos
- **Python** `3.11+`
- **Node.js** `20+` y **npm**
- **Google Chrome** (necesario para cualquier extracción de datos de Sofascore)

### Pasos de configuración

1. Clonar el repositorio y crear el entorno virtual de Python:
   ```bash
   git clone https://github.com/axelstefans/l1scan.git
   cd l1scan
   python -m venv .venv
   ```

2. Activar el entorno virtual e instalar las dependencias de Python:
   ```bash
   # Windows (PowerShell)
   .\.venv\Scripts\Activate.ps1

   # Linux / macOS
   source .venv/bin/activate

   pip install -r requirements.txt
   ```

3. Instalar las dependencias del frontend:
   ```bash
   npm install --prefix frontend
   ```

4. Configurar las variables de entorno copiando `.env.example` a `.env` (`DB_PATH`, `LOG_LEVEL`) e inicializar el esquema SQLite:
   ```bash
   cp .env.example .env
   python scripts/init_db.py
   ```

5. Poblar la base de datos local eligiendo una de las dos vías:

   - **Opción A — Carga inicial rápida (~5–6 min):**
     ```bash
     python -m scraper.run --squads-only --season-stats-only --matches-only --percentiles-only
     python -m scraper.run --shotmap-only --test-mode
     ```
     - El primer comando carga clubes, plantillas, calendario y estadísticas agregadas del año (habilita de inmediato los radares y tablas de **Scouting de jugador**).
     - `--test-mode` descarga únicamente **1 partido de muestra** para validar la extracción espacial sin esperar horas.
     - Con los catálogos ya inicializados, puedes poblar jornadas completas bajo demanda con `python -m scraper.unified_runner --recent 5` (o `--round 14 --tournament Clausura`) para activar las pizarras de **Análisis de club** y **Reporte de partido**.

   - **Opción B — Histórico completo (varias horas, ~103 MB en disco, reanudable):**
     ```bash
     python -m scraper.run --full
     ```
     Descarga todos los eventos espaciales de las temporadas 2023–2026. Ver banderas por etapa en [`docs/SCRAPER.md`](docs/SCRAPER.md).

---

## Fuentes de datos y cobertura

Los datos provienen de **Sofascore** (eventos espaciales en coordenadas normalizadas `0–100`, mapas de tiros, estadísticas individuales y arbitraje), **Flashscore** (estadísticas colectivas por tiempo `1T`/`2T`/`ALL` vía `curl_cffi`) y **Transfermarkt** (metadatos de clubes y plantillas).

Cobertura tras ejecutar el histórico completo (esquema `v32`, corte: **noviembre 2026**):
- **Temporadas**: `2023–2026` (incluye Torneos Apertura y Clausura)
- **Partidos finalizados**: `1,274` (de `1,338` programados)
- **Clubes registrados**: `26` (`18` activos en la temporada 2026)
- **Jugadores**: `893`
- **Acciones micro-espaciales geolocalizadas**: `419,411` (`+419,000` eventos de pase, conducción, acción defensiva, tiro y regate; incluye calificadores verificados de pase `is_key_pass`, `is_assist` e `is_long_ball`)
- **Tiros geolocalizados con xG**: `23,730`

Para el desglose completo de las 35 tablas, 2 vistas SQL, 46 índices explícitos y conteos por entidad, consulte [`docs/DATA.md`](docs/DATA.md).

---

## Cómo se usa

### Levantar la aplicación y sincronizar jornadas

El servidor backend y el servidor de desarrollo frontend se ejecutan en **dos terminales separadas**:

1. **Terminal 1 — Backend FastAPI** en `http://localhost:8000` (conexión SQLite en modo estricto de solo lectura `mode=ro`):
   ```bash
   uvicorn api.main:app --reload --port 8000
   ```

2. **Terminal 2 — Frontend React/Vite** en `http://localhost:5173`:
   ```bash
   npm run dev --prefix frontend
   ```

3. **Actualizar jornadas recientes** o simular la ejecución sin escrituras (`--dry-run`):
   ```bash
   python -m scraper.unified_runner --recent 5
   python -m scraper.unified_runner --recent 5 --dry-run
   ```
   Para sincronizar jornadas o etapas individuales, consulte [`docs/SCRAPER.md`](docs/SCRAPER.md).

### Ejemplo de consulta a la API

```bash
curl -s "http://localhost:8000/api/teams/metrics?tournament=all"
```

El endpoint devuelve un arreglo JSON con los 18 clubes (acumulado anual Apertura + Clausura 2026 a la fecha de corte; el esquema completo está en `http://localhost:8000/docs`). Extracto del primer elemento del arreglo (Alianza Lima, 34 partidos jugados):

```json
[
  {
    "team_id": 2311,
    "name": "Alianza Lima",
    "matches_played": 34,
    "points": 72,
    "goals_scored": 59,
    "xg": 57.21,
    "xga": 27.83,
    "ppda": 8.35,
    "field_tilt": 62.2
  }
]
```

### Verificación y pruebas

```bash
# Instalar dependencias de desarrollo y ejecutar la suite de pruebas de backend
# (excluye test_team_endpoints.py por data drift conocido en fixtures de partidos)
pip install -r requirements-dev.txt
pytest -k "not test_team_endpoints"

# Verificar tipado TypeScript y empaquetado de producción del frontend
npm run build --prefix frontend
```

---

## Vistas

### Scouting de jugador

![Scouting](docs/assets/scouting.png)

- Radar de percentiles por posición y rol táctico (con filtro por torneo Apertura/Clausura), dossier dedicado para arqueros (`xGOT`, goles prevenidos y radar específico de 10 métricas) y buscador de jugadores con perfil estadístico similar.
- Mapas individuales en cancha: tiros, ocasiones creadas, zonas de **Expected Threat (`xT`)**, regates, inicio y destino de pases, mapa de calor y acciones defensivas.
- Distribuciones comparativas frente a la liga y descarga de la ficha en PNG o PDF.

### Análisis de club y liga

![Clubes](docs/assets/clubs.png)

- Filtros por torneo, condición de local/visitante, altitud o llano y nivel del rival.
- Cuatro pizarras por club (red de pases, mapa de tiros xG, carriles de ataque y territorio defensivo) más exportación de informe en Markdown.
- Comparativa de los 18 clubes mediante cuadrantes tácticos 2D, rankings de liga y monitor arbitral.

### Reporte de partido

![Partido](docs/assets/match-sheet.png)

- Tres láminas por encuentro: ocasiones y evolución minuto a minuto del xG (01), construcción y entradas al área (02) y resumen estadístico (03).
- Mapas comparativos de tiros, direcciones de pase y embudo de posesiones de ambos equipos.
- Contexto de sede y altitud, desempeño arbitral, cronología de incidencias y exportación en PNG.

---

## Modelo xG y Expected Threat (xT)

El xG de todos los tiros se calcula con [`xg_model_pipeline.pkl`](xg_model_pipeline.pkl) (`XGBClassifier`, versión `v1.1-pipeline`, entrenado de forma reproducible vía `scripts/train_xg_model.py`). Los penales reciben una constante fija de `0.79` xG definida en el pipeline (la conversión histórica registrada en la base es de `78.23%`, 291 goles en 372 penales) y los autogoles reciben explícitamente `0.0` xG. Adicionalmente, el pipeline batch calcula **Expected Threat (`xT`, versión `v1.1-xt`)** sobre una grilla espacial de `12×8` celdas (`xt_grid_cells`) para valorar pases y conducciones progresivas por jugador, partido y torneo.

Las métricas de validación y prueba temporal se evalúan fuera de muestra (sin fuga de datos entre temporadas/torneos); Clausura 2026 es el conjunto de prueba final.

Variables de entrada (4): distancia a portería (`distance_m`), ángulo de visión al arco (`angle_rad`), parte del cuerpo (`body_part`) y situación de juego agrupada (`situation_grouped`, preservando `fast-break`).

| Conjunto (sin penales ni autogoles) | Tiros | ROC-AUC | Brier | Log Loss |
|---|---:|---:|---:|---:|
| Entrenamiento (2023 – 2025) | 15,028 | 0.7996 | 0.0735 | 0.2583 |
| Validación (Apertura 2026) | 3,875 | 0.8194 | 0.0697 | 0.2446 |
| Prueba fuera de muestra (Clausura 2026) | 4,432 | 0.7844 | 0.0717 | 0.2541 |

Calibración acumulada al corte `v32` (`v1.1-pipeline`, `23,730` tiros en partidos finalizados incluyendo 372 penales y 23 autogoles con `0.0` xG): `2,486.06` xG estimados frente a `2,495` goles totales (`2,192.18` xG vs. `2,181` goles en los `23,335` tiros de juego abierto/balón parado).

- **Limitaciones**: el modelo utiliza solo 4 variables de evento y no incorpora posición del portero ni presión defensiva.
- **Compatibilidad y seguridad**: requiere `scikit-learn==1.9.0` y `xgboost==3.3.0`; los archivos `.pkl` cargados con `pickle`/`joblib` pueden ejecutar código arbitrario, por lo que debe cargarse únicamente el artefacto del repositorio.

---

## Más documentación

- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — Diseño interno, flujo de datos y árbol del repositorio.
- [`docs/DATA.md`](docs/DATA.md) — Esquema SQLite (`v32`), catálogo de las 35 tablas, 2 vistas y cobertura por temporada.
- [`docs/XG_MODEL.md`](docs/XG_MODEL.md) — Entrenamiento, calibración y versionado del modelo de Expected Goals.
- [`docs/SCRAPER.md`](docs/SCRAPER.md) — Comandos de ingesta por etapa, recálculo histórico y sincronización incremental.

---

## Créditos

- **Fuentes de datos**: [Sofascore](https://www.sofascore.com/), [Flashscore](https://www.flashscore.pe/) y [Transfermarkt](https://www.transfermarkt.es/).
- **Librería de extracción en Python**: [LanusStats](https://github.com/federicorabanos/LanusStats) (dependencia empleada en la ingesta de eventos y datos de partido).
- **Referencias**: [ScraperFC](https://github.com/oseymour/ScraperFC) y la comunidad abierta de analítica de fútbol en Python.

---

## Licencia y aviso de datos

Código bajo licencia [MIT](LICENSE). Los datos y logos pertenecen a sus respectivas fuentes (Sofascore, Flashscore, Transfermarkt).

`liga1.db` no se distribuye en el repositorio; `tests/fixtures/` incluye únicamente muestras mínimas para las pruebas automatizadas.

El scraping puede incumplir los términos de servicio de las fuentes y su uso es responsabilidad exclusiva del usuario.

---

## Autor

**Axel Stefano Sipion Anton** — [@axelstefans](https://github.com/axelstefans)
