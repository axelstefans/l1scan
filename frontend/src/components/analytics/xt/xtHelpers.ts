import { TEAM_COLORS, normalizeTeamName, getTeamTricode } from '../../../utils/teams';

/**
 * Clean, untruncated short club names for all 18 Liga 1 2026 clubs.
 * Keyed by canonical Sofascore team_id.
 */
export const SHORT_CLUB_NAMES: Record<number, string> = {
  511206: 'Juan Pablo II',
  2307: 'Alianza Atlético',
  2311: 'Alianza Lima',
  335557: 'ADT',
  492848: 'CD Moquegua',
  2301: 'Cienciano',
  282538: 'Atlético Grau',
  2302: 'Sporting Cristal',
  213609: 'Comerciantes U.',
  63760: 'Cusco FC',
  458584: 'Dep. Garcilaso',
  1082002: 'FC Cajamarca',
  252254: 'Los Chankas',
  2308: 'Melgar',
  2312: 'Sport Boys',
  33895: 'Sport Huancayo',
  2305: 'Universitario',
  87854: 'UTC',
};

const SHORT_NAME_ALIASES: Record<string, number> = {
  utc: 87854,
  'universidad tecnica de cajamarca': 87854,
  'univ tecnica de cajamarca': 87854,
  'utc cajamarca': 87854,
  adt: 335557,
  'ad tarma': 335557,
  'asociacion deportiva tarma': 335557,
  tarma: 335557,
  'sporting cristal': 2302,
  'club sporting cristal': 2302,
  cristal: 2302,
  universitario: 2305,
  'universitario de deportes': 2305,
  'los chankas': 252254,
  'los chankas cyc': 252254,
  chankas: 252254,
  'cusco fc': 63760,
  cusco: 63760,
  'atletico grau': 282538,
  'club atletico grau': 282538,
  grau: 282538,
  'alianza atletico': 2307,
  'alianza atletico de sullana': 2307,
  sullana: 2307,
  'alianza lima': 2311,
  'juan pablo ii': 511206,
  'acd juan pablo ii': 511206,
  'juan pablo ii college': 511206,
  'adc juan pablo ii college': 511206,
  'cd moquegua': 492848,
  'deportivo moquegua': 492848,
  moquegua: 492848,
  melgar: 2308,
  'fbc melgar': 2308,
  'sport boys': 2312,
  'sport boys association': 2312,
  'sport huancayo': 33895,
  'csd sport huancayo': 33895,
  'deportivo garcilaso': 458584,
  'dep garcilaso': 458584,
  garcilaso: 458584,
  'fc cajamarca': 1082002,
  cajamarca: 1082002,
  cienciano: 2301,
  'comerciantes unidos': 213609,
  'comerciantes u': 213609,
};

/**
 * Resolves a canonical team_id from a club name string (used to sync team clicks with player rows).
 */
export function resolveTeamIdFromName(teamName?: string | null): number | null {
  if (!teamName) return null;
  const normalized = normalizeTeamName(teamName);
  if (!normalized) return null;

  if (SHORT_NAME_ALIASES[normalized]) {
    return SHORT_NAME_ALIASES[normalized];
  }

  for (const [idStr, entry] of Object.entries(TEAM_COLORS)) {
    const entryNorm = normalizeTeamName(entry.name);
    if (entryNorm === normalized) return Number(idStr);
  }

  for (const [idStr, entry] of Object.entries(TEAM_COLORS)) {
    const entryNorm = normalizeTeamName(entry.name);
    if (normalized.includes(entryNorm) || entryNorm.includes(normalized)) {
      return Number(idStr);
    }
  }

  return null;
}

/**
 * Returns a clean, concise, untruncated short club name for tables and labels.
 */
export function getShortClubName(teamId?: number | null, teamName?: string | null): string {
  if (teamId && SHORT_CLUB_NAMES[teamId]) {
    return SHORT_CLUB_NAMES[teamId];
  }
  const resolved = resolveTeamIdFromName(teamName);
  if (resolved && SHORT_CLUB_NAMES[resolved]) {
    return SHORT_CLUB_NAMES[resolved];
  }
  return teamName || '—';
}

/**
 * Compact display surname for scatter point labels (e.g. "Martín Cauteruccio" -> "M. Cauteruccio").
 */
export function getShortPlayerLabel(fullName: string): string {
  const parts = fullName.trim().split(/\s+/);
  if (parts.length <= 1) return fullName;
  const firstInitial = parts[0].charAt(0).toUpperCase();
  const surname = parts.length >= 3 && parts[1].length <= 3 ? `${parts[1]} ${parts[2]}` : parts[1];
  return `${firstInitial}. ${surname}`;
}

export function computeMedian(values: number[]): number {
  if (values.length === 0) return 0;
  const sorted = [...values].sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  return sorted.length % 2 !== 0 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
}

/**
 * Generates clean evenly-spaced numeric axis ticks within [min, max].
 */
export function generateCleanTicks(min: number, max: number, targetCount = 5): number[] {
  const span = max - min;
  if (!Number.isFinite(span) || span <= 0) return [min];

  const rawStep = span / Math.max(targetCount - 1, 1);
  const magnitude = Math.pow(10, Math.floor(Math.log10(rawStep)));
  const residual = rawStep / magnitude;

  let niceFactor = 1;
  if (residual <= 1.2) niceFactor = 1;
  else if (residual <= 2.2) niceFactor = 2;
  else if (residual <= 2.8) niceFactor = 2.5;
  else if (residual <= 5.5) niceFactor = 5;
  else niceFactor = 10;

  const step = niceFactor * magnitude;
  const start = Math.ceil(min / step) * step;
  const ticks: number[] = [];

  for (let val = start; val <= max + step * 0.001; val += step) {
    const clean = Math.round(val * 10000) / 10000;
    if (clean >= min - step * 0.01 && clean <= max + step * 0.01) {
      ticks.push(clean);
    }
    if (ticks.length > 10) break;
  }

  return ticks.length >= 2 ? ticks : [min, (min + max) / 2, max];
}

export interface LabelNodeInput {
  id: number | string;
  cx: number;
  cy: number;
  label: string;
  priority?: number;
}

export interface LabelObstacle {
  id?: number | string;
  cx: number;
  cy: number;
  radius?: number;
}

export interface PlacedLabel {
  id: number | string;
  x: number;
  y: number;
  anchor: 'middle' | 'start' | 'end';
  needsLeader: boolean;
}

interface BBox {
  x1: number;
  y1: number;
  x2: number;
  y2: number;
}

function boxesOverlapArea(a: BBox, b: BBox, pad = 2): number {
  const ox = Math.max(0, Math.min(a.x2 + pad, b.x2 + pad) - Math.max(a.x1 - pad, b.x1 - pad));
  const oy = Math.max(0, Math.min(a.y2 + pad, b.y2 + pad) - Math.max(a.y1 - pad, b.y1 - pad));
  return ox * oy;
}

/**
 * Deterministic greedy anti-collision label placement for SVG scatter plots.
 * Tests concentric candidate offsets around each dot, penalizing overlap with
 * already-placed labels, all visible data points (via `obstacles` or `nodes`), and plot boundaries.
 */
export function computeAntiCollisionLabels(
  nodes: LabelNodeInput[],
  bounds: { xMin: number; xMax: number; yMin: number; yMax: number },
  options?: {
    charWidth?: number;
    labelHeight?: number;
    dotRadius?: number;
    obstacles?: LabelObstacle[];
  }
): Record<string, PlacedLabel> {
  const charW = options?.charWidth ?? 5.1;
  const labelH = options?.labelHeight ?? 10.5;
  const dotR = options?.dotRadius ?? 6.5;

  const obstacleSource: LabelObstacle[] = options?.obstacles ?? nodes;
  const dotBoxes: { id?: number | string; box: BBox }[] = obstacleSource.map((o) => {
    const r = o.radius ?? dotR;
    return {
      id: o.id,
      box: { x1: o.cx - r, y1: o.cy - r, x2: o.cx + r, y2: o.cy + r },
    };
  });

  const ordered = [...nodes].sort((a, b) => (b.priority ?? 0) - (a.priority ?? 0));
  const placedBoxes: BBox[] = [];
  const result: Record<string, PlacedLabel> = {};

  const candidates: Array<{
    dx: number;
    dy: number;
    anchor: 'middle' | 'start' | 'end';
    distPenalty: number;
    leader: boolean;
  }> = [
    { dx: 0, dy: -10.5, anchor: 'middle', distPenalty: 0, leader: false },
    { dx: 0, dy: 16.5, anchor: 'middle', distPenalty: 4, leader: false },
    { dx: 9.5, dy: 3.2, anchor: 'start', distPenalty: 5, leader: false },
    { dx: -9.5, dy: 3.2, anchor: 'end', distPenalty: 5, leader: false },
    { dx: 8.5, dy: -8.5, anchor: 'start', distPenalty: 9, leader: false },
    { dx: -8.5, dy: -8.5, anchor: 'end', distPenalty: 9, leader: false },
    { dx: 8.5, dy: 14.5, anchor: 'start', distPenalty: 11, leader: false },
    { dx: -8.5, dy: 14.5, anchor: 'end', distPenalty: 11, leader: false },
    { dx: 0, dy: -21, anchor: 'middle', distPenalty: 22, leader: true },
    { dx: 0, dy: 27, anchor: 'middle', distPenalty: 24, leader: true },
    { dx: 18, dy: -11, anchor: 'start', distPenalty: 26, leader: true },
    { dx: -18, dy: -11, anchor: 'end', distPenalty: 26, leader: true },
    { dx: 18, dy: 16, anchor: 'start', distPenalty: 28, leader: true },
    { dx: -18, dy: 16, anchor: 'end', distPenalty: 28, leader: true },
  ];

  for (const node of ordered) {
    const w = Math.max(18, node.label.length * charW);
    let bestScore = Number.POSITIVE_INFINITY;
    let bestPlacement: PlacedLabel = {
      id: node.id,
      x: node.cx,
      y: node.cy - 10.5,
      anchor: 'middle',
      needsLeader: false,
    };
    let bestBox: BBox = {
      x1: node.cx - w / 2,
      y1: node.cy - 10.5 - labelH + 2,
      x2: node.cx + w / 2,
      y2: node.cy - 10.5 + 2,
    };

    for (const c of candidates) {
      const tx = node.cx + c.dx;
      const ty = node.cy + c.dy;
      const x1 = c.anchor === 'middle' ? tx - w / 2 : c.anchor === 'start' ? tx : tx - w;
      const x2 = x1 + w;
      const y1 = ty - labelH + 2;
      const y2 = ty + 2;
      const box: BBox = { x1, y1, x2, y2 };

      let score = c.distPenalty;

      // Penalize out-of-bounds
      if (x1 < bounds.xMin) score += (bounds.xMin - x1) * 40 + 500;
      if (x2 > bounds.xMax) score += (x2 - bounds.xMax) * 40 + 500;
      if (y1 < bounds.yMin) score += (bounds.yMin - y1) * 40 + 500;
      if (y2 > bounds.yMax) score += (y2 - bounds.yMax) * 40 + 500;

      // Penalize overlap with already placed labels
      for (const pb of placedBoxes) {
        const area = boxesOverlapArea(box, pb, 2.5);
        if (area > 0) score += area * 12 + 240;
      }

      // Penalize overlap with any dot
      for (const db of dotBoxes) {
        const area = boxesOverlapArea(box, db.box, 1.5);
        if (area > 0) score += area * 18 + 180;
      }

      if (score < bestScore) {
        bestScore = score;
        bestPlacement = {
          id: node.id,
          x: tx,
          y: ty,
          anchor: c.anchor,
          needsLeader: c.leader,
        };
        bestBox = box;
      }
    }

    placedBoxes.push(bestBox);
    result[String(node.id)] = bestPlacement;
  }

  return result;
}

export { getTeamTricode };
