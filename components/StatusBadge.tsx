// File: frontend/components/StatusBadge.tsx
import type { TransactionStatus } from "@/lib/types";
import { STATUS_COLORS, STATUS_LABELS } from "@/lib/format";
export default function StatusBadge({ status, size="md" }: { status: TransactionStatus; size?: "sm"|"md" }) {
  const c = STATUS_COLORS[status] || "bg-gray-100 text-gray-800";
  const l = STATUS_LABELS[status] || status;
  const s = size==="sm" ? "px-2 py-0.5 text-xs" : "px-3 py-1 text-sm";
  return <span className={`inline-block rounded-full font-medium ${c} ${s}`}>{l}</span>;
}