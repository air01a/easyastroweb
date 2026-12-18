export type PlanType = {
  start: number;
  expo: number;
  nExpo: number,
  ra: number;
  dec: number;
  filter: string;
  object: string;
  focus: boolean;
  gain: number;
};


export type DarkLibraryType = {
    gain: number
    temperature: number
    exposition: number
    count: number
    date?: string
}

export type DarkLibraryProcessType = DarkLibraryType & {
    eta: number;
    done: boolean;
    in_progress: boolean;
    progress: number;
}


export interface PlanHistory {
  start: number;
  expo: number;
  number: number;
  ra: number;
  dec: number;
  filter: string;
  object: string;
  focus: boolean;
  gain: number;
  real_start: string;
  end: string;
  images: number;
  rejected?: number;
  jpg: string;
}

export type PlansHistory = PlanHistory[];

export interface NightFrame {
  number: number;
  target: string;
  time: string;
  stars: number | null; // null : pose non mesurée
  fwhm: number | null;
  state: "pending" | "accepted" | "rejected";
  reason: string | null;
}

export interface NightReport {
  frames: NightFrame[];
  incidents: { time: string; code: string; target: string; reason: string | null }[];
}

export interface SavedPlan {
  name: string;
  start: number | null; // null : départ automatique
  targets: {
    name: string;
    delay: number;
    captures: { imageCount: number; exposureTime: number; filter: string; focus: boolean; gain: number }[];
  }[];
}

export interface ImageSettings {
  stretch: number;
  black_point: number;
}

export type FhwmType = Record<string, number|string>|null;


export interface FwhmPoint {
  focus_position: number;
  fwhm: number | null;
  num_stars: number;
  valid: boolean;
}

export interface AutofocusFit {
  method: "parabolic" | "hyperbolic";
  r_squared: number;
  x: number[];
  y: number[];
}

/** Vide pendant l'autofocus ; best_position null et error renseigné en cas d'échec. */
export interface AutofocusResult {
  best_position?: number | null;
  error?: string;
  /** Étape en cours : balayage configuré, recherche du point focal, affinage. */
  phase?: "sweep" | "search" | "refine";
  reason?: "not_enough_valid" | "flat_curve" | "not_bracketed" | "no_curve";
  direction?: "lower" | "higher";
  variation?: number;
  total_measurements?: number;
  valid_measurements?: number;
  fwhm_min?: number;
  fwhm_max?: number;
  position_min?: number;
  position_max?: number;
  fit?: AutofocusFit | null;
}

export type FwhmResults = [FwhmPoint[], AutofocusResult ];

export type DriverName = "simulator" | "alpaca" | "indi";
export type DeviceKey = "telescope" | "camera" | "focuser" | "filterwheel";

export interface DriverConfig {
  driver: DriverName;
  alpaca: { host: string; port: number };
  indi: { host: string; port: number } & Record<DeviceKey, string>;
}

export interface DeviceTestResult {
  name: string;
  connected: boolean;
  error: string;
}

export type DriverTestResult = Record<DeviceKey, DeviceTestResult>;
export type IndiDevices = Record<DeviceKey, string[]>;

/** Minutes d'arc : alt > 0 trop haut, az > 0 trop à l'est (angle de la base), total sur le ciel. */
export type PolarError = { alt: number; az: number; total: number };

export type PolarStatus = {
  state: "idle" | "measuring" | "adjusting" | "expired" | "stopped" | "error";
  reason: string | null;
  step: number;
  error: PolarError | null;
  initial: number | null;
  drift: number | null;
  unsolved: number;
  photos: number;
  age: number | null;
  southern: boolean;
};

export type GotoTarget = { name: string; ra: number; dec: number }; // RA en heures, Déc en degrés (J2000)

export type GotoStatus = {
  state: "idle" | "slewing" | "solving" | "done" | "failed" | "stopped" | "error";
  reason: string | null;
  target: GotoTarget | null;
  solve: boolean;
  attempts: number;
  error: number | null; // écart au dernier essai résolu, en degrés
};

export type GotoSearchResult = {
  id: string;
  name: string;
  type: string;
  ra: number;
  dec: number;
  magnitude: number | null;
  size: number | null;
};

export type JogDirection = "north" | "south" | "east" | "west";
