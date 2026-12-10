# Modelo de Expected Goals (xG) — Trazabilidad y Validación

Este documento detalla la arquitectura, los datos de entrenamiento, la calibración, el flujo de sincronización en base de datos y las limitaciones del modelo de Expected Goals utilizado por **L1Scan** ([`xg_model_pipeline.pkl`](../xg_model_pipeline.pkl)).

---

## 1. Arquitectura del Pipeline (`xg_model_pipeline.pkl`, `v1.1-pipeline`)

El artefacto serializado con `joblib` (entrenado de forma reproducible vía [`scripts/train_xg_model.py`](../scripts/train_xg_model.py)) contiene un `sklearn.pipeline.Pipeline` (`scikit-learn==1.9.0`, `xgboost==3.3.0`) con dos etapas:

1. **`preprocessor` (`ColumnTransformer`)**:
   - **`num` (`passthrough`)**: pasa sin escalar `distance_m` y `angle_rad` (los árboles de decisión no requieren estandarización).
   - **`cat` (`OneHotEncoder(handle_unknown='ignore', sparse_output=False)`)**: codifica las variables categóricas `body_part` y `situation_grouped`.
2. **`classifier` (`XGBClassifier`)**:
   - `objective="binary:logistic"`, `eval_metric="logloss"`
   - `n_estimators=150`, `max_depth=4`, `learning_rate=0.03`, `min_child_weight=10.0`, `reg_lambda=15.0`, `random_state=42`

### Ingeniería de Variables (4 atributos de evento)

Calculadas en `scraper/sources/shotmap.py:calculate_shot_features()` a partir de coordenadas normalizadas Opta/Sofascore (`0–100`) escaladas a campo reglamentario (`105 m × 68 m`) con portería objetivo en `(X = 0, Y = 34)` y ancho `7.32 m`:

- `distance_m`: $\sqrt{x_m^2 + (34 - y_m)^2}$
- `angle_rad`: $\operatorname{atan2}\left(7.32 \cdot x_m,\; x_m^2 + (34 - y_m)^2 - (7.32 / 2)^2\right)$
- `body_part`: `right-foot`, `left-foot`, `head`, `other`
- `situation_grouped`: mapea `throw-in-set-piece` $\rightarrow$ `set-piece` y preserva `fast-break`, `assisted`, `regular`, `corner`, `set-piece`, `free-kick` y `penalty` (vía `scraper/sources/shotmap.py:group_shot_situation()`).

---

## 2. Origen de los Datos y Partición Temporal sin Fuga

El entrenamiento en `scripts/train_xg_model.py` lee `liga1.db` en modo estricto de solo lectura (`mode=ro`), filtra exclusivamente partidos con `status = 'played'`, excluye penales (`372`) y autogoles (`23`), y valida coordenadas en `[0, 100]` (`0` fuera de rango), obteniendo **`23,335` tiros elegibles** divididos temporalmente:

- **Entrenamiento (2023–2025, `season_id != 88529`)**: `15,028` tiros (`1,433` goles).
- **Validación (Apertura 2026, selección de hiperparámetros y calibración)**: `3,875` tiros (`354` goles).
- **Prueba fuera de muestra (Clausura 2026, intocada hasta la evaluación final)**: `4,432` tiros (`394` goles).
- **Penales (`0.79` xG fijo)**: `372` lanzamientos registrados con `291` goles convertidos (**78.23%** de conversión histórica).
- **Autogoles (`0.0` xG explícito)**: `23` eventos excluidos del entrenamiento y del sumatorio ofensivo del rematador.

---

## 3. Métricas de Validación Unificadas (`v1.1-pipeline`)

Los `23,730` tiros de partidos finalizados registrados en `player_shots_xg` están evaluados de forma homogénea bajo `model_version = 'v1.1-pipeline'` (`xg_model_pipeline.pkl` redondeado a 4 decimales para tiros de juego abierto/balón parado, `0.79` fijo para los `372` penales y `0.0` para los `23` autogoles):

| Conjunto | Alcance | Tiros | Goles | Suma xG | ROC-AUC | Brier Score | Log Loss |
| :--- | :--- | ---: | ---: | ---: | :---: | :---: | :---: |
| **Entrenamiento (2023–2025)** | Sin penales ni autogoles | 15,028 | 1,433 | 1,407.71 | 0.7996 | 0.0735 | 0.2583 |
| **Validación (Apertura 2026)** | Sin penales ni autogoles | 3,875 | 354 | 367.31 | 0.8194 | 0.0697 | 0.2446 |
| **Prueba (Clausura 2026)** | Sin penales ni autogoles | 4,432 | 394 | 417.16 | 0.7844 | 0.0717 | 0.2541 |
| **Total Elegible (2023–2026)** | Sin penales ni autogoles | 23,335 | 2,181 | 2,192.18 | 0.8000 | 0.0725 | 0.2552 |
| **Total Histórico (`player_shots_xg`)** | Todos (`v1.1-pipeline`, incl. 372 penales y 23 autogoles) | 23,730 | 2,495 | 2,486.06 | 0.8130 | 0.0749 | 0.2941 |

---

## 4. Flujo Unificado de Cálculo y Consumo

1. **Entrenamiento reproducible (`scripts/train_xg_model.py`)**:
   - Selecciona hiperparámetros sobre Apertura 2026, evalúa calibración fuera de muestra en Clausura 2026 y persiste `xg_model_pipeline.pkl` usando solo clases nativas de `scikit-learn` y `xgboost`.
2. **Cálculo en ingesta (`scraper/sources/shotmap.py:calculate_and_store_pending_xg()`)**:
   - Asigna `0.0` a autogoles, `0.79` a penales, `NULL` a tiros sin geometría válida y puntúa los tiros válidos de juego abierto/balón parado mediante `xg_model_pipeline.pkl` (`.round(4)`), insertando en `player_shots_xg` con `model_version = 'v1.1-pipeline'`.
3. **Sincronización integral (`scraper/sources/xg_aggregation.py:backfill_xg()`)**:
   - Recalcula `player_shots_xg` (`force_all=True`) y propaga los resultados hacia `player_match_stats.expected_goals`, `player_season_stats.expected_goals`, `team_match_metrics` (`recompute_all_team_metrics`) y las tablas de percentiles (`player_season_percentiles`, `player_season_role_percentiles` y sus equivalentes por torneo).
4. **Consumo en la API (`api/repositories/player_repo.py`, `team_repo.py`, `api/routers/matches.py`, `matches_sheet_03.py`)**:
   - Todas las vistas (Scouting de jugador, Análisis de club/liga y Reporte de partido) leen `player_shots_xg.calculated_xg` excluyendo autogoles en los mapas ofensivos, garantizando consistencia en toda la plataforma.

---

## 5. Limitaciones y Seguridad

- **Limitaciones analíticas**: el modelo opera únicamente con 4 variables de evento; carece de coordenadas de portero y defensores (*freeze-frames*), altura del balón al momento del impacto, presión defensiva directa o tipo de pase asistido.
- **Compatibilidad de versiones**: la deserialización requiere `scikit-learn==1.9.0`, `xgboost==3.3.0` y `joblib` (fijados en `requirements.txt`).
- **Seguridad de `.pkl`**: el formato `pickle`/`joblib` puede ejecutar código arbitrario al cargarse. No reemplace `xg_model_pipeline.pkl` con archivos de procedencia no verificada.
