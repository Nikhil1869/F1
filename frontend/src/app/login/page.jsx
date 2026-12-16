'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { motion } from 'framer-motion';
import GlassCard from '@/components/ui/GlassCard';
import { Button } from '@/components/ui/Button';

export default function LoginPage() {
  const [isRegister, setIsRegister] = useState(false);
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const router = useRouter();
  // null = still checking; false = this deployment has accounts turned off.
  const [user, setUser] = useState(null);
  const [accountsEnabled, setAccountsEnabled] = useState(null);

  useEffect(() => {
    let active = true;
    fetch('/api/auth/me', { credentials: 'include' })
      .then((r) => r.json())
      .then((d) => { if (active) { setAccountsEnabled(d.accountsEnabled !== false); setUser(d.user || null); } })
      .catch(() => { if (active) setAccountsEnabled(false); });
    return () => { active = false; };
  }, []);

  if (user) return (
    <div className="mx-auto max-w-md px-5 py-12 text-center">
      <h1 className="mb-6 text-xl font-bold">Signed in as {user.username}</h1>
      <button className="rounded-md bg-red-700 px-5 py-3" onClick={async () => {
        const response = await fetch('/api/auth/logout', { method: 'POST' }).catch(() => null);
        if (response?.ok) { setUser(null); setPassword(''); setError(''); }
        else setError('Sign out failed. Please retry.');
      }}>Sign out</button>
      {error && <p role="alert">{error}</p>}
    </div>
  );

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError('');
    setLoading(true);
    try {
      const url = isRegister ? '/api/auth/register' : '/api/auth/login';
      const res = await fetch(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'include',
        body: JSON.stringify({ username, password }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || 'Something went wrong');
      router.push('/');
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-[calc(100vh-4rem)] flex items-center justify-center px-5">
      {/* Background glow */}
      <div className="fixed top-0 left-1/2 -translate-x-1/2 w-[600px] h-[400px] pointer-events-none"
        style={{ background: 'radial-gradient(ellipse at 50% 0%, rgba(225,6,0,0.12) 0%, transparent 65%)', filter: 'blur(60px)' }} />

      <motion.div initial={{ opacity: 0, y: 30 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.5 }} className="w-full max-w-md">
        <GlassCard hover={false}>
          <div className="text-center mb-8">
            <h1 className="text-3xl font-black uppercase tracking-tight mb-1" style={{ fontFamily: 'var(--font-titillium)' }}>
              F1 <span className="gradient-text">Data Lab</span>
            </h1>
            <p className="text-sm text-[#9a9ab0]">{isRegister ? 'Create your account' : 'Sign in to continue'}</p>
          </div>

          {accountsEnabled === false && (
            <div role="status" className="rounded-md border border-white/10 bg-white/[0.04] px-4 py-3 text-sm text-[#d0d0de]">
              <p className="font-semibold text-white mb-1">Accounts are turned off on this public demo.</p>
              <p>This deployment has no durable database, so it does not store accounts. Every analysis works without signing in.</p>
              <Link href="/" className="mt-3 inline-block text-[#ff6b63] underline">Go to the dashboard</Link>
            </div>
          )}

          {accountsEnabled && (
          <form onSubmit={handleSubmit} className="space-y-4">
            <div>
              <label htmlFor="login-username" className="block text-xs text-[#b4b4c8] uppercase tracking-wide font-semibold mb-1.5">Username</label>
              <input id="login-username" name="username" autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} required minLength={3}
                className="w-full bg-[#12121e] border border-white/[0.08] rounded-md px-4 py-3 text-sm text-white outline-none focus:border-[#e10600] focus:shadow-[0_0_10px_rgba(225,6,0,0.35)] transition-all"
                placeholder="Enter username" />
            </div>
            <div>
              <label htmlFor="login-password" className="block text-xs text-[#b4b4c8] uppercase tracking-wide font-semibold mb-1.5">Password</label>
              <input id="login-password" name="password" type="password" autoComplete={isRegister ? 'new-password' : 'current-password'}
                value={password} onChange={(e) => setPassword(e.target.value)} required minLength={8} maxLength={128}
                className="w-full bg-[#12121e] border border-white/[0.08] rounded-md px-4 py-3 text-sm text-white outline-none focus:border-[#e10600] focus:shadow-[0_0_10px_rgba(225,6,0,0.35)] transition-all"
                placeholder="Enter password" />
            </div>

            {error && (
              <motion.div role="alert" initial={{ opacity: 0 }} animate={{ opacity: 1 }}
                className="bg-[rgba(225,6,0,0.1)] border border-[rgba(225,6,0,0.3)] rounded-md px-4 py-2.5 text-sm text-[#e10600]">
                {error}
              </motion.div>
            )}

            <Button type="submit" size="lg" className="w-full" disabled={loading}>
              {loading ? '⏳ Please wait...' : isRegister ? '🚀 Create Account' : '🔐 Sign In'}
            </Button>
          </form>
          )}

          {accountsEnabled && (
          <div className="text-center mt-6">
            <button onClick={() => { setIsRegister(!isRegister); setError(''); }}
              className="text-sm text-[#9a9ab0] hover:text-[#e10600] transition-colors bg-transparent border-none cursor-pointer">
              {isRegister ? 'Already have an account? Sign in' : "Don't have an account? Register"}
            </button>
          </div>
          )}
        </GlassCard>
      </motion.div>
    </div>
  );
}
