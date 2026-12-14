import React from 'react';

export default function TabButton({ 
  isActive, 
  icon: Icon, 
  label, 
  onClick
}) {
  return (
    <li>
      <button
        className={`inline-flex h-10 items-center justify-center gap-1 whitespace-nowrap rounded px-4 text-sm font-medium tracking-wide transition duration-300 focus-visible:outline disabled:cursor-not-allowed ${
          isActive
            ? 'bg-emerald-500 text-white hover:bg-emerald-600 focus:bg-primary-700 disabled:bg-emerald-300'
            : 'w-full justify-self-center stroke-slate-700 text-slate-700 hover:bg-emerald-50 hover:stroke-emerald-500 hover:text-emerald-500 focus:bg-emerald-50 focus:stroke-emerald-600 focus:text-emerald-600 disabled:text-emerald-300'
        }`}
        type="button"
        aria-label={label}
        aria-pressed={isActive}
        onClick={onClick}
      >
        <span className="order-2 hidden sm:block dark:text-neutral-50">{label}</span>
        <span className="relative">
          <Icon />
        </span>
      </button>
    </li>
  );
}