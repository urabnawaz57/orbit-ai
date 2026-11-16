export const API_BASE = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';
export const apiFetch = async (url: string, options?: RequestInit) => {
  const res = await fetch(url, options);
  return res.json();
};
