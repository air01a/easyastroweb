import { forwardRef } from 'react';
import type {InputHTMLAttributes } from 'react';
type TextInputProps = InputHTMLAttributes<HTMLInputElement>;

const TextInput = forwardRef<HTMLInputElement, TextInputProps>(
  ({ className = '', ...props }, ref) => {
    return (
      <input
        ref={ref}
        className={`ml-3 px-3 py-2 rounded-lg border border-white/20 bg-slate-800 text-white placeholder-slate-400 transition-colors focus:outline-none focus:border-sky-400 focus:ring-1 focus:ring-sky-400 ${className}`}
        {...props}
      />
    );
  }
);

TextInput.displayName = 'TextInput';

export default TextInput;
