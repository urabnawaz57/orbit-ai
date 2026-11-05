// File: frontend/components/LegalNotice.tsx
// Purpose: Legal disclaimer (compact one-liner OR full notice)
interface Props {
  variant?: "compact" | "full";
  className?: string;
}

const TEXT_LINES = [
  "ORBIT acts as an escrow agent only.",
  "ORBIT is not a party to the transaction.",
  "Disputes are resolved per ICC arbitration rules.",
  "Total liability is limited to fees paid in the last 12 months.",
  "ORBIT does not provide legal advice.",
  "Auto-generated documents are DRAFTS until signed by both parties.",
];

export default function LegalNotice({ variant = "compact", className = "" }: Props) {
  if (variant === "compact") {
    return (
      <p className={`text-xs text-gray-500 ${className}`}>
        Escrow agent only · Not a party · ICC arbitration · Liability limited to fees paid
      </p>
    );
  }

  return (
    <div className={`rounded-md border border-gray-200 bg-gray-50 p-3 ${className}`}>
      <p className="text-xs font-semibold text-gray-700">Legal Notice</p>
      <ul className="mt-2 space-y-1 text-xs text-gray-600">
        {TEXT_LINES.map((line) => (
          <li key={line} className="flex gap-2">
            <span className="text-gray-400">•</span>
            <span>{line}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}