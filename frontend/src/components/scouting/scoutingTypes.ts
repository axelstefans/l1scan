import type React from 'react';
import type { PlayerSeasonStats } from '../../services/api';
import type {
  BeeswarmPoint,
  BeeswarmTick,
  BeeswarmStripData,
  BeeswarmHoverState,
  ScatterPoint,
} from './floor03/scoutingFloor03Utils';

export type {
  BeeswarmPoint,
  BeeswarmTick,
  BeeswarmStripData,
  BeeswarmHoverState,
  ScatterPoint,
};

export type RadarMetricCategory =
  | 'Attacking'
  | 'Passing'
  | 'Defending'
  | 'ShotStopping'
  | 'SweepingAerial'
  | 'Distribution';

export interface RadarMetricDef {
  key: string;
  pctKey: keyof PlayerSeasonStats;
  label: string;
  shortLabel: string;
  category: RadarMetricCategory;
  color: string;
  hoverColor: string;
  isPercentage?: boolean;
  isAlreadyPer90?: boolean;
  decimals?: number;
  isInverted?: boolean;
  rankingStatKey?: string | null;
}

export interface RoleMetricPreset {
  xAxis: string;
  yAxis: string;
  beeswarm1: string;
  beeswarm2: string;
  beeswarm3: string;
}

export interface PlayerNodeAvatarProps {
  playerId: number;
  name: string;
  isTarget?: boolean;
  ringClass?: string;
  targetRingColor?: string;
  ringColor?: string;
  sizeClass?: string;
  style?: React.CSSProperties;
  isHovered?: boolean;
  onMouseEnter?: () => void;
  onMouseLeave?: () => void;
  onClick?: () => void;
}
