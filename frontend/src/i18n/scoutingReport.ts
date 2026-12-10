import { useState, useCallback } from 'react';

export type ScoutingLang = 'es' | 'en';

const STORAGE_KEY = 'scouting_lang';

export interface MetricTranslation {
  short: string;
  long: string;
  radarSplit: [string, string | null];
}

export interface ScoutingTranslations {
  headerTitle: string;
  config: {
    dataConfigTitle: string;
    minAge: string;
    maxAge: string;
    leaguesLabel: string;
    tournamentApertura: string;
    tournamentClausura: string;
    excludeTeamsLabel: (excluded: number, total: number) => string;
    excludedStatus: (n: number) => string;
    filterClubsTitle: (n: number, total: number) => string;
    all: string;
    none: string;
    apply: string;
    filterTeamPlaceholder: string;
    selectedCount: (n: number, total: number) => string;
    benchmarkTitle: string;
    vsAllTeams: string;
    vsOwnTeam: string;
    vsTargetTier: string;
    targetTierLabel: string;
    targetGroups: {
      top6: string;
      lima: string;
      altitude: string;
      provincial: string;
    };
    metricsSectionTitle: string;
    resetPreset: (roleLabel?: string | null) => string;
    resetPresetTitle: (roleLabel?: string | null) => string;
    xAxis: string;
    yAxis: string;
    beeswarm: (idx: 1 | 2 | 3) => string;
    positionPlayerSlicesTitle: string;
    positionGroupLabel: string;
    positionGroups: Record<string, string>;
    playerLabel: string;
    loading: string;
    searchPlayerPlaceholder: string;
    searching: string;
    noPlayersFound: string;
    unknownPosition: string;
    radarSlicesLabel: (active: number, total: number) => string;
    slicesSelected: (n: number) => string;
    toggleSlices: string;
    allSlices: string;
    noneSlices: string;
  };
  floor1: {
    position: string;
    age: string;
    minutes: string;
    country: string;
    shirtNumber: string;
    league: string;
    roles: Record<string, string>;
    countries: Record<string, string>;
    cohortAbbr: Record<string, string>;
    cohortPlural: Record<string, string>;
    playersPlural: string;
    lowConfidenceTooltip: string;
    invertedMetricNote: string;
    radarCategories: Record<string, string>;
    top10Suffix: string;
    loadingRankings: string;
    noRankingsFound: string;
    timeInPositionTitle: string;
    minutesAcrossPositions: (mins: string, count: number) => string;
    noPositionalData: string;
    posAbbr: Record<string, string>;
    gkProfileTitle: string;
    gkMinutesVsCohort: (mins: string, count: number) => string;
    gkNoProfileData: string;
    gkPillarShotStopping: string;
    gkPillarCommandAerial: string;
    gkPillarDistribution: string;
    gkPillarSweeping: string;
    gkInsideBox: string;
    gkOutsideBox: string;
    gkSavesShort: string;
    gkGcShort: string;
    gkErrorsLine: (shotErrors: number, goalErrors: number) => string;
    gkClubMinutesTitle: string;
    gkActionZonesTitle: string;
    gkMinutesAndActions: (mins: string, actions: number) => string;
    gkAvgDistanceLabel: (meters: string) => string;
    gkNoActionZonesData: string;
    gkPillarsTitle: string;
    gkPositionHeatmapTitle: string;
    gkMinutesSinglePosition: (mins: string) => string;
  };
  floor2: {
    mostSimilarTo: (name: string) => string;
    closestSubtitle: (pos: string, count: number, similarCount?: number) => string;
    sharedMetricsTooltip: (shared: number) => string;
    noSimilarFound: string;
    shotsTitle: string;
    shotsSubtitle: (shots: number, goals: number, xg: string) => string;
    goal: string;
    noGoal: string;
    chancesTitle: string;
    chancesSubtitle: (big: number | null, chances: number | null, assists: number | null) => string;
    openPlay: string;
    cross: string;
    setPlay: string;
    assist: string;
    keyPass: string;
    chanceTypes: Record<string, string>;
    chanceDestinations: Record<'Box' | 'Final 3rd', string>;
    takeOnsTitle: string;
    takeOnsSubtitle: (succ: number, total: number, pct: number | null) => string;
    successful: string;
    unsuccessful: string;
    takeOnFallback: string;
    passStartsTitle: string;
    openPlayPasses: (n: number) => string;
    passEndingsTitle: string;
    openPlayPassEndpoints: (n: number) => string;
    heatmapTitle: string;
    openPlayActions: (n: number) => string;
    gkShotsFacedTitle: string;
    gkShotsFacedSubtitle: (sot: number, saved: number, gc: number, xg: string) => string;
    gkSavedLabel: string;
    gkGoalLabel: string;
    gkNoShotsFaced: string;
    gkGoalMouthTitle: string;
    gkGoalMouthSubtitle: (savePct: string, vsXg: string) => string;
    gkNoGoalMouthData: string;
    gkSweeperTitle: string;
    gkSweeperSubtitle: (totalFiltered: number, sweeperCount: number, sweeperP90: number | null) => string;
    gkBoxControlLegend: string;
    gkSweeperLegend: string;
    gkDefensiveActionFallback: string;
    gkNoSweeperData: string;
    gkPassingTitle: string;
    gkPassingSubtitle: (total: number, accuracyPct: number | null) => string;
    gkPassAccurateLegend: string;
    gkPassInaccurateLegend: string;
    gkNoPassesData: string;
  };
  floor3: {
    ageLabel: string;
    minLabel: string;
    playerFallback: string;
    defendingTitle: string;
    defendingSubtitle: (total: number, tackles: number, rec: number, aerial: number | null) => string;
    gkDefendingTitle: string;
    gkDefendingSubtitle: (total: number, rec: number, aerial: number | null) => string;
    noDefendingData: string;
  };
  export: {
    downloadPng: string;
    generatingPng: string;
    downloadPdf: string;
    generatingPdf: string;
    pngError: string;
    pdfError: string;
  };
  metrics: Record<string, MetricTranslation>;
  matchSheet01: MatchSheet01Translations;
  matchSheet03: MatchSheet03Translations;
}

export interface MatchSheet03Translations {
  friezeLeft: string;
  friezeRight: string;
  title: string;
  subtitle: string;
  venue: {
    stadium: string;
    altitude: string;
    surface: string;
    referee: string;
    smallSample: string;
    unavailable: string;
  };
  gameState: {
    title: string;
    regulationTime: string;
    lead: string;
    draw: string;
    trail: string;
    noGoals: string;
  };
  halves: {
    title: string;
    firstHalf: string;
    secondHalf: string;
    xg: string;
    goals: string;
    corners: string;
    fouls: string;
    yellowCards: string;
    possession: string;
    shots: string;
    shotsTotal: string;
    shotsOnTarget: string;
  };
  attackChannels: {
    title: string;
    subtitle: string;
    left: string;
    center: string;
    right: string;
  };
  shotTypology: {
    title: string;
    openPlay: string;
    setPiece: string;
    counterAttack: string;
    penalty: string;
    other: string;
    total: string;
  };
}

export interface MatchSheet01Translations {
  friezeLeft: string;
  friezeRight: string;
  title: string;
  subtitle: (tournament: string, round: number | null, dateStr: string) => string;
  conceptualSubtitle: string;
  months: string[];
  kpis: {
    xg: { label: string; sublabel: string };
    xgot: { label: string; sublabel: string };
    shots: { label: string; sublabel: string };
    onTarget: { label: string; sublabel: string };
  };
  module01: {
    number: string;
    title: string;
    subtitle: string;
    editorialTitle: string;
    editorialSubtitle: string;
    xAxisLabel: string;
    yAxisLabel: string;
    stoppageSuffix: string;
    axisNote: string;
    empty: string;
    ownGoalTag: string;
    penTag: string;
  };
  module02: {
    number: string;
    title: string;
    subtitle: string;
    scaleNote: string;
    empty: string;
    fieldTiltLabel: string;
    deepCompletionsLabel: string;
    metrics: {
      goals: string;
      xgPerShot: string;
      bigChances: string;
      boxEntries: string;
      fieldTilt: string;
      deepCompletions: string;
    };
  };
  module0304: {
    homeNumber: string;
    awayNumber: string;
    shotMapTitle: (teamName: string) => string;
    shotMapSubtitle: string;
    attacksRight: string;
    densityLabel: string;
    densityUnavailable: string;
    legendGoal: string;
    legendSaved: string;
    legendBlocked: string;
    legendOffTarget: string;
    legendOwnHalf: string;
    legendSize: string;
    emptyShots: string;
  };
  module05: {
    number: string;
    title: string;
    subtitle: string;
    yAxisLabel: string;
    stops: {
      created: string;
      onFrame: string;
      struck: string;
      scored: string;
    };
    editorialStops: {
      created: string;
      onFrame: string;
      struck: string;
      scored: string;
    };
    xgotMissingNote: string;
    ownGoalNote: (n: number) => string;
    empty: string;
  };
  module06: {
    number: string;
    title: string;
    subtitle: string;
    xAxisLabel: string;
    tieOffsetNote: string;
    categories: {
      goals: string;
      saved: string;
      blocked: string;
      offTarget: string;
    };
    woodworkBadge: (n: number) => string;
    empty: string;
  };
  footer: {
    dataSource: string;
    copyright: string;
    exportButton: string;
    exportingButton: string;
    selectMatchPrompt: string;
    loadingSheet: string;
    errorTitle: string;
    retryButton: string;
    noData: string;
    modelEstimates: string;
  };
}

export const TRANSLATIONS: Record<ScoutingLang, ScoutingTranslations> = {
  es: {
    headerTitle: 'Plantilla Interactiva de Informe de Scouting',
    config: {
      dataConfigTitle: 'Configuración de Datos',
      minAge: 'Edad mín.:',
      maxAge: 'Edad máx.:',
      leaguesLabel: 'Ligas (filtrar universo de jugadores)',
      tournamentApertura: 'Torneo Apertura',
      tournamentClausura: 'Torneo Clausura',
      excludeTeamsLabel: (excluded, total) => `Equipos a excluir (${excluded}/${total})`,
      excludedStatus: (n) =>
        n > 0 ? `${n} ${n === 1 ? 'equipo excluido' : 'equipos excluidos'}` : 'Sin equipos excluidos',
      filterClubsTitle: (n, total) => `Filtrar Clubes (${n}/${total})`,
      all: 'Todos',
      none: 'Ninguno',
      apply: 'Aplicar',
      filterTeamPlaceholder: 'filtrar nombre de club...',
      selectedCount: (n, total) => `${n} de ${total} seleccionados`,
      benchmarkTitle: 'Modo de Comparación y Grupo Objetivo',
      vsAllTeams: 'vs todos los equipos',
      vsOwnTeam: 'vs propio club',
      vsTargetTier: 'vs nivel objetivo →',
      targetTierLabel: 'Nivel / grupo objetivo',
      targetGroups: {
        top6: "Top 6 Clubes (Candidatos: 'U', Alianza, Cristal, Melgar, Cusco, Cienciano)",
        lima: "Clubes de Lima (Alianza, 'U', Cristal, Sport Boys)",
        altitude: 'Clubes de Altura (Sierra: Melgar, Cienciano, Cusco, ADT, Huancayo)',
        provincial: 'Clubes de Provincia (Fuera de Lima)',
      },
      metricsSectionTitle: 'Métricas de Dispersión y Distribuciones Beeswarm',
      resetPreset: (roleLabel) => `Restablecer preset${roleLabel ? ` (${roleLabel})` : ''}`,
      resetPresetTitle: (roleLabel) =>
        roleLabel ? `Restablecer métricas sugeridas para ${roleLabel}` : 'Restablecer métricas por defecto',
      xAxis: 'Eje X',
      yAxis: 'Eje Y',
      beeswarm: (idx) => `Distribución ${idx}`,
      positionPlayerSlicesTitle: 'Posición, Jugador y Métricas del Radar',
      positionGroupLabel: 'Grupo de posición',
      positionGroups: {
        'All Positions': 'Todas las posiciones',
        Defender: 'Defensa',
        Midfielder: 'Mediocampista',
        Forward: 'Delantero',
        Goalkeeper: 'Arquero',
      },
      playerLabel: 'Jugador',
      loading: 'Cargando...',
      searchPlayerPlaceholder: 'Buscar nombre de jugador...',
      searching: 'Buscando...',
      noPlayersFound: 'No se encontraron jugadores',
      unknownPosition: 'Desconocido',
      radarSlicesLabel: (active, total) => `Métricas del radar (${active}/${total})`,
      slicesSelected: (n) => `${n} ${n === 1 ? 'métrica activa' : 'métricas activas'}`,
      toggleSlices: 'Alternar Métricas',
      allSlices: 'Todas',
      noneSlices: 'Ninguna',
    },
    floor1: {
      position: 'Posición',
      age: 'Edad',
      minutes: 'Minutos',
      country: 'País',
      shirtNumber: 'Dorsal',
      league: 'Liga',
      roles: {
        'Full Back': 'Lateral',
        'Centre Back': 'Defensa Central',
        'Defensive Mid': 'Med. Defensivo',
        'Defensive Midfielder': 'Med. Defensivo',
        'Central Mid': 'Mediocentro',
        'Central Midfielder': 'Mediocentro',
        'Attacking Mid': 'Mediapunta',
        'Attacking Midfielder': 'Mediapunta',
        'Winger': 'Extremo',
        Striker: 'Delantero',
        Defender: 'Defensa',
        Midfielder: 'Mediocampista',
        Forward: 'Delantero',
        Goalkeeper: 'Arquero',
      },
      countries: {
        peru: 'Perú',
        argentina: 'Argentina',
        uruguay: 'Uruguay',
        brazil: 'Brasil',
        colombia: 'Colombia',
        chile: 'Chile',
        ecuador: 'Ecuador',
        paraguay: 'Paraguay',
        venezuela: 'Venezuela',
        bolivia: 'Bolivia',
        spain: 'España',
        mexico: 'México',
        'united states': 'Estados Unidos',
        usa: 'Estados Unidos',
        panama: 'Panamá',
        senegal: 'Senegal',
        palestine: 'Palestina',
      },
      cohortAbbr: {
        'Full Back': 'Laterales',
        'Centre Back': 'Defensas Centrales',
        'Defensive Mid': 'Mediocentros Defensivos',
        'Central Mid': 'Mediocentros',
        'Attacking Mid': 'Mediocentros Ofensivos',
        'Winger': 'Extremos',
        'Striker': 'Delanteros',
        'Goalkeeper': 'Arqueros',
      },
      cohortPlural: {
        Defender: 'Defensas',
        D: 'Defensas',
        Midfielder: 'Mediocampistas',
        M: 'Mediocampistas',
        Forward: 'Delanteros',
        F: 'Delanteros',
        Goalkeeper: 'Arqueros',
        G: 'Arqueros',
      },
      playersPlural: 'Jugadores',
      lowConfidenceTooltip: 'Cohorte pequeño o muchos ceros: percentil poco estable',
      invertedMetricNote: 'Métrica invertida: menos goles encajados /90 = mayor percentil',
      radarCategories: {
        Attacking: 'Ataque',
        Passing: 'Pase y Creación',
        Defending: 'Defensa',
        ShotStopping: 'Bajo Palos',
        SweepingAerial: 'Área / Juego Aéreo',
        Distribution: 'Juego con los Pies',
      },
      top10Suffix: 'Top 10',
      loadingRankings: 'Cargando ranking...',
      noRankingsFound: 'Sin datos de ranking.',
      timeInPositionTitle: 'Minutos por Posición',
      minutesAcrossPositions: (mins, count) =>
        `${mins} minutos en ${count} ${count === 1 ? 'posición' : 'posiciones'}`,
      noPositionalData: 'Sin datos posicionales disponibles.',
      posAbbr: {
        GK: 'POR',
        G: 'POR',
        LB: 'LI',
        LCB: 'DFC-I',
        CB: 'DFC',
        CD: 'DFC',
        D: 'DFC',
        RCB: 'DFC-D',
        RB: 'LD',
        LWB: 'CI',
        RWB: 'CD',
        LDM: 'MCD-I',
        LCDM: 'MCD-I',
        CDM: 'MCD',
        DM: 'MCD',
        RDM: 'MCD-D',
        RCDM: 'MCD-D',
        LM: 'MI',
        LWM: 'MI',
        LCM: 'MC-I',
        CM: 'MC',
        M: 'MC',
        RCM: 'MC-D',
        RM: 'MD',
        RWM: 'MD',
        LAM: 'MCO-I',
        LCAM: 'MCO-I',
        CAM: 'MCO',
        AM: 'MCO',
        RAM: 'MCO-D',
        RCAM: 'MCO-D',
        LW: 'EI',
        SS: 'MP',
        LS: 'DC-I',
        CF: 'DC',
        ST: 'DC',
        F: 'DC',
        RS: 'DC-D',
        RW: 'ED',
      },
      gkProfileTitle: 'Perfil de Portero',
      gkMinutesVsCohort: (mins, count) => `${mins} minutos · vs ${count} porteros`,
      gkNoProfileData: 'Sin perfil de portero disponible',
      gkPillarShotStopping: 'Bajo Palos',
      gkPillarCommandAerial: 'Dominio Aéreo',
      gkPillarDistribution: 'Distribución',
      gkPillarSweeping: 'Juego Líbero',
      gkInsideBox: 'Dentro del Área',
      gkOutsideBox: 'Fuera del Área',
      gkSavesShort: 'ataj.',
      gkGcShort: 'GE',
      gkErrorsLine: (shotErrors, goalErrors) => `Errores → Tiro: ${shotErrors} · Gol: ${goalErrors}`,
      gkClubMinutesTitle: 'Cuota de Minutos (Club)',
      gkActionZonesTitle: 'Zonas de Acción',
      gkMinutesAndActions: (mins, actions) => `${mins} minutos · ${actions.toLocaleString()} acciones`,
      gkAvgDistanceLabel: (meters) => `Media ${meters}m`,
      gkNoActionZonesData: 'Sin acciones defensivas registradas',
      gkPillarsTitle: 'Pilares del Portero',
      gkPositionHeatmapTitle: 'Posición y Mapa de Calor',
      gkMinutesSinglePosition: (mins) => `${mins} minutos · 1 posición`,
    },
    floor2: {
      mostSimilarTo: (name) => `Más similares a ${name}`,
      closestSubtitle: (pos, count, similarCount = 10) => `${similarCount} más cercanos en ${pos} · ${count} métricas`,
      sharedMetricsTooltip: (shared) => `${shared} métricas compartidas`,
      noSimilarFound: 'No se encontraron jugadores similares.',
      shotsTitle: 'Tiros',
      shotsSubtitle: (shots, goals, xg) => `${shots} Tiros · ${goals} Goles · ${xg} xG`,
      goal: 'Gol',
      noGoal: 'Sin gol',
      chancesTitle: 'Ocasiones',
      chancesSubtitle: (big, chances, assists) => {
        const fmt = (v: number | null) => (typeof v === 'number' && Number.isFinite(v) ? String(v) : '—');
        return `${fmt(big)} Claras · ${fmt(chances)} Ocasiones · ${fmt(assists)} Asist.`;
      },
      openPlay: 'J. Abierto',
      cross: 'Centro',
      setPlay: 'B. Parado',
      assist: 'Asistencia',
      keyPass: 'Pase clave',
      chanceTypes: {
        'Open Play': 'J. Abierto',
        Cross: 'Centro',
        'Set Play': 'B. Parado',
        'ball-touch': 'Toque / desvío',
        miss: 'Desvío / remate',
      },
      chanceDestinations: {
        Box: 'Al área',
        'Final 3rd': 'Último tercio',
      },
      takeOnsTitle: 'Regates',
      takeOnsSubtitle: (succ, total, pct) =>
        `${succ}/${total} exitosos · ${typeof pct === 'number' && Number.isFinite(pct) ? `${pct}%` : '—'}`,
      successful: 'Exitoso',
      unsuccessful: 'Fallido',
      takeOnFallback: 'Regate',
      passStartsTitle: 'Inicio de Pases',
      openPlayPasses: (n) => `${n} Pases totales`,
      passEndingsTitle: 'Destino de Pases',
      openPlayPassEndpoints: (n) => `${n} Destinos de pase`,
      heatmapTitle: 'Mapa de Calor',
      openPlayActions: (n) => `${n} Acciones totales`,
      gkShotsFacedTitle: 'Remates Recibidos',
      gkShotsFacedSubtitle: (sot, saved, gc, xg) =>
        `${sot} Al Arco · ${saved} Ataj. · ${gc} GC · ${xg} xG`,
      gkSavedLabel: 'Atajado',
      gkGoalLabel: 'Gol',
      gkNoShotsFaced: 'Sin remates recibidos',
      gkGoalMouthTitle: 'Mapa de Portería',
      gkGoalMouthSubtitle: (savePct, vsXg) => `${savePct} Atajadas · ${vsXg} vs xG`,
      gkNoGoalMouthData: 'Sin remates al arco',
      gkSweeperTitle: 'Líbero y Área',
      gkSweeperSubtitle: (totalFiltered, sweeperCount, sweeperP90) =>
        typeof sweeperP90 === 'number' && Number.isFinite(sweeperP90)
          ? `${totalFiltered} fuera área chica · ${sweeperCount} líbero (${sweeperP90.toFixed(2)}/90)`
          : `${totalFiltered} fuera área chica · ${sweeperCount} líbero · —`,
      gkBoxControlLegend: 'Control de área',
      gkSweeperLegend: 'Líbero',
      gkDefensiveActionFallback: 'acción defensiva',
      gkNoSweeperData: 'Sin acciones fuera del área chica',
      gkPassingTitle: 'Pases largos',
      gkPassingSubtitle: (total, accuracyPct) =>
        typeof accuracyPct === 'number' && Number.isFinite(accuracyPct)
          ? `${total} pases largos · ${accuracyPct.toFixed(1)}% precisión`
          : `${total} pases largos · —`,
      gkPassAccurateLegend: 'Preciso',
      gkPassInaccurateLegend: 'Fallado',
      gkNoPassesData: 'Sin pases largos registrados',
    },
    floor3: {
      ageLabel: 'Edad',
      minLabel: 'Min',
      playerFallback: 'Jugador',
      defendingTitle: 'Acciones Defensivas',
      defendingSubtitle: (total, tackles, rec, aerial) => {
        const aerialStr = typeof aerial === 'number' && Number.isFinite(aerial) ? String(aerial) : '—';
        return `${total} tot. · ${tackles} Entr. · ${rec} Rec. · ${aerialStr} Aér. (mapa /90)`;
      },
      gkDefendingTitle: 'Recuperaciones y Aéreo',
      gkDefendingSubtitle: (total, rec, aerial) => {
        const aerialStr = typeof aerial === 'number' && Number.isFinite(aerial) ? String(aerial) : '—';
        return `${total} tot. · ${rec} Recup. · ${aerialStr} Aéreos (mapa /90)`;
      },
      noDefendingData: 'Sin acciones defensivas registradas',
    },
    export: {
      downloadPng: 'Descargar PNG',
      generatingPng: 'Generando PNG...',
      downloadPdf: 'Descargar PDF',
      generatingPdf: 'Generando PDF...',
      pngError: 'No se pudo generar la exportación PNG. Inténtalo de nuevo.',
      pdfError: 'No se pudo generar la exportación PDF. Inténtalo de nuevo.',
    },
    metrics: {
      goals: {
        short: 'Goles /90',
        long: 'Goles /90',
        radarSplit: ['Goles', '/90'],
      },
      expected_goals: {
        short: 'xG /90',
        long: 'Goles Esperados (xG) /90',
        radarSplit: ['Goles esp.', '(xG) /90'],
      },
      total_shots: {
        short: 'Tiros /90',
        long: 'Tiros Totales /90',
        radarSplit: ['Tiros', 'Totales /90'],
      },
      shots_on_target: {
        short: 'Tiros Puerta /90',
        long: 'Tiros a Puerta /90',
        radarSplit: ['Tiros a', 'Puerta /90'],
      },
      goal_conversion_percentage: {
        short: 'Conversión %',
        long: 'Conversión de Gol %',
        radarSplit: ['Conversión', 'de Gol %'],
      },
      big_chances_missed: {
        short: 'Ocas. Fall. /90',
        long: 'Ocasiones Claras Falladas /90',
        radarSplit: ['Ocasiones', 'Fall. /90'],
      },
      assists: {
        short: 'Asistencias /90',
        long: 'Asistencias /90',
        radarSplit: ['Asistencias', '/90'],
      },
      key_passes: {
        short: 'Pases Clave /90',
        long: 'Pases Clave /90',
        radarSplit: ['Pases', 'Clave /90'],
      },
      big_chances_created: {
        short: 'Ocas. Cread. /90',
        long: 'Ocasiones Claras Creadas /90',
        radarSplit: ['Ocasiones', 'Cread. /90'],
      },
      accurate_passes_percentage: {
        short: 'Precisión Pases %',
        long: 'Precisión de Pases %',
        radarSplit: ['Precisión', 'Pases %'],
      },
      accurate_final_third_passes: {
        short: 'Pases Últ. 3ro /90',
        long: 'Pases en Último Tercio /90',
        radarSplit: ['Pases Últ.', 'Tercio /90'],
      },
      accurate_crosses: {
        short: 'Centros Prec. /90',
        long: 'Centros Precisos /90',
        radarSplit: ['Centros', 'Prec. /90'],
      },
      successful_dribbles: {
        short: 'Regates /90',
        long: 'Regates Completados /90',
        radarSplit: ['Regates', '/90'],
      },
      successful_dribbles_percentage: {
        short: 'Éxito Regates %',
        long: 'Éxito en Regates %',
        radarSplit: ['Éxito', 'Regates %'],
      },
      ground_duels_won_percentage: {
        short: 'Duelos Suelo %',
        long: 'Duelos en Suelo %',
        radarSplit: ['Duelos', 'Suelo %'],
      },
      aerial_duels_won: {
        short: 'Duelos Aéreos /90',
        long: 'Duelos Aéreos Ganados /90',
        radarSplit: ['Duelos', 'Aéreos /90'],
      },
      tackles: {
        short: 'Entradas /90',
        long: 'Entradas /90',
        radarSplit: ['Entradas', '/90'],
      },
      interceptions: {
        short: 'Intercep. /90',
        long: 'Intercepciones /90',
        radarSplit: ['Intercep.', '/90'],
      },
      clearances: {
        short: 'Despejes /90',
        long: 'Despejes /90',
        radarSplit: ['Despejes', '/90'],
      },
      saves: {
        short: 'Atajadas /90',
        long: 'Atajadas por 90 min',
        radarSplit: ['Atajadas', '/90'],
      },
      save_pct: {
        short: '% Atajadas',
        long: 'Porcentaje de Atajadas (%)',
        radarSplit: ['%', 'Atajadas'],
      },
      goals_conceded_p90: {
        short: 'Goles Enc. /90',
        long: 'Goles Encajados /90 (invertido)',
        radarSplit: ['Goles Enc.', '/90'],
      },
      xgot_faced_p90: {
        short: 'xGOT Rec. /90',
        long: 'xGOT Recibido /90',
        radarSplit: ['xGOT Rec.', '/90'],
      },
      goals_prevented_p90: {
        short: 'Goles Evit. /90',
        long: 'Goles Evitados /90',
        radarSplit: ['Goles Evit.', '/90'],
      },
      clean_sheets_rate: {
        short: 'Vallas Inv. %',
        long: 'Vallas Invictas (%)',
        radarSplit: ['Vallas', 'Invictas %'],
      },
      clean_sheets: {
        short: 'Vallas Invictas',
        long: 'Vallas Invictas',
        radarSplit: ['Vallas', 'Invictas'],
      },
      high_claims: {
        short: 'Centros Atrap. /90',
        long: 'Centros Atrapados por 90 min',
        radarSplit: ['Centros', 'Atrap. /90'],
      },
      successful_runs_out: {
        short: 'Salidas Exit. /90',
        long: 'Salidas Exitosas por 90 min',
        radarSplit: ['Salidas', 'Exit. /90'],
      },
      runs_out: {
        short: 'Salidas /90',
        long: 'Salidas del Arco /90',
        radarSplit: ['Salidas', '/90'],
      },
      punches: {
        short: 'Despejes Puño /90',
        long: 'Despejes de Puño por 90 min',
        radarSplit: ['Despejes', 'Puño /90'],
      },
      accurate_long_balls_percentage: {
        short: 'Balón Largo %',
        long: 'Precisión Balón Largo (%)',
        radarSplit: ['Balón', 'Largo %'],
      },
      xt_total_pos_p90: {
        short: 'xT Total /90',
        long: 'xT Total Positivo por 90 min',
        radarSplit: ['xT Total', '/90'],
      },
      xt_pass_pos_p90: {
        short: 'xT Pases /90',
        long: 'xT Pases Positivo por 90 min',
        radarSplit: ['xT Pases', '/90'],
      },
      xt_carry_pos_p90: {
        short: 'xT Conduc. /90',
        long: 'xT Conducción Positivo por 90 min',
        radarSplit: ['xT Conduc.', '/90'],
      },
    },
    matchSheet01: {
      friezeLeft: 'TACTICAL / MATCH ANALYSIS',
      friezeRight: '01 / 03',
      title: 'Resultado y ocasiones',
      subtitle: (tournament, round, dateStr) =>
        `Liga 1 2026 · Torneo ${tournament}${round ? ` · Fecha ${round}` : ''}${dateStr ? ` · ${dateStr}` : ''}`,
      conceptualSubtitle: 'De dónde vinieron los goles y si la calidad de las ocasiones correspondió al marcador.',
      months: ['Ene', 'Feb', 'Mar', 'Abr', 'May', 'Jun', 'Jul', 'Ago', 'Sep', 'Oct', 'Nov', 'Dic'],
      kpis: {
        xg: { label: 'EXPECTED GOALS', sublabel: '' },
        xgot: { label: 'EXPECTED GOALS ON TARGET', sublabel: '' },
        shots: { label: 'SHOTS', sublabel: '' },
        onTarget: { label: 'ON TARGET', sublabel: '' },
      },
      module01: {
        number: '01',
        title: 'Flujo de xG',
        subtitle: 'Evolución acumulada minuto a minuto',
        editorialTitle: 'Expected goals through the match',
        editorialSubtitle: 'xG acumulado por tiro | cada escalón es un remate | minuto del evento',
        xAxisLabel: 'Minuto de juego',
        yAxisLabel: 'xG acumulado',
        stoppageSuffix: 'añadido',
        axisNote: "Eje X: 0' a 90'+ (añadido y goles en descuento escalonados cronológicamente)",
        empty: 'Sin flujo de xG registrado para este encuentro',
        ownGoalTag: 'AG',
        penTag: 'PEN',
      },
      module02: {
        number: '02',
        title: 'Chance balance',
        subtitle: 'Two bars per metric; shared scale within each row; — = unavailable',
        scaleNote: 'Escala normalizada por fila · Local (sólido) vs Visitante (tramado)',
        empty: 'Sin métricas de balance disponibles',
        fieldTiltLabel: 'Field tilt',
        deepCompletionsLabel: 'Deep completions',
        metrics: {
          goals: 'Goals',
          xgPerShot: 'xG per shot',
          bigChances: 'Big chances',
          boxEntries: 'Box entries',
          fieldTilt: 'Field tilt',
          deepCompletions: 'Deep completions',
        },
      },
      module0304: {
        homeNumber: '03',
        awayNumber: '04',
        shotMapTitle: (teamName) => `${teamName} · tiros`,
        shotMapSubtitle: 'Área de punto = xG del tiro; estrellas = goles; sombreado = densidad de toques | ataca →',
        attacksRight: 'Ataca →',
        densityLabel: 'Densidad: acciones con balón en campo rival (6×5)',
        densityUnavailable: 'Densidad espacial no disponible',
        legendGoal: '★ Gol',
        legendSaved: 'Atajado',
        legendBlocked: 'Bloqueado',
        legendOffTarget: 'Fuera / Poste',
        legendOwnHalf: "Borde punteado: tiro desde campo propio (anclado en x'=50)",
        legendSize: 'Radio ∝ √(xG)',
        emptyShots: 'Sin tiros registrados',
      },
      module05: {
        number: '05',
        title: 'De la ocasión al gol',
        subtitle: 'Pre-shot xG, the share that reached the frame, its post-shot value, and goals',
        yAxisLabel: 'Goles esperados / goles',
        stops: {
          created: 'Created',
          onFrame: 'On frame',
          struck: 'Struck',
          scored: 'Scored',
        },
        editorialStops: {
          created: 'Created',
          onFrame: 'On frame',
          struck: 'Struck',
          scored: 'Scored',
        },
        xgotMissingNote: 'Parada Struck (xGOT) sin tramo: partido sin cobertura post-tiro',
        ownGoalNote: (n) => `Incluye ${n} autogol(es) a favor`,
        empty: 'Sin datos de conversión disponibles',
      },
      module06: {
        number: '06',
        title: 'Resultados de los tiros',
        subtitle: 'Recorded outcome counts | both teams use the same shot-count axis',
        xAxisLabel: 'Tiros',
        tieOffsetNote: 'Valores iguales desfasados verticalmente',
        categories: {
          goals: 'Goals',
          saved: 'Saved',
          blocked: 'Blocked',
          offTarget: 'Off target',
        },
        woodworkBadge: (n) => `Postes: ${n}`,
        empty: 'Sin desenlaces de tiro registrados',
      },
      footer: {
        dataSource:
          'Fuentes: SofaScore (coordenadas, xG calculado y eventos espaciales) · Flashscore (xGOT y grandes ocasiones)',
        copyright: 'LIGA 1 PERÚ · UNIDAD DE ANÁLISIS TÁCTICO Y SCOUTING EDITORIAL',
        exportButton: 'Exportar PNG',
        exportingButton: 'Exportando...',
        selectMatchPrompt: 'Selecciona un partido jugado en el selector superior para visualizar la Lámina 01 / 03.',
        loadingSheet: 'Construyendo Lámina 01 / 03 — Resultado y ocasiones...',
        errorTitle: 'Error al consultar el reporte del partido seleccionado',
        retryButton: 'Reintentar',
        noData: 'No se registran datos tácticos para el partido seleccionado.',
        modelEstimates: 'Local model values are estimates',
      },
    },
    matchSheet03: {
      friezeLeft: 'LIGA 1 TE APUESTO · REPORTE DE PARTIDO',
      friezeRight: 'LÁMINA 03 / 03',
      title: 'Match statistics and performance data hub',
      subtitle: 'Consolidación métrica exhaustiva comparando datos de eventos de Sofascore y Flashscore.',
      venue: {
        stadium: 'Estadio',
        altitude: 'm s. n. m.',
        surface: 'Superficie',
        referee: 'Árbitro',
        smallSample: 'muestra pequeña',
        unavailable: '—',
      },
      gameState: {
        title: 'CRONOLOGÍA DE GOLES Y ESTADO DE JUEGO',
        regulationTime: '90 min reglamentarios',
        lead: 'Ventaja',
        draw: 'Empate',
        trail: 'Desventaja',
        noGoals: 'Sin goles en el partido',
      },
      halves: {
        title: 'DESGLOSE POR MITADES (1T / 2T)',
        firstHalf: '1T · PRIMER TIEMPO',
        secondHalf: '2T · SEGUNDO TIEMPO',
        xg: 'xG',
        goals: 'Goles',
        corners: 'Córners',
        fouls: 'Faltas',
        yellowCards: 'Amarillas',
        possession: 'Posesión',
        shots: 'Tiros',
        shotsTotal: 'Tiros Totales',
        shotsOnTarget: 'Tiros a Puerta',
      },
      attackChannels: {
        title: 'CANALES DE ATAQUE',
        subtitle: 'Pases completados en último tercio (x ≥ 66.7)',
        left: 'Banda Izquierda',
        center: 'Pasillo Central',
        right: 'Banda Derecha',
      },
      shotTypology: {
        title: 'TIPOLOGÍA DE REMATES',
        openPlay: 'Jugada abierta',
        setPiece: 'Balón parado',
        counterAttack: 'Contraataque',
        penalty: 'Penalti',
        other: 'Otros',
        total: 'Total remates',
      },
    },
  },
  en: {
    headerTitle: 'Interactive Scouting Report Template',
    config: {
      dataConfigTitle: 'Data Configuration',
      minAge: 'Min age:',
      maxAge: 'Max age:',
      leaguesLabel: "Leagues (filter who's in the pool)",
      tournamentApertura: 'Torneo Apertura',
      tournamentClausura: 'Torneo Clausura',
      excludeTeamsLabel: (excluded, total) => `Teams to exclude (${excluded}/${total})`,
      excludedStatus: (n) =>
        n > 0 ? `${n} ${n === 1 ? 'team' : 'teams'} excluded` : 'No teams excluded',
      filterClubsTitle: (n, total) => `Filter Clubs (${n}/${total})`,
      all: 'All',
      none: 'None',
      apply: 'Apply',
      filterTeamPlaceholder: 'filter team name...',
      selectedCount: (n, total) => `${n} of ${total} selected`,
      benchmarkTitle: 'Benchmark Mode & Target League',
      vsAllTeams: 'vs all teams',
      vsOwnTeam: 'vs own team',
      vsTargetTier: 'vs target tier →',
      targetTierLabel: 'Target tier / group',
      targetGroups: {
        top6: "Top 6 Clubs (Title Contenders: 'U', Alianza, Cristal, Melgar, Cusco, Cienciano)",
        lima: "Lima Powerhouses (Alianza, 'U', Cristal, Sport Boys)",
        altitude: 'Altitude Clubs (Sierra: Melgar, Cienciano, Cusco, ADT, Huancayo)',
        provincial: 'Provincial Clubs (Outside Lima)',
      },
      metricsSectionTitle: 'Metrics for Scatterplot & Beeswarm Distributions',
      resetPreset: (roleLabel) => `Reset preset${roleLabel ? ` (${roleLabel})` : ''}`,
      resetPresetTitle: (roleLabel) =>
        roleLabel ? `Reset suggested metrics for ${roleLabel}` : 'Reset default metrics',
      xAxis: 'X axis',
      yAxis: 'Y axis',
      beeswarm: (idx) => `Beeswarm ${idx}`,
      positionPlayerSlicesTitle: 'Select Position, Player & Slices',
      positionGroupLabel: 'Position group',
      positionGroups: {
        'All Positions': 'All Positions',
        Defender: 'Defender',
        Midfielder: 'Midfielder',
        Forward: 'Forward',
        Goalkeeper: 'Goalkeeper',
      },
      playerLabel: 'Player',
      loading: 'Loading...',
      searchPlayerPlaceholder: 'Search player name...',
      searching: 'Searching...',
      noPlayersFound: 'No players found',
      unknownPosition: 'Unknown',
      radarSlicesLabel: (active, total) => `Radar slices (${active}/${total})`,
      slicesSelected: (n) => `${n} ${n === 1 ? 'slice' : 'slices'} selected`,
      toggleSlices: 'Toggle Slices',
      allSlices: 'All',
      noneSlices: 'None',
    },
    floor1: {
      position: 'Position',
      age: 'Age',
      minutes: 'Minutes',
      country: 'Country',
      shirtNumber: 'Shirt #',
      league: 'League',
      roles: {
        'Full Back': 'Full Back',
        'Centre Back': 'Centre Back',
        'Defensive Mid': 'Defensive Midfielder',
        'Defensive Midfielder': 'Defensive Midfielder',
        'Central Mid': 'Central Midfielder',
        'Central Midfielder': 'Central Midfielder',
        'Attacking Mid': 'Attacking Midfielder',
        'Attacking Midfielder': 'Attacking Midfielder',
        'Winger': 'Winger',
        Striker: 'Striker',
        Defender: 'Defender',
        Midfielder: 'Midfielder',
        Forward: 'Forward',
        Goalkeeper: 'Goalkeeper',
      },
      countries: {
        peru: 'Peru',
        argentina: 'Argentina',
        uruguay: 'Uruguay',
        brazil: 'Brazil',
        colombia: 'Colombia',
        chile: 'Chile',
        ecuador: 'Ecuador',
        paraguay: 'Paraguay',
        venezuela: 'Venezuela',
        bolivia: 'Bolivia',
        spain: 'Spain',
        mexico: 'Mexico',
        'united states': 'United States',
        usa: 'United States',
        panama: 'Panama',
        senegal: 'Senegal',
        palestine: 'Palestine',
      },
      cohortAbbr: {
        'Full Back': 'Full Backs',
        'Centre Back': 'Centre Backs',
        'Defensive Mid': 'Defensive Midfielders',
        'Central Mid': 'Central Midfielders',
        'Attacking Mid': 'Attacking Midfielders',
        'Winger': 'Wingers',
        'Striker': 'Strikers',
        'Goalkeeper': 'Goalkeepers',
      },
      cohortPlural: {
        Defender: 'Defenders',
        D: 'Defenders',
        Midfielder: 'Midfielders',
        M: 'Midfielders',
        Forward: 'Forwards',
        F: 'Forwards',
        Goalkeeper: 'Goalkeepers',
        G: 'Goalkeepers',
      },
      playersPlural: 'Players',
      lowConfidenceTooltip: 'Small cohort or many zeros: unstable percentile',
      invertedMetricNote: 'Inverted metric: fewer goals conceded /90 = higher percentile',
      radarCategories: {
        Attacking: 'Attacking',
        Passing: 'Passing & Creation',
        Defending: 'Defending',
        ShotStopping: 'Shot-Stopping',
        SweepingAerial: 'Sweeping & Aerial',
        Distribution: 'Distribution',
      },
      top10Suffix: 'Top 10',
      loadingRankings: 'Loading rankings...',
      noRankingsFound: 'No rankings found.',
      timeInPositionTitle: 'Time in Position',
      minutesAcrossPositions: (mins, count) =>
        `${mins} minutes across ${count} ${count === 1 ? 'position' : 'positions'}`,
      noPositionalData: 'No positional data available.',
      posAbbr: {
        GK: 'GK',
        G: 'GK',
        LB: 'LB',
        LCB: 'LCB',
        CB: 'CB',
        CD: 'CB',
        D: 'CB',
        RCB: 'RCB',
        RB: 'RB',
        LWB: 'LWB',
        RWB: 'RWB',
        LDM: 'LDM',
        LCDM: 'LCDM',
        CDM: 'CDM',
        DM: 'CDM',
        RDM: 'RDM',
        RCDM: 'RCDM',
        LM: 'LM',
        LWM: 'LWM',
        LCM: 'LCM',
        CM: 'CM',
        M: 'CM',
        RCM: 'RCM',
        RM: 'RM',
        RWM: 'RWM',
        LAM: 'LAM',
        LCAM: 'LCAM',
        CAM: 'CAM',
        AM: 'CAM',
        RAM: 'RAM',
        RCAM: 'RCAM',
        LW: 'LW',
        SS: 'SS',
        LS: 'LS',
        CF: 'ST',
        ST: 'ST',
        F: 'ST',
        RS: 'RS',
        RW: 'RW',
      },
      gkProfileTitle: 'Goalkeeper Profile',
      gkMinutesVsCohort: (mins, count) => `${mins} minutes · vs ${count} GKs`,
      gkNoProfileData: 'No goalkeeper profile data',
      gkPillarShotStopping: 'Shot Stopping',
      gkPillarCommandAerial: 'Command & Aerial',
      gkPillarDistribution: 'Distribution',
      gkPillarSweeping: 'Sweeping',
      gkInsideBox: 'Inside Box',
      gkOutsideBox: 'Outside Box',
      gkSavesShort: 'saves',
      gkGcShort: 'GC',
      gkErrorsLine: (shotErrors, goalErrors) => `Errors → Shot: ${shotErrors} · Goal: ${goalErrors}`,
      gkClubMinutesTitle: 'Club GK Minutes Share',
      gkActionZonesTitle: 'Action Zones',
      gkMinutesAndActions: (mins, actions) => `${mins} minutes · ${actions.toLocaleString()} actions`,
      gkAvgDistanceLabel: (meters) => `Avg ${meters}m`,
      gkNoActionZonesData: 'No defensive actions recorded',
      gkPillarsTitle: 'Goalkeeper Pillars',
      gkPositionHeatmapTitle: 'Position & Heatmap',
      gkMinutesSinglePosition: (mins) => `${mins} minutes · 1 position`,
    },
    floor2: {
      mostSimilarTo: (name) => `Most similar to ${name}`,
      closestSubtitle: (pos, count, similarCount = 10) => `${similarCount} closest in ${pos} · ${count} metrics`,
      sharedMetricsTooltip: (shared) => `${shared} shared metrics`,
      noSimilarFound: 'No similar players found.',
      shotsTitle: 'Shots',
      shotsSubtitle: (shots, goals, xg) => `${shots} Shots · ${goals} Goals · ${xg} xG`,
      goal: 'Goal',
      noGoal: 'No goal',
      chancesTitle: 'Chances',
      chancesSubtitle: (big, chances, assists) => {
        const fmt = (v: number | null) => (typeof v === 'number' && Number.isFinite(v) ? String(v) : '—');
        return `${fmt(big)} Big Chances · ${fmt(chances)} Chances · ${fmt(assists)} Assists`;
      },
      openPlay: 'Open Play',
      cross: 'Cross',
      setPlay: 'Set Play',
      assist: 'Assist',
      keyPass: 'Key pass',
      chanceTypes: {
        'Open Play': 'Open Play',
        Cross: 'Cross',
        'Set Play': 'Set Play',
        'ball-touch': 'Touch / deflection',
        miss: 'Shot deflection',
      },
      chanceDestinations: {
        Box: 'Into Box',
        'Final 3rd': 'Final 3rd',
      },
      takeOnsTitle: 'Take-ons',
      takeOnsSubtitle: (succ, total, pct) =>
        `${succ}/${total} successful · ${typeof pct === 'number' && Number.isFinite(pct) ? `${pct}%` : '—'}`,
      successful: 'Successful',
      unsuccessful: 'Unsuccessful',
      takeOnFallback: 'Take-on',
      passStartsTitle: 'Pass Starts',
      openPlayPasses: (n) => `${n} Total Passes`,
      passEndingsTitle: 'Pass Endings',
      openPlayPassEndpoints: (n) => `${n} Pass Endpoints`,
      heatmapTitle: 'Heatmap',
      openPlayActions: (n) => `${n} Total Actions`,
      gkShotsFacedTitle: 'Shots Faced',
      gkShotsFacedSubtitle: (sot, saved, gc, xg) =>
        `${sot} SOT · ${saved} Saved · ${gc} GC · ${xg} xG`,
      gkSavedLabel: 'Saved',
      gkGoalLabel: 'Goal',
      gkNoShotsFaced: 'No shots faced',
      gkGoalMouthTitle: 'Goal Mouth',
      gkGoalMouthSubtitle: (savePct, vsXg) => `${savePct} Save Rate · ${vsXg} vs xG`,
      gkNoGoalMouthData: 'No shots on target',
      gkSweeperTitle: 'Sweeper & Box',
      gkSweeperSubtitle: (totalFiltered, sweeperCount, sweeperP90) =>
        typeof sweeperP90 === 'number' && Number.isFinite(sweeperP90)
          ? `${totalFiltered} outside 6-yd · ${sweeperCount} sweeper (${sweeperP90.toFixed(2)}/90)`
          : `${totalFiltered} outside 6-yd · ${sweeperCount} sweeper · —`,
      gkBoxControlLegend: 'Box control',
      gkSweeperLegend: 'Sweeper',
      gkDefensiveActionFallback: 'defensive action',
      gkNoSweeperData: 'No actions outside 6-yd box',
      gkPassingTitle: 'Long Passes',
      gkPassingSubtitle: (total, accuracyPct) =>
        typeof accuracyPct === 'number' && Number.isFinite(accuracyPct)
          ? `${total} long passes · ${accuracyPct.toFixed(1)}% accurate`
          : `${total} long passes · —`,
      gkPassAccurateLegend: 'Accurate',
      gkPassInaccurateLegend: 'Inaccurate',
      gkNoPassesData: 'No long passes recorded',
    },
    floor3: {
      ageLabel: 'Age',
      minLabel: 'Min',
      playerFallback: 'Player',
      defendingTitle: 'Defending',
      defendingSubtitle: (total, tackles, rec, aerial) => {
        const aerialStr = typeof aerial === 'number' && Number.isFinite(aerial) ? String(aerial) : '—';
        return `${total} tot. · ${tackles} Tkl · ${rec} Rec · ${aerialStr} Aer (grid /90)`;
      },
      gkDefendingTitle: 'Recoveries & Aerial',
      gkDefendingSubtitle: (total, rec, aerial) => {
        const aerialStr = typeof aerial === 'number' && Number.isFinite(aerial) ? String(aerial) : '—';
        return `${total} tot. · ${rec} Rec · ${aerialStr} Aerial (grid /90)`;
      },
      noDefendingData: 'No defensive actions recorded',
    },
    export: {
      downloadPng: 'Download PNG',
      generatingPng: 'Generating PNG...',
      downloadPdf: 'Download PDF',
      generatingPdf: 'Generating PDF...',
      pngError: 'Could not generate PNG export. Please try again.',
      pdfError: 'Could not generate PDF export. Please try again.',
    },
    metrics: {
      goals: {
        short: 'Goals /90',
        long: 'Goals /90',
        radarSplit: ['Goals', '/90'],
      },
      expected_goals: {
        short: 'xG /90',
        long: 'Expected Goals (xG) /90',
        radarSplit: ['Expected', 'Goals /90'],
      },
      total_shots: {
        short: 'Shots /90',
        long: 'Total Shots /90',
        radarSplit: ['Total', 'Shots /90'],
      },
      shots_on_target: {
        short: 'Shots OT /90',
        long: 'Shots On Target /90',
        radarSplit: ['Shots on', 'Target /90'],
      },
      goal_conversion_percentage: {
        short: 'Conversion %',
        long: 'Goal Conversion %',
        radarSplit: ['Goal', 'Conv. %'],
      },
      big_chances_missed: {
        short: 'Big Ch. Missed /90',
        long: 'Big Chances Missed /90',
        radarSplit: ['Big Ch.', 'Missed /90'],
      },
      assists: {
        short: 'Assists /90',
        long: 'Assists /90',
        radarSplit: ['Assists', '/90'],
      },
      key_passes: {
        short: 'Key Passes /90',
        long: 'Key Passes /90',
        radarSplit: ['Key', 'Passes /90'],
      },
      big_chances_created: {
        short: 'Big Ch. Created /90',
        long: 'Big Chances Created /90',
        radarSplit: ['Big Ch.', 'Created /90'],
      },
      accurate_passes_percentage: {
        short: 'Pass Acc %',
        long: 'Pass Accuracy %',
        radarSplit: ['Pass Acc', '%'],
      },
      accurate_final_third_passes: {
        short: 'Final 3rd /90',
        long: 'Final 3rd Passes /90',
        radarSplit: ['Final 3rd', 'Passes /90'],
      },
      accurate_crosses: {
        short: 'Crosses /90',
        long: 'Accurate Crosses /90',
        radarSplit: ['Accurate', 'Crosses /90'],
      },
      successful_dribbles: {
        short: 'Dribbles /90',
        long: 'Completed Dribbles /90',
        radarSplit: ['Dribbles', '/90'],
      },
      successful_dribbles_percentage: {
        short: 'Dribble Success %',
        long: 'Dribble Success %',
        radarSplit: ['Dribble', 'Success %'],
      },
      ground_duels_won_percentage: {
        short: 'Ground Duels %',
        long: 'Ground Duels %',
        radarSplit: ['Ground', 'Duels %'],
      },
      aerial_duels_won: {
        short: 'Aerial Duels /90',
        long: 'Aerial Duels Won /90',
        radarSplit: ['Aerial', 'Duels /90'],
      },
      tackles: {
        short: 'Tackles /90',
        long: 'Tackles /90',
        radarSplit: ['Tackles', '/90'],
      },
      interceptions: {
        short: 'Interceptions /90',
        long: 'Interceptions /90',
        radarSplit: ['Intercep.', '/90'],
      },
      clearances: {
        short: 'Clearances /90',
        long: 'Clearances /90',
        radarSplit: ['Clearances', '/90'],
      },
      saves: {
        short: 'Saves /90',
        long: 'Saves per 90 min',
        radarSplit: ['Saves', '/90'],
      },
      save_pct: {
        short: 'Save %',
        long: 'Save Percentage (%)',
        radarSplit: ['Save', '%'],
      },
      goals_conceded_p90: {
        short: 'Goals Conc. /90',
        long: 'Goals Conceded /90 (inverted)',
        radarSplit: ['Goals Conc.', '/90'],
      },
      xgot_faced_p90: {
        short: 'xGOT Faced /90',
        long: 'xGOT Faced /90',
        radarSplit: ['xGOT', 'Faced /90'],
      },
      goals_prevented_p90: {
        short: 'Goals Prev. /90',
        long: 'Goals Prevented /90',
        radarSplit: ['Goals Prev.', '/90'],
      },
      clean_sheets_rate: {
        short: 'Clean Sheets %',
        long: 'Clean Sheets Rate (%)',
        radarSplit: ['Clean', 'Sheets %'],
      },
      clean_sheets: {
        short: 'Clean Sheets',
        long: 'Clean Sheets',
        radarSplit: ['Clean', 'Sheets'],
      },
      high_claims: {
        short: 'High Claims /90',
        long: 'High Claims per 90 min',
        radarSplit: ['High', 'Claims /90'],
      },
      successful_runs_out: {
        short: 'Runs Out /90',
        long: 'Successful Runs Out per 90 min',
        radarSplit: ['Runs Out', '/90'],
      },
      runs_out: {
        short: 'Runs Out /90',
        long: 'Runs Out /90',
        radarSplit: ['Runs Out', '/90'],
      },
      punches: {
        short: 'Punches /90',
        long: 'Punches per 90 min',
        radarSplit: ['Punches', '/90'],
      },
      accurate_long_balls_percentage: {
        short: 'Long Balls %',
        long: 'Long Ball Accuracy (%)',
        radarSplit: ['Long', 'Balls %'],
      },
      xt_total_pos_p90: {
        short: 'xT Total /90',
        long: 'Positive Total xT per 90 min',
        radarSplit: ['xT Total', '/90'],
      },
      xt_pass_pos_p90: {
        short: 'xT Pass /90',
        long: 'Positive Pass xT per 90 min',
        radarSplit: ['xT Pass', '/90'],
      },
      xt_carry_pos_p90: {
        short: 'xT Carry /90',
        long: 'Positive Carry xT per 90 min',
        radarSplit: ['xT Carry', '/90'],
      },
    },
    matchSheet01: {
      friezeLeft: 'TACTICAL / MATCH ANALYSIS',
      friezeRight: '01 / 03',
      title: 'The result and the chances',
      subtitle: (tournament, round, dateStr) =>
        `Liga 1 2026 · ${tournament} Tournament${round ? ` · Round ${round}` : ''}${dateStr ? ` · ${dateStr}` : ''}`,
      conceptualSubtitle: 'Where the goals came from and whether the chance quality matched the scoreline.',
      months: ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'],
      kpis: {
        xg: { label: 'EXPECTED GOALS', sublabel: '' },
        xgot: { label: 'EXPECTED GOALS ON TARGET', sublabel: '' },
        shots: { label: 'SHOTS', sublabel: '' },
        onTarget: { label: 'ON TARGET', sublabel: '' },
      },
      module01: {
        number: '01',
        title: 'xG flow',
        subtitle: 'Cumulative minute-by-minute progression',
        editorialTitle: 'Expected goals through the match',
        editorialSubtitle: 'Cumulative shot xG | each step is one attempt | elapsed event minute',
        xAxisLabel: 'Elapsed minute',
        yAxisLabel: 'Cumulative xG',
        stoppageSuffix: 'added',
        axisNote: "X-axis: 0' to 90'+ (stoppage time and added-time goals staggered chronologically)",
        empty: 'No xG flow recorded for this match',
        ownGoalTag: 'OG',
        penTag: 'PEN',
      },
      module02: {
        number: '02',
        title: 'Chance balance',
        subtitle: 'Two bars per metric; shared scale within each row; — = unavailable',
        scaleNote: 'Row-normalized scale · Home (solid) vs Away (hatched)',
        empty: 'No chance balance metrics available',
        fieldTiltLabel: 'Field tilt',
        deepCompletionsLabel: 'Deep completions',
        metrics: {
          goals: 'Goals',
          xgPerShot: 'xG per shot',
          bigChances: 'Big chances',
          boxEntries: 'Box entries',
          fieldTilt: 'Field tilt',
          deepCompletions: 'Deep completions',
        },
      },
      module0304: {
        homeNumber: '03',
        awayNumber: '04',
        shotMapTitle: (teamName) => `${teamName} · shots`,
        shotMapSubtitle: 'Point area = shot xG; stars = goals; shading = touch density | attacks →',
        attacksRight: 'Attacks →',
        densityLabel: 'Density: opponent-half ball actions (6×5)',
        densityUnavailable: 'Spatial density unavailable',
        legendGoal: '★ Goal',
        legendSaved: 'Saved',
        legendBlocked: 'Blocked',
        legendOffTarget: 'Off target / Post',
        legendOwnHalf: "Dashed rim: shot from own half (anchored at x'=50)",
        legendSize: 'Radius ∝ √(xG)',
        emptyShots: 'No shots recorded',
      },
      module05: {
        number: '05',
        title: 'From chance to goal',
        subtitle: 'Pre-shot xG, the share that reached the frame, its post-shot value, and goals',
        yAxisLabel: 'Expected goals / goals',
        stops: {
          created: 'Created',
          onFrame: 'On frame',
          struck: 'Struck',
          scored: 'Scored',
        },
        editorialStops: {
          created: 'Created',
          onFrame: 'On frame',
          struck: 'Struck',
          scored: 'Scored',
        },
        xgotMissingNote: 'Struck (xGOT) segment omitted: no post-shot coverage for this match',
        ownGoalNote: (n) => `Includes ${n} own goal(s) in favor`,
        empty: 'No conversion data available',
      },
      module06: {
        number: '06',
        title: 'Shot outcomes',
        subtitle: 'Recorded outcome counts | both teams use the same shot-count axis',
        xAxisLabel: 'Shots',
        tieOffsetNote: 'Equal values vertically offset',
        categories: {
          goals: 'Goals',
          saved: 'Saved',
          blocked: 'Blocked',
          offTarget: 'Off target',
        },
        woodworkBadge: (n) => `Woodwork: ${n}`,
        empty: 'No shot outcomes recorded',
      },
      footer: {
        dataSource:
          'Sources: SofaScore (coordinates, calculated xG & spatial events) · Flashscore (xGOT & big chances)',
        copyright: 'LIGA 1 PERU · TACTICAL ANALYSIS & EDITORIAL SCOUTING UNIT',
        exportButton: 'Export PNG',
        exportingButton: 'Exporting...',
        selectMatchPrompt: 'Select a played match in the top selector to view Sheet 01 / 03.',
        loadingSheet: 'Building Sheet 01 / 03 — The result and the chances...',
        errorTitle: 'Error fetching the selected match report',
        retryButton: 'Retry',
        noData: 'No tactical data recorded for the selected match.',
        modelEstimates: 'Local model values are estimates',
      },
    },
    matchSheet03: {
      friezeLeft: 'LIGA 1 TE APUESTO · MATCH REPORT',
      friezeRight: 'SHEET 03 / 03',
      title: 'Match statistics and performance data hub',
      subtitle: 'Comprehensive metric consolidation comparing Sofascore and Flashscore event data.',
      venue: {
        stadium: 'Stadium',
        altitude: 'm a.s.l.',
        surface: 'Surface',
        referee: 'Referee',
        smallSample: 'small sample',
        unavailable: '—',
      },
      gameState: {
        title: 'GOALS CHRONOLOGY & GAME STATE',
        regulationTime: '90 min regulation',
        lead: 'Lead',
        draw: 'Draw',
        trail: 'Trail',
        noGoals: 'No goals in match',
      },
      halves: {
        title: 'HALVES BREAKDOWN (1H / 2H)',
        firstHalf: '1H · FIRST HALF',
        secondHalf: '2H · SECOND HALF',
        xg: 'xG',
        goals: 'Goals',
        corners: 'Corners',
        fouls: 'Fouls',
        yellowCards: 'Yellow cards',
        possession: 'Possession',
        shots: 'Shots',
        shotsTotal: 'Total Shots',
        shotsOnTarget: 'Shots on Target',
      },
      attackChannels: {
        title: 'ATTACK CHANNELS',
        subtitle: 'Final third completed passes (x ≥ 66.7)',
        left: 'Left Flank',
        center: 'Central Channel',
        right: 'Right Flank',
      },
      shotTypology: {
        title: 'SHOT TYPOLOGY',
        openPlay: 'Open play',
        setPiece: 'Set piece',
        counterAttack: 'Counter attack',
        penalty: 'Penalty',
        other: 'Other',
        total: 'Total shots',
      },
    },
  },
};

export function useScoutingLanguage(defaultLang: ScoutingLang = 'es') {
  const [lang, setLangState] = useState<ScoutingLang>(() => {
    try {
      const saved = localStorage.getItem(STORAGE_KEY);
      return saved === 'en' || saved === 'es' ? saved : defaultLang;
    } catch {
      return defaultLang;
    }
  });

  const setLang = useCallback((next: ScoutingLang) => {
    setLangState(next);
    try {
      localStorage.setItem(STORAGE_KEY, next);
    } catch {
      // Ignore storage errors
    }
  }, []);

  return { lang, setLang, t: TRANSLATIONS[lang] };
}
