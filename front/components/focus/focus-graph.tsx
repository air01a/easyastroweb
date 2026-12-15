// FwhmChart.tsx : courbe d'autofocus (mesures, courbe ajustée, meilleure position).
import React, { useMemo } from "react";
import Plot from "react-plotly.js";
import type { Data, Layout } from "plotly.js";
import { useTranslation } from "react-i18next";
import type { AutofocusResult, FwhmPoint, FwhmResults } from "../../types/api.type";

/**
 * L'API renvoie un tuple :
 * - [0] = toutes les mesures (valides ou non) ;
 * - [1] = {} pendant l'autofocus, puis le résultat (best_position, fit…) ou une erreur.
 */
interface FwhmChartProps {
  data: FwhmResults;
  height?: number;
}

const COLORS = {
  measure: "#fcd34d", // amber-300
  last: "#ffffff",
  fit: "#38bdf8", // sky-400
  best: "#34d399", // emerald-400
  invalid: "#fb7185", // rose-400
  grid: "rgba(255,255,255,0.08)",
  axis: "rgba(255,255,255,0.25)",
  text: "#cbd5e1", // slate-300
};

type Status = "waiting" | "running" | "done" | "failed";

const formatInt = (n: number) => Math.round(n).toLocaleString();

function Stat({ label, value, accent }: { label: string; value: string; accent?: string }) {
  return (
    <div className="rounded-lg bg-white/5 border border-white/10 px-3 py-2 min-w-0">
      <div className="text-[11px] uppercase tracking-wide text-slate-400 truncate">{label}</div>
      <div className="font-mono text-lg leading-tight truncate" style={accent ? { color: accent } : undefined}>
        {value}
      </div>
    </div>
  );
}

const FwhmChart: React.FC<FwhmChartProps> = ({ data, height = 360 }) => {
  const { t } = useTranslation();

  const measures: FwhmPoint[] = useMemo(() => data?.[0] ?? [], [data]);
  const result: AutofocusResult = useMemo(() => (data?.[1] && !Array.isArray(data[1]) ? data[1] : {}), [data]);

  const valid = useMemo(() => measures.filter((m) => m.valid && m.fwhm != null), [measures]);
  const invalid = useMemo(() => measures.filter((m) => !(m.valid && m.fwhm != null)), [measures]);

  const status: Status =
    result.error || result.best_position === null
      ? "failed"
      : result.best_position != null
        ? "done"
        : measures.length
          ? "running"
          : "waiting";

  const fit = result.fit ?? null;
  const best = status === "done" ? (result.best_position as number) : null;

  // Bornes : mesures + courbe ajustée, avec une marge pour que rien ne colle aux bords.
  const ys = [...valid.map((m) => m.fwhm as number), ...(fit ? fit.y : [])];
  const xs = measures.map((m) => m.focus_position);
  const yLo = ys.length ? Math.min(...ys) : 0;
  const yHi = ys.length ? Math.max(...ys) : 1;
  const yPad = Math.max((yHi - yLo) * 0.15, 0.2);
  const yMin = Math.max(0, yLo - yPad);
  const yMax = yHi + yPad;
  const xLo = xs.length ? Math.min(...xs) : 0;
  const xHi = xs.length ? Math.max(...xs) : 1;
  const xPad = Math.max((xHi - xLo) * 0.05, 10);

  // FWHM ajustée à la meilleure position (ou mesurée si pas d'ajustement)
  const bestFwhm = useMemo(() => {
    if (best == null) return null;
    if (fit && fit.x.length) {
      let i = 0;
      fit.x.forEach((x, k) => { if (Math.abs(x - best) < Math.abs(fit.x[i] - best)) i = k; });
      return fit.y[i];
    }
    return result.fwhm_min ?? null;
  }, [best, fit, result.fwhm_min]);

  const last = status === "running" && valid.length ? valid[valid.length - 1] : null;

  const traces: Data[] = [];
  if (fit) {
    traces.push({
      type: "scatter",
      mode: "lines",
      x: fit.x,
      y: fit.y,
      name: t("focuser.chart.fitCurve"),
      line: { color: COLORS.fit, width: 3, shape: "spline" },
      hoverinfo: "skip",
    });
  }
  traces.push({
    type: "scatter",
    mode: "markers",
    x: valid.map((m) => m.focus_position),
    y: valid.map((m) => m.fwhm as number),
    customdata: valid.map((m) => m.num_stars),
    name: t("focuser.chart.measures"),
    marker: { color: COLORS.measure, size: 9, line: { color: "rgba(0,0,0,0.6)", width: 1 } },
    hovertemplate: `${t("focuser.chart.position")} %{x}<br>FWHM %{y:.2f} px<br>%{customdata} ${t("focuser.chart.stars")}<extra></extra>`,
  });
  if (invalid.length) {
    traces.push({
      type: "scatter",
      mode: "markers",
      x: invalid.map((m) => m.focus_position),
      y: invalid.map(() => yMin + (yMax - yMin) * 0.04),
      name: t("focuser.chart.noStars"),
      marker: { color: COLORS.invalid, symbol: "x-thin-open", size: 10, line: { width: 2, color: COLORS.invalid } },
      hovertemplate: `${t("focuser.chart.position")} %{x}<br>${t("focuser.chart.noStars")}<extra></extra>`,
    });
  }
  if (last) {
    traces.push({
      type: "scatter",
      mode: "markers",
      x: [last.focus_position],
      y: [last.fwhm as number],
      marker: { color: "rgba(0,0,0,0)", size: 18, line: { color: COLORS.last, width: 2 } },
      hoverinfo: "skip",
      showlegend: false,
    });
  }

  const axis = {
    gridcolor: COLORS.grid,
    zeroline: false,
    linecolor: COLORS.axis,
    tickcolor: COLORS.axis,
    tickfont: { color: COLORS.text, size: 11 },
    title: { font: { color: COLORS.text, size: 12 } },
  };

  const layout: Partial<Layout> = {
    height,
    margin: { l: 56, r: 16, t: 28, b: 80 },
    paper_bgcolor: "rgba(0,0,0,0)",
    plot_bgcolor: "rgba(0,0,0,0)",
    font: { family: "Geist, sans-serif", color: COLORS.text },
    hovermode: "closest",
    hoverlabel: { bgcolor: "#0f172a", bordercolor: COLORS.axis, font: { color: "#f8fafc" } },
    showlegend: true,
    legend: { orientation: "h", x: 0.5, xanchor: "center", y: -0.32, yanchor: "top", font: { size: 11 }, bgcolor: "rgba(0,0,0,0)" },
    xaxis: {
      ...axis,
      title: { ...axis.title, text: t("focuser.chart.position") },
      range: [xLo - xPad, xHi + xPad],
      tickformat: ",d",
    },
    yaxis: {
      ...axis,
      title: { ...axis.title, text: t("focuser.chart.fwhm") },
      range: [yMin, yMax],
      showticklabels: valid.length > 0, // sans mesure valide, l'échelle ne veut rien dire
    },
    shapes:
      best != null
        ? [{ type: "line", x0: best, x1: best, yref: "paper", y0: 0, y1: 1, line: { color: COLORS.best, width: 2, dash: "dot" } }]
        : [],
    annotations:
      best != null
        ? [{
            x: best,
            yref: "paper",
            y: 1,
            yanchor: "bottom",
            text: `${t("focuser.chart.best")} ${formatInt(best)}`,
            showarrow: false,
            font: { color: COLORS.best, size: 12 },
            bgcolor: "rgba(2,6,23,0.85)",
            borderpad: 3,
          }]
        : [],
  };

  const badge = {
    waiting: "bg-slate-500/20 text-slate-300",
    running: "bg-sky-500/20 text-sky-300 animate-pulse",
    done: "bg-emerald-500/20 text-emerald-300",
    failed: "bg-rose-500/20 text-rose-300",
  }[status];

  // Libellé : modèle ajusté ; valeur : qualité de l'ajustement
  const fitTitle = fit ? `${t("focuser.chart.fit")} · ${t(`focuser.chart.${fit.method}`)}` : t("focuser.chart.fit");
  const fitValue = fit ? `R² ${fit.r_squared.toFixed(2)}` : status === "done" ? t("focuser.chart.minimum") : "—";

  return (
    <div className="w-full rounded-xl border border-white/10 bg-black/40 backdrop-blur p-4 space-y-4 text-white">
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-base font-semibold">{t("focuser.chart.title")}</h3>
        <span className={`text-xs px-2 py-0.5 rounded-full ${badge}`}>{t(`focuser.chart.${status === "running" && result.phase ? result.phase : status}`)}</span>
      </div>

      <div className="grid grid-cols-2 md:grid-cols-4 gap-2">
        <Stat label={t("focuser.chart.bestPosition")} value={best != null ? formatInt(best) : "—"} accent={best != null ? COLORS.best : undefined} />
        <Stat label={t("focuser.chart.fwhmMin")} value={bestFwhm != null ? `${bestFwhm.toFixed(2)} px` : valid.length ? `${Math.min(...valid.map((m) => m.fwhm as number)).toFixed(2)} px` : "—"} />
        <Stat label={t("focuser.chart.validMeasures")} value={`${valid.length} / ${measures.length}`} accent={invalid.length && !valid.length ? COLORS.invalid : undefined} />
        <Stat label={fitTitle} value={fitValue} />
      </div>

      {status === "failed" && (
        <div className="rounded-lg border border-rose-400/30 bg-rose-500/10 px-3 py-2 text-sm text-rose-200">
          {result.reason === "flat_curve"
            ? t(`focuser.chart.flatHint_${result.direction ?? "lower"}`, {
                variation: Math.round((result.variation ?? 0) * 100),
                from: formatInt(result.position_min ?? xLo),
                to: formatInt(result.position_max ?? xHi),
              })
            : result.reason === "not_bracketed"
            ? t(`focuser.chart.limitHint_${result.direction ?? "lower"}`, {
                from: formatInt(result.position_min ?? xLo),
                to: formatInt(result.position_max ?? xHi),
              })
            : t("focuser.chart.failedHint", { valid: result.valid_measurements ?? valid.length, total: result.total_measurements ?? measures.length })}
        </div>
      )}

      {measures.length ? (
        <Plot
          data={traces}
          layout={layout}
          config={{ displayModeBar: false, responsive: true }}
          style={{ width: "100%", height }}
          useResizeHandler
        />
      ) : (
        <div className="flex items-center justify-center text-sm text-slate-400" style={{ height }}>
          {t("focuser.chart.waiting")}
        </div>
      )}
    </div>
  );
};

export default FwhmChart;
