import { Link } from "react-router-dom";
import type { ReactNode } from "react";

type NavButtonProps = {
  href: string;
  children: ReactNode;
  onClick?: () => void;
  selected: boolean;
};

export function NavButton({ href, children, onClick, selected }: NavButtonProps) {
  return (
    <Link
      to={href}
      onClick={onClick}
      className={
        selected
          ? "px-4 py-2 rounded-lg bg-sky-500/15 font-medium text-sky-300 transition-colors"
          : "px-4 py-2 rounded-lg text-slate-300 hover:bg-white/10 hover:text-white transition-colors"
      }
    >
      {children}
    </Link>
  );
}
