# Catálogo de Datos y Esquema SQL (`liga1.db`)

Este documento detalla la cobertura histórica, el esquema relacional y el volumen de registros de la base de datos SQLite (`liga1.db`, versión de esquema `32`, `35` tablas de usuario, `2` vistas SQL y `46` índices explícitos; corte a **noviembre de 2026**, `103.12 MB` en disco).

> **Nota de distribución**: El archivo `liga1.db` está excluido del control de versiones (`.gitignore`). Para inicializar el esquema vacío ejecute `python scripts/init_db.py` y utilice los módulos de `scraper/` para poblar los datos desde las fuentes originales.

---

## Cobertura por Temporada (Liga 1 Perú)

| Temporada | `season_id` (Sofascore) | Partidos Finalizados (`played`) | Desglose por Torneo |
| :--- | :---: | :---: | :--- |
| **2023** | `48078` | 334 | Temporada completa |
| **2024** | `57741` | 306 | Temporada completa |
| **2025** | `70962` | 328 | Temporada completa |
| **2026** | `88529` | 306 | 153 Apertura + 153 Clausura |
| **Total** | — | **1,274** | De 1,338 programados (8 cancelados, 56 postergados) |

---

## Inventario de Tablas y Vistas SQL

### 1. Entidades Base y Partidos

| Tabla | Registros | Clave Primaria | Descripción y Columnas Principales |
| :--- | ---: | :--- | :--- |
| `teams` | 26 | `team_id` | Clubes registrados entre 2023 y 2026 (18 activos en 2026). Incluye `name`, `short_name`, `slug`, `primary_color`, `secondary_color`, `logo_url`, `tm_team_id` y `flashscore_id`. |
| `players` | 893 | `player_id` | Plantillas de jugadores con `team_id`, `name`, `date_of_birth`, `nationality`, `position`, `position_group`, `shirt_number`, `height` y `preferred_foot`. |
| `matches` | 1,338 | `match_id` | Calendario y resultados (`1,274` con `status = 'played'`). Incluye `season_id`, `round`, `match_date`, `home_team_id`, `away_team_id`, `home_score`, `away_score` y `referee_id`. |
| `referees` | 26 | `referee_id` | Árbitros principales de la Liga 1 (`name`, `slug`, `country`, `total_games_sofa`, `total_yellows_sofa`, `total_reds_sofa`). |

### 2. Eventos Espaciales (Coordenadas Opta/Sofascore 0–100; `419,411` acciones geolocalizadas)

| Tabla | Registros | Clave Primaria | Descripción y Columnas Principales |
| :--- | ---: | :--- | :--- |
| `player_passes` | 231,450 | `id` | Eventos de pase con coordenadas de origen (`x_start`, `y_start`), destino (`x_end`, `y_end`), indicador de precisión (`is_successful`) y calificadores verificados de migración `032` (`event_action_type`, `is_key_pass`, `is_assist`, `is_long_ball`). |
| `player_ball_carries` | 100,322 | `id` | Conducciones inferidas espacialmente (`x_start`, `y_start`, `x_end`, `y_end`, `distance_m`, `prog_distance_m`). |
| `player_defensive_actions` | 56,071 | `id` | Intervenciones defensivas geolocalizadas (`x`, `y`, `end_x`, `end_y`) clasificadas por `action_type` (`ball-recovery`, `tackle`, `interception`, `clearance`, `foul`, `challenge`). |
| `player_shots` | 23,730 | `shot_id` | Tiros en partidos finalizados con coordenadas de origen (`coord_x`, `coord_y`), proyección en portería (`goal_mouth_x`, `goal_mouth_y`, `goal_mouth_z`, `goal_mouth_location`), geometría (`distance_m`, `angle_rad`) y contexto (`shot_type`, `situation`, `body_part`, `is_home`). |
| `player_shots_xg` | 23,730 | `shot_id` | Probabilidades Expected Goals (`calculated_xg`) vinculadas 1:1 con `player_shots`, unificadas bajo `model_version = 'v1.1-pipeline'` (`xg_model_pipeline.pkl`, `0.79` en penales y `0.0` en autogoles; calibración acumulada `2,486.06` xG vs. `2,495` goles) y `calculated_at`. |
| `player_dribbles` | 7,838 | `id` | Regates intentados con coordenadas (`x`, `y`) y resultado (`is_successful`). |
| `player_heatmaps` | 503 | `(player_id, season_id)` | Distribuciones de ocupación espacial serializadas en JSON (`heatmap_json`). |

### 3. Agregados Estadísticos, Percentiles, Expected Threat (`xT`) e Incidentes

| Tabla | Registros | Clave Primaria | Descripción y Columnas Principales |
| :--- | ---: | :--- | :--- |
| `player_match_stats` | 12,188 | `id` | Rendimiento individual por partido (`minutes_played`, `was_substitute`, `position`, `sofascore_rating`, `goals`, `assists`, `expected_goals`, pases, duelos, acciones defensivas y disciplina). |
| `player_season_stats` | 503 | `player_id` | Totales acumulados de temporada en métricas ofensivas, creativas, de pase, defensivas y de portería (incluyendo perfil `xGOT` de arqueros). |
| `player_season_percentiles` | 503 | `player_id` | Percentiles (0–100) calculados dentro del grupo posicional general (`Goalkeeper`, `Defender`, `Midfielder`, `Forward`) sobre cohorte calificada (`>= 450` minutos). |
| `player_season_role_percentiles` | 503 | `player_id` | Percentiles (0–100) calculados dentro del rol táctico específico (incluye radar de 10 métricas para arqueros) sobre cohorte calificada (`MIN_QUALIFIED_MINUTES = 450`) con tamaño de cohorte (`cohort_size`). |
| `player_tournament_stats` | 867 | `(player_id, season_id, tournament)` | Estadísticas individuales desagregadas por torneo (`Apertura` / `Clausura`). |
| `player_tournament_percentiles` | 867 | `(player_id, season_id, tournament)` | Percentiles posicionales por torneo (`Apertura` / `Clausura`). |
| `player_tournament_role_percentiles` | 867 | `(player_id, season_id, tournament)` | Percentiles por rol táctico desagregados por torneo (`Apertura` / `Clausura`). |
| `xt_grid_cells` | 96 | `(season_id, model_version, col_idx, row_idx)` | Grilla espacial `12×8` del modelo de Expected Threat (`model_version = 'v1.1-xt'`) con valor de amenaza por celda. |
| `player_match_xt` | 9,451 | `(match_id, player_id)` | Producción de Expected Threat (`xT` de pase, conducción y total) por jugador y partido. |
| `player_season_xt` | 511 | `(player_id, season_id)` | Acumulados de temporada de Expected Threat (`xT`) y métricas por 90 minutos. |
| `player_tournament_xt` | 878 | `(player_id, season_id, tournament)` | Acumulados de Expected Threat (`xT`) segmentados por torneo (`Apertura` / `Clausura`). |
| `player_role_groups` | 893 | `player_id` | Tabla materializada (migración `027`) con la clasificación de rol táctico principal de cada jugador derivada de `player_role_groups_v`. |
| `player_tournament_role_groups` | 867 | `(player_id, season_id, tournament)` | Tabla materializada (migración `031`) con la clasificación de rol táctico principal por torneo (`Apertura` / `Clausura`) derivada de `player_tournament_role_groups_v`. |
| `role_metric_quality` | 226 | `(role_group, metric)` | Diagnóstico de calidad estadística por rol y métrica (`cohort_size`, `zero_share`, `tie_share`, `low_confidence`). |
| `position_role_map` | 33 | `(code, position_group)` | Diccionario de mapeo entre códigos posicionales de partido (`CB`, `LB`, `CDM`, `CAM`, etc.) y roles tácticos. |
| `team_match_metrics` | 612 | `id` | 34+ métricas tácticas por club y partido (temporada 2026 completa: 306 partidos × 2 equipos), incluyendo `ppda`, `field_tilt_pct`, `deep_completions`, `box_entries`, `progressive_passes`, `xg`, `set_piece_xg`, `xT`, altura media de bloque y fricción disciplinaria. |
| `match_period_stats` | 1,836 | `(match_id, team_id, period)` | Estadísticas colectivas por tramo (`ALL`, `1ST`, `2ND`): posesión, córners, faltas, tarjetas, tiros, pases y duelos. |
| `flashscore_match_team_stats` | 1,814 | `id` | Bloques de estadísticas detalladas de equipo por periodo (`1T`, `2T`, `ALL`) sincronizados desde Flashscore (`xg`, `xgot`, `xa`, `big_chances`, `touches_in_box`, `saves`, `goals_prevented`). |
| `match_goal_incidents` | 869 | `id` | Cronología de goles con `minute`, `period`, `incident_type` e indicador de origen en córner (`is_corner_origin`). |
| `match_card_incidents` | 746 | `id` | Tarjetas amarillas, segundas amarillas y rojas con minuto exacto (`minute`, `extra_minute`), motivo (`reason`) y jugador involucrado. |
| `match_substitution_incidents` | 1,417 | `id` | Sustituciones por partido (`player_in_id`, `player_out_id`, `minute`, `extra_minute`, `is_injury`). |

### 4. Vistas SQL y Tablas de Control

| Objeto | Tipo | Registros | Descripción |
| :--- | :---: | ---: | :--- |
| `player_role_groups_v` | `VIEW` | 893 | Vista fuente que calcula el rol táctico principal de cada jugador según minutos por posición y huella espacial (materializada en `player_role_groups`). |
| `player_tournament_role_groups_v` | `VIEW` | 867 | Vista fuente que calcula el rol táctico principal de cada jugador segmentado por torneo (`Apertura` / `Clausura`; materializada en `player_tournament_role_groups`, migración `031`). |
| `schema_version` | `TABLE` | 32 | Control secuencial de migraciones SQL aplicadas (`001` a `032`). |
| `scrape_log` | `TABLE` | 19,516 | Bitácora de auditoría y caché de peticiones de ingesta (`resource_type`, `resource_key`, `status`, `scraped_at`). |
| `player_market_values` | `TABLE` | 0 | Esquema reservado para valores de mercado de Transfermarkt. |

> **Saneamiento de esquema (migración `030`)**: se retiraron la tabla legada `player_heatmap` (sustituida por `player_heatmaps`), `transfer_history` y las vistas auxiliares obsoletas (`vw_team_metrics`, `vw_fuerza_ataque_xg90`), incorporando además los índices faltantes hasta alcanzar `46` índices explícitos.
