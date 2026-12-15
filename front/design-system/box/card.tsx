import type { HTMLAttributes, ReactNode } from "react";

type CardProps = Omit<HTMLAttributes<HTMLElement>, "title"> & {
  title?: ReactNode;
  icon?: ReactNode;
  action?: ReactNode;
};

/** Carte sombre vitrée commune à toute l'application. */
export default function Card({ title, icon, action, className = "", children, ...props }: CardProps) {
  return (
    <section className={`rounded-xl border border-white/10 bg-slate-900/60 p-5 shadow-lg backdrop-blur ${className}`} {...props}>
      {title && (
        <header className="mb-4 flex items-center gap-2">
          {icon}
          <h2 className="flex-1 text-lg font-semibold text-white">{title}</h2>
          {action}
        </header>
      )}
      {children}
    </section>
  );
}

/** Ligne libellé / valeur. */
export function InfoRow({ label, children }: { label: ReactNode; children: ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-4 border-b border-white/5 py-1.5 text-sm last:border-0">
      <span className="text-slate-400">{label}</span>
      <span className="min-w-0 truncate text-right font-medium text-slate-100">{children}</span>
    </div>
  );
}
