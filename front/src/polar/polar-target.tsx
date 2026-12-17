import type { PolarError } from "../../types/api.type";

const SCALES = [5, 15, 60, 180, 600]; // rayon de la cible, en minutes d'arc

/** Pôle au centre, axe de la monture en point : vue de l'observateur tourné vers le pôle. */
export default function PolarTarget({ error, latitude, label }: { error: PolarError; latitude: number; label: string }) {
  const scale = SCALES.find((s) => error.total <= s) ?? SCALES[SCALES.length - 1];
  // Dans l'hémisphère sud on regarde vers le sud : l'est est à gauche.
  const east = error.az * Math.cos((latitude * Math.PI) / 180) * (latitude < 0 ? -1 : 1);
  const x = (east / scale) * 100;
  const y = (-error.alt / scale) * 100;
  return (
    <svg viewBox="-112 -112 224 224" className="mx-auto w-full max-w-xs" role="img" aria-label={label}>
      {[1 / 3, 2 / 3, 1].map((ring) => (
        <g key={ring}>
          <circle r={ring * 100} className="fill-none stroke-slate-600" />
          <text x={3} y={-ring * 100 + 10} className="fill-slate-400 text-[8px]">{Number((ring * scale).toFixed(1))}′</text>
        </g>
      ))}
      <path d="M-106 0H106M0 -106V106" className="stroke-slate-700" />
      <circle r={2.5} className="fill-sky-400" />
      <line x2={x} y2={y} className="stroke-amber-300/60" strokeDasharray="3 3" />
      <circle cx={x} cy={y} r={5} className="fill-amber-300" />
    </svg>
  );
}
