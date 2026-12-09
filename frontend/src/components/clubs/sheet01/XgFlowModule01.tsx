import React, { useMemo } from 'react';
import type {
  MatchSheetModule01GoalItem,
  MatchSheetModule01XgFlow,
  MatchSheetXgFlowPoint,
} from '../../../services/api';
import type { MatchSheet01Translations, ScoutingLang } from '../../../i18n/scoutingReport';
import {
  PlacedGoalLabel,
  SVG_FONT_MONO,
  SVG_FONT_SANS,
  computeGoalLabelLayout,
  computeNiceXgAxis,
} from '../matchReportSheet01Utils';

export interface XgFlowModule01Props {
  module01: MatchSheetModule01XgFlow | null;
  fallbackXgFlow?: MatchSheetXgFlowPoint[];
  finalMinute?: number | null;
  hasExactShotMinutes?: boolean;
  lang?: ScoutingLang;
  homeLabel: string;
  awayLabel: string;
  homeColor: string;
  awayColor: string;
  areColorsSimilar: boolean;
  ms: MatchSheet01Translations;
}

const M01_W = 570;
const M01_H = 224;
const M01_PAD_L = 44;
const M01_PAD_R = 126;
const M01_PAD_T = 18;
const M01_PAD_B = 36;
const M01_PLOT_W = M01_W - M01_PAD_L - M01_PAD_R;
const M01_PLOT_H = M01_H - M01_PAD_T - M01_PAD_B;

export const XgFlowModule01: React.FC<XgFlowModule01Props> = ({
  module01,
  fallbackXgFlow,
  finalMinute,
  hasExactShotMinutes,
  lang = 'es',
  homeLabel,
  awayLabel,
  homeColor,
  awayColor,
  areColorsSimilar,
  ms,
}) => {
  const isEs = lang === 'es';
  const showEstimatedNote =
    module01?.has_exact_shot_minutes === false || hasExactShotMinutes === false;
  const resolvedSubtitle = showEstimatedNote
    ? isEs
      ? 'xG acumulado por tiro | cada escalón es un remate | goles en minuto exacto, resto estimado'
      : 'Cumulative shot xG | each step is one attempt | exact goal minutes, non-goal shots estimated'
    : ms.module01.editorialSubtitle;

  const m01Points = useMemo<MatchSheetXgFlowPoint[]>(() => {
    if (module01?.points?.length) return module01.points;
    return Array.isArray(fallbackXgFlow) ? fallbackXgFlow : [];
  }, [module01, fallbackXgFlow]);

  const m01Goals = useMemo<MatchSheetModule01GoalItem[]>(() => {
    if (!module01?.goals) return [];
    return module01.goals;
  }, [module01]);

  const m01MaxMin = useMemo(() => {
    const finalM = finalMinute != null && Number.isFinite(finalMinute) ? finalMinute : 90;
    const maxPointM = m01Points.reduce((acc, pt) => {
      const m = pt.effective_minute ?? pt.minute;
      return Number.isFinite(m) ? Math.max(acc, m) : acc;
    }, 90);
    const maxGoalM = m01Goals.reduce((acc, g) => {
      if (!Number.isFinite(g.minute)) return acc;
      const pUpper = (g.period || '').trim().toUpperCase();
      const is1T = pUpper === '1T' || pUpper === '1ST';
      const added = !is1T && g.minute >= 90 && g.added_time != null && Number.isFinite(g.added_time) && g.added_time > 0
        ? g.added_time
        : 0;
      return Math.max(acc, g.minute + added);
    }, 90);
    return Math.max(90, finalM, maxPointM, maxGoalM);
  }, [finalMinute, m01Points, m01Goals]);

  const m01YAxis = useMemo(() => {
    const maxPointXg = m01Points.reduce((acc, p) => {
      const h = Number.isFinite(p.home_xg) ? p.home_xg : 0;
      const a = Number.isFinite(p.away_xg) ? p.away_xg : 0;
      return Math.max(acc, h, a);
    }, 0);
    const maxGoalXg = m01Goals.reduce(
      (acc, g) => (Number.isFinite(g.cum_team_xg) ? Math.max(acc, g.cum_team_xg) : acc),
      0
    );
    return computeNiceXgAxis(Math.max(maxPointXg, maxGoalXg));
  }, [m01Points, m01Goals]);

  const m01MaxY = m01YAxis.axisMax;

  const m01MinToX = (m: number) =>
    M01_PAD_L + (Math.min(m01MaxMin, Math.max(0, m)) / m01MaxMin) * M01_PLOT_W;
  const m01XgToY = (xg: number) =>
    M01_PAD_T + M01_PLOT_H - (Math.max(0, xg) / m01MaxY) * M01_PLOT_H;

  const {
    homeStepPath,
    awayStepPath,
    homeAreaPath,
    awayAreaPath,
    endHomeY,
    endAwayY,
    finalHomeXg,
    finalAwayXg,
  } = useMemo(() => {
    if (m01Points.length === 0) {
      const y0 = m01XgToY(0);
      return {
        homeStepPath: '',
        awayStepPath: '',
        homeAreaPath: '',
        awayAreaPath: '',
        endHomeY: y0,
        endAwayY: y0,
        finalHomeXg: 0,
        finalAwayXg: 0,
      };
    }
    const buildStepAndArea = (key: 'home_xg' | 'away_xg') => {
      const cmds: string[] = [];
      const baseY = m01XgToY(0);
      let prevX = m01MinToX(0);
      let prevY = baseY;
      cmds.push(`M ${prevX.toFixed(1)} ${prevY.toFixed(1)}`);
      for (const pt of m01Points) {
        const rawMin = pt.effective_minute ?? pt.minute;
        const safeMin = Number.isFinite(rawMin) ? rawMin : 0;
        const x = Math.max(prevX, m01MinToX(safeMin));
        const rawVal = pt[key];
        const y = Number.isFinite(rawVal) ? m01XgToY(rawVal) : prevY;
        cmds.push(`L ${x.toFixed(1)} ${prevY.toFixed(1)}`);
        cmds.push(`L ${x.toFixed(1)} ${y.toFixed(1)}`);
        prevX = x;
        prevY = y;
      }
      const endX = Math.max(prevX, m01MinToX(m01MaxMin));
      cmds.push(`L ${endX.toFixed(1)} ${prevY.toFixed(1)}`);
      const stepPath = cmds.join(' ');
      const areaPath = `${stepPath} L ${endX.toFixed(1)} ${baseY.toFixed(1)} Z`;
      return { stepPath, areaPath };
    };
    const last = m01Points[m01Points.length - 1];
    const safeLastHome = Number.isFinite(last.home_xg) ? last.home_xg : 0;
    const safeLastAway = Number.isFinite(last.away_xg) ? last.away_xg : 0;
    let hEnd = m01XgToY(safeLastHome);
    let aEnd = m01XgToY(safeLastAway);
    if (Math.abs(hEnd - aEnd) < 11) {
      if (hEnd <= aEnd) {
        hEnd -= 5.5;
        aEnd += 5.5;
      } else {
        aEnd -= 5.5;
        hEnd += 5.5;
      }
    }
    const homePaths = buildStepAndArea('home_xg');
    const awayPaths = buildStepAndArea('away_xg');
    return {
      homeStepPath: homePaths.stepPath,
      awayStepPath: awayPaths.stepPath,
      homeAreaPath: homePaths.areaPath,
      awayAreaPath: awayPaths.areaPath,
      endHomeY: hEnd,
      endAwayY: aEnd,
      finalHomeXg: last.home_xg,
      finalAwayXg: last.away_xg,
    };
  }, [m01Points, m01MaxMin, m01MaxY]);

  const placedGoals = useMemo<PlacedGoalLabel[]>(() => {
    if (m01Goals.length === 0) return [];
    return computeGoalLabelLayout(
      m01Goals,
      m01MinToX,
      m01XgToY,
      {
        left: M01_PAD_L,
        right: M01_PAD_L + M01_PLOT_W,
        top: M01_PAD_T,
        bottom: M01_PAD_T + M01_PLOT_H,
      },
      { ownGoalTag: ms.module01.ownGoalTag, penTag: ms.module01.penTag }
    );
  }, [m01Goals, m01MaxMin, m01MaxY, ms.module01.ownGoalTag, ms.module01.penTag]);

  return (
    <div className="col-span-7 pr-6 border-r border-slate-200 flex flex-col justify-between">
      <div>
        <div className="border-b border-slate-200 pb-2 mb-2.5">
          <div className="flex items-baseline gap-2">
            <span className="font-mono text-xs font-bold text-slate-400">
              {ms.module01.number}
            </span>
            <h2 className="text-xs font-bold tracking-[0.04em] text-slate-900">
              {ms.module01.editorialTitle}
            </h2>
          </div>
          <p className="font-mono text-[10px] text-slate-500 mt-0.5">
            {resolvedSubtitle}
          </p>
        </div>

        {!module01 || m01Points.length === 0 ? (
          <div className="h-[200px] flex items-center justify-center font-mono text-xs text-slate-400">
            — {ms.module01.empty} —
          </div>
        ) : (
          <svg
            viewBox={`0 0 ${M01_W} ${M01_H}`}
            className="w-full h-auto block select-none"
          >
            {/* Stoppage time band (>90') */}
            {m01MaxMin > 90 && (
              <rect
                x={m01MinToX(90)}
                y={M01_PAD_T}
                width={M01_PAD_L + M01_PLOT_W - m01MinToX(90)}
                height={M01_PLOT_H}
                fill="#f8fafc"
              />
            )}

            {/* Y-axis ticks & gridlines (continuous subtle gray slate-100) */}
            {m01YAxis.ticks.map((val) => {
              const y = m01XgToY(val);
              return (
                <g key={`ygrid-${val}`}>
                  <line x1={M01_PAD_L} y1={y} x2={M01_PAD_L + M01_PLOT_W} y2={y} stroke={val === 0 ? '#cbd5e1' : '#f1f5f9'} strokeWidth="1" />
                  <text
                    x={M01_PAD_L - 6}
                    y={y + 3}
                    textAnchor="end"
                    fontSize="9.5"
                    fontFamily={SVG_FONT_MONO}
                    fontWeight="500"
                    className="font-mono text-[9.5px] fill-slate-500"
                  >
                    {val.toFixed(1)}
                  </text>
                </g>
              );
            })}

            {/* Vertical Y-axis Title: Cumulative xG */}
            <text
              x={13}
              y={M01_PAD_T + M01_PLOT_H / 2}
              textAnchor="middle"
              transform={`rotate(-90 13 ${M01_PAD_T + M01_PLOT_H / 2})`}
              fontSize="9.5"
              fontFamily={SVG_FONT_SANS}
              fontWeight="600"
              className="font-mono text-[9.5px] font-semibold fill-slate-600"
            >
              {ms.module01.yAxisLabel}
            </text>

            {/* X-axis ticks: 0, 20, 40, 60, 80 (+ 90 when match exceeds 80) */}
            {[0, 20, 40, 60, 80, ...(m01MaxMin > 80 ? [90] : [])].map((minTick) => {
              const x = m01MinToX(minTick);
              return (
                <g key={`xtick-${minTick}`}>
                  <line x1={x} y1={M01_PAD_T} x2={x} y2={M01_PAD_T + M01_PLOT_H} stroke={minTick === 90 ? '#cbd5e1' : '#f1f5f9'} strokeWidth={minTick === 90 ? '1' : '0.8'} strokeDasharray={minTick === 90 ? '3 2' : undefined} />
                  <text
                    x={x}
                    y={M01_PAD_T + M01_PLOT_H + 13}
                    textAnchor="middle"
                    fontSize="9.5"
                    fontFamily={SVG_FONT_MONO}
                    fontWeight="500"
                    className="font-mono text-[9.5px] fill-slate-500"
                  >
                    {minTick}
                  </text>
                </g>
              );
            })}

            {/* Stoppage time label at right edge when m01MaxMin > 90 */}
            {m01MaxMin > 90 && (
              <text
                x={M01_PAD_L + M01_PLOT_W}
                y={M01_PAD_T + M01_PLOT_H + 13}
                textAnchor="end"
                fontSize="9"
                fontFamily={SVG_FONT_SANS}
                fontWeight="600"
                className="font-mono text-[9px] fill-slate-500 font-semibold"
              >
                +{m01MaxMin - 90}&apos; {ms.module01.stoppageSuffix}
              </text>
            )}

            {/* X-axis Title: Elapsed minute */}
            <text
              x={M01_PAD_L + M01_PLOT_W / 2}
              y={M01_H - 4}
              textAnchor="middle"
              fontSize="9.5"
              fontFamily={SVG_FONT_SANS}
              fontWeight="600"
              className="font-mono text-[9.5px] font-semibold fill-slate-600"
            >
              {ms.module01.xAxisLabel}
            </text>

            {/* Translucent step area fills underneath contour curves */}
            <path d={homeAreaPath} fill={homeColor} fillOpacity="0.08" stroke="none" />
            <path d={awayAreaPath} fill={awayColor} fillOpacity="0.08" stroke="none" />

            {/* Step curves */}
            <path d={homeStepPath} fill="none" stroke={homeColor} strokeWidth="2.5" />
            <path
              d={awayStepPath}
              fill="none"
              stroke={awayColor}
              strokeWidth="2.5"
              strokeDasharray={areColorsSimilar ? '6 3' : undefined}
            />

            {/* Team names & final xG at right end without clipping (M01_PAD_R = 126) */}
            <text
              x={M01_PAD_L + M01_PLOT_W + 8}
              y={endHomeY + 3}
              fontSize="9.5"
              fontFamily={SVG_FONT_MONO}
              fontWeight="700"
              className="font-mono text-[9px] font-bold"
              fill={homeColor}
            >
              {homeLabel} {Number.isFinite(finalHomeXg) ? finalHomeXg.toFixed(2) : '—'}
            </text>
            <text
              x={M01_PAD_L + M01_PLOT_W + 8}
              y={endAwayY + 3}
              fontSize="9.5"
              fontFamily={SVG_FONT_MONO}
              fontWeight="700"
              className="font-mono text-[9px] font-bold"
              fill={awayColor}
            >
              {awayLabel} {Number.isFinite(finalAwayXg) ? finalAwayXg.toFixed(2) : '—'}
            </text>

            {/* Goal circles & minute-only labels anchored at the step */}
            {placedGoals.map((pg, idx) => {
              const color = pg.goal.is_home ? homeColor : awayColor;
              return (
                <g key={`goal-${idx}-${pg.goal.minute}-${pg.goal.player_name}`}>
                  {pg.hasLeaderLine && (
                    <line
                      x1={pg.gx}
                      y1={pg.gy}
                      x2={pg.lx}
                      y2={pg.direction === 'up' ? pg.ly + 2 : pg.ly - 8}
                      stroke="#94a3b8"
                      strokeWidth="0.8"
                    />
                  )}
                  <circle
                    cx={pg.gx}
                    cy={pg.gy}
                    r="4"
                    fill={pg.goal.is_home || !areColorsSimilar ? color : '#ffffff'}
                    stroke={color}
                    strokeWidth="1.8"
                  />
                  <text
                    x={pg.lx}
                    y={pg.ly}
                    textAnchor="middle"
                    fontSize="9.5"
                    fontFamily={SVG_FONT_MONO}
                    fontWeight="700"
                    className="font-mono text-[9.5px] font-bold"
                    fill="#0f172a"
                    stroke="#ffffff"
                    strokeWidth="2.8"
                    paintOrder="stroke"
                  >
                    {pg.labelText}
                  </text>
                </g>
              );
            })}
          </svg>
        )}
      </div>
    </div>
  );
};
