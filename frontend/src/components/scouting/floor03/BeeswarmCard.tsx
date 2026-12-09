import React, { useState, useMemo, useEffect } from 'react';
import {
  BeeswarmStripData,
  BeeswarmPoint,
  BeeswarmHoverState,
  PEER_RING_COLORS,
  generateNiceTicks,
  formatScatterTickLabel,
  formatFloor03TooltipValue,
} from './scoutingFloor03Utils';

export const DOM_CANVAS_WIDTH = 400;
export const DOM_CANVAS_HEIGHT = 122;
export const DOM_MARGIN_X = 16;
export const DOM_PLOT_X_MIN = DOM_MARGIN_X;
export const DOM_PLOT_X_MAX = DOM_CANVAS_WIDTH - DOM_MARGIN_X; // 384
export const DOM_PLOT_WIDTH = DOM_PLOT_X_MAX - DOM_PLOT_X_MIN; // 368
export const DOM_GUIDE_TOP_Y = 4;
export const DOM_SWARM_Y = 52;
export const DOM_AXIS_Y = 98;

const AVATAR_RADIUS = 9.5;
const AVATAR_IMAGE_RADIUS = 9;

export interface BeeswarmCardProps {
  strip: BeeswarmStripData;
  metricKey?: string;
  label?: string;
  similarPeers?: BeeswarmPoint[];
  peerColors?: string[];
  targetRingColor?: string;
  hoveredPoint?: BeeswarmHoverState | null;
  onHoverPoint?: (hover: BeeswarmHoverState | null) => void;
  onSelectPlayer?: (playerId: number) => void;
  playerAge?: number | null;
  resolvePlayerAge?: (item: any) => number | null;
  similarPlayersMap?: Map<number, any>;
  t?: any;
}

interface BeeswarmAvatarNodeProps {
  playerId: number;
  name: string;
  cx: number;
  themeColor: string;
  clipId: string;
  isHovered?: boolean;
  onMouseEnter?: () => void;
  onMouseLeave?: () => void;
  onClick?: () => void;
}

const BeeswarmAvatarNode: React.FC<BeeswarmAvatarNodeProps> = ({
  playerId,
  name,
  cx,
  themeColor,
  clipId,
  isHovered = false,
  onMouseEnter,
  onMouseLeave,
  onClick,
}) => {
  const [imgError, setImgError] = useState(false);
  useEffect(() => {
    setImgError(false);
  }, [playerId]);
  const initials = useMemo(() => {
    if (!name) return '?';
    return name
      .split(' ')
      .filter(Boolean)
      .map((n) => n[0])
      .slice(0, 2)
      .join('')
      .toUpperCase();
  }, [name]);

  const strokeWidth = isHovered ? 2 : 1.6;

  return (
    <g
      className="cursor-pointer select-none"
      style={{ cursor: 'pointer' }}
      onMouseEnter={onMouseEnter}
      onMouseLeave={onMouseLeave}
      onClick={onClick}
    >
      {/* Subtle 1px white outer halo to separate contiguous nodes cleanly */}
      <circle
        cx={cx}
        cy={DOM_SWARM_Y}
        r={AVATAR_RADIUS + 0.8}
        fill="none"
        stroke="#ffffff"
        strokeWidth={1}
      />

      {/* Outer Circle (White fill + clean Theme Color stroke) */}
      <circle
        cx={cx}
        cy={DOM_SWARM_Y}
        r={AVATAR_RADIUS}
        fill="#ffffff"
        stroke={themeColor}
        strokeWidth={strokeWidth}
      />

      {/* Clipped Headshot or Solid Initials Fallback (scaled to same AVATAR_RADIUS) */}
      {!imgError ? (
        <image
          href={`/players/${playerId}.png`}
          x={cx - AVATAR_IMAGE_RADIUS}
          y={DOM_SWARM_Y - AVATAR_IMAGE_RADIUS}
          width={AVATAR_IMAGE_RADIUS * 2}
          height={AVATAR_IMAGE_RADIUS * 2}
          clipPath={`url(#${clipId})`}
          preserveAspectRatio="xMidYMin slice"
          onError={() => setImgError(true)}
        />
      ) : (
        <g clipPath={`url(#${clipId})`}>
          <circle cx={cx} cy={DOM_SWARM_Y} r={AVATAR_IMAGE_RADIUS} fill={themeColor || '#64748B'} />
          <text
            x={cx}
            y={DOM_SWARM_Y}
            dy="0.35em"
            textAnchor="middle"
            fill="#ffffff"
            fontSize="7.5"
            fontWeight="700"
            fontFamily="sans-serif"
            pointerEvents="none"
          >
            {initials}
          </text>
        </g>
      )}
    </g>
  );
};

interface HighlightedAvatarItem {
  id: string;
  point: BeeswarmPoint;
  cx: number;
  themeColor: string;
  clipId: string;
  isTarget: boolean;
}

export const BeeswarmCard: React.FC<BeeswarmCardProps> = ({
  strip,
  metricKey: propMetricKey,
  label: propLabel,
  similarPeers = [],
  peerColors = PEER_RING_COLORS,
  targetRingColor = '#1D4ED8',
  hoveredPoint,
  onHoverPoint,
  onSelectPlayer,
  playerAge,
  resolvePlayerAge,
  similarPlayersMap,
  t,
}) => {
  const metricKey = propMetricKey || strip.key;
  const label = propLabel || strip.label;

  // Domain & mapping across maximized horizontal span [16, 384]
  const dMin = strip.domainMin !== undefined ? strip.domainMin : strip.minVal;
  const dMax = strip.domainMax !== undefined ? strip.domainMax : strip.maxVal;
  const dRange = dMax - dMin || 1;
  const isInverted = Boolean(strip.inverted);

  const mapValToX = (val: number): number => {
    const norm = isInverted ? (dMax - val) / dRange : (val - dMin) / dRange;
    return DOM_PLOT_X_MIN + Math.max(0, Math.min(1, norm)) * DOM_PLOT_WIDTH;
  };

  // Reference vertical line: league median benchmark
  const refX = mapValToX(strip.medianVal);

  // Calibrated 5-6 ticks for compact horizontal span (supports 3-decimal xT & inverted axes)
  const ticks = useMemo(() => {
    const roundVals = generateNiceTicks(dMin, dMax, 5);
    const tickStep = roundVals.length >= 2 ? Math.abs(roundVals[1] - roundVals[0]) : 1;
    return roundVals.map((val) => {
      const norm = isInverted ? (dMax - val) / dRange : (val - dMin) / dRange;
      return {
        val,
        x: DOM_PLOT_X_MIN + Math.max(0, Math.min(1, norm)) * DOM_PLOT_WIDTH,
        label: formatScatterTickLabel(val, tickStep),
      };
    });
  }, [dMin, dMax, dRange, isInverted]);

  // Peer identification & filtering
  const similarPeerIds = useMemo(
    () => new Set(similarPeers.map((p) => p.player_id)),
    [similarPeers]
  );

  const neutralPoints = useMemo(
    () => strip.points.filter((p) => !p.isTarget && !similarPeerIds.has(p.player_id)),
    [strip.points, similarPeerIds]
  );

  const targetPoint = strip.targetPoint;

  // All highlighted avatars sit strictly on single horizontal baseline DOM_SWARM_Y (dy = 0)
  const { peerNodes, targetNode, allAvatarNodes } = useMemo(() => {
    const mapX = (val: number) => {
      const norm = isInverted ? (dMax - val) / dRange : (val - dMin) / dRange;
      return DOM_PLOT_X_MIN + Math.max(0, Math.min(1, norm)) * DOM_PLOT_WIDTH;
    };
    const peers: HighlightedAvatarItem[] = similarPeers.map((pt, idx) => ({
      id: `peer-${pt.player_id}-${idx}`,
      point: pt,
      cx: mapX(pt.val),
      themeColor: peerColors[idx % peerColors.length],
      clipId: `clip-swarm-peer-${metricKey}-${pt.player_id}-${idx}`,
      isTarget: false,
    }));

    const target: HighlightedAvatarItem | null = targetPoint
      ? {
          id: `target-${targetPoint.player_id}`,
          point: targetPoint,
          cx: mapX(targetPoint.val),
          themeColor: targetRingColor,
          clipId: `clip-swarm-target-${metricKey}-${targetPoint.player_id}`,
          isTarget: true,
        }
      : null;

    const all = target ? [...peers, target] : [...peers];
    return { peerNodes: peers, targetNode: target, allAvatarNodes: all };
  }, [similarPeers, targetPoint, peerColors, targetRingColor, metricKey, dMin, dMax, dRange, isInverted]);

  // Strict z-order: grey dots -> non-hovered peers -> non-hovered target -> hovered avatar on top
  const hoveredAvatarId =
    hoveredPoint && hoveredPoint.metricKey === metricKey ? hoveredPoint.player_id : null;

  const nonHoveredPeers = peerNodes.filter((n) => n.point.player_id !== hoveredAvatarId);
  const hoveredAvatarNode =
    allAvatarNodes.find((n) => n.point.player_id === hoveredAvatarId) || null;
  const showTargetInBaseLayer =
    targetNode && targetNode.point.player_id !== hoveredAvatarId;

  const renderAvatarNode = (node: HighlightedAvatarItem) => {
    const isHovered =
      hoveredPoint?.player_id === node.point.player_id &&
      hoveredPoint?.metricKey === metricKey;

    return (
      <BeeswarmAvatarNode
        key={node.id}
        playerId={node.point.player_id}
        name={node.point.name}
        cx={node.cx}
        themeColor={node.themeColor}
        clipId={node.clipId}
        isHovered={isHovered}
        onMouseEnter={() =>
          onHoverPoint?.({
            player_id: node.point.player_id,
            name: node.point.name,
            team_name: node.point.team_name?.trim() || '—',
            position: node.point.position || node.point.position_group,
            position_group: node.point.position_group,
            minutes_played: node.point.minutes_played,
            age: node.isTarget
              ? node.point.age ?? playerAge ?? null
              : node.point.age ??
                (similarPlayersMap
                  ? resolvePlayerAge?.(similarPlayersMap.get(node.point.player_id)) ?? null
                  : null),
            val: node.point.val,
            metricLabel: label,
            metricKey,
            svgX: node.cx,
            svgY: DOM_SWARM_Y,
            isTarget: node.isTarget,
            percentile: node.isTarget ? strip.percentile : node.point.percentile,
          })
        }
        onMouseLeave={() => onHoverPoint?.(null)}
        onClick={node.isTarget ? undefined : () => onSelectPlayer?.(node.point.player_id)}
      />
    );
  };

  return (
    <div className="relative w-full flex-1 min-h-0 flex flex-col bg-[#fafafa] border border-[#e0e0e0] rounded-lg px-1 pt-2.5 pb-1.5 select-none">
      {/* Crisp HTML Metric Title aligned cleanly with DOM_PLOT_X_MIN (16/400 = 4%) */}
      <div className="text-[12px] font-semibold text-slate-800 leading-tight mb-2 pl-[4%] pr-2 truncate shrink-0">
        {label}
      </div>

      {/* SVG Distribution Track */}
      <div className="relative flex-1 min-h-0 w-full flex items-center">
        <svg
          viewBox={`0 0 ${DOM_CANVAS_WIDTH} ${DOM_CANVAS_HEIGHT}`}
          preserveAspectRatio="xMidYMid meet"
          className="w-full h-full max-h-full block select-none overflow-visible"
        >
          {/* ClipPath definitions for circular player avatars */}
          <defs>
            {allAvatarNodes.map((node) => (
              <clipPath key={node.clipId} id={node.clipId}>
                <circle cx={node.cx} cy={DOM_SWARM_Y} r={AVATAR_IMAGE_RADIUS} />
              </clipPath>
            ))}
          </defs>

          {/* Vertical Average/Median Reference Guide: starts strictly below title and ends on X-axis */}
          <line
            x1={refX}
            y1={DOM_GUIDE_TOP_Y}
            x2={refX}
            y2={DOM_AXIS_Y}
            stroke="#cbd5e1"
            strokeWidth={0.85}
            strokeDasharray="3,3"
          />

          {/* Layer 1: Neutral League Cohort Dots aligned cleanly on single baseline DOM_SWARM_Y */}
          <g className="league-points">
            {neutralPoints.map((pt) => {
              const isHovered =
                hoveredPoint?.player_id === pt.player_id &&
                hoveredPoint?.metricKey === metricKey;
              const cx = mapValToX(pt.val);

              return (
                <circle
                  key={`neutral-${metricKey}-${pt.player_id}`}
                  cx={cx}
                  cy={DOM_SWARM_Y}
                  r={2.8}
                  fill="#64748b"
                  fillOpacity={isHovered ? 1 : 0.45}
                  stroke="#ffffff"
                  strokeWidth={0.6}
                  className="cursor-pointer transition-opacity duration-150"
                  style={{ cursor: 'pointer' }}
                  onMouseEnter={() =>
                    onHoverPoint?.({
                      player_id: pt.player_id,
                      name: pt.name,
                      team_name: pt.team_name?.trim() || '—',
                      position: pt.position || pt.position_group,
                      position_group: pt.position_group,
                      minutes_played: pt.minutes_played,
                      age:
                        pt.age ??
                        (similarPlayersMap
                          ? resolvePlayerAge?.(similarPlayersMap.get(pt.player_id)) ?? null
                          : null),
                      val: pt.val,
                      metricLabel: label,
                      metricKey,
                      svgX: cx,
                      svgY: DOM_SWARM_Y,
                      isTarget: false,
                      percentile: pt.percentile,
                    })
                  }
                  onMouseLeave={() => onHoverPoint?.(null)}
                />
              );
            })}
          </g>

          {/* Fine X-Axis */}
          <g
            transform={`translate(0, ${DOM_AXIS_Y})`}
            fill="none"
            fontSize="8.5"
            fontWeight="400"
            fontFamily="ui-sans-serif, system-ui, sans-serif"
            textAnchor="middle"
          >
            <path
              stroke="#cbd5e1"
              strokeWidth={0.85}
              d={`M${DOM_PLOT_X_MIN},3.5V0H${DOM_PLOT_X_MAX}V3.5`}
            />
            {ticks.map((tick, idx) => (
              <g key={`tick-${idx}`} transform={`translate(${tick.x}, 0)`}>
                <line y2={3.5} stroke="#cbd5e1" strokeWidth={0.85} />
                <text y={7} dy="0.71em" fill="#64748b" fontSize="8.5" fontWeight="400">
                  {tick.label}
                </text>
              </g>
            ))}
          </g>

          {/* Layer 2: Similar Peer Avatars */}
          <g className="similar-peers">
            {nonHoveredPeers.map((node) => renderAvatarNode(node))}
          </g>

          {/* Layer 3: Target Player Avatar (always above peers) */}
          {showTargetInBaseLayer && targetNode && (
            <g className="target-player">{renderAvatarNode(targetNode)}</g>
          )}

          {/* Layer 4: Hovered Avatar Node (always brought to top during interaction) */}
          {hoveredAvatarNode && (
            <g className="hovered-avatar">{renderAvatarNode(hoveredAvatarNode)}</g>
          )}
        </svg>

        {/* Interactive Floating Tooltip (Dark Minimalist Overlay) */}
        {hoveredPoint && hoveredPoint.metricKey === metricKey && (
          <div
            className="export-ignore absolute z-50 pointer-events-none transform -translate-x-1/2 -translate-y-full -mt-3 bg-[#18181b] text-white p-2.5 rounded-lg shadow-xl border border-zinc-700/50 text-left min-w-[170px]"
            style={{
              left: `${Math.max(12, Math.min(88, (hoveredPoint.svgX / DOM_CANVAS_WIDTH) * 100))}%`,
              top: `${Math.max(8, (DOM_SWARM_Y / DOM_CANVAS_HEIGHT) * 100)}%`,
            }}
          >
            <div className="text-[12.5px] font-bold text-white tracking-tight leading-tight">
              {hoveredPoint.name}
            </div>
            <div className="text-[10px] text-zinc-400 mt-0.5 leading-snug">
              {hoveredPoint.team_name?.trim() || '—'} ·{' '}
              {(() => {
                const rawPos =
                  hoveredPoint.position === 'D'
                    ? hoveredPoint.position_group || 'Defender'
                    : hoveredPoint.position ||
                      hoveredPoint.position_group ||
                      t?.floor3?.playerFallback ||
                      'Player';
                return t?.floor1?.roles?.[rawPos] || rawPos;
              })()}
            </div>
            <div className="text-[9.5px] text-zinc-400 mt-0.5">
              {t?.floor3?.ageLabel || 'Edad'}{' '}
              {hoveredPoint.age ??
                (hoveredPoint.isTarget ? playerAge : null) ??
                (similarPlayersMap
                  ? resolvePlayerAge?.(similarPlayersMap.get(hoveredPoint.player_id))
                  : null) ??
                '—'}{' '}
              · {t?.floor3?.minLabel || 'Min'}{' '}
              {hoveredPoint.minutes_played != null
                ? hoveredPoint.minutes_played.toLocaleString()
                : '—'}
            </div>
            <div className="border-t border-zinc-700/60 my-2" />
            <div className="text-[11px] font-medium text-zinc-300 flex justify-between gap-3">
              <span>{hoveredPoint.metricLabel}:</span>
              <span className="font-mono font-bold text-white">
                {formatFloor03TooltipValue(
                  hoveredPoint.val,
                  hoveredPoint.metricKey,
                  hoveredPoint.metricLabel
                )}
              </span>
            </div>
          </div>
        )}
      </div>
    </div>
  );
};
