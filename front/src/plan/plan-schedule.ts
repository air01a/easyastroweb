import { AltitudeGraphStep } from "../../lib/astro/astro-utils";
import type { AltitudeGraphType } from "../../lib/astro/astro-utils.type";
import type { PlanType } from "../../types/api.type";
import type { CatalogItem } from "../../lib/astro/catalog/catalog.type";
import type { ImageConfig } from "../../components/plan/plan.type";

/** Un objet du plan : attente avant de commencer (secondes) puis séries d'images. */
export type PlanTarget = { index: number; delay: number; captures: ImageConfig[] };

/** Heures décimales continues : 25.5 = 1 h 30 le lendemain. */
export type Slot = { start: number; end: number; minAltitude: number | null; masked: boolean; pastSunrise: boolean };

export const LOW_ALTITUDE = 20;

export const captureSeconds = (c: ImageConfig) => (c.exposureTime || 0) * (c.imageCount || 0);
export const targetSeconds = (t: PlanTarget) => t.captures.reduce((sum, c) => sum + captureSeconds(c), 0);

const samplesDuring = (data: AltitudeGraphType, start: number, end: number) => {
  const base = data[0].time;
  const at = (hour: number) => Math.min(Math.max((hour - base) / AltitudeGraphStep, 0), data.length - 1);
  return data.slice(Math.floor(at(start)), Math.ceil(at(end)) + 1);
};

/** Créneau de chaque objet, enchaînés à partir de l'heure de départ. */
export function computeSchedule(targets: PlanTarget[], items: Map<number, CatalogItem>, planStart: number, sunrise: number): Slot[] {
  let cursor = planStart;
  return targets.map((target) => {
    const start = cursor + target.delay / 3600;
    const end = start + targetSeconds(target) / 3600;
    cursor = end;
    const data = items.get(target.index)?.altitudeData;
    const samples = data?.length && end > start ? samplesDuring(data, start, end) : [];
    return {
      start,
      end,
      minAltitude: samples.length ? Math.min(...samples.map((s) => s.altitude)) : null,
      masked: samples.some((s) => s.visibility === "masked"),
      pastSunrise: end > start && end > sunrise,
    };
  });
}

/** Conserve l'ordre et les réglages existants ; ajoute les nouveaux objets, retire les désélectionnés. */
export function mergeTargets(previous: PlanTarget[], selected: CatalogItem[]): PlanTarget[] {
  const wanted = new Set(selected.map((item) => item.index));
  const kept = previous.filter((target) => wanted.has(target.index));
  const known = new Set(kept.map((target) => target.index));
  const added = selected
    .filter((item) => !known.has(item.index))
    .sort((a, b) => (a.meridian && b.meridian ? new Date(a.meridian).getTime() - new Date(b.meridian).getTime() : 0))
    .map((item) => ({ index: item.index, delay: 0, captures: [] }));
  return [...kept, ...added];
}

export function buildPlan(targets: PlanTarget[], items: Map<number, CatalogItem>, planStart: number): PlanType[] {
  let start = planStart;
  return targets.flatMap((target) => {
    const item = items.get(target.index);
    start += target.delay / 3600;
    if (!item) return [];
    return target.captures.map((c) => {
      const entry: PlanType = {
        start, expo: c.exposureTime, nExpo: c.imageCount, ra: item.ra, dec: item.dec,
        filter: c.filter, object: item.name, focus: c.focus, gain: c.gain,
      };
      start += captureSeconds(c) / 3600;
      return entry;
    });
  });
}

/** Heure d'horloge vers heure continue de la nuit : le matin compte comme le lendemain. */
export const toNightHour = (hour: number) => (hour < 12 ? hour + 24 : hour);

export const formatHour = (hour: number) => {
  const minutes = Math.round(hour * 60) % 1440;
  return `${String(Math.floor(minutes / 60)).padStart(2, "0")}:${String(minutes % 60).padStart(2, "0")}`;
};

export const formatDuration = (seconds: number) => {
  if (seconds < 60) return `${Math.round(seconds)} s`;
  const minutes = Math.round(seconds / 60);
  return minutes < 60 ? `${minutes} min` : `${Math.floor(minutes / 60)} h ${String(minutes % 60).padStart(2, "0")}`;
};
