import './globals.css';

export const metadata = {
  title: 'Orbit AI - Enterprise Trade Compliance',
  description: 'Global protocol for trade compliance.',
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
