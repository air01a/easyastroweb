import { forwardRef } from 'react';
import type { ButtonHTMLAttributes } from 'react';

interface ToggleButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  active?: boolean;
}

const ToggleButton = forwardRef<HTMLButtonElement, ToggleButtonProps>(
  ({ className = '', children, active = false, ...props }, ref) => {
    return (
      <button
        ref={ref}
        className={`
          px-3 py-1 rounded-md text-sm font-medium border transition h-11 
          ${active ? 'bg-sky-500/20 text-sky-200 border-sky-400/50' : 'bg-slate-800 text-slate-400 border-white/20 hover:text-white'}
          ${className}
        `}
        {...props}
      >
        {children}
      </button>
    );
  }
);

ToggleButton.displayName = 'ToggleButton';

export default ToggleButton;
