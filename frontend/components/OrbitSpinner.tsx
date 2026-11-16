import React from "react";

interface OrbitSpinnerProps {
  size?: "sm" | "md" | "lg" | "xl";
  className?: string;
  color?: "gradient" | "white";
}

export default function OrbitSpinner({ size = "md", className = "", color = "gradient" }: OrbitSpinnerProps) {
  const sizeClasses = {
    sm: "w-6 h-6",
    md: "w-8 h-8",
    lg: "w-12 h-12",
    xl: "w-20 h-20"
  };

  const strokeColor = color === "white" ? "#ffffff" : "url(#orbitSpinnerGradient)";
  const fillColor = color === "white" ? "#ffffff" : "url(#orbitSpinnerGradient)";

  return (
    <div className={`relative flex items-center justify-center ${className}`}>
      {/* Custom CSS Animation for the beautiful breathing and rotating effect */}
      <style>{`
        @keyframes orbit-breathe {
          0% { transform: rotate(0deg) scale(0.9); opacity: 0.3; }
          50% { transform: rotate(180deg) scale(1.1); opacity: 1; }
          100% { transform: rotate(360deg) scale(0.9); opacity: 0.3; }
        }
        .animate-orbit-breathe {
          animation: orbit-breathe 2s cubic-bezier(0.4, 0, 0.2, 1) infinite;
        }
      `}</style>
      
      <svg
        viewBox="0 0 36 36"
        fill="none"
        xmlns="http://www.w3.org/2000/svg"
        className={`${sizeClasses[size]} animate-orbit-breathe`}
      >
        <defs>
          <linearGradient id="orbitSpinnerGradient" x1="0%" y1="0%" x2="100%" y2="100%">
            <stop offset="0%" stopColor="#0284c7" />
            <stop offset="100%" stopColor="#4f46e5" />
          </linearGradient>
        </defs>
        <circle cx="18" cy="18" r="11" stroke={strokeColor} strokeWidth="3.5" opacity="0.5" />
        <ellipse cx="18" cy="18" rx="17" ry="6" stroke={strokeColor} strokeWidth="2" transform="rotate(-35 18 18)" />
        <circle cx="18" cy="18" r="4" fill={fillColor} />
      </svg>
    </div>
  );
}
