export const getToken = (): string | null => {
  if (typeof window === 'undefined') return null;
  return localStorage.getItem('orbit_jwt') || localStorage.getItem('token') || localStorage.getItem('orbit_master_token');
};
export const clearAuth = (): void => {
  if (typeof window === 'undefined') return;
  localStorage.removeItem('orbit_jwt');
  localStorage.removeItem('token');
  localStorage.removeItem('orbit_master_token');
};
export const isAdmin = (): boolean => {
  if (typeof window === 'undefined') return false;
  return !!getToken();
};
