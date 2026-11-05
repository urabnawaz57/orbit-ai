// File: frontend/app/not-found.tsx
// Purpose: 404 page
import Link from "next/link";

export default function NotFound() {
  return (
    <div className="mx-auto max-w-md px-4 py-20 text-center">
      <div className="text-6xl font-bold text-gray-300">404</div>
      <h1 className="mt-4 text-2xl font-bold text-gray-900">Page not found</h1>
      <p className="mt-2 text-sm text-gray-600">
        The page you are looking for does not exist.
      </p>
      <Link
        href="/"
        className="mt-6 inline-block rounded-md bg-brand-600 px-5 py-2 text-white hover:bg-brand-700"
      >
        Go Home
      </Link>
    </div>
  );
}