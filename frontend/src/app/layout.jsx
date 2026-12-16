// Fonts are self-hosted from npm (SIL Open Font License) instead of being
// fetched from Google at build time, so builds work offline/in CI and
// visitors' browsers make no third-party font requests.
import '@fontsource/outfit/400.css';
import '@fontsource/outfit/600.css';
import '@fontsource/outfit/800.css';
import '@fontsource/titillium-web/400.css';
import '@fontsource/titillium-web/600.css';
import '@fontsource/titillium-web/700.css';
import '@fontsource/titillium-web/900.css';
import './globals.css';
import StartupNotice from '@/components/StartupNotice';
import Navbar from '@/components/layout/Navbar';
import MotionProvider from '@/components/MotionProvider';

export const metadata = {
  title: 'F1 Data Lab | Race Analytics & Learning',
  description:
    'An unofficial Formula 1 fan project: explore race data, telemetry and strategy, with clearly labelled model estimates.',
};

export default function RootLayout({ children }) {
  return (
    <html lang="en" data-scroll-behavior="smooth">
      <body className="antialiased">
        <a href="#main" className="skip-link">Skip to content</a>
        <MotionProvider>
          <Navbar />
          <StartupNotice />
          <main id="main" className="pt-16">{children}</main>
        </MotionProvider>
        <footer className="max-w-6xl mx-auto px-5 py-8 text-xs text-[#8c8ca3] border-t border-white/[0.06]">
          F1 Data Lab is an unofficial fan project and is not associated with Formula 1, the FIA or any team.
          Race data from <a className="underline" href="https://docs.fastf1.dev" rel="noopener noreferrer">FastF1</a> and{' '}
          <a className="underline" href="https://openf1.org" rel="noopener noreferrer">OpenF1</a>. Predictions and simulations are estimates.
        </footer>
      </body>
    </html>
  );
}
