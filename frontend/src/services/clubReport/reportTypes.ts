import type {
  ContextFilter,
  MostUsedXIResponse,
  TeamFlashscoreSummaryResponse,
  TeamMatchItem,
  TeamMetricEntry,
  TeamPassNetworkResponse,
  TeamPeriodMetricsResponse,
  TeamShotMapResponse,
  VenueFilter,
} from '../api';

export interface TacticalRadarAxisReport {
  name: string;
  valueFormatted: string;
  percentile: number | null;
  rank: number | null;
  cohortSize: number;
}

export interface ShotMapTopShooter {
  name: string;
  shots: number;
  goals: number;
  xg: number;
  roles?: string[];
}

export interface ShotMapReport {
  totalShots: number;
  shotsPerMatch: number | null;
  goals: number;
  xgDelta: number;
  totalXg: number;
  xgPerShot: number | null;
  shotsOnTarget: number;
  onTargetPct: number | null;
  pctInBox: number | null;
  pctOutBox: number | null;
  inBoxCount: number;
  outBoxCount: number;
  topShooters: ShotMapTopShooter[];
  postImpact?: {
    avgXgot: number | null;
    avgXg: number | null;
    deltaXgotXg: number | null;
  };
  bigChances?: {
    scored: number | null;
    missed: number | null;
    convPct: number | null;
  };
}

export interface SetPiecesReport {
  cornersForAvg?: number | null;
  cornersAgainstAvg?: number | null;
  cornersTotalAvg?: number | null;
  over45CornersForPct?: number | null;
  over45CornersForCount?: number;
  over45CornersForTotal?: number;
  over55CornersForPct?: number | null;
  over55CornersForCount?: number;
  over55CornersForTotal?: number;
  over85CornersPct: number | null;
  over85CornersCount: number;
  over85CornersTotal: number;
  over95CornersPct: number | null;
  over95CornersCount: number;
  over95CornersTotal: number;
  concededOver45Pct: number | null;
  concededOver45Count: number;
  concededOver45Total: number;
  penaltiesAwarded: number;
  penaltiesScored: number;
  penaltiesConceded: number;
  setPieceGoals: number;
  setPieceGoalsAvg: number | null;
  cornerGoals: number;
  setPieceGoalsConceded: number;
  setPieceGoalsConcededAvg: number | null;
  cornerGoalsConceded: number;
  crossesAvailable?: boolean;
  avgCrossesTotal?: number | null;
  avgCrossesCompleted?: number | null;
  crossAccuracyPct?: number | null;
  headedGoals?: number | null;
}

export interface PeriodDynamicsReport {
  goals1T: number | string;
  goals2T: number | string;
  pctGoals2T: number | null;
  xg1T: string;
  xg2T: string;
  corners1T?: string;
  corners2T?: string;
  peakScoringInterval: string;
  bttsPct: number | null;
  bttsCount: number;
  bttsTotal: number;
  cleanSheetsCount: number;
  cleanSheetsTotal: number;
  cleanSheetsPct: number | null;
  failedToScoreCount: number;
  failedToScoreTotal: number;
  failedToScorePct: number | null;
  earlyConcededCount: number;
  earlyConcededTotal: number;
  earlyConcededPct: number | null;
  htWon: number;
  htDrawn: number;
  htLost: number;
  htTotal: number;
  scored1stCount: number;
  scored1stTotal: number;
  scored1stPct: number | null;
  scored1stRecord: string;
  conceded1stCount: number;
  conceded1stTotal: number;
  conceded1stPct: number | null;
  conceded1stRecord: string;
}

export interface DisciplineReport {
  yellowsAvg: number | null;
  redsAvg: number | null;
  cardsTotalAvg: number | null;
  cardsForcedAvg?: number | null;
  cardsMatchTotalAvg?: number | null;
  redCardsTotal: number;
  redCardsAvg: number | null;
  cards2hPct: number | string;
  over35CardsPct: number | null;
  over35CardsCount: number;
  over35CardsTotal: number;
  over45CardsPct: number | null;
  over45CardsCount: number;
  over45CardsTotal: number;
  foulsCommittedAvg?: number | null;
  foulsDrawnAvg?: number | null;
  foulsNetStr: string;
}

export interface MostUsedXIReportPlayer {
  slot: string;
  name: string;
  minutesSharePct: number;
  age: number | string;
  starts: number | string;
  ga: string | number;
  xg: string;
  shotsP90: string;
  foulsP90: string;
  yellowCards: number | null;
  redCards: number | null;
  isEnCapilla: boolean;
  disciplineStr: string;
  setPieceRoles: string[];
  setPieceRolesStr: string;
  isGK?: boolean;
  saves?: number | null;
  savesP90?: number | null;
}

export interface FlashscoreAdvancedReport {
  available: boolean;
  avgTouchesBox: number | null;
  touches1T: number | null;
  touches2T: number | null;
  avgXgot: number | null;
  avgXg: number | null;
  deltaXgotXg: number | null;
  avgP3: number | null;
  p3_1T: number | null;
  p3_2T: number | null;
  bigScored: number | null;
  bigMissed: number | null;
  bigTotal: number | null;
  bigConvPct: number | null;
  goalsPrevented: number | null;
  preventedPerMatch: number | null;
  xgotFaced: number | null;
  goalsConceded: number | null;
  netXg1T: number | null;
  xgFav1T: number | null;
  xgCon1T: number | null;
  netXg2T: number | null;
  xgFav2T: number | null;
  xgCon2T: number | null;
  possession1T: number | null;
  possession2T: number | null;
}

export interface ClubReportData {
  teamName: string;
  dateStr: string;
  perspective: 'for' | 'against';
  aggregationMode: 'cumulative' | 'match';
  tournamentLabel: string;
  venueLabel: string;
  contextLabel: string;
  perspectiveLabel: string;
  isNonDefaultVenue?: boolean;
  isNonDefaultContext?: boolean;
  isNonDefaultPerspective?: boolean;
  matchContextLines?: string[];
  leagueRank: number | string;
  record: {
    matchesPlayed: number;
    wins: number;
    draws: number;
    losses: number;
    points: number;
    goalsScored: number;
    goalsConceded: number;
    goalDifference: number;
  };
  tacticalRadarAxes: TacticalRadarAxisReport[];
  passNetwork: {
    formation: string;
    edgeCount: number;
    passVolume?: number;
  };
  shotMap: ShotMapReport;
  setPieces: SetPiecesReport;
  periodDynamics: PeriodDynamicsReport;
  discipline: DisciplineReport;
  mostUsedXI: {
    formation: string;
    players: MostUsedXIReportPlayer[];
  };
  flashscore?: FlashscoreAdvancedReport;
}

export interface RadarDimDef {
  key: string;
  name: string;
  shortName: string;
  extractor: (t: TeamMetricEntry) => number | null;
  format: (v: number) => string;
  higherIsBetter: boolean;
}

export interface PrepareClubReportParams {
  activeTeam: TeamMetricEntry;
  teams?: TeamMetricEntry[];
  leagueRank: number | string;
  selectedTournament: 'all' | 'Apertura' | 'Clausura';
  venue: VenueFilter;
  contextFilter: ContextFilter;
  perspective: 'for' | 'against';
  aggregationMode: 'cumulative' | 'match';
  activeMatch?: TeamMatchItem | null;
  passNetworkData?: TeamPassNetworkResponse;
  shotData?: TeamShotMapResponse;
  periodMetricsData?: TeamPeriodMetricsResponse;
  disciplinePeriodMetricsData?: TeamPeriodMetricsResponse;
  mostUsedXIData?: MostUsedXIResponse;
  flashscoreSummary?: TeamFlashscoreSummaryResponse;
  dateStr?: string;
}
