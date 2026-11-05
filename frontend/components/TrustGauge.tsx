// File: frontend/components/ui/TrustGauge.tsx
// Purpose: Circular trust-score gauge (0-100) — international style
// Version: 1.0.0

"use client";

interface Props {
  score: number;
  size?: number;
  label?: string;
}

export default function TrustGauge({ score, size = 120, label = "Trust Score" }: Props) {
  const clamped = Math.max(0, Math.min(100, Math.round(score)));
  const stroke = 10;
  const radius = (size - stroke) / 2;
  const circumference = 2 * Math.PI * radius;
  const offset = circumference * (1 - clamped / 100);

  const color =
    clamped >= 80 ? "#059669" /* emerald-600 */ :
    clamped >= 50 ? "#d97706" /* amber-600 */ :
                    "#dc2626" /* red-600 */;

  const tier =
    clamped >= 80 ? "Trusted" :
    clamped >= 50 ? "Standard" :
                    "At risk";

  return (
    <div className="flex flex-col items-center">
      <div className="relative" style={{ width: size, height: size }}>
        <svg width={size} height={size} className="-rotate-90">
          <circle
            cx={size / 2}
            cy={size / 2}
            r={radius}
            stroke="#e2e8f0"
            strokeWidth={stroke}
            fill="none"
          />
          <circle
            cx={size / 2}
            cy={size / 2}
            r={radius}
            stroke={color}
            strokeWidth={stroke}
            strokeLinecap="round"
            fill="none"
            strokeDasharray={circumference}
            strokeDashoffset={offset}
            style={{ transition: "stroke-dashoffset 0.6s ease" }}
          />
        </svg>
        <div className="absolute inset-0 flex flex-col items-center justify-center">
          <div className="text-3xl font-bold text-slate-900 tabular-nums">{clamped}</div>
          <div className="text-[10px] uppercase tracking-wider text-slate-400 font-medium">
            /100
          </div>
        </div>
      </div>
      <div className="mt-2 text-center">
        <div className="text-xs uppercase tracking-wide text-slate-400 font-medium">
          {label}
        </div>
        <div className="text-sm font-semibold mt-0.5" style={{ color }}>
          {tier}
        </div>
      </div>
    </div>
  );
}
