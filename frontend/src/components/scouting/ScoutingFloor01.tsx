import React from 'react';
import {
  PlayerProfile,
  PlayerSeasonStats,
  PlayerMatchStats,
  PlayerRankingEntry,
  HeatmapPoint,
} from '../../services/api';
import { ScoutingLang, ScoutingTranslations } from '../../i18n/scoutingReport';
import { getTeamCrestUrl } from '../../utils/teams';
import TimeInPosition from '../TimeInPosition';
import GkFloor01RightPanel from './gk/GkFloor01RightPanel';
import type { GoalkeeperProfile } from './gk/gkTypes';
import type { RadarMetricDef } from './scoutingTypes';
import { formatRadarMetricValue } from './gkRadarMetrics';

export type { RadarMetricDef };

export interface RadarGeometryItem {
  metric: RadarMetricDef;
  pct: number | null;
  hasData?: boolean;
  pathData: string;
  bgPathData?: string;
  badgeX: number;
  badgeY: number;
  labelX: number;
  labelY: number;
  textAnchor: 'start' | 'end' | 'middle';
  rOuter: number;
  formattedValue: string;
  ray: { x1: number; y1: number; x2: number; y2: number };
}

export interface ScoutingFloor01Props {
  t: ScoutingTranslations;
  lang: ScoutingLang;
  playerId: number;
  playerName: string;
  isPlayerLoading: boolean;
  profile: PlayerProfile | undefined;
  seasonStats: PlayerSeasonStats | undefined;
  matchStats: PlayerMatchStats[] | undefined;
  isMatchStatsLoading?: boolean;
  positionLabel: string;
  playerAge: number | null;
  countryCode: string;
  cohortHeaderLabel: string;
  activeMetrics: RadarMetricDef[];
  radarGeometry: RadarGeometryItem[];
  hoveredMetric: string | null;
  setHoveredMetric: React.Dispatch<React.SetStateAction<string | null>>;
  clubThemeColor: string;
  clubTextColor: string;
  clubTextRgb: { r: number; g: number; b: number };
  radarBadgeTextColor: string;
  getSplitMetricLabel: (metricKey: string, fallbackLabel: string) => [string, string | null];
  currentLeaderboardStat: string;
  activeHoveredMetricDef: RadarMetricDef | null;
  radarMetrics: RadarMetricDef[];
  isGoalkeeper?: boolean;
  gkProfile?: GoalkeeperProfile | null;
  gkProfileLoading?: boolean;
  heatmapData?: HeatmapPoint[];
  isTopPlayersLoading: boolean;
  topPlayers: PlayerRankingEntry[];
}

export const RADAR_CENTER_X = 350;
export const RADAR_CENTER_Y = 350;
export const RADAR_MAX_RADIUS = 252;
export const RADAR_LABEL_RADIUS = 307;

const ScoutingFloor01: React.FC<ScoutingFloor01Props> = ({
  t,
  lang,
  playerId,
  playerName,
  isPlayerLoading,
  profile,
  seasonStats,
  matchStats,
  isMatchStatsLoading,
  positionLabel,
  playerAge,
  countryCode,
  cohortHeaderLabel,
  activeMetrics,
  radarGeometry,
  hoveredMetric,
  setHoveredMetric,
  clubThemeColor,
  clubTextColor: _clubTextColor,
  clubTextRgb,
  radarBadgeTextColor: _radarBadgeTextColor,
  getSplitMetricLabel,
  currentLeaderboardStat,
  activeHoveredMetricDef,
  radarMetrics,
  isGoalkeeper = false,
  gkProfile = null,
  gkProfileLoading = false,
  heatmapData,
  isTopPlayersLoading,
  topPlayers,
}) => {
  const sortedMetricRows = React.useMemo(() => {
    return activeMetrics
      .map((metric, idx) => {
        const rawPct = seasonStats ? (seasonStats[metric.pctKey] as number | undefined | null) : null;
        const hasPct = typeof rawPct === 'number' && Number.isFinite(rawPct);
        const pct = hasPct ? Math.round(rawPct) : null;
        return { metric, idx, pct };
      })
      .sort((a, b) => {
        if (a.pct === null && b.pct === null) return a.idx - b.idx;
        if (a.pct === null) return 1;
        if (b.pct === null) return -1;
        if (b.pct !== a.pct) return b.pct - a.pct;
        return a.idx - b.idx;
      });
  }, [activeMetrics, seasonStats]);

  return (
    <div className="grid grid-cols-1 lg:grid-cols-[0.9fr_1.2fr_1.1fr_1.1fr_1.1fr] gap-[8px] w-full items-stretch">
      {/* COLUMN 1 (card, 0.9fr): Bio Card + Standalone Percentile Mini-Table */}
      <div className="w-full h-full flex flex-col gap-[8px] min-w-0">
        {/* Card 1: Player Bio Card (Top) */}
        <div className="bg-[#fafafa] border border-[#e0e0e0] rounded-[6px] p-[8px] flex flex-col justify-start box-border shrink-0">
          {/* White Inner Container */}
          <div className="w-full bg-white border border-[#e0e0e0] rounded-[6px] p-3 flex flex-col items-center gap-[10px] shadow-[0_1px_2px_rgba(0,0,0,0.03)]">
            {isPlayerLoading ? (
              <>
                <div className="flex items-center justify-between w-full px-1">
                  <div className="w-[32px] h-[32px] rounded-full bg-slate-200 animate-pulse shrink-0" />
                  <div className="flex-1 flex flex-col items-center gap-1.5 px-2">
                    <div className="h-3.5 w-28 bg-slate-200 animate-pulse rounded" />
                    <div className="h-3 w-20 bg-slate-200 animate-pulse rounded" />
                  </div>
                  <div className="w-[28px] h-[28px] rounded-full bg-slate-200 animate-pulse shrink-0" />
                </div>
                <div className="w-[95px] h-[95px] rounded-full bg-slate-200 animate-pulse shrink-0 my-1" />
                <div className="grid grid-cols-[auto_1fr] gap-x-[12px] gap-y-[6px] w-full text-[11px] mt-1">
                  {[
                    t.floor1.position,
                    t.floor1.age,
                    t.floor1.minutes,
                    t.floor1.country,
                    t.floor1.shirtNumber,
                    t.floor1.league,
                  ].map((label) => (
                    <React.Fragment key={label}>
                      <span className="text-[#888888] font-normal text-left">{label}</span>
                      <div className="h-3.5 w-20 bg-slate-200 animate-pulse rounded" />
                    </React.Fragment>
                  ))}
                </div>
              </>
            ) : (
              <>
                {/* Top Identity Row (3 elements: Crest, Name/Club, Liga 1 Logo) */}
                <div className="flex items-center justify-between w-full px-1">
                  <img
                    src={getTeamCrestUrl(profile?.team?.team_id, profile?.team?.logo_url)}
                    alt=""
                    onError={(e) => {
                      const target = e.currentTarget;
                      if (target.src !== '/liga1-logo.png') {
                        target.src = '/liga1-logo.png';
                      }
                    }}
                    className="w-[32px] h-[32px] object-contain shrink-0"
                  />
                  <div className="min-w-0 text-center">
                    <div className="text-[14px] font-bold text-[#1a1d1c] leading-tight">
                      {playerName || '-'}
                    </div>
                    <div className="text-[12px] text-[#666666] mt-[1px] leading-tight">
                      {profile?.team?.name || '-'}
                    </div>
                  </div>
                  <img
                    src="/liga1-logo.png"
                    alt="Liga 1"
                    className="w-[28px] h-[28px] object-contain shrink-0"
                    onError={(e) => {
                      e.currentTarget.style.display = 'none';
                    }}
                  />
                </div>

                {/* Centered Circular Photo */}
                <img
                  src={`/players/${playerId}.png`}
                  alt={playerName}
                  className="w-[95px] h-[95px] rounded-full object-cover shrink-0 my-1"
                  onError={(e) => {
                    const target = e.currentTarget;
                    target.onerror = null;
                    target.src = '/liga1-logo.png';
                  }}
                />

                {/* Demographic Data Grid (6 rows) */}
                <div className="grid grid-cols-[auto_1fr] gap-x-[12px] gap-y-[3px] w-full text-[11px] mt-1">
                  <span className="text-[#888888] font-normal text-left">{t.floor1.position}</span>
                  <span className="text-[#1a1d1c] font-semibold text-left">
                    {positionLabel || '-'}
                  </span>

                  <span className="text-[#888888] font-normal text-left">{t.floor1.age}</span>
                  <span className="text-[#1a1d1c] font-semibold text-left">
                    {playerAge !== null && playerAge !== undefined ? playerAge : '-'}
                  </span>

                  <span className="text-[#888888] font-normal text-left">{t.floor1.minutes}</span>
                  <span className="text-[#1a1d1c] font-semibold text-left">
                    {seasonStats?.minutes_played !== undefined && seasonStats?.minutes_played !== null
                      ? seasonStats.minutes_played.toLocaleString()
                      : '-'}
                  </span>

                  <span className="text-[#888888] font-normal text-left">{t.floor1.country}</span>
                  <span className="text-[#1a1d1c] font-semibold text-left flex items-center gap-1">
                    {profile?.nationality ? (
                      <>
                        {countryCode && (
                          <img
                            src={`https://flagcdn.com/w20/${countryCode}.png`}
                            crossOrigin="anonymous"
                            alt=""
                            onError={(e) => {
                              e.currentTarget.style.display = 'none';
                            }}
                            className="w-3.5 h-2.5 object-cover rounded-xs shrink-0"
                          />
                        )}
                        <span>
                          {t.floor1.countries[profile.nationality.toLowerCase()] ||
                            profile.nationality}
                        </span>
                      </>
                    ) : (
                      <span>-</span>
                    )}
                  </span>

                  <span className="text-[#888888] font-normal text-left">{t.floor1.shirtNumber}</span>
                  <span className="text-[#1a1d1c] font-semibold text-left">
                    {profile?.shirt_number ?? '-'}
                  </span>

                  <span className="text-[#888888] font-normal text-left">{t.floor1.league}</span>
                  <span className="text-[#1a1d1c] font-semibold text-left">Liga 1</span>
                </div>
              </>
            )}
          </div>
        </div>

        {/* Card 2: Standalone Percentile Mini-Table (Bottom) */}
        <div className="bg-[#fafafa] border border-[#e0e0e0] rounded-[6px] px-3 py-2.5 flex flex-col justify-start box-border flex-1 min-h-0">
          {isPlayerLoading ? (
            <div className="flex flex-col gap-2 p-1">
              <div className="h-3 w-24 bg-slate-200 animate-pulse rounded" />
              {Array.from({ length: 8 }).map((_, idx) => (
                <div key={`sk-row-${idx}`} className="flex items-center justify-between py-1">
                  <div className="h-3 w-24 bg-slate-200 animate-pulse rounded" />
                  <div className="h-4 w-12 bg-slate-200 animate-pulse rounded" />
                </div>
              ))}
            </div>
          ) : (
            <>
              {/* Cohort Header */}
              <div className="text-[11px] font-normal text-slate-400 mb-1.5 shrink-0">
                {cohortHeaderLabel || '—'}
              </div>

              {/* Metric Rows: sorted descending by percentile; graceful scroll only if >13 manual slices */}
              <div
                data-export-expand="true"
                className="flex flex-col justify-start w-full flex-1 min-h-0 overflow-y-auto"
              >
                {sortedMetricRows.map(({ metric, pct }) => {
                  const valStr = formatRadarMetricValue(metric, seasonStats, {
                    signed: false,
                  });

                  const baseLabel = (t.metrics[metric.key]?.short || metric.label).replace(/\*/g, '');
                  const metricTooltip = metric.isInverted
                    ? `${baseLabel} — ${t.floor1.invertedMetricNote}`
                    : metric.key === 'clean_sheets_rate' && seasonStats?.clean_sheets != null
                      ? `${baseLabel} (${seasonStats.clean_sheets}/${seasonStats.appearances ?? '-'})`
                      : baseLabel;

                  const badgeColor =
                    pct === null
                      ? '#94a3b8'
                      : pct >= 85
                        ? '#1d7a46'
                        : pct >= 70
                          ? '#4ea655'
                          : pct >= 40
                            ? '#ea9a1e'
                            : pct >= 20
                              ? '#dc4c41'
                              : '#8c241e';

                  const arrowInfo =
                    pct === null
                      ? { symbol: '–', color: '#94a3b8' }
                      : pct >= 85
                        ? { symbol: '▲▲', color: '#1d7a46' }
                        : pct >= 70
                          ? { symbol: '▲', color: '#4ea655' }
                          : pct >= 66
                            ? { symbol: '▶', color: '#4ea655' }
                            : pct >= 40
                              ? { symbol: '▶', color: '#ea9a1e' }
                              : pct >= 20
                                ? { symbol: '▼', color: '#dc4c41' }
                                : { symbol: '▼', color: '#8c241e' };

                  const isHovered = hoveredMetric === metric.key;

                  return (
                    <div
                      key={metric.key}
                      className={`flex items-center justify-between py-[2.5px] px-0.5 rounded-[3px] border-b border-slate-100 last:border-b-0 transition-colors cursor-pointer ${
                        isHovered ? 'bg-blue-50/80' : 'hover:bg-slate-100/70'
                      }`}
                      onMouseEnter={() => setHoveredMetric(metric.key)}
                      onMouseLeave={() => setHoveredMetric(null)}
                      title={metricTooltip}
                    >
                      <span
                        className="text-[11.5px] font-normal text-slate-800 truncate pr-2"
                        title={metricTooltip}
                      >
                        {baseLabel}
                      </span>
                      <div className="flex items-center gap-1.5 font-sans tabular-nums shrink-0">
                        <span
                          className="w-[16px] text-right text-[8px] leading-none shrink-0"
                          style={{ color: arrowInfo.color }}
                        >
                          {arrowInfo.symbol}
                        </span>
                        <span className="text-[11px] font-semibold text-slate-900 tabular-nums text-right min-w-[38px]">
                          {valStr}
                        </span>
                        <span
                          className="w-[26px] h-[17px] inline-flex items-center justify-center rounded-[3px] text-[10.5px] font-bold text-white tabular-nums shrink-0"
                          style={{ backgroundColor: badgeColor }}
                        >
                          {pct !== null ? pct : '—'}
                        </span>
                      </div>
                    </div>
                  );
                })}
              </div>
            </>
          )}
        </div>
      </div>

      {/* COLUMNS 2-4 (radar, lg:col-span-3): Symmetric 700x740 Polar Pizza Radar & Top 10 Panel */}
      <div className="lg:col-span-3 bg-[#fafafa] border border-[#e0e0e0] rounded-[6px] p-2 overflow-hidden w-full">
        <div className="flex flex-col xl:flex-row gap-[12px] items-start w-full min-w-0 max-w-full">
          {/* Center Pizza Chart Canvas Wrapper */}
          <div className="flex-[2_1_0px] min-w-0 w-full flex flex-col items-center justify-center select-none">
            {isPlayerLoading ? (
              <div className="w-full max-w-[640px] aspect-[700/740] flex flex-col items-center justify-center gap-4 p-8">
                <div className="w-64 h-64 sm:w-80 sm:h-80 rounded-full bg-slate-200/80 animate-pulse border border-slate-300/60" />
                <div className="h-3 w-36 bg-slate-200 animate-pulse rounded" />
              </div>
            ) : (
            <>
            <svg
              viewBox="-15 0 730 740"
              preserveAspectRatio="xMidYMid meet"
              className="w-full max-w-[640px] h-auto block"
            >
              {/* Layer 0: Background Wedges */}
              <g className="radar-bg-wedges">
                {radarGeometry.map(({ metric, bgPathData }) => (
                  <path
                    key={`bg-${metric.key}`}
                    d={bgPathData}
                    fill="#f4f4f4"
                    stroke="#dddddd"
                    strokeWidth="1"
                  />
                ))}
              </g>

              {/* Layer 1 (Background): Filled pizza wedges */}
              <g className="pizza-slices">
                {radarGeometry.map(({ metric, pathData, hasData }) => {
                  if (hasData === false || !pathData) return null;
                  const isHovered = hoveredMetric === metric.key;
                  const sliceFill = clubThemeColor;
                  const sliceTooltip = metric.isInverted
                    ? `${t.metrics[metric.key]?.long || metric.label} — ${t.floor1.invertedMetricNote}`
                    : t.metrics[metric.key]?.long || metric.label;
                  return (
                    <path
                      key={metric.key}
                      d={pathData}
                      fill={sliceFill}
                      fillOpacity={isHovered ? 1.0 : 0.72}
                      stroke={sliceFill}
                      strokeWidth="1.5"
                      style={{ cursor: 'pointer' }}
                      onMouseEnter={() => setHoveredMetric(metric.key)}
                      onMouseLeave={() => setHoveredMetric(null)}
                      className="transition-opacity duration-150"
                    >
                      <title>{sliceTooltip}</title>
                    </path>
                  );
                })}
              </g>

              {/* Layer 2 (Radial Lines / Spokes) */}
              <g pointerEvents="none">
                {radarGeometry.map(({ metric, ray }) => (
                  <line
                    key={`ray-${metric.key}`}
                    x1={ray.x1}
                    y1={ray.y1}
                    x2={ray.x2}
                    y2={ray.y2}
                    stroke="#999999"
                    strokeWidth="0.7"
                  />
                ))}
              </g>

              {/* Layer 3 (Concentric Percentile Rings Over the Wedges) */}
              <g pointerEvents="none">
                {/* 25% Quartile */}
                <circle
                  cx={350}
                  cy={350}
                  r={63}
                  fill="none"
                  stroke="#aaaaaa"
                  strokeWidth="1"
                  strokeDasharray="4 4"
                />
                {/* 50% Median (Orange) */}
                <circle
                  cx={350}
                  cy={350}
                  r={126}
                  fill="none"
                  stroke="#e8a33d"
                  strokeWidth="1.5"
                  strokeDasharray="4 4"
                />
                {/* 75% Quartile */}
                <circle
                  cx={350}
                  cy={350}
                  r={189}
                  fill="none"
                  stroke="#aaaaaa"
                  strokeWidth="1"
                  strokeDasharray="4 4"
                />
              </g>

              {/* Floating Numeric Value Badges at edge of each slice */}
              <g pointerEvents="none">
                {radarGeometry.map(({ metric, badgeX, badgeY, formattedValue, hasData }) => {
                  const isHovered = hoveredMetric === metric.key;
                  const isMissing = hasData === false || formattedValue === 'N/A' || formattedValue === '—';
                  const badgeW = formattedValue.length >= 6 ? 48 : 44;
                  const badgeFill = isMissing ? '#94a3b8' : isHovered ? '#0F172A' : clubThemeColor;
                  return (
                    <g
                      key={`badge-${metric.key}`}
                      transform={`translate(${badgeX}, ${badgeY})`}
                      style={{ pointerEvents: 'none' }}
                    >
                      <rect
                        x={-badgeW / 2}
                        y={-10}
                        width={badgeW}
                        height={20}
                        rx={3}
                        fill={badgeFill}
                        stroke="white"
                        strokeWidth="1"
                      />
                      <text
                        textAnchor="middle"
                        dy="0.35em"
                        fill="white"
                        fontSize="11"
                        fontWeight="600"
                        fontFamily="system-ui, sans-serif"
                        className="select-none"
                      >
                        {formattedValue}
                      </text>
                    </g>
                  );
                })}
              </g>

              {/* Perimeter Metric Labels in 1 or 2 lines */}
              <g pointerEvents="none">
                {radarGeometry.map(({ metric, labelX, labelY }) => {
                  const [line1, line2] = getSplitMetricLabel(metric.key, metric.label);
                  return (
                    <g key={`lbl-${metric.key}`} transform={`translate(${labelX}, ${labelY})`}>
                      {line2 ? (
                        <>
                          <text
                            textAnchor="middle"
                            y={-7}
                            dy="0.35em"
                            fontSize="16"
                            fontWeight="600"
                            fill="#1a1d1c"
                            fontFamily="system-ui, sans-serif"
                            className="select-none"
                          >
                            {line1}
                          </text>
                          <text
                            textAnchor="middle"
                            y={7}
                            dy="0.35em"
                            fontSize="16"
                            fontWeight="600"
                            fill="#1a1d1c"
                            fontFamily="system-ui, sans-serif"
                            className="select-none"
                          >
                            {line2}
                          </text>
                        </>
                      ) : (
                        <text
                          textAnchor="middle"
                          y={0}
                          dy="0.35em"
                          fontSize="16"
                          fontWeight="600"
                          fill="#1a1d1c"
                          fontFamily="system-ui, sans-serif"
                          className="select-none"
                        >
                          {line1}
                        </text>
                      )}
                    </g>
                  );
                })}
              </g>
            </svg>
            </>
            )}
          </div>

          {/* Top 10 Leaders Panel in natural flex flow */}
          {(() => {
            const activeLeaderboardMetric =
              radarMetrics.find(
                (m) => m.key === currentLeaderboardStat || m.rankingStatKey === currentLeaderboardStat
              ) ||
              (activeHoveredMetricDef &&
              (activeHoveredMetricDef.key === currentLeaderboardStat ||
                activeHoveredMetricDef.rankingStatKey === currentLeaderboardStat)
                ? activeHoveredMetricDef
                : null);
            const metricKey =
              activeLeaderboardMetric?.key ||
              currentLeaderboardStat ||
              activeHoveredMetricDef?.key ||
              'accurate_passes_percentage';
            const label =
              t.metrics[metricKey]?.short ||
              (activeLeaderboardMetric
                ? activeLeaderboardMetric.label
                : activeHoveredMetricDef && activeHoveredMetricDef.key === metricKey
                  ? activeHoveredMetricDef.label
                  : 'Pass Accuracy');
            const isPercentage = Boolean(
              activeLeaderboardMetric?.isPercentage ||
                (activeHoveredMetricDef?.key === metricKey && activeHoveredMetricDef?.isPercentage)
            );
            const metricDecimals =
              activeLeaderboardMetric?.decimals ??
              (isPercentage ? 1 : metricKey.startsWith('xt_') ? 3 : 2);
            const displayLabel = isPercentage && !label.includes('%') ? `${label} (%)` : label;

            return (
              <div className="flex-[1_1_0px] max-w-[240px] shrink-0 bg-[#fafafa] border border-[#e0e0e0] rounded-[6px] p-[14px_16px] text-[13px] self-start">
                <div className="font-semibold text-[12px] text-[#222222] mb-1.5 leading-snug">
                  {`${displayLabel} — ${t.floor1.top10Suffix}`}
                </div>

                {/* Top 10 List Table */}
                <div className="flex flex-col">
                  {isTopPlayersLoading && (
                    <p className="text-[10px] text-slate-400 py-6 text-center">{t.floor1.loadingRankings}</p>
                  )}

                  {!isTopPlayersLoading && topPlayers && topPlayers.length > 0 ? (
                    topPlayers.map((player, idx) => {
                      const isCurrentPlayer = player.player_id === playerId;
                      const rawVal = player.value;
                      const numericVal =
                        typeof rawVal === 'number'
                          ? rawVal
                          : typeof rawVal === 'string' && rawVal.trim() !== ''
                            ? Number(rawVal)
                            : NaN;
                      const formattedValue =
                        rawVal === null || rawVal === undefined || rawVal === ''
                          ? '—'
                          : Number.isFinite(numericVal)
                            ? isPercentage
                              ? `${numericVal.toFixed(metricDecimals)}%`
                              : numericVal.toFixed(metricDecimals)
                            : typeof rawVal === 'string'
                              ? rawVal
                              : '—';

                      return (
                        <div
                          key={player.player_id}
                          className="flex items-start justify-between py-[3px] border-b border-[#eeeeee] text-[11px] leading-tight"
                          style={
                            isCurrentPlayer
                              ? {
                                  backgroundColor: `rgba(${clubTextRgb.r}, ${clubTextRgb.g}, ${clubTextRgb.b}, 0.10)`,
                                  borderRadius: '4px',
                                  paddingLeft: '4px',
                                  paddingRight: '4px',
                                }
                              : undefined
                          }
                        >
                          <div className="min-w-0 pr-1.5">
                            <span className="text-[#999999] w-[16px] inline-block shrink-0">
                              {idx + 1}.
                            </span>
                            <b className={isCurrentPlayer ? 'text-[#111111]' : 'font-bold text-[#222222]'}>
                              {player.name}
                            </b>
                            <span className="text-[#888888] font-normal"> — {player.team_name || '—'}</span>
                          </div>
                          <div className="text-[#444444] tabular-nums font-medium shrink-0 ml-1.5 pt-[0.5px]">
                            {formattedValue}
                          </div>
                        </div>
                      );
                    })
                  ) : (
                    !isTopPlayersLoading && (
                      <p className="text-[10px] text-slate-400 py-6 text-center">
                        {t.floor1.noRankingsFound}
                      </p>
                    )
                  )}
                </div>
              </div>
            );
          })()}
        </div>
      </div>

      {/* COLUMN 5 (bc, 1.1fr): Neutral container without background or border */}
      <div className="w-full h-full flex flex-col gap-[8px] min-w-0">
        {isGoalkeeper ? (
          <GkFloor01RightPanel
            gkProfile={gkProfile}
            heatmapData={heatmapData}
            isLoading={isPlayerLoading || gkProfileLoading}
            playerName={playerName}
            clubPrimaryColor={clubThemeColor}
            lang={lang}
            t={t}
            className="w-full h-full flex-1 flex flex-col gap-[8px] min-h-0"
          />
        ) : (
          <TimeInPosition
            matchStats={matchStats}
            isLoading={isPlayerLoading || Boolean(isMatchStatsLoading)}
            themeColor={clubThemeColor}
            orientation="vertical"
            playerName={playerName}
            lang={lang}
            className="w-full h-full flex-1 flex flex-col gap-[8px] min-h-0"
          />
        )}
      </div>
    </div>
  );
};

export default ScoutingFloor01;
