import React from "react";
export default function Logo({ className = "", size = 46 }: { className?: string; size?: number }) {
  return (
    <span className={"inline-flex items-center gap-2.5 " + className}>
      <img
        src="/brand/falctrust-mark.png"
        alt="FalcTrust"
        width={size}
        height={size}
        style={{ width: size, height: size, objectFit: "contain" }}
        className="shrink-0 select-none"
        draggable={false}
      />
      <span className="font-extrabold tracking-tight text-xl leading-none whitespace-nowrap">
        <span className="text-white">FALC</span>
        <span style={{ color: "#7FB3C8" }}>TRUST</span>
      </span>
    </span>
  );
}
