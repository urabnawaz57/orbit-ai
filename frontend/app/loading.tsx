import OrbitSpinner from "@/components/OrbitSpinner";

export default function Loading() {
  return (
    <div className="flex h-screen w-full items-center justify-center bg-slate-50/80 backdrop-blur-sm">
      <div className="flex flex-col items-center gap-5">
        <OrbitSpinner size="xl" />
        <p className="text-slate-500 font-bold tracking-widest text-sm uppercase animate-pulse">Loading FalcTrust...</p>
      </div>
    </div>
  );
}
