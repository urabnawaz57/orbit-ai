import React from "react";

interface OrbitSpinnerProps {
  size?: "sm" | "md" | "lg" | "xl";
  className?: string;
}

export default function OrbitSpinner({ size = "md", className = "" }: OrbitSpinnerProps) {
  const sizeClasses = {
    sm: "w-4 h-4",
    md: "w-8 h-8",
    lg: "w-12 h-12",
    xl: "w-20 h-20"
  };

  return (
    <div className={`relative flex items-center justify-center ${className}`}>
      <svg
        viewBox="0 0 36 36"
        fill="none"
        xmlns="http://www.w3.org/2000/svg"
        className={`${sizeClasses[size]} animate-spin`}
        style={{ animationDuration: '1.5s', animationTimingFunction: 'cubic-bezier(0.4, 0, 0.2, 1)' }}
      >
        <defs>
          <linearGradient id="orbitSpinnerGradient" x1="0%" y1="0%" x2="100%" y2="100%">
            <stop offset="0%" stopColor="#0284c7" />
            <stop offset="100%" stopColor="#4f46e5" />
          </linearGradient>
        </defs>
        {/* Back circle */}
        <circle cx="18" cy="18" r="11" stroke="url(#orbitSpinnerGradient)" strokeWidth="3.5" opacity="0.2" />
        {/* Spinning ring */}
        <ellipse cx="18" cy="18" rx="17" ry="6" stroke="url(#orbitSpinnerGradient)" strokeWidth="2" transform="rotate(-35 18 18)" />
        {/* Center dot */}
        <circle cx="18" cy="18" r="4" fill="url(#orbitSpinnerGradient)" className="animate-pulse" />
      </svg>
    </div>
  );
}
